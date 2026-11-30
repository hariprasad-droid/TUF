"""File search, clipboard arguments and web search/page parsing (no network needed)."""

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("TUF_DATA", TMP.name)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config  # noqa: E402
import tools  # noqa: E402
import web  # noqa: E402

DDG = '''<div class="result results_links results_links_deep result--ad "><a class="result__a" href="https://ad.example/">Ad</a></div>
<div class="result results_links results_links_deep web-result "><div class="links_main links_deep result__body">
<h2 class="result__title"><a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.python.org%2Fdownloads%2F&amp;rut=abc">Download <b>Python</b></a></h2>
<a class="result__snippet" href="//duckduckgo.com/l/?uddg=x">The official home of the <b>Python</b> Programming Language</a></div></div>
<div class="result results_links web-result "><div class="result__body"><h2 class="result__title">
<a rel="nofollow" class="result__a" href="https://example.org/a?b=1&amp;c=2">Second &amp; result</a></h2></div></div>'''

BING = '''<ol id="b_results"><li class="b_algo" data-id=""><h2><a target="_blank" href="https://www.bing.com/ck/a?!&amp;&amp;p=1&amp;u=a1aHR0cHM6Ly93d3cuZXhhbXBsZS5jb20vcGFnZQ&amp;ntb=1" h="ID=1">Example <strong>page</strong></a></h2>
<div class="b_caption"><p class="b_lineclamp2">Snippet <strong>text</strong> here</p></div></li>
<li class="b_algo"><h2><a href="https://plain.example.net/">Plain</a></h2></li></ol>'''

PAGE = '''<!doctype html><html><head><title> Marks  &amp; results </title><style>.x{}</style><script>var a="hidden";</script></head>
<body><nav>Menu Home</nav><h1>Results 2026</h1><p>Hari scored <b>90</b>.</p><ul><li>Maths</li><li>Physics</li></ul>
<footer>Footer text</footer></body></html>'''


class WebTests(unittest.TestCase):
    def test_duckduckgo_results(self):
        results = web.parse_duckduckgo(DDG)
        self.assertEqual([r["url"] for r in results], ["https://www.python.org/downloads/", "https://example.org/a?b=1&c=2"])
        self.assertEqual(results[0]["title"], "Download Python")
        self.assertEqual(results[0]["snippet"], "The official home of the Python Programming Language")
        self.assertEqual(results[1]["title"], "Second & result")

    def test_bing_results(self):
        results = web.parse_bing(BING)
        self.assertEqual([r["url"] for r in results], ["https://www.example.com/page", "https://plain.example.net/"])
        self.assertEqual((results[0]["title"], results[0]["snippet"]), ("Example page", "Snippet text here"))

    def test_page_text(self):
        title, text = web.page_text(PAGE)
        self.assertEqual(title, "Marks & results")
        self.assertIn("# Results 2026", text)
        self.assertIn("Hari scored 90 .", text.replace("90.", "90 ."))
        self.assertIn("- Maths", text)
        for hidden in ("hidden", "Menu Home", "Footer text", ".x{}"):
            self.assertNotIn(hidden, text)

    def test_local_addresses_are_refused(self):
        for url in ("http://127.0.0.1:8765/status", "http://localhost/", "http://192.168.1.1/", "file:///C:/x",
                    "http://10.0.0.5/admin", "http://[::1]/", "http://router/"):
            with self.assertRaises(web.WebError, msg=url):
                web.check_public(url)

    def test_nat64_and_proxy_addresses_are_public(self):
        for address in ("64:ff9b::4ba:9dc0", "198.18.0.7", "100.64.1.2", "167.82.56.223", "2a04:4e42:fe7::223"):
            self.assertFalse(web.is_local(address), address)
        for address in ("127.0.0.1", "::1", "10.1.2.3", "192.168.1.1", "172.20.0.5", "169.254.1.1",
                        "64:ff9b::a00:1", "::ffff:127.0.0.1", "fd00::5", "fe80::1%12", "0.0.0.0"):
            self.assertTrue(web.is_local(address), address)

    def test_unrelated_results_are_rejected(self):
        gmail = [{"title": "Gmail", "url": "https://mail.google.com/", "snippet": "Email from Google"},
                 {"title": "Sign in - Google Accounts", "url": "https://accounts.google.com/", "snippet": ""}]
        good = [{"title": "Releases · ollama/ollama", "url": "https://github.com/ollama/ollama/releases", "snippet": "v0.40.5"},
                {"title": "Download Ollama", "url": "https://ollama.com/download", "snippet": ""}]
        self.assertFalse(web.relevant("latest ollama version", gmail))
        self.assertTrue(web.relevant("latest ollama version", good))

        def fake(url, data=None, timeout=20):
            return url, "text/html", "<html></html>"

        with patch("web.fetch", fake), self.assertRaises(web.WebError):
            web.search("latest ollama version")

    def test_search_uses_the_browser_when_engines_fail(self):
        class FakeBrowser:
            opened = []

            def open(self, url, new_tab=False):
                self.opened.append(url)
                return url

            def read(self):
                return {"title": "ollama at DuckDuckGo", "url": "u", "text": "Releases ollama v0.40.5"}

        box = tools.Toolbox(None, dict(config.DEFAULTS), tools.Apps(), FakeBrowser())
        with patch("web.search", side_effect=web.WebError("blocked")), patch("time.sleep"):
            _, run = box.get("web_search").prepare({"query": "latest ollama version"})
            out = run()
        self.assertIn("v0.40.5", out)
        self.assertIn("duckduckgo.com/?q=latest+ollama+version", FakeBrowser.opened[0])

    def test_search_falls_back_to_bing(self):
        def fake(url, data=None, timeout=20):
            if "duckduckgo" in url:
                return url, "text/html", "<html>anomaly</html>"
            return url, "text/html", BING

        with patch("web.fetch", fake):
            self.assertEqual(web.search("example page")[0]["url"], "https://www.example.com/page")

    def test_web_tools_page_long_text(self):
        box = tools.Toolbox(None, dict(config.DEFAULTS), tools.Apps())
        page = {"title": "T", "url": "https://e.org/", "text": "a" * 3000 + "b" * 3000 + "c" * 100}
        with patch("web.read", return_value=page):
            _, run = box.get("web_read").prepare({"url": "e.org", "part": 2})
            out = run()
        self.assertIn("(part 2 of 3)", out)
        self.assertIn("b" * 100, out)
        self.assertNotIn("a" * 10, out)
        with patch("web.search", return_value=[{"title": "Python", "url": "https://python.org", "snippet": "home"}]):
            _, run = box.get("web_search").prepare({"query": "python"})
            self.assertIn("1. Python\n   https://python.org\n   home", run())
        self.assertEqual(box.get("web_search").risk, "read")


class FileSearchTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "Projects" / "node_modules").mkdir(parents=True)
        (self.root / "Projects" / "Resume Hari.pdf").write_bytes(b"%PDF")
        (self.root / "Projects" / "notes.txt").write_text("Meeting with Manikandan on Friday", encoding="utf-8")
        (self.root / "Projects" / "node_modules" / "resume.js").write_text("skip me")
        (self.root / "Old resume").mkdir()
        os.utime(self.root / "Projects" / "notes.txt", (time.time() - 99999, time.time() - 99999))

    def names(self, match, needle=""):
        found, timed_out = tools.find_files([self.root], match, needle)
        self.assertFalse(timed_out)
        return sorted(Path(p).name for _, p, _, _ in found)

    def test_by_name_skips_heavy_folders(self):
        self.assertEqual(self.names(tools._name_matcher("resume")), ["Old resume", "Resume Hari.pdf"])
        self.assertEqual(self.names(tools._name_matcher("*.PDF")), ["Resume Hari.pdf"])

    def test_by_text_inside(self):
        self.assertEqual(self.names(None, "manikandan"), ["notes.txt"])
        self.assertEqual(self.names(tools._name_matcher("*.txt"), "nobody"), [])

    def test_roots_are_searched_once_in_order(self):
        inner = self.root / "Projects"
        found, _ = tools.find_files([inner, self.root], tools._name_matcher("notes"), "")
        self.assertEqual([Path(p).name for _, p, _, _ in found], ["notes.txt"])

    def test_tool_output(self):
        box = tools.Toolbox(None, dict(config.DEFAULTS), tools.Apps())
        summary, run = box.get("find_files").prepare({"name": "resume", "folder": str(self.root)})
        out = run()
        self.assertIn("Find files named 'resume'", summary)
        self.assertIn("Resume Hari.pdf", out)
        self.assertIn("[folder]", out)
        with self.assertRaises(tools.ToolError):
            box.get("find_files").prepare({})
        with self.assertRaises(tools.ToolError):
            box.get("find_files").prepare({"name": "x", "folder": str(config.PRIVATE)})

    def test_clipboard_arguments(self):
        box = tools.Toolbox(None, dict(config.DEFAULTS), tools.Apps())
        self.assertEqual(box.get("clipboard").prepare({"action": "get"})[0], "Read the clipboard")
        with patch("tools.run_powershell", return_value="") as ps:
            summary, run = box.get("clipboard").prepare({"action": "set", "text": "hello"})
            self.assertEqual(run(), "Copied 5 characters to the clipboard.")
            self.assertEqual(ps.call_args.kwargs["env"], {"TUF_CLIP": "hello"})
        with self.assertRaises(tools.ToolError):
            box.get("clipboard").prepare({"action": "set"})


class MouseKeyboardTests(unittest.TestCase):
    def setUp(self):
        self.box = tools.Toolbox(None, dict(config.DEFAULTS), tools.Apps())

    def test_clicks_never_land_on_the_kill_switch_corner(self):
        import desktop

        with patch("desktop.virtual_screen", return_value=(0, 0, 1920, 1080)):
            self.assertEqual(desktop._safe_point(0, 0), (1, 1))
            self.assertEqual(desktop._safe_point(0, 500), (0, 500))
            with self.assertRaises(desktop.DesktopError):
                desktop._safe_point(1920, 10)

    def test_click_on_screen_finds_then_clicks(self):
        clicks = []
        with patch.object(tools.Toolbox, "_locate", return_value=(640, 360)), \
                patch("desktop.click", side_effect=lambda *a: clicks.append(a)):
            summary, run = self.box.get("click_on_screen").prepare({"description": "the blue Subscribe button", "double": True})
            self.assertIn("Clicked 'the blue Subscribe button' at (640, 360)", run())
        self.assertEqual(summary, "Look at the screen and double-click 'the blue Subscribe button'")
        self.assertEqual(clicks, [(640, 360, "left", True)])
        with patch.object(tools.Toolbox, "_locate", return_value=None), patch("desktop.click") as click:
            self.assertIn("nothing was clicked", self.box.get("click_on_screen").prepare({"description": "x"})[1]())
            click.assert_not_called()

    def test_drag_move_and_hold_arguments(self):
        with patch("desktop.drag") as drag:
            summary, run = self.box.get("drag").prepare({"from_x": 10, "from_y": 20, "to_x": 300, "to_y": 400})
            run()
        drag.assert_called_once_with(10, 20, 300, 400, "left")
        self.assertEqual(self.box.get("mouse_move").prepare({"x": 5, "y": 6})[0], "Move the mouse to (5, 6)")
        with patch.object(tools.Toolbox, "_target", return_value=(1, "Game")):
            self.assertEqual(self.box.get("hold_keys").prepare({"keys": "w", "seconds": 30})[0], "Hold w for 10 s in 'Game'")
            with self.assertRaises(tools.ToolError):
                self.box.get("hold_keys").prepare({"keys": "notakey", "seconds": 1})

    def test_click_on_screen_asks_like_a_click_and_a_screen_capture(self):
        from orchestrator import Orchestrator

        orch = Orchestrator(approver=lambda s, r: "yes", kill_switch=lambda: False)
        ask = orch.needs_approval
        base = dict(config.DEFAULTS)
        self.assertFalse(ask("act", dict(base, approval="full", ask_before_screen=False), "click_on_screen"))
        self.assertTrue(ask("act", dict(base, approval="ask", ask_before_screen=False), "click_on_screen"))
        self.assertTrue(ask("act", dict(base, approval="trusted", ask_before_screen=True), "click_on_screen"))
        self.assertFalse(ask("act", dict(base, approval="trusted", ask_before_screen=False), "click_on_screen"))


if __name__ == "__main__":
    unittest.main()
