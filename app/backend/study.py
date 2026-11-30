"""The owner's study list: courses and certifications they are working on, with deadlines.

TUF keeps the list, reminds the owner, and helps them learn. It never takes graded tests or
certification exams for them (see ASSESSMENT and the system prompt).
"""

import json
import re
from datetime import date, datetime, timedelta

from config import DATA

STUDY = DATA / "study.json"
STATUSES = ("not started", "in progress", "done")

# Pages of graded tests and certification exams. TUF won't type or click on these in its browser.
ASSESSMENT = re.compile(
    r"hackerrank\.com/(test|tests)/|hackerrank\.com/skills-verification/[^/?#]+"   # certification tests
    r"|nptel\.ac\.in/[^?#]*(assessment|assignment)|[?&]assessment="                # NPTEL graded assignments
    r"|coursera\.org/learn/[^/]+/(exam|quiz|assignment-submission)/"                 # graded Coursera items
    r"|/(proctor\w*|certification-test|certification-exam|exam)(/|\?|#|$)",           # proctored / certification exams
    re.I)


class StudyError(ValueError):
    pass


def is_assessment(url: str) -> bool:
    return bool(ASSESSMENT.search(url or ""))


def _load() -> dict:
    try:
        data = json.loads(STUDY.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("courses"), list):
            return data
    except (OSError, ValueError):
        pass
    return {"courses": [], "last_reminder": ""}


def _save(data: dict) -> None:
    STUDY.parent.mkdir(parents=True, exist_ok=True)
    tmp = STUDY.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STUDY)


def parse_deadline(text: str, today: date | None = None) -> str:
    """'2026-11-30', '30-11-2026', '30/11/2026', '30 November', 'Nov 30', 'tomorrow', 'in 5 days' -> ISO date."""
    today = today or date.today()
    raw = " ".join((text or "").strip().lower().replace(",", " ").split())
    if not raw or raw in ("none", "no deadline", "-"):
        return ""
    if raw == "today":
        return today.isoformat()
    if raw == "tomorrow":
        return (today + timedelta(days=1)).isoformat()
    match = re.fullmatch(r"in (\d{1,3}) (day|days|week|weeks)", raw)
    if match:
        n = int(match.group(1)) * (7 if match.group(2).startswith("week") else 1)
        return (today + timedelta(days=n)).isoformat()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d %B %Y", "%d %b %Y", "%B %d %Y", "%b %d %Y"):
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            pass
    for fmt in ("%d %B", "%d %b", "%B %d", "%b %d"):
        try:
            day = datetime.strptime(f"{raw} {today.year}", fmt + " %Y").date()
        except ValueError:
            continue
        if day < today - timedelta(days=30):
            day = day.replace(year=today.year + 1)
        return day.isoformat()
    raise StudyError(f"I couldn't read the deadline '{text}'. Use a date like 2026-11-30 or '30 November'.")


def _find(courses: list, name: str) -> dict | None:
    key = name.strip().lower()
    for course in courses:
        if course["name"].lower() == key:
            return course
    matches = [c for c in courses if key in c["name"].lower()]
    return matches[0] if len(matches) == 1 else None


def _status(value: str) -> str:
    value = (value or "").strip().lower().replace("_", " ")
    aliases = {"todo": "not started", "to do": "not started", "started": "in progress", "doing": "in progress",
               "ongoing": "in progress", "completed": "done", "complete": "done", "finished": "done"}
    value = aliases.get(value, value)
    if value not in STATUSES:
        raise StudyError("status must be: not started, in progress or done.")
    return value


def add(name: str, site: str = "", deadline: str = "", link: str = "", note: str = "", status: str = "") -> str:
    name = " ".join((name or "").split())
    if not name or len(name) > 120:
        raise StudyError("Give the course or certification a name (up to 120 characters).")
    data = _load()
    if any(c["name"].lower() == name.lower() for c in data["courses"]):
        raise StudyError(f"'{name}' is already on your study list. Use update to change it.")
    course = {"name": name, "site": site.strip()[:80], "status": _status(status) if status else "not started",
              "deadline": parse_deadline(deadline), "link": link.strip()[:500], "note": note.strip()[:500],
              "added": date.today().isoformat()}
    data["courses"].append(course)
    _save(data)
    return f"Added '{name}' to your study list" + (f" (deadline {course['deadline']})." if course["deadline"] else ".")


def update(name: str, site: str | None = None, deadline: str | None = None, link: str | None = None,
           note: str | None = None, status: str | None = None) -> str:
    data = _load()
    course = _find(data["courses"], name or "")
    if not course:
        raise StudyError(f"'{name}' isn't on your study list. Use list to see the names.")
    if status:
        course["status"] = _status(status)
        if course["status"] == "done":
            course["finished"] = date.today().isoformat()
    if deadline is not None and deadline != "":
        course["deadline"] = parse_deadline(deadline)
    for key, value in (("site", site), ("link", link), ("note", note)):
        if value:
            course[key] = value.strip()[:500]
    _save(data)
    return f"Updated '{course['name']}': {course['status']}" + (f", deadline {course['deadline']}." if course["deadline"] else ".")


def remove(name: str) -> str:
    data = _load()
    course = _find(data["courses"], name or "")
    if not course:
        raise StudyError(f"'{name}' isn't on your study list.")
    data["courses"].remove(course)
    _save(data)
    return f"Removed '{course['name']}' from your study list."


def _days_left(course: dict, today: date) -> int | None:
    if not course.get("deadline"):
        return None
    return (date.fromisoformat(course["deadline"]) - today).days


def listing(today: date | None = None) -> str:
    today = today or date.today()
    courses = _load()["courses"]
    if not courses:
        return "Your study list is empty. Add a course with study action add."
    order = {"in progress": 0, "not started": 1, "done": 2}
    lines = []
    for course in sorted(courses, key=lambda c: (order[c["status"]], c.get("deadline") or "9999")):
        left = _days_left(course, today)
        when = ""
        if left is not None and course["status"] != "done":
            when = " — OVERDUE" if left < 0 else " — due today" if left == 0 else f" — {left} day(s) left ({course['deadline']})"
        site = f" [{course['site']}]" if course.get("site") else ""
        extra = f" | {course['link']}" if course.get("link") else ""
        note = f" | note: {course['note']}" if course.get("note") else ""
        lines.append(f"- {course['name']}{site}: {course['status']}{when}{extra}{note}")
    done = sum(c["status"] == "done" for c in courses)
    return f"Study list ({done} of {len(courses)} done):\n" + "\n".join(lines)


def reminder(today: date | None = None, mark: bool = True) -> str:
    """Text for one reminder a day about deadlines within 3 days (or overdue). Empty when nothing is due."""
    today = today or date.today()
    data = _load()
    if data.get("last_reminder") == today.isoformat():
        return ""
    due = []
    for course in data["courses"]:
        left = _days_left(course, today)
        if course["status"] != "done" and left is not None and left <= 3:
            due.append((left, course["name"]))
    if not due:
        return ""
    due.sort()
    parts = [f"{name} ({'overdue' if left < 0 else 'today' if left == 0 else 'tomorrow' if left == 1 else f'in {left} days'})"
             for left, name in due[:3]]
    if mark:
        data["last_reminder"] = today.isoformat()
        _save(data)
    more = f" and {len(due) - 3} more" if len(due) > 3 else ""
    return "Study deadlines: " + ", ".join(parts) + more + ". Ask TUF to quiz you or explain a topic."
