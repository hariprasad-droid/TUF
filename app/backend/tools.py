"""Everything TUF can do on the PC.

Each tool has a risk level that decides whether the owner is asked first:
  read   - only looks (windows, apps, files, UI elements); never asks
  screen - captures the screen for the local vision model; asks unless ask_before_screen is off
  act    - opens, clicks, types or presses keys; asks when approval is "ask"
  high   - changes files, closes windows or powers off; always asks

prepare() validates the arguments and returns a one-line summary (shown in the approval
popup) plus the function that does the work. Nothing runs during prepare().
"""

import difflib
import json
import os
import re
import shutil
import subprocess
import time
import urllib.parse
import webbrowser
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

import desktop
import office
import sites
import study
import web
from browser import Browser, BrowserError
from config import APP, MEMORY, PRIVATE
from desktop import DesktopError

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
POWERSHELL = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
UIA_SCRIPT = Path(__file__).with_name("uia.ps1")


class ToolError(Exception):
    pass


@dataclass
class Tool:
    name: str
    description: str
    properties: dict
    required: list
    risk: str
    prepare: Callable[[dict], tuple]

    def schema(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": self.properties, "required": self.required}}}


def run_powershell(args: list, timeout: float, env: dict | None = None) -> str:
    try:
        done = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass"] + args,
                              capture_output=True, timeout=timeout, creationflags=NO_WINDOW,
                              env=dict(os.environ, **(env or {})))
    except subprocess.TimeoutExpired as exc:
        raise ToolError("Windows took too long to answer.") from exc
    except OSError as exc:
        raise ToolError("PowerShell couldn't start.") from exc
    if done.returncode != 0:
        lines = [l.strip() for l in done.stderr.decode("utf-8", "replace").splitlines() if l.strip()]
        raise ToolError(lines[0] if lines else "The Windows command failed.")
    return done.stdout.decode("utf-8-sig", "replace").strip()


def _text(args: dict, key: str, limit: int = 4000, required: bool = True) -> str:
    value = args.get(key, "")
    if value is None:
        value = ""
    if not isinstance(value, (str, int, float)):
        raise ToolError(f"{key} must be text.")
    value = str(value)
    if required and not value.strip():
        raise ToolError(f"{key} is required.")
    if len(value) > limit:
        raise ToolError(f"{key} is too long (max {limit} characters).")
    return value


def _int(args: dict, key: str, default: int | None = None, low: int = -10**9, high: int = 10**9) -> int:
    value = args.get(key, default)
    if value is None or value == "":
        if default is None:
            raise ToolError(f"{key} is required.")
        value = default
    try:
        number = int(float(value))
    except (TypeError, ValueError) as exc:
        raise ToolError(f"{key} must be a number.") from exc
    return max(low, min(high, number))


def _bool(args: dict, key: str) -> bool:
    value = args.get(key, False)
    if isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "1")
    return bool(value)


def short(text: str, limit: int = 70) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _norm(name: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9+#. ]", " ", name.lower()).split())


ALIASES = {
    "chrome": "google chrome", "vs code": "visual studio code", "vscode": "visual studio code",
    "code": "visual studio code", "explorer": "file explorer", "files": "file explorer",
    "file manager": "file explorer", "cmd": "command prompt", "edge": "microsoft edge",
    "calc": "calculator", "store": "microsoft store", "control panel": "control panel",
    "task manager": "task manager", "paint": "paint", "camera": "camera",
}


class Apps:
    """Installed apps from the Start menu (desktop and Store apps)."""

    def __init__(self):
        self.items: list = []
        self.loaded = 0.0

    def all(self) -> list:
        if not self.items or time.monotonic() - self.loaded > 600:
            out = run_powershell(["-Command", "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"], 45)
            data = json.loads(out or "[]")
            if isinstance(data, dict):
                data = [data]
            self.items = [(d["Name"], d["AppID"]) for d in data if d.get("Name") and d.get("AppID")]
            self.loaded = time.monotonic()
        return self.items

    def find(self, query: str) -> list:
        q = _norm(query)
        q = ALIASES.get(q, q)
        ranked = []
        for name, app_id in self.all():
            n = _norm(name)
            if n == q:
                score = 100
            elif n.startswith(q + " ") or n.startswith(q):
                score = 80
            elif q in n:
                score = 60
            elif q.split() and all(word in n.split() for word in q.split()):
                score = 50
            else:
                ratio = difflib.SequenceMatcher(None, q, n).ratio()
                score = int(ratio * 45) if ratio >= 0.6 else 0
            if score:
                ranked.append((score, -len(n), name, app_id))
        ranked.sort(reverse=True)
        return [(name, app_id) for _, _, name, app_id in ranked]


def _within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


def resolve_path(raw: str) -> Path:
    if not isinstance(raw, str) or not raw.strip():
        raise ToolError("Give a file or folder path.")
    text = os.path.expandvars(raw.strip().strip('"')).replace("/", "\\")
    head, _, rest = text.partition("\\")
    known = desktop.known_folder(head) if head and ":" not in head else None
    if known is not None:
        path = known.joinpath(*[p for p in rest.split("\\") if p]) if rest else known
    else:
        path = Path(os.path.expanduser(text if os.name == "nt" else text.replace("\\", "/")))
        if not path.is_absolute():
            path = desktop.known_folder("home") / path
    return Path(os.path.normpath(str(path)))


def guard_read(path: Path) -> None:
    if _within(path, PRIVATE):
        raise ToolError("TUF's credential folder is off-limits.")


def guard_write(path: Path) -> None:
    guard_read(path)
    protected = [APP]
    for var in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
        if os.environ.get(var):
            protected.append(Path(os.environ[var]))
    if any(_within(path, root) for root in protected):
        raise ToolError("TUF doesn't change Windows, ProgramData or program folders.")
    if path.parent == path:
        raise ToolError("TUF doesn't change whole drives.")


def parse_point(text: str) -> tuple | None:
    """Reads a vision model's answer: {"x":..,"y":..}, a point or a bounding box on a 0-1000 scale."""
    match = re.search(r"\{.*\}|\[.*\]", text or "", re.S)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except ValueError:
        numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", match.group(0))]
        data = numbers
    if isinstance(data, list) and data and isinstance(data[0], dict):
        data = data[0]
    if isinstance(data, dict):
        if isinstance(data.get("x"), (int, float)) and isinstance(data.get("y"), (int, float)):
            return float(data["x"]), float(data["y"])
        for key in ("point_2d", "point", "bbox_2d", "bbox"):
            if isinstance(data.get(key), list):
                data = data[key]
                break
        else:
            return None
    if isinstance(data, list) and all(isinstance(n, (int, float)) for n in data):
        if len(data) == 2:
            return float(data[0]), float(data[1])
        if len(data) == 4:
            return (data[0] + data[2]) / 2, (data[1] + data[3]) / 2
    return None


SKIP_DIRS = {"node_modules", ".git", "__pycache__", "$recycle.bin", "system volume information", "windows",
             "appdata", ".venv", "venv", "site-packages", ".cache", "temp", "tmp", "programdata", "$windows.~ws",
             "windowsapps", "winsxs", ".gradle", ".nuget", ".m2", "intermediate", "deriveddatacache", "saved"}
TEXT_FILES = {".txt", ".md", ".csv", ".log", ".json", ".xml", ".html", ".htm", ".ini", ".cfg", ".conf", ".yaml", ".yml",
              ".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".kt", ".c", ".h", ".cpp", ".hpp", ".cs", ".go", ".rs", ".dart",
              ".php", ".rb", ".sql", ".ps1", ".bat", ".cmd", ".sh", ".css", ".scss", ".gd", ".tscn", ".lua", ".tex", ".rtf", ".srt"}


def _size(size: int) -> str:
    return f"{size / 2**20:.1f} MB" if size >= 2**20 else f"{max(1, size // 1024)} KB"


def _fixed_drives() -> list:
    import psutil

    drives = [p.mountpoint for p in psutil.disk_partitions(all=False) if "fixed" in p.opts or not p.opts]
    return drives or [os.environ.get("SystemDrive", "C:") + "\\"]


def _name_matcher(name: str):
    import fnmatch

    if not name:
        return None
    low = name.lower()
    if any(ch in low for ch in "*?["):
        return lambda candidate: fnmatch.fnmatch(candidate.lower(), low)
    words = low.split()
    return lambda candidate: all(word in candidate.lower() for word in words)


def find_files(roots: list, match, needle: str, seconds: float = 25, limit: int = 200) -> tuple:
    """Walks the folders without loading everything into memory. Returns ([(mtime, path, size, is_dir)], timed_out).
    A folder that is itself one of the roots is searched once, in root order."""
    deadline = time.monotonic() + seconds
    found, stack = [], [str(root) for root in reversed(roots)]
    deep = {str(root).lower() for root in roots}
    while stack:
        if time.monotonic() > deadline:
            return found, True
        folder = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        subfolders = []
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    low = entry.name.lower()
                    if entry.path.lower() in deep:
                        continue  # a root of its own, searched separately
                    if low in SKIP_DIRS or low.startswith("."):
                        continue
                    if _within(Path(entry.path), PRIVATE):
                        continue
                    if match and not needle and match(entry.name):
                        found.append((entry.stat().st_mtime, entry.path, 0, True))
                    subfolders.append(entry.path)
                elif entry.is_file(follow_symlinks=False):
                    if match and not match(entry.name):
                        continue
                    stat = entry.stat()
                    if needle:
                        if os.path.splitext(entry.name)[1].lower() not in TEXT_FILES or stat.st_size > 5 * 2**20:
                            continue
                        with open(entry.path, "rb") as fp:
                            if needle not in fp.read().decode("utf-8", "ignore").lower():
                                continue
                    found.append((stat.st_mtime, entry.path, stat.st_size, False))
            except OSError:
                continue
            if len(found) >= limit:
                return found, False
        stack.extend(reversed(subfolders))
    return found, False


class Toolbox:
    def __init__(self, brain, settings: dict, apps: Apps | None = None, browser: Browser | None = None):
        self.brain = brain
        self.settings = settings
        self.apps = apps or Apps()
        self.browser = browser or Browser(settings.get("browser", "auto"))
        self.elements: dict = {}
        self.web_items: dict = {}
        self.tools: dict[str, Tool] = {}
        self._register()

    # ----- registry -----
    def add(self, name, description, properties, required, risk, prepare):
        self.tools[name] = Tool(name, description, properties, required, risk, prepare)

    def get(self, name: str) -> Tool | None:
        return self.tools.get(name)

    def schemas(self) -> list:
        return [t.schema() for t in self.tools.values()]

    def _register(self):
        S, I, B = {"type": "string"}, {"type": "integer"}, {"type": "boolean"}
        add = self.add
        add("system_status", "CPU, memory, disk, battery and the apps using the most memory.", {}, [], "read", self.p_status)
        add("list_windows", "List open windows (front first) with their ids.", {}, [], "read", self.p_list_windows)
        add("focus_window", "Bring a window to the front.", {"window_id": I}, ["window_id"], "act", self.p_focus)
        add("close_window", "Close a window (the app may ask to save).", {"window_id": I}, ["window_id"], "high", self.p_close)
        add("find_apps", "Search installed apps by name.", {"query": S}, ["query"], "read", self.p_find_apps)
        add("open_app", "Open an installed app by name, e.g. 'notepad', 'chrome', 'settings'.", {"name": S}, ["name"], "act", self.p_open_app)
        add("get_ui_elements", "List buttons, fields, links and menu items in a window (default: the front app window) with ids for click_element.",
            {"window_id": I}, [], "read", self.p_elements)
        add("click_element", "Click an element id from get_ui_elements.",
            {"element_id": S, "button": {"type": "string", "enum": ["left", "right"]}, "double": B}, ["element_id"], "act", self.p_click_element)
        add("click", "Click at screen pixel coordinates.",
            {"x": I, "y": I, "button": {"type": "string", "enum": ["left", "right", "middle"]}, "double": B}, ["x", "y"], "act", self.p_click)
        add("click_on_screen", "Look at the screen and click the thing described, e.g. 'the blue Subscribe button'. "
            "Use when get_ui_elements doesn't list it.",
            {"description": S, "button": {"type": "string", "enum": ["left", "right"]}, "double": B}, ["description"], "act",
            self.p_click_on_screen)
        add("mouse_move", "Move the mouse pointer to a point without clicking (to hover and show menus or tooltips).",
            {"x": I, "y": I}, ["x", "y"], "act", self.p_mouse_move)
        add("drag", "Drag with the mouse from one point to another (move files or windows, sliders, select text).",
            {"from_x": I, "from_y": I, "to_x": I, "to_y": I, "button": {"type": "string", "enum": ["left", "right"]}},
            ["from_x", "from_y", "to_x", "to_y"], "act", self.p_drag)
        add("hold_keys", "Hold a key or shortcut down for some seconds (max 10), e.g. 'w' for 3 seconds in a game.",
            {"keys": S, "seconds": {"type": "number"}}, ["keys", "seconds"], "act", self.p_hold_keys)
        add("type_text", "Type text into the front app window (focus or click the field first).",
            {"text": S, "press_enter": B}, ["text"], "act", self.p_type)
        add("press_keys", "Press keys or shortcuts in the front app window, e.g. 'ctrl+s', 'alt+f4', 'enter', 'win+d'. Several: 'ctrl+a ctrl+c'.",
            {"keys": S}, ["keys"], "act", self.p_keys)
        add("scroll", "Scroll the front window or at a point.",
            {"direction": {"type": "string", "enum": ["up", "down"]}, "amount": I, "x": I, "y": I}, ["direction"], "act", self.p_scroll)
        add("look_at_screen", "Capture the screen and ask the local vision model a question about it (e.g. read an error).",
            {"question": S}, ["question"], "screen", self.p_look)
        add("find_on_screen", "Find something visible on screen and get its pixel coordinates for click.",
            {"description": S}, ["description"], "screen", self.p_find_on_screen)
        add("list_folder", "List a folder. Shortcuts: desktop, documents, downloads, pictures, music, videos, home.",
            {"path": S}, ["path"], "read", self.p_list_folder)
        add("read_text_file", "Read the start of a text file.", {"path": S}, ["path"], "read", self.p_read_file)
        add("write_text_file", "Create, overwrite or append to a text file.",
            {"path": S, "content": S, "mode": {"type": "string", "enum": ["create", "overwrite", "append"]}}, ["path", "content"], "high", self.p_write_file)
        add("copy_path", "Copy a file or folder.", {"source": S, "destination": S}, ["source", "destination"], "high", self.p_copy)
        add("move_path", "Move or rename a file or folder.", {"source": S, "destination": S}, ["source", "destination"], "high", self.p_move)
        add("delete_path", "Move a file or folder to the Recycle Bin.", {"path": S}, ["path"], "high", self.p_delete)
        add("open_path", "Open a file or folder with its default app.", {"path": S}, ["path"], "act", self.p_open_path)
        add("find_files", "Search this PC for files and folders by name (e.g. 'resume', '*.pdf') and/or by text inside text files. "
            "folder: where to look (default: your user folders; 'all' = every drive).",
            {"name": S, "contains": S, "folder": S}, [], "read", self.p_find_files)
        add("clipboard", "Read the clipboard text, or put text on the clipboard.",
            {"action": {"type": "string", "enum": ["get", "set"]}, "text": S}, ["action"], "act", self.p_clipboard)
        add("site_guide", "How to use a learning, coding-practice or certification site (HackerRank, LeetCode, CodeChef, "
            "Codeforces, GeeksforGeeks, NPTEL, Infosys Springboard, Microsoft Learn, Kaggle, Coursera and more): "
            "its useful pages and links. Call it before opening one of these sites.",
            {"site": S}, [], "read", self.p_site_guide)
        add("study", "The owner's study list of courses and certifications: add, update (status: not started, in progress, "
            "done; deadline), remove or list them.",
            {"action": {"type": "string", "enum": ["add", "update", "remove", "list"]}, "name": S, "site": S,
             "status": S, "deadline": S, "link": S, "note": S}, ["action"], "read", self.p_study)
        add("open_url", "Open a web page in the default browser.", {"url": S}, ["url"], "act", self.p_open_url)
        add("web_search", "Search the internet and get the top results (title, address, snippet). Then use web_read on a result.",
            {"query": S}, ["query"], "read", self.p_search)
        add("web_read", "Read the text of a public web page without opening a browser. Long pages come in parts: part 2, 3...",
            {"url": S, "part": I}, ["url"], "read", self.p_fetch_page)
        add("media", "Media and volume keys.",
            {"action": {"type": "string", "enum": ["play_pause", "next", "previous", "volume_up", "volume_down", "mute"]}, "times": I},
            ["action"], "act", self.p_media)
        add("lock_pc", "Lock the PC.", {}, [], "act", self.p_lock)
        add("power", "Sleep, restart or shut down (restart/shutdown wait 60 s; 'shutdown /a' cancels).",
            {"action": {"type": "string", "enum": ["sleep", "restart", "shutdown"]}}, ["action"], "high", self.p_power)
        add("browser_open", "Open a web address in TUF's browser window (new_tab to keep the current page).",
            {"url": S, "new_tab": B}, ["url"], "act", self.p_web_open)
        add("browser_read", "Read the title, address and text of the current page in TUF's browser.", {}, [], "read", self.p_web_read)
        add("browser_elements", "List the links, buttons and fields on the current page with numbers for browser_click/browser_type.",
            {}, [], "read", self.p_web_elements)
        add("browser_click", "Click a numbered link or button from browser_elements.", {"element": I}, ["element"], "act", self.p_web_click)
        add("browser_type", "Type into a numbered field from browser_elements (replaces its text); submit presses Enter.",
            {"element": I, "text": S, "submit": B}, ["element", "text"], "act", self.p_web_type)
        add("browser_scroll", "Scroll the current page.", {"direction": {"type": "string", "enum": ["up", "down"]}}, ["direction"], "read", self.p_web_scroll)
        add("browser_back", "Go back to the previous page.", {}, [], "act", self.p_web_back)
        add("browser_tabs", "List the tabs in TUF's browser with their ids.", {}, [], "read", self.p_web_tabs)
        add("browser_switch_tab", "Switch to a tab id from browser_tabs.", {"tab_id": S}, ["tab_id"], "read", self.p_web_switch)
        add("browser_close_tab", "Close a tab id from browser_tabs.", {"tab_id": S}, ["tab_id"], "act", self.p_web_close)
        add("browser_look", "Look at the current page with the local vision model, only for images, charts and layout (use browser_read for its text).",
            {"question": S}, ["question"], "screen", self.p_web_look)
        P = {"type": "string", "description": "File path, e.g. documents\\marks.xlsx. Leave out to use the file already open in Office."}
        add("excel_read", "Read cells from an Excel workbook (a file, or the workbook open in Excel).",
            {"path": P, "sheet": S, "range": {"type": "string", "description": "e.g. A1:D20; leave out for all used cells"}}, [], "read", self.p_excel_read)
        add("excel_write", "Write a table of values or formulas into Excel. Creates the file if it doesn't exist. values example: [[\"Name\",\"Marks\"],[\"Hari\",90],[\"Total\",\"=SUM(B2:B2)\"]].",
            {"path": P, "sheet": S, "cell": {"type": "string", "description": "top-left cell, default A1"},
             "values": {"type": "array", "items": {"type": "array", "items": {}}}, "bold_header": B}, ["values"], "high", self.p_excel_write)
        add("word_read", "Read the text of a Word document (a file, or the document open in Word).", {"path": P}, [], "read", self.p_word_read)
        add("word_write", "Write text into a Word document (creates it if needed). Lines starting with '# ', '## ' or '### ' become headings and '- ' bullets.",
            {"path": P, "text": S, "mode": {"type": "string", "enum": ["append", "replace"]}}, ["text"], "high", self.p_word_write)
        add("powerpoint_read", "Read the slides of a PowerPoint presentation (a file, or the one open in PowerPoint).", {"path": P}, [], "read", self.p_ppt_read)
        add("powerpoint_write", "Add slides to a PowerPoint presentation (creates it if needed). slides example: [{\"title\": \"Intro\", \"bullets\": [\"Point 1\", \"Point 2\"]}].",
            {"path": P, "slides": {"type": "array", "items": {"type": "object", "properties": {"title": S, "bullets": {"type": "array", "items": S}}}}},
            ["slides"], "high", self.p_ppt_write)
        add("office_save_pdf", "Save a Word, Excel or PowerPoint file as a PDF.", {"path": S, "output": S}, ["path"], "high", self.p_office_pdf)
        add("run_command", "Run a PowerShell command and return its output. Always asks the owner first. Use when no other tool fits.",
            {"command": S}, ["command"], "high", self.p_command)
        add("remember", "Save a short note about the owner for future conversations.", {"note": S}, ["note"], "read", self.p_remember)
        add("wait", "Wait a few seconds for something to load.", {"seconds": I}, ["seconds"], "read", self.p_wait)

    # ----- system -----
    def p_status(self, args):
        def run():
            import psutil

            disk = psutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\" if os.name == "nt" else "/")
            lines = [f"CPU {psutil.cpu_percent(interval=0.3):.0f}%",
                     f"Memory {psutil.virtual_memory().percent:.0f}% used",
                     f"System drive {disk.free / 2**30:.0f} GB free of {disk.total / 2**30:.0f} GB"]
            battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
            if battery:
                lines.append(f"Battery {battery.percent:.0f}%{' (charging)' if battery.power_plugged else ''}")
            usage = {}
            for proc in psutil.process_iter(["name", "memory_info"]):
                try:
                    usage[proc.info["name"]] = usage.get(proc.info["name"], 0) + proc.info["memory_info"].rss
                except (TypeError, AttributeError):
                    continue
            top = sorted(usage.items(), key=lambda kv: kv[1], reverse=True)[:6]
            lines.append("Top memory: " + ", ".join(f"{n} {b / 2**20:.0f} MB" for n, b in top))
            return "\n".join(lines)
        return "Check system status", run

    # ----- windows -----
    def p_list_windows(self, args):
        def run():
            windows = desktop.list_windows()
            if not windows:
                return "No app windows are open."
            return "\n".join(f"id={w['id']} | {w['app']} | {w['title']}{' (minimized)' if w['minimized'] else ''}" for w in windows)
        return "List open windows", run

    def _window(self, args) -> tuple:
        hwnd = _int(args, "window_id")
        if not desktop.window_exists(hwnd):
            raise ToolError("That window id doesn't exist. Call list_windows again.")
        return hwnd, desktop.window_title(hwnd) or "untitled window"

    def p_focus(self, args):
        hwnd, title = self._window(args)

        def run():
            ok = desktop.focus(hwnd)
            return f"'{title}' is in front." if ok else f"Windows didn't let TUF bring '{title}' to the front."
        return f"Bring '{short(title)}' to the front", run

    def p_close(self, args):
        hwnd, title = self._window(args)

        def run():
            desktop.close_window(hwnd)
            time.sleep(0.6)
            return f"Asked '{title}' to close." + (" It is still open (maybe a save prompt)." if desktop.window_exists(hwnd) else "")
        return f"Close '{short(title)}'", run

    # ----- apps -----
    def p_find_apps(self, args):
        query = _text(args, "query", 100)

        def run():
            matches = self.apps.find(query)[:8]
            return "\n".join(name for name, _ in matches) if matches else f"No installed app matches '{query}'."
        return f"Search apps for '{short(query)}'", run

    def p_open_app(self, args):
        query = _text(args, "name", 100)
        matches = self.apps.find(query)
        if not matches:
            raise ToolError(f"No installed app matches '{query}'. Try find_apps.")
        name, app_id = matches[0]

        def run():
            subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + app_id], creationflags=NO_WINDOW)
            time.sleep(2.0)
            front = desktop.front_app_window()
            title = desktop.window_title(front) if front else ""
            return f"Opened {name}." + (f" Front window now: '{title}' (id={front})." if title else "")
        return f"Open {name}", run

    # ----- UI elements -----
    def p_elements(self, args):
        hwnd = _int(args, "window_id", 0)
        if hwnd and not desktop.window_exists(hwnd):
            raise ToolError("That window id doesn't exist. Call list_windows again.")

        def run():
            target = hwnd or desktop.front_app_window()
            if not target:
                return "No app window is open."
            data = json.loads(run_powershell(["-File", str(UIA_SCRIPT), "-Handle", str(target)], 30) or "{}")
            self.elements = {}
            lines = [f"Window '{data.get('window', '')}' (id={target}):"]
            for i, e in enumerate(data.get("elements") or [], 1):
                key = f"e{i}"
                self.elements[key] = dict(e, window=target)
                state = "" if e.get("enabled", True) else " (disabled)"
                lines.append(f"{key} {e.get('type')} '{short(e.get('name', ''), 60)}'{state}")
            if len(lines) == 1:
                lines.append("No named controls found. Try look_at_screen or keyboard shortcuts.")
            return "\n".join(lines)
        return "Read the controls in the front window", run

    def p_click_element(self, args):
        key = _text(args, "element_id", 10).strip().lower()
        element = self.elements.get(key)
        if not element:
            raise ToolError("Unknown element id. Call get_ui_elements first.")
        button = args.get("button") or "left"
        double = _bool(args, "double")
        title = desktop.window_title(element["window"])

        def run():
            if desktop.window_exists(element["window"]):
                desktop.focus(element["window"])
            desktop.click(element["x"], element["y"], button, double)
            time.sleep(0.4)
            return f"Clicked {element['type']} '{element['name']}'. Call get_ui_elements to see the result."
        verb = "Double-click" if double else ("Right-click" if button == "right" else "Click")
        return f"{verb} {element['type']} '{short(element['name'], 50)}' in '{short(title, 40)}'", run

    def p_click(self, args):
        x, y = _int(args, "x"), _int(args, "y")
        button = args.get("button") or "left"
        double = _bool(args, "double")

        def run():
            desktop.click(x, y, button, double)
            return f"Clicked at ({x}, {y})."
        return f"{'Double-click' if double else button.capitalize() + '-click'} at screen point ({x}, {y})", run

    def _target(self) -> tuple:
        hwnd = desktop.front_app_window()
        if not hwnd:
            raise ToolError("There's no app window to send keys to. Open or focus one first.")
        return hwnd, desktop.window_title(hwnd) or "the front window"

    def _bring(self, hwnd: int) -> None:
        if desktop.foreground() != hwnd and not desktop.focus(hwnd):
            raise ToolError("Windows didn't let TUF bring that window to the front. Click it, then try again.")

    def p_type(self, args):
        text = _text(args, "text", 5000)
        enter = _bool(args, "press_enter")
        hwnd, title = self._target()

        def run():
            self._bring(hwnd)
            desktop.type_text(text + ("\n" if enter else ""))
            return f"Typed {len(text)} characters into '{title}'."
        return f"Type into '{short(title, 40)}': \"{short(text, 120)}\"{' then Enter' if enter else ''}", run

    def p_keys(self, args):
        keys = _text(args, "keys", 100)
        for combo in keys.replace(",", " ").split():
            try:
                desktop.parse_combo(combo)
            except DesktopError as exc:
                raise ToolError(str(exc)) from exc
        hwnd, title = self._target()

        def run():
            self._bring(hwnd)
            desktop.press_keys(keys)
            return f"Pressed {keys}."
        return f"Press {keys} in '{short(title, 50)}'", run

    def p_scroll(self, args):
        direction = args.get("direction")
        if direction not in ("up", "down"):
            raise ToolError("direction must be up or down.")
        amount = _int(args, "amount", 5, 1, 30)
        x, y = args.get("x"), args.get("y")
        point = (_int(args, "x"), _int(args, "y")) if x is not None and y is not None else None

        def run():
            if point:
                desktop.scroll(amount if direction == "up" else -amount, *point)
            else:
                self._bring(self._target()[0])
                desktop.scroll(amount if direction == "up" else -amount)
            return f"Scrolled {direction}."
        return f"Scroll {direction} {amount}" + (f" at ({point[0]}, {point[1]})" if point else ""), run

    # ----- screen -----
    def p_look(self, args):
        question = _text(args, "question", 1000)

        def run():
            png, _, _ = desktop.screenshot_b64()
            prompt = ("This is a screenshot of a Windows PC. " + question +
                      "\nAnswer precisely and quote any relevant text you can read.")
            return self.brain.look(prompt, png)
        return "Capture the screen and look at it (stays on this PC)", run

    def _locate(self, description: str):
        """Asks the vision model where something is. Returns screen pixels or None."""
        png, _, screen = desktop.screenshot_b64()
        prompt = (f"Locate this in the screenshot: {description}\n"
                  'Reply with only JSON like {"x": 500, "y": 300} on a 0-1000 scale '
                  "(0,0 = top-left, 1000,1000 = bottom-right). If it is not visible reply {\"x\": null, \"y\": null}.")
        point = parse_point(self.brain.look(prompt, png))
        if not point:
            return None
        return (round(max(0, min(1000, point[0])) / 1000 * (screen[0] - 1)),
                round(max(0, min(1000, point[1])) / 1000 * (screen[1] - 1)))

    def p_find_on_screen(self, args):
        description = _text(args, "description", 300)

        def run():
            point = self._locate(description)
            if not point:
                return f"Couldn't find '{description}' on screen."
            return f"'{description}' looks to be at ({point[0]}, {point[1]}). Use click with these coordinates."
        return f"Capture the screen to find '{short(description, 50)}' (stays on this PC)", run

    def p_click_on_screen(self, args):
        description = _text(args, "description", 300)
        button = args.get("button") or "left"
        if button not in ("left", "right"):
            raise ToolError("button must be left or right.")
        double = _bool(args, "double")

        def run():
            point = self._locate(description)
            if not point:
                return f"Couldn't find '{description}' on screen, so nothing was clicked."
            desktop.click(point[0], point[1], button, double)
            return f"Clicked '{description}' at ({point[0]}, {point[1]}). Check the result with look_at_screen or get_ui_elements."
        kind = "Double-click" if double else ("Right-click" if button == "right" else "Click")
        return f"Look at the screen and {kind.lower()} '{short(description, 60)}'", run

    def p_mouse_move(self, args):
        x, y = _int(args, "x"), _int(args, "y")

        def run():
            desktop.move(x, y)
            return f"The mouse pointer is at ({x}, {y})."
        return f"Move the mouse to ({x}, {y})", run

    def p_drag(self, args):
        x1, y1, x2, y2 = (_int(args, k) for k in ("from_x", "from_y", "to_x", "to_y"))
        button = args.get("button") or "left"
        if button not in ("left", "right"):
            raise ToolError("button must be left or right.")

        def run():
            desktop.drag(x1, y1, x2, y2, button)
            return f"Dragged from ({x1}, {y1}) to ({x2}, {y2})."
        return f"Drag the mouse from ({x1}, {y1}) to ({x2}, {y2})", run

    def p_hold_keys(self, args):
        keys = _text(args, "keys", 40).strip()
        try:
            desktop.parse_combo(keys)
            seconds = max(0.1, min(10.0, float(args.get("seconds") or 1)))
        except DesktopError as exc:
            raise ToolError(str(exc)) from exc
        except (TypeError, ValueError) as exc:
            raise ToolError("seconds must be a number.") from exc
        hwnd, title = self._target()

        def run():
            self._bring(hwnd)
            desktop.hold_keys(keys, seconds)
            return f"Held {keys} for {seconds:g} seconds."
        return f"Hold {keys} for {seconds:g} s in '{short(title, 40)}'", run

    # ----- files -----
    def p_list_folder(self, args):
        path = resolve_path(_text(args, "path", 500))
        guard_read(path)

        def run():
            if not path.is_dir():
                return f"{path} isn't a folder."
            entries = sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
            lines = [f"{path} ({len(entries)} items):"]
            for entry in entries[:120]:
                try:
                    if entry.is_dir():
                        lines.append(f"[folder] {entry.name}")
                    else:
                        stat = entry.stat()
                        stamp = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d")
                        lines.append(f"{entry.name}  {stat.st_size / 1024:.0f} KB  {stamp}")
                except OSError:
                    lines.append(entry.name)
            if len(entries) > 120:
                lines.append(f"… and {len(entries) - 120} more")
            return "\n".join(lines)
        return f"List {path}", run

    def p_site_guide(self, args):
        name = _text(args, "site", 80, required=False).strip()

        def run():
            return sites.guide(name)
        return f"Look up how to use {short(name, 40) or 'learning sites'}", run

    def p_study(self, args):
        action = args.get("action") or "list"
        text = {k: (str(args.get(k)) if args.get(k) is not None else "") for k in ("name", "site", "status", "deadline", "link", "note")}

        def run():
            try:
                if action == "list":
                    return study.listing()
                if action == "add":
                    return study.add(**text)
                if action == "update":
                    return study.update(**text)
                if action == "remove":
                    return study.remove(text["name"])
            except study.StudyError as exc:
                raise ToolError(str(exc)) from exc
            raise ToolError("action must be add, update, remove or list.")
        what = {"list": "Show the study list", "add": f"Add '{short(text['name'], 50)}' to the study list",
                "update": f"Update '{short(text['name'], 50)}' on the study list",
                "remove": f"Remove '{short(text['name'], 50)}' from the study list"}.get(action, "Study list")
        return what, run

    def p_find_files(self, args):
        name = _text(args, "name", 200, required=False).strip().strip('"')
        contains = _text(args, "contains", 200, required=False).strip()
        if not name and not contains:
            raise ToolError("Give a name and/or text to look for.")
        where = _text(args, "folder", 500, required=False).strip() or "home"
        if where.lower() in ("all", "pc", "everywhere", "computer", "all drives"):
            # Your own folders first, so a 25-second search finds your files before program folders.
            roots = [Path.home()] + [Path(d) for d in _fixed_drives()]
            where = "all drives"
        else:
            roots = [resolve_path(where)]
        for root in roots:
            guard_read(root)
        match = _name_matcher(name)
        needle = contains.lower()

        def run():
            found, timed_out = find_files(roots, match, needle)
            if not found:
                return f"Nothing found in {where}." + (" The search stopped after 25 seconds; give a folder to search deeper." if timed_out else "")
            found.sort(key=lambda item: item[0], reverse=True)
            lines = [f"Found {len(found)}{'+' if len(found) >= 200 else ''} in {where} (newest first):"]
            for mtime, path, size, is_dir in found[:40]:
                stamp = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d")
                lines.append(f"[folder] {path}  {stamp}" if is_dir else f"{path}  {_size(size)}  {stamp}")
            if len(found) > 40:
                lines.append(f"… and {len(found) - 40} more. Narrow the search with a folder or a longer name.")
            if timed_out:
                lines.append("(Stopped after 25 seconds; there may be more.)")
            return "\n".join(lines)
        what = " ".join(x for x in (f"named '{name}'" if name else "", f"containing '{contains}'" if contains else "") if x)
        return f"Find files {what} in {short(where, 60)}", run

    def p_clipboard(self, args):
        action = args.get("action") or "get"
        utf8 = "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
        if action == "get":
            def run():
                text = run_powershell(["-Command", utf8 + "Get-Clipboard -Raw"], 15)
                if not text:
                    return "The clipboard has no text."
                return text if len(text) <= 3000 else text[:3000] + "\n… (truncated)"
            return "Read the clipboard", run
        if action != "set":
            raise ToolError("action must be get or set.")
        text = _text(args, "text", 20_000)

        def run():
            run_powershell(["-Command", "Set-Clipboard -Value $env:TUF_CLIP"], 15, env={"TUF_CLIP": text})
            return f"Copied {len(text)} characters to the clipboard."
        return f"Copy '{short(text, 60)}' to the clipboard", run

    def p_read_file(self, args):
        path = resolve_path(_text(args, "path", 500))
        guard_read(path)

        def run():
            if not path.is_file():
                return f"{path} isn't a file."
            with path.open("rb") as fp:
                data = fp.read(6000)
            if b"\x00" in data[:1000]:
                return f"{path.name} is not a text file."
            return data.decode("utf-8", "replace") + ("\n… (truncated)" if path.stat().st_size > 6000 else "")
        return f"Read {path}", run

    def p_write_file(self, args):
        path = resolve_path(_text(args, "path", 500))
        content = _text(args, "content", 200_000, required=False)
        mode = args.get("mode") or "create"
        if mode not in ("create", "overwrite", "append"):
            raise ToolError("mode must be create, overwrite or append.")
        guard_write(path)
        if mode == "create" and path.exists():
            raise ToolError(f"{path} already exists. Use mode overwrite or append.")

        def run():
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a" if mode == "append" else "w", encoding="utf-8", newline="") as fp:
                fp.write(content)
            return f"Saved {path}."
        verb = {"create": "Create", "overwrite": "Overwrite", "append": "Add to"}[mode]
        return f"{verb} file {path} with: \"{short(content, 100)}\"", run

    def _two_paths(self, args) -> tuple:
        source = resolve_path(_text(args, "source", 500))
        destination = resolve_path(_text(args, "destination", 500))
        guard_read(source)
        guard_write(destination)
        if not source.exists():
            raise ToolError(f"{source} doesn't exist.")
        if destination.is_dir():
            destination = destination / source.name
        if destination.exists():
            raise ToolError(f"{destination} already exists.")
        return source, destination

    def p_copy(self, args):
        source, destination = self._two_paths(args)

        def run():
            if source.is_dir():
                shutil.copytree(source, destination)
            else:
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
            return f"Copied to {destination}."
        return f"Copy {source} to {destination}", run

    def p_move(self, args):
        source, destination = self._two_paths(args)
        guard_write(source)

        def run():
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(destination))
            return f"Moved to {destination}."
        return f"Move {source} to {destination}", run

    def p_delete(self, args):
        path = resolve_path(_text(args, "path", 500))
        guard_write(path)
        if not path.exists():
            raise ToolError(f"{path} doesn't exist.")
        kind = "folder" if path.is_dir() else "file"

        def run():
            method = "DeleteDirectory" if kind == "folder" else "DeleteFile"
            run_powershell(["-Command",
                            "Add-Type -AssemblyName Microsoft.VisualBasic; "
                            f"[Microsoft.VisualBasic.FileIO.FileSystem]::{method}($env:TUF_PATH, 'OnlyErrorDialogs', 'SendToRecycleBin')"],
                           60, env={"TUF_PATH": str(path)})
            return f"Moved {path.name} to the Recycle Bin."
        return f"Delete {kind} {path} (to the Recycle Bin)", run

    def p_open_path(self, args):
        path = resolve_path(_text(args, "path", 500))
        guard_read(path)
        if not path.exists():
            raise ToolError(f"{path} doesn't exist.")
        if path.suffix.lower() in (".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".msi", ".scr", ".lnk", ".com"):
            raise ToolError("TUF doesn't run programs or scripts from files. Use open_app for installed apps.")

        def run():
            os.startfile(str(path))  # type: ignore[attr-defined]
            time.sleep(1.5)
            return f"Opened {path.name}."
        return f"Open {path}", run

    # ----- web -----
    def p_open_url(self, args):
        url = _text(args, "url", 2000).strip()
        if not re.match(r"^https?://", url, re.I):
            if re.match(r"^[\w.-]+\.[a-z]{2,}(/.*)?$", url, re.I):
                url = "https://" + url
            else:
                raise ToolError("Only web addresses (http or https) can be opened.")

        def run():
            webbrowser.open(url)
            time.sleep(1.5)
            return f"Opened {url} in the browser."
        return f"Open {short(url, 90)} in your browser", run

    def p_search(self, args):
        query = _text(args, "query", 300).strip()

        def run():
            try:
                results = web.search(query)
            except web.WebError:
                # Fall back to a real browser, which search engines always answer properly.
                try:
                    self.browser.open("https://duckduckgo.com/?q=" + urllib.parse.quote_plus(query))
                    time.sleep(1.5)
                    page = self.browser.read()
                except BrowserError as exc:
                    raise ToolError(f"The web search didn't work: {exc}") from exc
                return (f"Web results for '{query}' (from TUF's browser):\n{page['text'][:3000]}\n"
                        "Use web_read with an address, or browser_elements to click a result.")
            lines = [f"Web results for '{query}':"]
            for n, item in enumerate(results, 1):
                lines.append(f"{n}. {item['title']}\n   {item['url']}" + (f"\n   {short(item['snippet'], 240)}" if item["snippet"] else ""))
            lines.append("Use web_read with an address above to read a page.")
            return "\n".join(lines)
        return f"Search the web for '{short(query, 80)}'", run

    def p_fetch_page(self, args):
        url = _text(args, "url", 2000).strip()
        if not re.match(r"^https?://", url, re.I):
            url = "https://" + url
        part = _int(args, "part", 1, 1, 50)
        size = 3000

        def run():
            try:
                page = web.read(url)
            except web.WebError as exc:
                raise ToolError(str(exc)) from exc
            text = page["text"]
            parts = max(1, -(-len(text) // size))
            if part > parts:
                return f"The page has only {parts} part(s)."
            chunk = text[(part - 1) * size: part * size]
            more = f"\n… (part {part} of {parts}; ask web_read part {part + 1} for more)" if part < parts else ""
            return f"{page['title']} | {page['url']} (part {part} of {parts})\n\n{chunk}{more}"
        return f"Read the web page {short(url, 90)}", run

    # ----- media and power -----
    def p_media(self, args):
        keys = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD}
        action = args.get("action")
        if action not in keys:
            raise ToolError("Unknown media action.")
        times = _int(args, "times", 5 if action.startswith("volume_") and action != "mute" else 1, 1, 50)

        def run():
            desktop.press_vk(keys[action], times)
            return f"Done: {action.replace('_', ' ')}."
        label = action.replace("_", " ") + (f" ×{times}" if times > 1 else "")
        return f"Media: {label}", run

    def p_lock(self, args):
        def run():
            desktop.lock()
            return "Locked the PC."
        return "Lock the PC", run

    def p_power(self, args):
        action = args.get("action")
        commands = {
            "sleep": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
            "restart": ["shutdown.exe", "/r", "/t", "60"],
            "shutdown": ["shutdown.exe", "/s", "/t", "60"],
        }
        if action not in commands:
            raise ToolError("action must be sleep, restart or shutdown.")

        def run():
            subprocess.Popen(commands[action], creationflags=NO_WINDOW)
            return f"{action.capitalize()} started." + (" Run 'shutdown /a' within 60 seconds to cancel." if action != "sleep" else "")
        return {"sleep": "Put the PC to sleep", "restart": "Restart the PC in 60 seconds",
                "shutdown": "Shut down the PC in 60 seconds"}[action], run

    # ----- TUF's browser -----
    def _url(self, args) -> str:
        url = _text(args, "url", 2000).strip()
        if re.match(r"^https?://", url, re.I):
            return url
        if re.match(r"^[\w.-]+\.[a-z]{2,}(:\d+)?(/.*)?$", url, re.I):
            return "https://" + url
        raise ToolError("Only web addresses (http or https) can be opened.")

    def p_web_open(self, args):
        url = self._url(args)
        new_tab = _bool(args, "new_tab")

        def run():
            return "Opened: " + self.browser.open(url, new_tab) + ". Use browser_read or browser_elements next."
        return f"Open {short(url, 90)} in TUF's browser" + (" (new tab)" if new_tab else ""), run

    def p_web_read(self, args):
        def run():
            page = self.browser.read()
            return f"{page['title']} | {page['url']}\n\n{page['text']}"
        return "Read the current web page", run

    def p_web_elements(self, args):
        def run():
            data = self.browser.elements()
            self.web_items = {item["n"]: item for item in data["items"]}
            lines = [f"{data['title']} | {data['url']}"]
            for item in data["items"]:
                kind = item["type"] or item["tag"]
                extra = f" -> {item['href']}" if item["href"] and item["tag"] == "a" else ""
                lines.append(f"{item['n']} {item['tag']}[{kind}] '{item['label']}'{extra}")
            if len(lines) == 1:
                lines.append("No links, buttons or fields are visible. Try browser_scroll or browser_read.")
            return "\n".join(lines)
        return "List the links, buttons and fields on the page", run

    def _web_item(self, args) -> tuple:
        n = _int(args, "element")
        item = self.web_items.get(n)
        if not item:
            raise ToolError("Unknown element number. Call browser_elements first.")
        return n, item

    def _no_graded_tests(self) -> None:
        """TUF helps the owner learn; it doesn't answer graded tests or certification exams for them."""
        try:
            url = self.browser.tab().get("url", "")
        except BrowserError:
            return
        if study.is_assessment(url):
            raise ToolError("This page is a graded test or certification exam. TUF won't answer or click through it "
                            "for the owner; it can explain the topics or quiz them so they're ready to take it.")

    def p_web_click(self, args):
        n, item = self._web_item(args)
        self._no_graded_tests()

        def run():
            return "Clicked. Page now: " + self.browser.click(n)
        return f"Click {item['tag']} '{short(item['label'], 60)}' on the web page", run

    def p_web_type(self, args):
        n, item = self._web_item(args)
        self._no_graded_tests()
        if item["type"] == "password":
            raise ToolError("TUF doesn't type passwords. Ask the owner to type it in the browser.")
        text = _text(args, "text", 5000)
        submit = _bool(args, "submit")

        def run():
            return "Typed. Page now: " + self.browser.type(n, text, submit)
        return f"Type into '{short(item['label'], 40)}' on the web page: \"{short(text, 100)}\"{' then Enter' if submit else ''}", run

    def p_web_scroll(self, args):
        direction = args.get("direction")
        if direction not in ("up", "down"):
            raise ToolError("direction must be up or down.")

        def run():
            self.browser.scroll(direction)
            return f"Scrolled {direction}. Call browser_elements to see what is visible now."
        return f"Scroll the web page {direction}", run

    def p_web_back(self, args):
        def run():
            return "Went back. Page now: " + self.browser.back()
        return "Go back to the previous web page", run

    def p_web_tabs(self, args):
        def run():
            tabs = self.browser.tabs()
            if not tabs:
                return "No tabs are open."
            return "\n".join(f"id={t['id']} | {t.get('title', '')} | {t.get('url', '')}" for t in tabs)
        return "List browser tabs", run

    def p_web_switch(self, args):
        tab_id = _text(args, "tab_id", 100).strip()

        def run():
            return "Now on: " + self.browser.switch(tab_id)
        return "Switch browser tab", run

    def p_web_close(self, args):
        tab_id = _text(args, "tab_id", 100).strip()

        def run():
            self.browser.close_tab(tab_id)
            return "Tab closed."
        return "Close a browser tab", run

    def p_web_look(self, args):
        question = _text(args, "question", 1000)

        def run():
            return self.brain.look("This is a screenshot of a web page. " + question +
                                   "\nAnswer precisely and quote any relevant text you can read.", self.browser.screenshot_b64())
        return "Capture the web page and look at it (stays on this PC)", run

    # ----- Microsoft Office -----
    def _office_path(self, args, kinds: tuple, write: bool, default_ext: str) -> str | None:
        raw = args.get("path")
        if raw in (None, ""):
            return None
        path = resolve_path(_text(args, "path", 500))
        if not path.suffix:
            path = path.with_suffix(default_ext)
        if path.suffix.lower() not in kinds:
            raise ToolError(f"Use a {'/'.join(kinds)} file.")
        if write:
            guard_write(path)
        else:
            guard_read(path)
            if not path.is_file():
                raise ToolError(f"{path} doesn't exist.")
        return str(path)

    @staticmethod
    def _where(path: str | None, what: str) -> str:
        return path or f"the {what} open now"

    def p_excel_read(self, args):
        path = self._office_path(args, (".xlsx", ".xlsm", ".xls", ".csv"), False, ".xlsx")
        sheet = args.get("sheet") or None
        cells = args.get("range") or None

        def run():
            r = office.run("excel_read", path=path, sheet=sheet, range=cells)
            return (f"{r['workbook']} | sheet '{r['sheet']}' of {', '.join(r['sheets'])} | {r['address']} "
                    f"({r['total_rows']} rows x {r['total_columns']} columns in range)\n{r['text']}")
        return f"Read Excel {self._where(path, 'workbook')}", run

    def p_excel_write(self, args):
        path = self._office_path(args, (".xlsx", ".xlsm", ".xls", ".csv"), True, ".xlsx")
        values = args.get("values")
        if not isinstance(values, list) or not values or not all(isinstance(r, list) for r in values):
            raise ToolError('values must be rows, like [["Name","Marks"],["Hari",90]].')
        if len(values) > 500 or max(len(r) for r in values) > 50 or sum(len(r) for r in values) > 5000:
            raise ToolError("Too many cells for one step (max 500 rows, 50 columns, 5000 cells).")
        for row in values:
            for cell in row:
                if not (cell is None or isinstance(cell, (str, int, float, bool))) or (isinstance(cell, str) and len(cell) > 2000):
                    raise ToolError("Each cell must be text, a number or a formula.")
        sheet = _text(args, "sheet", 31, required=False) or None
        cell = (_text(args, "cell", 10, required=False) or "A1").upper()
        if not re.match(r"^[A-Z]{1,3}[0-9]{1,7}$", cell):
            raise ToolError("cell must look like A1 or C5.")
        bold = _bool(args, "bold_header")

        def run():
            r = office.run("excel_write", path=path, sheet=sheet, cell=cell, values=values, bold_header=bold)
            return f"Wrote {r['address']} on sheet '{r['sheet']}' of {r['workbook']}." + (f" Saved {r['saved']}." if r["saved"] else " Not saved yet.")
        first = " | ".join(str(c) for c in values[0])
        where = self._where(path, "workbook") + (f", sheet '{sheet}'" if sheet else "")
        return (f"Write {len(values)} rows x {max(len(r) for r in values)} columns into Excel {where} at {cell}"
                f"{' and save' if path else ''}. First row: {short(first, 90)}"), run

    def p_word_read(self, args):
        path = self._office_path(args, (".docx", ".docm", ".doc", ".rtf"), False, ".docx")

        def run():
            r = office.run("word_read", path=path)
            more = "\n… (shortened)" if r["characters"] > len(r["text"]) else ""
            return f"{r['document']} ({r['paragraphs']} paragraphs)\n{r['text']}{more}"
        return f"Read Word {self._where(path, 'document')}", run

    def p_word_write(self, args):
        path = self._office_path(args, (".docx", ".docm", ".doc", ".rtf"), True, ".docx")
        text = _text(args, "text", 15000)
        mode = args.get("mode") or "append"
        if mode not in ("append", "replace"):
            raise ToolError("mode must be append or replace.")

        def run():
            r = office.run("word_write", path=path, text=text, mode=mode)
            return f"Wrote to {r['document']} ({r['paragraphs']} paragraphs)." + (f" Saved {r['saved']}." if r["saved"] else " Not saved yet.")
        verb = "Replace all text in" if mode == "replace" else "Add text to"
        return f"{verb} Word {self._where(path, 'document')}{' and save' if path else ''}: \"{short(text, 120)}\"", run

    def p_ppt_read(self, args):
        path = self._office_path(args, (".pptx", ".pptm", ".ppt"), False, ".pptx")

        def run():
            r = office.run("ppt_read", path=path)
            lines = [f"{r['presentation']} ({r['count']} slides)"]
            for slide in r.get("slides") or []:
                lines.append(f"{slide['number']}. {slide['title']}" + (f" - {short(slide['text'], 200)}" if slide["text"] else ""))
            return "\n".join(lines)
        return f"Read PowerPoint {self._where(path, 'presentation')}", run

    def p_ppt_write(self, args):
        path = self._office_path(args, (".pptx", ".pptm", ".ppt"), True, ".pptx")
        slides = args.get("slides")
        if not isinstance(slides, list) or not slides or len(slides) > 30:
            raise ToolError('slides must be a list (1-30), like [{"title": "Intro", "bullets": ["Point 1"]}].')
        clean = []
        for item in slides:
            if not isinstance(item, dict):
                raise ToolError("Each slide needs a title and optional bullets.")
            bullets = item.get("bullets") or []
            if isinstance(bullets, str):
                bullets = [b for b in bullets.splitlines() if b.strip()]
            if not isinstance(bullets, list) or len(bullets) > 12:
                raise ToolError("Each slide can have up to 12 bullets.")
            clean.append({"title": short(str(item.get("title") or ""), 200), "bullets": [short(str(b), 300) for b in bullets]})

        def run():
            r = office.run("ppt_write", path=path, slides=clean)
            return f"Added {r['added']} slides to {r['presentation']} (now {r['count']})." + (f" Saved {r['saved']}." if r["saved"] else " Not saved yet.")
        titles = ", ".join(s["title"] for s in clean[:6]) + ("…" if len(clean) > 6 else "")
        return f"Add {len(clean)} slides to PowerPoint {self._where(path, 'presentation')}{' and save' if path else ''}: {short(titles, 120)}", run

    def p_office_pdf(self, args):
        source = self._office_path(args, (".docx", ".docm", ".doc", ".rtf", ".xlsx", ".xlsm", ".xls", ".csv", ".pptx", ".pptm", ".ppt"), False, ".docx")
        if not source:
            raise ToolError("Give the path of the file to save as PDF.")
        output = resolve_path(_text(args, "output", 500)) if args.get("output") else Path(source).with_suffix(".pdf")
        if output.suffix.lower() != ".pdf":
            output = output.with_suffix(".pdf")
        guard_write(output)

        def run():
            r = office.run("pdf", path=source, output=str(output))
            return f"Saved {r['saved']}."
        return f"Save {source} as PDF: {output}", run

    # ----- full PC: PowerShell -----
    def p_command(self, args):
        command = _text(args, "command", 800).strip()
        lowered = command.lower().replace("/", "\\")
        if any(word in lowered for word in ("tuf\\private", "approver.env", "agent.env", "keys.json")):
            raise ToolError("TUF's credentials are off-limits.")

        def run():
            try:
                done = subprocess.run(
                    [POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                     "[Console]::OutputEncoding = [Text.Encoding]::UTF8; " + command],
                    capture_output=True, timeout=120, creationflags=NO_WINDOW, cwd=str(Path.home()))
            except subprocess.TimeoutExpired as exc:
                raise ToolError("The command ran longer than 2 minutes and was stopped.") from exc
            output = (done.stdout + done.stderr).decode("utf-8-sig", "replace").strip()
            if len(output) > 3500:
                output = output[:3500] + "\n… (output shortened)"
            return f"Exit code {done.returncode}\n{output or '(no output)'}"
        return "Run this PowerShell command:\n\n" + command, run

    # ----- memory and timing -----
    def p_remember(self, args):
        note = short(_text(args, "note", 300), 300)

        def run():
            notes = load_memory()
            if note not in notes:
                notes.append(note)
            MEMORY.parent.mkdir(parents=True, exist_ok=True)
            MEMORY.write_text(json.dumps(notes[-100:], indent=1), encoding="utf-8")
            return "Saved to memory."
        return f"Remember: {note}", run

    def p_wait(self, args):
        seconds = _int(args, "seconds", 2, 1, 10)

        def run():
            time.sleep(seconds)
            return f"Waited {seconds} s."
        return f"Wait {seconds} s", run


def load_memory() -> list:
    try:
        notes = json.loads(MEMORY.read_text(encoding="utf-8"))
        return [n for n in notes if isinstance(n, str)] if isinstance(notes, list) else []
    except (OSError, ValueError):
        return []
