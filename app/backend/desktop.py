"""Windows desktop control using only ctypes (no extra packages).

tools.py is the only caller, and it runs anything that changes the PC only after the
user has approved it.
"""

import base64
import ctypes
import io
import os
import time
from ctypes import wintypes
from pathlib import Path

WINDOWS = os.name == "nt"


class DesktopError(RuntimeError):
    pass


def _need() -> None:
    if not WINDOWS:
        raise DesktopError("This action only works on Windows.")


ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x1, 0x2, 0x4
MOUSE_BUTTONS = {"left": (0x2, 0x4), "right": (0x8, 0x10), "middle": (0x20, 0x40)}
MOUSEEVENTF_MOVE, MOUSEEVENTF_WHEEL = 0x1, 0x800
GWL_EXSTYLE, WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = -20, 0x80, 0x40000
SW_RESTORE, WM_CLOSE, DWMWA_CLOAKED = 9, 0x10, 14
VK_CONTROL, VK_SHIFT, VK_MENU, VK_RETURN, VK_TAB = 0x11, 0x10, 0x12, 0x0D, 0x09

# MessageBox flags and results
MB_YESNOCANCEL, MB_YESNO, MB_OK = 0x3, 0x4, 0x0
MB_ICONQUESTION, MB_ICONWARNING = 0x20, 0x30
MB_DEFBUTTON2, MB_SETFOREGROUND, MB_TOPMOST = 0x100, 0x10000, 0x40000
IDYES, IDNO, IDCANCEL = 6, 7, 2

KEYS = {
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "windows": 0x5B, "meta": 0x5B,
    "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09, "backspace": 0x08,
    "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "space": 0x20, "up": 0x26, "down": 0x28, "left": 0x25,
    "right": 0x27, "home": 0x24, "end": 0x23, "pageup": 0x21, "pgup": 0x21, "pagedown": 0x22, "pgdn": 0x22,
    "capslock": 0x14, "printscreen": 0x2C, "prtsc": 0x2C, "apps": 0x5D, "menu": 0x5D,
    "volumeup": 0xAF, "volumedown": 0xAE, "volumemute": 0xAD, "mute": 0xAD,
    "playpause": 0xB3, "nexttrack": 0xB0, "prevtrack": 0xB1, "stop": 0xB2,
    "plus": 0xBB, "minus": 0xBD, "comma": 0xBC, "period": 0xBE,
}
KEYS.update({f"f{n}": 0x6F + n for n in range(1, 25)})
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D}

if WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    dwmapi = ctypes.WinDLL("dwmapi")
    shell32 = ctypes.WinDLL("shell32")
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
    user32.SendInput.restype = wintypes.UINT
    user32.GetForegroundWindow.restype = wintypes.HWND
    for _name in ("SetForegroundWindow", "BringWindowToTop", "IsWindow", "IsWindowVisible", "IsIconic"):
        getattr(user32, _name).argtypes = (wintypes.HWND,)
        getattr(user32, _name).restype = wintypes.BOOL
    user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
    user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
    user32.GetWindowLongW.restype = ctypes.c_long
    user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    user32.AttachThreadInput.argtypes = (wintypes.DWORD, wintypes.DWORD, wintypes.BOOL)
    user32.MessageBoxW.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT)
    user32.MessageBoxW.restype = ctypes.c_int
    user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.VkKeyScanW.argtypes = (wintypes.WCHAR,)
    user32.VkKeyScanW.restype = ctypes.c_short
    dwmapi.DwmGetWindowAttribute.argtypes = (wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
    shell32.SHGetFolderPathW.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.SetProcessWorkingSetSize.argtypes = (wintypes.HANDLE, ctypes.c_size_t, ctypes.c_size_t)
else:
    user32 = kernel32 = dwmapi = shell32 = None


def trim_memory() -> None:
    """Hands unused memory back to Windows (it comes back automatically if needed)."""
    import gc

    gc.collect()
    if WINDOWS:
        kernel32.SetProcessWorkingSetSize(kernel32.GetCurrentProcess(), ctypes.c_size_t(-1).value, ctypes.c_size_t(-1).value)


def set_dpi_aware() -> None:
    """Use real pixels so screenshots, UI element positions and clicks agree."""
    if not WINDOWS:
        return
    try:
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # per-monitor v2
            return
    except (AttributeError, OSError):
        pass
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        user32.SetProcessDPIAware()


# ----- input -----
def _send(events: list) -> None:
    for start in range(0, len(events), 60):
        chunk = events[start:start + 60]
        array = (INPUT * len(chunk))(*chunk)
        if user32.SendInput(len(chunk), array, ctypes.sizeof(INPUT)) != len(chunk):
            raise DesktopError("Windows blocked the input. An app running as administrator may be in front.")
        time.sleep(0.008)


def _key(vk: int, up: bool) -> INPUT:
    flags = (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0)
    return INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0))


def _unicode(unit: int, up: bool) -> INPUT:
    flags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0)
    return INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=0, wScan=unit, dwFlags=flags, time=0, dwExtraInfo=0))


def _mouse(flags: int, data: int = 0) -> INPUT:
    return INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dx=0, dy=0, mouseData=data & 0xFFFFFFFF, dwFlags=flags, time=0, dwExtraInfo=0))


def utf16_units(ch: str) -> list:
    data = ch.encode("utf-16-le")
    return [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]


def type_text(text: str) -> None:
    _need()
    events = []
    for ch in text.replace("\r\n", "\n"):
        if ch == "\n":
            events += [_key(VK_RETURN, False), _key(VK_RETURN, True)]
        elif ch == "\t":
            events += [_key(VK_TAB, False), _key(VK_TAB, True)]
        else:
            for unit in utf16_units(ch):
                events += [_unicode(unit, False), _unicode(unit, True)]
    _send(events)


def parse_combo(combo: str) -> list:
    """'ctrl+shift+s' -> [0x11, 0x10, 0x53]."""
    codes = []
    for token in combo.lower().replace(" ", "").split("+"):
        if not token:
            continue
        if token in KEYS:
            codes.append(KEYS[token])
        elif len(token) == 1 and (token.isalpha() or token.isdigit()):
            codes.append(ord(token.upper()))
        elif len(token) == 1 and WINDOWS:
            scan = user32.VkKeyScanW(token)
            if scan == -1:
                raise DesktopError(f"Unknown key: {token}")
            codes.append(scan & 0xFF)
        else:
            raise DesktopError(f"Unknown key: {token}")
    if not codes:
        raise DesktopError("No keys given.")
    return codes


def press_keys(keys: str) -> None:
    """One or more combos separated by spaces or commas, e.g. 'ctrl+a ctrl+c'."""
    _need()
    combos = [c for c in keys.replace(",", " ").split() if c]
    parsed = [parse_combo(c) for c in combos]
    for codes in parsed:
        _send([_key(c, False) for c in codes] + [_key(c, True) for c in reversed(codes)])
        time.sleep(0.05)


def press_vk(vk: int, times: int = 1) -> None:
    _need()
    for _ in range(max(1, min(times, 50))):
        _send([_key(vk, False), _key(vk, True)])


def virtual_screen() -> tuple:
    _need()
    return tuple(user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))  # x, y, width, height


def screen_size() -> tuple:
    if not WINDOWS:
        return (1920, 1080)
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def _check_point(x: int, y: int) -> None:
    left, top, width, height = virtual_screen()
    if not (left <= x < left + width and top <= y < top + height):
        raise DesktopError(f"({x}, {y}) is outside the screen.")


def _safe_point(x: int, y: int) -> tuple:
    """Checks the point is on screen and keeps TUF off the exact top-left pixel (the kill switch)."""
    x, y = int(x), int(y)
    _check_point(x, y)
    left, top, _, _ = virtual_screen()
    if x <= left and y <= top:
        x, y = left + 1, top + 1
    return x, y


def move(x: int, y: int) -> None:
    _need()
    user32.SetCursorPos(*_safe_point(x, y))
    time.sleep(0.05)


def drag(x1: int, y1: int, x2: int, y2: int, button: str = "left", seconds: float = 0.6) -> None:
    """Press at (x1, y1), glide to (x2, y2) like a hand would, release."""
    _need()
    if button not in MOUSE_BUTTONS:
        raise DesktopError("button must be left, right or middle.")
    start, end = _safe_point(x1, y1), _safe_point(x2, y2)
    down, up = MOUSE_BUTTONS[button]
    user32.SetCursorPos(*start)
    time.sleep(0.08)
    _send([_mouse(down)])
    try:
        steps = max(8, int(seconds / 0.02))
        for i in range(1, steps + 1):
            user32.SetCursorPos(round(start[0] + (end[0] - start[0]) * i / steps),
                                round(start[1] + (end[1] - start[1]) * i / steps))
            _send([_mouse(MOUSEEVENTF_MOVE)])
            time.sleep(seconds / steps)
        time.sleep(0.08)
    finally:
        _send([_mouse(up)])


def hold_keys(keys: str, seconds: float) -> None:
    """Hold a key or combo down for a while (games, long presses), then release it."""
    _need()
    codes = parse_combo(keys)
    seconds = max(0.1, min(10.0, float(seconds)))
    _send([_key(c, False) for c in codes])
    try:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            # Repeat the key-down like a real held key, so games and text boxes see it.
            time.sleep(0.05)
            _send([_key(codes[-1], False)])
    finally:
        _send([_key(c, True) for c in reversed(codes)])


def click(x: int, y: int, button: str = "left", double: bool = False) -> None:
    _need()
    x, y = _safe_point(x, y)
    if button not in MOUSE_BUTTONS:
        raise DesktopError("button must be left, right or middle.")
    user32.SetCursorPos(x, y)
    time.sleep(0.05)
    down, up = MOUSE_BUTTONS[button]
    for _ in range(2 if double else 1):
        _send([_mouse(down), _mouse(up)])
        time.sleep(0.06)


def scroll(amount: int, x: int | None = None, y: int | None = None) -> None:
    """Positive scrolls up, negative scrolls down (in notches)."""
    _need()
    if x is not None and y is not None:
        _check_point(int(x), int(y))
        user32.SetCursorPos(int(x), int(y))
        time.sleep(0.05)
    amount = max(-30, min(30, int(amount)))
    _send([_mouse(MOUSEEVENTF_WHEEL, 120 * amount)])


def cursor() -> tuple:
    _need()
    point = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    return point.x, point.y


def kill_switch_pressed() -> bool:
    """Ctrl+Alt+Q, or the mouse pushed into the top-left corner."""
    if not WINDOWS:
        return False
    held = all(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (VK_CONTROL, VK_MENU, ord("Q")))
    if held:
        return True
    x, y = cursor()
    left, top, _, _ = virtual_screen()
    return x <= left and y <= top


# ----- windows -----
def _title(hwnd) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def _pid(hwnd) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _process_name(pid: int) -> str:
    try:
        import psutil

        return psutil.Process(pid).name()
    except Exception:
        return ""


def _cloaked(hwnd) -> bool:
    value = wintypes.DWORD()
    try:
        dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value))
    except OSError:
        return False
    return bool(value.value)


def list_windows(limit: int = 40) -> list:
    """Visible app windows in front-to-back order, without TUF's own windows."""
    _need()
    own = os.getpid()
    found = []

    def visit(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.GetWindowTextLengthW(hwnd) == 0:
            return True
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if ex & WS_EX_TOOLWINDOW and not ex & WS_EX_APPWINDOW:
            return True
        if _cloaked(hwnd):
            return True
        pid = _pid(hwnd)
        title = _title(hwnd)
        app = _process_name(pid)
        if pid == own or app.lower() == "tuf.exe" or title in ("Program Manager", "TUF Island"):
            return True
        found.append({"id": int(hwnd), "title": title[:120], "app": app, "minimized": bool(user32.IsIconic(hwnd))})
        return len(found) < limit

    user32.EnumWindows(WNDENUMPROC(visit), 0)
    return found


def foreground() -> int:
    if not WINDOWS:
        return 0
    return int(user32.GetForegroundWindow() or 0)


def is_tuf_window(hwnd: int) -> bool:
    if not hwnd:
        return True
    pid = _pid(hwnd)
    return pid == os.getpid() or _process_name(pid).lower() == "tuf.exe"


def window_exists(hwnd: int) -> bool:
    return bool(WINDOWS and hwnd and user32.IsWindow(hwnd))


def focus(hwnd: int) -> bool:
    _need()
    if not window_exists(hwnd):
        raise DesktopError("That window no longer exists. Call list_windows again.")
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    current = user32.GetForegroundWindow()
    me = kernel32.GetCurrentThreadId()
    other = user32.GetWindowThreadProcessId(current, None) if current else 0
    attached = bool(other and other != me and user32.AttachThreadInput(me, other, True))
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(me, other, False)
    time.sleep(0.15)
    if foreground() != hwnd:
        # A zero-length mouse move counts as our input, which lets us take the foreground.
        _send([_mouse(MOUSEEVENTF_MOVE)])
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.15)
    return foreground() == hwnd


def front_app_window() -> int:
    """The window the user was last using (TUF's island and dialogs excluded)."""
    current = foreground()
    if current and not is_tuf_window(current):
        return current
    windows = list_windows(limit=1)
    return windows[0]["id"] if windows else 0


def close_window(hwnd: int) -> None:
    _need()
    if not window_exists(hwnd):
        raise DesktopError("That window no longer exists. Call list_windows again.")
    user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)


def window_title(hwnd: int) -> str:
    return _title(hwnd) if window_exists(hwnd) else ""


def message_box(text: str, title: str, flags: int) -> int:
    _need()
    return user32.MessageBoxW(None, text, title, flags | MB_SETFOREGROUND | MB_TOPMOST)


def lock() -> None:
    _need()
    user32.LockWorkStation()


# ----- screen -----
def screenshot_b64(max_width: int = 1280) -> tuple:
    """PNG of the primary display, scaled down. Returns (base64, image_size, screen_size)."""
    _need()
    from PIL import ImageGrab

    image = ImageGrab.grab(all_screens=False)
    screen = image.size
    if image.width > max_width:
        height = round(image.height * max_width / image.width)
        image = image.resize((max_width, height))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii"), image.size, screen


# ----- folders -----
CSIDL = {"desktop": 0x10, "documents": 0x05, "pictures": 0x27, "music": 0x0D, "videos": 0x0E}


def known_folder(name: str) -> Path | None:
    name = name.lower()
    if name == "downloads":
        return Path.home() / "Downloads"
    if name == "home":
        return Path.home()
    if name not in CSIDL:
        return None
    if WINDOWS:
        buffer = ctypes.create_unicode_buffer(260)
        if shell32.SHGetFolderPathW(None, CSIDL[name], None, 0, buffer) == 0:
            return Path(buffer.value)
    return Path.home() / name.capitalize()
