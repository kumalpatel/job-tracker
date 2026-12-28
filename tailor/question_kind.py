"""What kind of question a job asks, from its wording (docs/ANSWERS_PLAN.md step 2).

Only a "resume" question makes a resume Needs answers: its answer (experience, a skill, a
certification) could change what the resume says. The others are for the application itself:
- "written": about the company or its products, or one to answer in your own words;
- "condition": a condition or a form question ("Travel less than 10%", sponsorship, salary, start
  date), and anything the words don't settle.

Worked out each time questions.md is read, so older resumes follow the rule with their files
untouched. The dashboard has the same patterns in web/lib/question-kind.ts; tests keep the two equal.
"""

from __future__ import annotations

import re
from typing import Literal

Kind = Literal["resume", "written", "condition"]

PREFIX = r"^The job asks:\s*"
WRITTEN = (
    r"^(?:why|how would|how do you|describe|explain|tell (?:us|me)|share|walk (?:us|me)|in \d+ words|"
    r"what (?:excites|interests|draws|motivates|attracts|makes you|project))\b"
    r"|\bour (?:\w+ )?(?:products?|company|mission|values|platform|team|customers?|apps?|website|culture|work)\b"
)
CONDITION = (
    r"\btravel|\brelocat|\bremote|\bon[- ]?site\b|\bhybrid\b|\bin[- ](?:the[- ])?office\b|\bcommut|\bschedules?\b|\bshifts?\b|\bweekends?\b|\bovertime\b|\bon[- ]call\b"
    r"|\bcamera\b|\bsalary|\bcompensation\b|\bbackground check|\bdrug\b|\bpolic(?:y|ies)\b|\bveteran|\benglish\b|\bwith us\b|\bthis application\b|\b(?:willing|able) to\b"
)
"""Topics that are never about the resume, whatever else the question says ("Are you comfortable with travel?")."""
RESUME = (
    r"\bexperience (?:with|in|using|\w+ing)\b"
    r"|\bdo you have (?:[\w+#./-]+ ){1,4}experience\b"
    r"|\byears?['’]? (?:of )?(?:[\w/+#.-]+ ){0,4}experience\b"
    r"|\bhow many years (?:of\b|have you (?!lived|been living|resided))"
    r"|\bdo you have \d+\+? years? of\b"
    r"|\bhave you (?:(?:ever|previously|recently) )?(?:used|built|led|managed|shipped|written|deployed|designed|worked with)\b"
    r"|\bdo you know (?!any|some|how|who|if|about|that)|\b(?:comfortable|familiar) with\b|\bproficien(?:t|cy)\b"
    r"|\bcertifications?\b|\bcertified in\b|\bare you (?:[\w+-]+ ){1,3}certified\b|\bprogramming languages?\b"
)

_FLAGS = re.IGNORECASE | re.ASCII
_PREFIX_RE, _WRITTEN_RE, _CONDITION_RE, _RESUME_RE = (re.compile(p, _FLAGS) for p in (PREFIX, WRITTEN, CONDITION, RESUME))


def question_kind(question: str) -> Kind:
    text = _PREFIX_RE.sub("", " ".join(question.split()))
    if _WRITTEN_RE.search(text):
        return "written"
    return "resume" if _RESUME_RE.search(text) and not _CONDITION_RE.search(text) else "condition"


def changes_resume(question: str) -> bool:
    return question_kind(question) == "resume"
