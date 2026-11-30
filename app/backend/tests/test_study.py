"""Study list, deadline reminders and the graded-test block."""

import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("TUF_DATA", TMP.name)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config  # noqa: E402
import study  # noqa: E402
import tools  # noqa: E402

TODAY = date(2026, 11, 22)


class StudyListTests(unittest.TestCase):
    def setUp(self):
        study.STUDY.unlink(missing_ok=True)

    def test_deadlines_in_many_forms(self):
        p = lambda t: study.parse_deadline(t, TODAY)  # noqa: E731
        self.assertEqual(p("2026-11-30"), "2026-11-30")
        self.assertEqual(p("30-11-2026"), "2026-11-30")
        self.assertEqual(p("30/11/2026"), "2026-11-30")
        self.assertEqual(p("30 November"), "2026-11-30")
        self.assertEqual(p("Nov 30"), "2026-11-30")
        self.assertEqual(p("5 January"), "2027-01-05")      # already past this year -> next year
        self.assertEqual(p("tomorrow"), "2026-11-23")
        self.assertEqual(p("in 2 weeks"), "2026-12-06")
        self.assertEqual(p(""), "")
        with self.assertRaises(study.StudyError):
            p("someday")

    def test_add_update_list_remove(self):
        self.assertIn("deadline 2026-11-30", study.add("HackerRank SQL (Basic)", site="HackerRank", deadline="2026-11-30"))
        study.add("NPTEL Data Structures", site="NPTEL", deadline="2026-12-20", status="in progress")
        with self.assertRaises(study.StudyError):
            study.add("hackerrank sql (basic)")
        self.assertIn("in progress", study.update("sql", status="started"))   # unique partial name works
        listing = study.listing(TODAY)
        self.assertIn("Study list (0 of 2 done)", listing)
        self.assertIn("HackerRank SQL (Basic) [HackerRank]: in progress — 8 day(s) left (2026-11-30)", listing)
        study.update("HackerRank SQL (Basic)", status="completed")
        self.assertIn("(1 of 2 done)", study.listing(TODAY))
        self.assertIn("Removed", study.remove("NPTEL Data Structures"))
        with self.assertRaises(study.StudyError):
            study.update("nothing here", status="done")
        with self.assertRaises(study.StudyError):
            study.update("HackerRank SQL (Basic)", status="maybe")

    def test_one_reminder_a_day_only_for_close_deadlines(self):
        study.add("Far course", deadline="2027-02-01")
        self.assertEqual(study.reminder(TODAY), "")
        study.add("Python cert", deadline="2026-11-23")
        study.add("Old course", deadline="2026-11-20")
        study.add("Finished", deadline="2026-11-22", status="done")
        text = study.reminder(TODAY)
        self.assertIn("Old course (overdue)", text)
        self.assertIn("Python cert (tomorrow)", text)
        self.assertNotIn("Finished", text)
        self.assertNotIn("Far course", text)
        self.assertEqual(study.reminder(TODAY), "")                 # already reminded today
        self.assertIn("Python cert (today)", study.reminder(date(2026, 11, 23)))

    def test_study_tool(self):
        box = tools.Toolbox(None, dict(config.DEFAULTS), tools.Apps())
        summary, run = box.get("study").prepare({"action": "add", "name": "Infosys Springboard Python", "deadline": "in 5 days"})
        self.assertEqual(summary, "Add 'Infosys Springboard Python' to the study list")
        self.assertIn("Added", run())
        self.assertIn("Infosys Springboard Python", box.get("study").prepare({"action": "list"})[1]())
        with self.assertRaises(tools.ToolError):
            box.get("study").prepare({"action": "add", "name": "x", "deadline": "whenever"})[1]()
        self.assertEqual(box.get("study").risk, "read")


class SiteGuideTests(unittest.TestCase):
    def test_guides(self):
        import sites

        for name, site in (("HackerRank", "hackerrank"), ("gfg", "geeksforgeeks"), ("leetcode.com", "leetcode"),
                           ("NPTEL", "nptel"), ("swayam", "nptel"), ("Coding Ninjas", "code360"), ("ms learn", "microsoft learn")):
            self.assertEqual(sites.find(name), site, name)
        text = sites.guide("leetcode")
        self.assertIn("https://leetcode.com/problems/two-sum/", text)
        self.assertNotIn("web_search", text)  # TUF-only notes stay in the system prompt, not in text the model may repeat
        self.assertIn("Sites TUF knows:", sites.guide(""))
        self.assertIn("isn't one of them", sites.guide("some random site"))
        box = tools.Toolbox(None, dict(config.DEFAULTS), tools.Apps())
        summary, run = box.get("site_guide").prepare({"site": "codechef"})
        self.assertEqual(summary, "Look up how to use codechef")
        self.assertIn("https://www.codechef.com/practice", run())
        for guide in sites.GUIDES.values():
            for url in guide["pages"].values():
                self.assertTrue(url.startswith("https://") or url.startswith("use web_search"), url)


class GradedTestBlockTests(unittest.TestCase):
    def test_assessment_pages(self):
        for url in ("https://www.hackerrank.com/test/abc123/questions/xyz", "https://www.hackerrank.com/skills-verification/sql_basic",
                    "https://onlinecourses.nptel.ac.in/noc26_cs01/unit?unit=12&assessment=55",
                    "https://www.coursera.org/learn/sql-basics/exam/Ab12/final", "https://lms.example.com/exam?id=4"):
            self.assertTrue(study.is_assessment(url), url)
        for url in ("https://www.hackerrank.com/domains/sql", "https://www.hackerrank.com/skills-verification",
                    "https://www.hackerrank.com/certificates/abc123", "https://onlinecourses.nptel.ac.in/noc26_cs01/preview",
                    "https://leetcode.com/problems/two-sum/", "https://www.geeksforgeeks.org/sql-joins/",
                    "https://examform.nptel.ac.in", "https://www.w3schools.com/quiztest/default.asp",
                    "https://example.edu/course/7/quiz/3", "https://www.kaggle.com/learn/python"):
            self.assertFalse(study.is_assessment(url), url)

    def test_browser_refuses_to_answer_graded_tests(self):
        class FakeBrowser:
            url = "https://www.hackerrank.com/test/abc/questions/1"
            elements = {"3": {"tag": "textarea", "label": "Answer", "type": "textarea"}}

            def tab(self):
                return {"url": self.url}

            def type(self, n, text, submit):
                return "typed"

        browser = FakeBrowser()
        box = tools.Toolbox(None, dict(config.DEFAULTS), tools.Apps(), browser)
        with patch.object(tools.Toolbox, "_web_item", return_value=("3", browser.elements["3"])):
            with self.assertRaises(tools.ToolError) as caught:
                box.get("browser_type").prepare({"element": 3, "text": "SELECT 1"})
            self.assertIn("graded test or certification exam", str(caught.exception))
            browser.url = "https://www.hackerrank.com/domains/sql"
            self.assertEqual(box.get("browser_type").prepare({"element": 3, "text": "SELECT 1"})[1](), "Typed. Page now: typed")


if __name__ == "__main__":
    unittest.main()
