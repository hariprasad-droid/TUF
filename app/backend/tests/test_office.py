"""Office tools: argument checks, summaries and the office.ps1 bridge (with Office simulated)."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("TUF_DATA", TMP.name)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config  # noqa: E402
import office  # noqa: E402
import tools  # noqa: E402


class OfficeToolTests(unittest.TestCase):
    def setUp(self):
        self.box = tools.Toolbox(None, dict(config.DEFAULTS), tools.Apps())
        self.dir = Path(tempfile.mkdtemp(dir=TMP.name))

    def test_excel_write_summary_and_call(self):
        target = self.dir / "marks"
        values = [["Name", "Marks"], ["Hari", 90], ["Total", "=SUM(B2:B2)"]]
        summary, run = self.box.get("excel_write").prepare({"path": str(target), "values": values, "bold_header": True})
        self.assertIn("3 rows x 2 columns", summary)
        self.assertIn("marks.xlsx", summary)
        reply = {"ok": True, "workbook": "marks.xlsx", "sheet": "Sheet1", "address": "A1:B3", "saved": str(target) + ".xlsx"}
        with patch("office.run", return_value=reply) as call:
            self.assertIn("Saved", run())
        self.assertEqual(call.call_args.args[0], "excel_write")
        self.assertEqual(call.call_args.kwargs["values"], values)
        self.assertEqual(self.box.get("excel_write").risk, "high")

    def test_excel_write_rejects_bad_tables(self):
        tool = self.box.get("excel_write")
        for bad in ("not a table", [], [[{"x": 1}]], [["a"]] * 501):
            with self.assertRaises(tools.ToolError):
                tool.prepare({"path": str(self.dir / "a.xlsx"), "values": bad})
        with self.assertRaises(tools.ToolError):
            tool.prepare({"path": str(self.dir / "a.docx"), "values": [["x"]]})
        with self.assertRaises(tools.ToolError):
            tool.prepare({"values": [["x"]], "cell": "nonsense!"})

    def test_reading_needs_an_existing_file(self):
        with self.assertRaises(tools.ToolError):
            self.box.get("word_read").prepare({"path": str(self.dir / "missing.docx")})
        summary, _ = self.box.get("word_read").prepare({})
        self.assertIn("the document open now", summary)

    def test_word_and_powerpoint_summaries(self):
        summary, _ = self.box.get("word_write").prepare({"path": str(self.dir / "report"), "text": "# Title\n- point", "mode": "replace"})
        self.assertIn("Replace all text in Word", summary)
        self.assertIn("report.docx", summary)
        summary, run = self.box.get("powerpoint_write").prepare(
            {"path": str(self.dir / "deck.pptx"), "slides": [{"title": "Intro", "bullets": "one\ntwo"}, {"title": "End"}]})
        self.assertIn("Add 2 slides", summary)
        with patch("office.run", return_value={"ok": True, "added": 2, "presentation": "deck.pptx", "count": 2, "saved": "x"}) as call:
            run()
        self.assertEqual(call.call_args.kwargs["slides"][0]["bullets"], ["one", "two"])

    def test_pdf_goes_next_to_the_file(self):
        source = self.dir / "notes.docx"
        source.write_text("x")
        summary, run = self.box.get("office_save_pdf").prepare({"path": str(source)})
        self.assertIn(str(self.dir / "notes.pdf"), summary)

    def test_bridge_reads_the_json_answer(self):
        good = CompletedProcess([], 0, b"\xef\xbb\xbfnoise TUFJSON:" + json.dumps({"ok": True, "x": 1}).encode(), b"")
        with patch("office.subprocess.run", return_value=good) as call:
            self.assertEqual(office.run("word_read", path=None)["x"], 1)
        self.assertEqual(json.loads(call.call_args.kwargs["env"]["TUF_ARGS"]), {})
        failed = CompletedProcess([], 1, b"TUFJSON:" + json.dumps({"ok": False, "error": "Office says no"}).encode(), b"")
        with patch("office.subprocess.run", return_value=failed), self.assertRaises(office.OfficeError) as err:
            office.run("word_read")
        self.assertIn("Office says no", str(err.exception))


if __name__ == "__main__":
    unittest.main()
