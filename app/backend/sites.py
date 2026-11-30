"""How to use the learning, coding-practice and certification sites the owner studies on.

Each guide says what the site is for and which pages do what, so TUF can go straight to the right
page in its browser (browser_open, browser_elements, browser_click, browser_read). If a link has
moved, TUF falls back to web_search with the site's name. The owner signs in once in TUF's browser;
TUF never types passwords.
"""

GUIDES = {
    "hackerrank": {
        "aliases": ["hacker rank", "hr"],
        "for": "Coding practice by topic and free timed skills certifications.",
        "pages": {
            "practice topics": "https://www.hackerrank.com/dashboard",
            "algorithms / problem solving": "https://www.hackerrank.com/domains/algorithms",
            "data structures": "https://www.hackerrank.com/domains/data-structures",
            "sql practice": "https://www.hackerrank.com/domains/sql",
            "python practice": "https://www.hackerrank.com/domains/python",
            "java practice": "https://www.hackerrank.com/domains/java",
            "interview prep kit": "https://www.hackerrank.com/interview/interview-preparation-kit",
            "certifications list": "https://www.hackerrank.com/skills-verification",
        },
        "how": ["Sign in once in TUF's browser.",
                "Practice: open a domain page, filter by difficulty, open a problem, read it with browser_read.",
                "Your earned certificates are on your profile page (hackerrank.com/profile/<username>).",
                "Certification tests themselves are taken by the owner, not by TUF."],
    },
    "leetcode": {
        "aliases": ["leet code", "lc"],
        "for": "Coding-interview practice and weekly/biweekly contests.",
        "pages": {
            "all problems (daily problem is at the top)": "https://leetcode.com/problemset/",
            "a problem": "https://leetcode.com/problems/<problem-slug>/  e.g. https://leetcode.com/problems/two-sum/",
            "study plans (LeetCode 75, Top Interview 150)": "https://leetcode.com/studyplan/",
            "contests": "https://leetcode.com/contest/",
            "your progress": "https://leetcode.com/progress/",
        },
        "how": ["The problem slug is the title in lowercase with dashes (Two Sum -> two-sum).",
                "Read the statement with browser_read; the code editor is on the right of the problem page.",
                "On the problem list, problems show as 'number. Title' (1. Two Sum) after the topic tags and filters."],
    },
    "codechef": {
        "aliases": ["code chef"],
        "for": "Indian competitive programming: practice, Starters contests every week, star ratings.",
        "pages": {
            "practice by difficulty": "https://www.codechef.com/practice",
            "contests": "https://www.codechef.com/contests",
            "a problem": "https://www.codechef.com/problems/<PROBLEMCODE>",
            "learning paths": "https://www.codechef.com/learn",
        },
        "how": ["Your rating and stars are on your profile: codechef.com/users/<username>."],
    },
    "codeforces": {
        "aliases": ["code forces", "cf"],
        "for": "Hard competitive programming contests and a large problem archive with ratings.",
        "pages": {
            "problem archive (filter by rating/tags)": "https://codeforces.com/problemset",
            "a problem": "https://codeforces.com/problemset/problem/<contest>/<index>  e.g. /problemset/problem/4/A",
            "upcoming contests": "https://codeforces.com/contests",
        },
        "how": ["Problems are named by contest number and letter (4A = contest 4, problem A).",
                "Profile and rating: codeforces.com/profile/<handle>."],
    },
    "geeksforgeeks": {
        "aliases": ["gfg", "geeks for geeks"],
        "for": "Tutorials on every CS topic, practice problems by company, and a daily problem.",
        "pages": {
            "practice problems": "https://www.geeksforgeeks.org/explore",
            "problem of the day": "https://www.geeksforgeeks.org/problem-of-the-day",
            "articles": "use web_search 'geeksforgeeks <topic>' then web_read the result",
        },
        "how": ["The practice page filters by company (e.g. Amazon, TCS) and difficulty."],
    },
    "hackerearth": {
        "aliases": ["hacker earth"],
        "for": "Hackathons, hiring challenges and practice.",
        "pages": {"challenges and hackathons": "https://www.hackerearth.com/challenges/",
                  "practice": "https://www.hackerearth.com/practice/"},
        "how": [],
    },
    "code360": {
        "aliases": ["naukri code360", "coding ninjas", "codestudio", "naukri"],
        "for": "Practice problems, guided paths and interview experiences from companies.",
        "pages": {"problems": "https://www.naukri.com/code360/problems",
                  "guided paths": "https://www.naukri.com/code360/guided-paths",
                  "interview experiences": "https://www.naukri.com/code360/interview-experiences"},
        "how": [],
    },
    "interviewbit": {
        "aliases": ["interview bit"],
        "for": "Step-by-step interview preparation tracks.",
        "pages": {"programming track": "https://www.interviewbit.com/courses/programming/"},
        "how": [],
    },
    "atcoder": {
        "aliases": ["at coder"],
        "for": "Clean, well-made weekly contests (ABC for beginners).",
        "pages": {"contests": "https://atcoder.jp/contests/"},
        "how": ["Past ABC contests are good practice: atcoder.jp/contests/abc<number>/tasks."],
    },
    "codewars": {
        "aliases": ["code wars"],
        "for": "Short coding exercises (katas) in many languages.",
        "pages": {"katas": "https://www.codewars.com/kata/search"},
        "how": [],
    },
    "exercism": {
        "aliases": [],
        "for": "Language tracks with exercises and free mentoring.",
        "pages": {"tracks": "https://exercism.org/tracks"},
        "how": [],
    },
    "kaggle": {
        "aliases": ["kaggle learn"],
        "for": "Data science competitions, datasets, notebooks and free micro-courses with certificates.",
        "pages": {"courses (Kaggle Learn)": "https://www.kaggle.com/learn",
                  "competitions": "https://www.kaggle.com/competitions",
                  "datasets": "https://www.kaggle.com/datasets"},
        "how": ["Course certificates appear on your profile after each course is finished."],
    },
    "nptel": {
        "aliases": ["swayam", "nptel swayam"],
        "for": "Free 4-12 week courses by IIT/IISc professors; certificate needs a paid proctored exam.",
        "pages": {"course catalogue": "https://nptel.ac.in/courses",
                  "enrolled courses / join a running course": "https://onlinecourses.nptel.ac.in",
                  "exam registration": "https://examform.nptel.ac.in",
                  "SWAYAM portal": "https://swayam.gov.in"},
        "how": ["Courses run in January-April and July-October; enrolment opens a few weeks before.",
                "Weekly lectures and assignments are on the course page; assignments count toward the final score "
                "and are done by the owner.",
                "Certificates are downloaded from the exam/candidate portal after results."],
    },
    "tcs ion": {
        "aliases": ["tcs ion career edge", "career edge", "tcs"],
        "for": "Career Edge: free employability course for Indian freshers, with certificate.",
        "pages": {"Career Edge course": "https://learning.tcsionhub.in/courses/career-edge-young-professional/"},
        "how": [],
    },
    "infosys springboard": {
        "aliases": ["springboard", "infosys"],
        "for": "Free courses with certificates in programming, AI, cloud and soft skills.",
        "pages": {"home": "https://infyspringboard.onwingspan.com"},
        "how": ["Search the catalogue from the home page; finished-course certificates are under your profile."],
    },
    "microsoft learn": {
        "aliases": ["ms learn", "microsoft", "azure"],
        "for": "Free training paths; paid certification exams (e.g. AZ-900); free Applied Skills credentials.",
        "pages": {"training": "https://learn.microsoft.com/training/",
                  "credentials and exams": "https://learn.microsoft.com/credentials/"},
        "how": [],
    },
    "google cloud skills boost": {
        "aliases": ["skills boost", "google cloud", "qwiklabs"],
        "for": "Hands-on cloud, data and AI labs and free skill badges.",
        "pages": {"home": "https://www.cloudskillsboost.google"},
        "how": [],
    },
    "ibm skillsbuild": {
        "aliases": ["skillsbuild", "ibm"],
        "for": "Free courses and digital badges in data, AI and cybersecurity for students.",
        "pages": {"home": "https://skillsbuild.org"},
        "how": [],
    },
    "cisco networking academy": {
        "aliases": ["netacad", "cisco"],
        "for": "Networking, cybersecurity and Python courses with free certificates.",
        "pages": {"home": "https://www.netacad.com"},
        "how": [],
    },
    "aws skill builder": {
        "aliases": ["aws", "skill builder"],
        "for": "Free AWS cloud training; certification exams are paid.",
        "pages": {"home": "https://skillbuilder.aws"},
        "how": [],
    },
    "freecodecamp": {
        "aliases": ["free code camp", "fcc"],
        "for": "Free certifications earned by building projects (web, JavaScript, Python, data).",
        "pages": {"curriculum": "https://www.freecodecamp.org/learn"},
        "how": ["Certifications unlock after the required projects are finished."],
    },
    "cs50": {
        "aliases": ["harvard cs50", "edx cs50"],
        "for": "Harvard's intro to computer science; free certificate after the problem sets and final project.",
        "pages": {"CS50x": "https://cs50.harvard.edu/x/", "edX": "https://www.edx.org"},
        "how": [],
    },
    "coursera": {
        "aliases": [],
        "for": "University courses; free to audit, paid certificates, financial aid on request.",
        "pages": {"home": "https://www.coursera.org"},
        "how": ["'Financial aid available' is a link on each course page."],
    },
    "great learning": {
        "aliases": ["great learning academy"],
        "for": "Free short courses with certificates.",
        "pages": {"academy": "https://www.mygreatlearning.com/academy"},
        "how": [],
    },
    "simplilearn": {
        "aliases": ["simplilearn skillup", "skillup"],
        "for": "Free SkillUp courses with certificates.",
        "pages": {"SkillUp": "https://www.simplilearn.com/skillup-free-online-courses"},
        "how": [],
    },
}

def find(name: str) -> str | None:
    key = " ".join((name or "").lower().replace(".com", "").replace(".org", "").split())
    for site, guide in GUIDES.items():
        if key == site or key in guide["aliases"]:
            return site
    for site, guide in GUIDES.items():
        if key and (key in site or site in key or any(key in a or a in key for a in guide["aliases"] if len(a) > 3)):
            return site
    return None


def guide(name: str = "") -> str:
    site = find(name) if name else None
    if not site:
        names = ", ".join(sorted(GUIDES))
        return ("Sites TUF knows: " + names + ". Ask site_guide for one of them to get its pages."
                + (f" ('{name}' isn't one of them; use web_search.)" if name else ""))
    entry = GUIDES[site]
    lines = [f"{site}: {entry['for']}"]
    lines += [f"- {what}: {url}" for what, url in entry["pages"].items()]
    lines += [f"* {tip}" for tip in entry["how"]]
    return "\n".join(lines)
