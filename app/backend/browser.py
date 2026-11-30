"""TUF's own browser window, driven over the Chrome DevTools Protocol (Chrome or Edge).

TUF starts the browser with a separate profile in %LOCALAPPDATA%\\TUF\\browser, so it never
touches your everyday browser profile. Sign in to sites there once and they stay signed in.
The DevTools port only listens on 127.0.0.1. No extra packages: a tiny WebSocket client is below.
"""

import base64
import json
import os
import shlex
import socket
import struct
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from config import DATA

PORT = int(os.environ.get("TUF_BROWSER_PORT", "9333"))
PROFILE = Path(os.environ.get("TUF_BROWSER_PROFILE", str(DATA / "browser")))


class BrowserError(RuntimeError):
    pass


# ----- minimal WebSocket client (RFC 6455, client side) -----
class WebSocket:
    def __init__(self, url: str, timeout: float = 15):
        if not url.startswith("ws://127.0.0.1:") and not url.startswith("ws://localhost:"):
            raise BrowserError("Refusing to connect outside this PC.")
        rest = url[len("ws://"):]
        hostport, _, path = rest.partition("/")
        host, _, port = hostport.partition(":")
        self.sock = socket.create_connection((host, int(port)), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET /{path} HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise BrowserError("The browser closed the connection.")
            head += chunk
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise BrowserError("The browser refused the control connection.")
        self.buffer = head.split(b"\r\n\r\n", 1)[1]

    def _exact(self, n: int) -> bytes:
        while len(self.buffer) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise BrowserError("The browser closed the connection.")
            self.buffer += chunk
        data, self.buffer = self.buffer[:n], self.buffer[n:]
        return data

    def _frame(self, opcode: int, payload: bytes) -> None:
        header = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header += bytes([0x80 | n])
        elif n < 65536:
            header += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            header += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(header + mask + masked)

    def send(self, text: str) -> None:
        self._frame(0x1, text.encode("utf-8"))

    def recv(self) -> str:
        parts = []
        while True:
            first, second = self._exact(2)
            fin, opcode = first & 0x80, first & 0x0F
            n = second & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._exact(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._exact(8))[0]
            mask = self._exact(4) if second & 0x80 else None
            payload = self._exact(n)
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 0x8:
                raise BrowserError("The browser closed the connection.")
            if opcode == 0x9:
                self._frame(0xA, payload)
                continue
            if opcode == 0xA:
                continue
            parts.append(payload)
            if fin:
                return b"".join(parts).decode("utf-8", "replace")

    def close(self) -> None:
        try:
            self._frame(0x8, b"")
        except OSError:
            pass
        self.sock.close()


class Page:
    """One DevTools session with a tab."""

    def __init__(self, ws_url: str):
        self.ws = WebSocket(ws_url)
        self.next_id = 0

    def call(self, method: str, params: dict | None = None, timeout: float = 30) -> dict:
        self.next_id += 1
        wanted = self.next_id
        self.ws.send(json.dumps({"id": wanted, "method": method, "params": params or {}}))
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise BrowserError("The browser didn't answer in time.")
            self.ws.sock.settimeout(remaining)
            try:
                message = json.loads(self.ws.recv())
            except socket.timeout as exc:
                raise BrowserError("The browser didn't answer in time.") from exc
            if message.get("id") == wanted:
                if "error" in message:
                    raise BrowserError(message["error"].get("message", "Browser error."))
                return message.get("result", {})

    def js(self, expression: str, timeout: float = 20):
        result = self.call("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True}, timeout)
        if "exceptionDetails" in result:
            detail = result["exceptionDetails"].get("exception", {}).get("description") or result["exceptionDetails"].get("text", "")
            raise BrowserError("The page script failed: " + str(detail)[:200])
        return result.get("result", {}).get("value")

    def wait_ready(self, seconds: float = 15) -> None:
        deadline = time.monotonic() + seconds
        time.sleep(0.4)
        while time.monotonic() < deadline:
            try:
                if self.js("document.readyState", 5) == "complete":
                    return
            except BrowserError:
                pass
            time.sleep(0.3)

    def close(self) -> None:
        self.ws.close()


# ----- page scripts -----
ELEMENTS_JS = r"""(() => {
  const sel = 'a[href], button, input:not([type=hidden]), textarea, select, summary, [role=button], [role=link], [role=tab], [role=menuitem], [role=checkbox], [role=option], [contenteditable=""], [contenteditable=true]';
  document.querySelectorAll('[data-tuf]').forEach(e => e.removeAttribute('data-tuf'));
  const items = [];
  let n = 0;
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2 || r.bottom < -100 || r.top > innerHeight + 900) continue;
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none' || st.opacity === '0') continue;
    n += 1;
    el.setAttribute('data-tuf', String(n));
    const secret = el.type === 'password';
    const text = el.getAttribute('aria-label') || (secret ? '' : (el.innerText || el.value || '')) ||
                 el.placeholder || el.title || el.alt || el.name || '';
    items.push({n, tag: el.tagName.toLowerCase(), type: secret ? 'password' : (el.type || el.getAttribute('role') || ''),
                label: String(text).trim().replace(/\s+/g, ' ').slice(0, 80),
                href: el.href ? String(el.href).slice(0, 90) : ''});
    if (items.length >= 90) break;
  }
  return {title: document.title, url: location.href, items};
})()"""

READ_JS = r"""(() => ({title: document.title, url: location.href,
  text: (document.body ? document.body.innerText : '').replace(/\n\s*\n\s*\n+/g, '\n\n').slice(0, 6000)}))()"""


def find_js(n: int) -> str:
    return f"document.querySelector('[data-tuf=\"{int(n)}\"]')"


# ----- the browser -----
def find_browser(preference: str = "auto") -> str:
    override = os.environ.get("TUF_BROWSER_EXE")
    if override:
        return override
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local = os.environ.get("LOCALAPPDATA", "")
    candidates = {
        "chrome": [Path(pf) / "Google/Chrome/Application/chrome.exe", Path(pf86) / "Google/Chrome/Application/chrome.exe",
                   Path(local) / "Google/Chrome/Application/chrome.exe"],
        "edge": [Path(pf86) / "Microsoft/Edge/Application/msedge.exe", Path(pf) / "Microsoft/Edge/Application/msedge.exe"],
    }
    order = [preference] if preference in candidates else ["chrome", "edge"]
    for name in order:
        for path in candidates[name]:
            if path.is_file():
                return str(path)
    raise BrowserError("Neither Google Chrome nor Microsoft Edge was found.")


class Browser:
    def __init__(self, preference: str = "auto"):
        self.preference = preference
        self.current = None  # id of the tab TUF is working in

    def _http(self, path: str, method: str = "GET", timeout: float = 3):
        request = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", method=method)
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)

    def running(self) -> bool:
        try:
            return "Browser" in self._http("/json/version", timeout=1)
        except (OSError, ValueError):
            return False

    def start(self) -> None:
        if self.running():
            return
        PROFILE.mkdir(parents=True, exist_ok=True)
        args = [find_browser(self.preference), f"--remote-debugging-port={PORT}", f"--user-data-dir={PROFILE}",
                "--no-first-run", "--no-default-browser-check",
                # Lighter on memory: fewer background processes and services.
                "--renderer-process-limit=3", "--disable-extensions", "--disable-background-networking",
                "--disable-component-update", "--disable-sync", "--disable-default-apps",
                "--disable-features=Translate,MediaRouter,OptimizationHints"]
        args += shlex.split(os.environ.get("TUF_BROWSER_ARGS", ""))
        subprocess.Popen(args + ["about:blank"], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            if self.running():
                return
            time.sleep(0.25)
        raise BrowserError("The browser didn't start. Close other copies started with debugging and try again.")

    def tabs(self) -> list:
        self.start()
        return [t for t in self._http("/json/list") if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]

    def tab(self) -> dict:
        tabs = self.tabs()
        for t in tabs:
            if t["id"] == self.current:
                return t
        if not tabs:
            tabs = [self._http("/json/new?about:blank", method="PUT")]
        self.current = tabs[0]["id"]
        return tabs[0]

    def page(self) -> Page:
        return Page(self.tab()["webSocketDebuggerUrl"])

    def _with_page(self, work):
        page = self.page()
        try:
            return work(page)
        except OSError as exc:
            raise BrowserError("Lost the connection to the browser. Try again.") from exc
        finally:
            page.close()

    def quit(self) -> bool:
        """Closes TUF's browser window (not your own browser). Returns True if it was open."""
        if not self.running():
            return False
        try:
            ws = WebSocket(self._http("/json/version")["webSocketDebuggerUrl"])
            try:
                ws.send(json.dumps({"id": 1, "method": "Browser.close"}))
            finally:
                ws.sock.close()
        except (OSError, KeyError, ValueError, BrowserError):
            return False
        self.current = None
        return True

    # ----- actions -----
    def open(self, url: str, new_tab: bool = False) -> str:
        self.start()
        if new_tab:
            created = self._http("/json/new?" + url, method="PUT")
            self.current = created["id"]

        def work(page):
            page.call("Page.bringToFront")
            if not new_tab:
                page.call("Page.navigate", {"url": url})
            page.wait_ready()
            return page.js("document.title + ' | ' + location.href")
        return self._with_page(work)

    def switch(self, tab_id: str) -> str:
        for t in self.tabs():
            if t["id"] == tab_id:
                self.current = tab_id
                self._http(f"/json/activate/{tab_id}")
                return t.get("title") or t.get("url", "")
        raise BrowserError("That tab no longer exists. Call browser_tabs again.")

    def close_tab(self, tab_id: str) -> None:
        self._http(f"/json/close/{tab_id}")
        if self.current == tab_id:
            self.current = None

    def read(self) -> dict:
        return self._with_page(lambda page: page.js(READ_JS))

    def elements(self) -> dict:
        return self._with_page(lambda page: page.js(ELEMENTS_JS))

    def click(self, n: int) -> str:
        def work(page):
            box = page.js(f"""(() => {{ const el = {find_js(n)}; if (!el) return null;
                el.scrollIntoView({{block: 'center', inline: 'center'}});
                const r = el.getBoundingClientRect(); return {{x: r.left + r.width / 2, y: r.top + r.height / 2}}; }})()""")
            if not box:
                raise BrowserError("That element is gone (the page changed). Call browser_elements again.")
            for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
                page.call("Input.dispatchMouseEvent", {"type": kind, "x": box["x"], "y": box["y"], "button": "left", "clickCount": 1})
            page.wait_ready(8)
            return page.js("document.title + ' | ' + location.href")
        return self._with_page(work)

    def type(self, n: int, text: str, submit: bool) -> str:
        def work(page):
            kind = page.js(f"""(() => {{ const el = {find_js(n)}; if (!el) return null;
                if (el.type === 'password') return 'password';
                el.scrollIntoView({{block: 'center'}}); el.focus();
                if (typeof el.select === 'function') el.select();
                return 'ok'; }})()""")
            if kind is None:
                raise BrowserError("That field is gone (the page changed). Call browser_elements again.")
            if kind == "password":
                raise BrowserError("TUF doesn't type passwords. Please type it yourself.")
            page.call("Input.insertText", {"text": text})
            if submit:
                for kind_ in ("keyDown", "keyUp"):
                    page.call("Input.dispatchKeyEvent", {"type": kind_, "key": "Enter", "code": "Enter",
                                                         "windowsVirtualKeyCode": 13, "nativeVirtualKeyCode": 13,
                                                         **({"text": "\r"} if kind_ == "keyDown" else {})})
                page.wait_ready(10)
            return page.js("document.title + ' | ' + location.href")
        return self._with_page(work)

    def scroll(self, direction: str) -> None:
        amount = "0.8" if direction == "down" else "-0.8"
        self._with_page(lambda page: page.js(f"window.scrollBy(0, innerHeight * {amount}); true"))

    def back(self) -> str:
        def work(page):
            page.js("history.back(); true")
            page.wait_ready(8)
            return page.js("document.title + ' | ' + location.href")
        return self._with_page(work)

    def screenshot_b64(self) -> str:
        return self._with_page(lambda page: page.call("Page.captureScreenshot", {"format": "jpeg", "quality": 70})["data"])
