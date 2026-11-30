"""Drives a real headless Chrome/Edge through TUF's browser tools (skipped when neither is installed)."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("TUF_DATA", TMP.name)
os.environ["TUF_BROWSER_PORT"] = "9444"
os.environ["TUF_BROWSER_PROFILE"] = str(Path(TMP.name) / "browser-test")
os.environ["TUF_BROWSER_ARGS"] = "--headless=new --no-sandbox --disable-gpu"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import browser  # noqa: E402
import config  # noqa: E402
import orchestrator  # noqa: E402
import tools  # noqa: E402

for candidate in ("/usr/bin/google-chrome", "/usr/bin/chromium"):
    if not os.environ.get("TUF_BROWSER_EXE") and os.name != "nt" and Path(candidate).exists():
        os.environ["TUF_BROWSER_EXE"] = candidate
try:
    browser.find_browser()
    HAVE_BROWSER = True
except browser.BrowserError:
    HAVE_BROWSER = False

PAGE = """<!doctype html><html><head><title>Test form</title></head><body>
<h1>Hello from the test page</h1>
<label>Name <input placeholder="Your name"></label>
<input type="password" placeholder="Secret">
<button onclick="document.title='Clicked: '+document.querySelector('input').value">Send</button>
<form onsubmit="document.title='Searched: '+this.q.value; return false"><input name="q" placeholder="Search box"></form>
</body></html>"""


@unittest.skipUnless(HAVE_BROWSER, "Chrome or Edge is not installed")
class BrowserToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        page = Path(TMP.name) / "page.html"
        page.write_text(PAGE, encoding="utf-8")
        cls.box = tools.Toolbox(None, dict(config.DEFAULTS), tools.Apps())
        cls.box.browser.open(page.as_uri())

    @classmethod
    def tearDownClass(cls):
        try:
            cls.box.browser._http("/json/version")
            for t in cls.box.browser.tabs():
                cls.box.browser.close_tab(t["id"])
        except Exception:
            pass

    def run_tool(self, name, **args):
        summary, run = self.box.get(name).prepare(args)
        return summary, run()

    def number(self, listing, label):
        for line in listing.splitlines():
            if f"'{label}'" in line:
                return int(line.split()[0])
        self.fail(f"{label} not listed:\n{listing}")

    def test_read_type_click_and_submit(self):
        _, text = self.run_tool("browser_read")
        self.assertIn("Hello from the test page", text)
        _, listing = self.run_tool("browser_elements")
        name = self.number(listing, "Your name")
        summary, result = self.run_tool("browser_type", element=name, text="Hari")
        self.assertIn('"Hari"', summary)
        _, result = self.run_tool("browser_click", element=self.number(listing, "Send"))
        self.assertIn("Clicked: Hari", result)
        _, listing = self.run_tool("browser_elements")
        _, result = self.run_tool("browser_type", element=self.number(listing, "Search box"), text="tuf", submit=True)
        self.assertIn("Searched: tuf", result)

    def test_passwords_are_never_typed(self):
        _, listing = self.run_tool("browser_elements")
        secret = self.number(listing, "Secret")
        with self.assertRaises(tools.ToolError):
            self.box.get("browser_type").prepare({"element": secret, "text": "hunter2"})

    def test_tabs(self):
        _, listing = self.run_tool("browser_tabs")
        self.assertIn("id=", listing)


class CommandAndContextTests(unittest.TestCase):
    def test_run_command_always_asks_and_guards_credentials(self):
        box = tools.Toolbox(None, dict(config.DEFAULTS), tools.Apps())
        tool = box.get("run_command")
        self.assertEqual(tool.risk, "high")
        summary, _ = tool.prepare({"command": "Get-Date"})
        self.assertIn("Get-Date", summary)
        with self.assertRaises(tools.ToolError):
            tool.prepare({"command": r"Get-Content $env:LOCALAPPDATA\TUF\private\approver.env"})

    def test_only_web_addresses_open_in_the_browser(self):
        box = tools.Toolbox(None, dict(config.DEFAULTS), tools.Apps())
        with self.assertRaises(tools.ToolError):
            box.get("browser_open").prepare({"url": "file:///C:/Windows/win.ini"})
        summary, _ = box.get("browser_open").prepare({"url": "youtube.com"})
        self.assertIn("https://youtube.com", summary)

    def test_old_tool_results_are_shortened(self):
        messages = [{"role": "tool", "name": "x", "id": str(i), "content": "a" * 2000} for i in range(5)]
        orchestrator.compact(messages)
        self.assertEqual([len(m["content"]) < 1000 for m in messages], [True, True, False, False, False])


if __name__ == "__main__":
    unittest.main()
