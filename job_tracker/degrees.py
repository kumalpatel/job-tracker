"""Does a posting require a degree above a bachelor's? (SPEC.md, Score; docs/ANSWERS_PLAN.md step 1)

Kumal has a bachelor's, so a job that only takes a master's or a PhD gets a warning and loses points.
A wrong warning is worse than a missing one, so when in doubt there is none. These never count:
- a nice-to-have ("preferred", "a plus", or under a heading that says so);
- another way in: a bachelor's ("bachelor's or master's", also on another line), "or equivalent
  experience", "or 3 years";
- a mention that isn't an ask ("our team has PhDs", "tuition help for a master's").
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .filters import _is_preferred, _looks_like_heading

_MASTER = (
    r"(?<!scrum )master(?:['’ʼ`]?s|s['’ʼ`])(?=\W+(?:degrees?|of|in|or|and|level|required|from|with|phd|ph\.d)\b|\s*[/,.;:()\n•]|\s*$)"
    r"|masters?(?=\s+(?:degree|of (?:science|arts|engineering)))|masters(?=\s+in\b)"
    # Not the state ("Jackson, MS or remote") or Microsoft ("MS Office").
    r"|(?-i:\bM\.S\.?(?:c\.?)?|\bMSc\b|(?<!, )\bMS\b|\bMSCS\b|\bM\.?Eng\b)"
    r"(?=\.?[\s,]{0,4}(?:degrees?\b|in\b|with\b|required\b|\(?(?:/|or\b|and\b)?\s{0,4}(?:an?\s)?(?:ph\.?\s?d|mba|m\.?\s?eng|mtech|higher|advanced|doctor)))"
)
_DOCTOR = r"(?-i:\bPh\.?\s?D\b\.?|\bPHD\b)|phd\b(?!\s+filter)|doctorate|doctoral degree"
_ADVANCED = r"(?:advanced|graduate|postgraduate|post-graduate) degree"
_GRADUATE = re.compile(rf"(?P<master>\b(?:{_MASTER}))|(?P<doctor>\b(?:{_DOCTOR}))|(?P<advanced>(?<!under)(?<!under-)\b{_ADVANCED})", re.IGNORECASE)

_LOWER_DEGREE = re.compile(
    r"\bbachelor|\bundergrad|\bbaccalaureate|(?-i:\bB\.\s?(?:S|A|E|Sc|Tech)\b|\bBSc?\b|\bBA(?=\s*(?:/|,|in\b|or\b|and\b|degree))|\bBSCS\b|\bBBA\b|\bBTech\b|\bB\.?Eng\b)"
    r"|\bassociate(?:['’]?s)? degree|\bhigh school|\bcollege (?:degree|graduate)|\b(?:four|4)[- ]year degree|\bGED\b",
    re.IGNORECASE,
)
"""A degree Kumal has (or needn't have). Anywhere in the posting: "Bachelor's and 5 years" and
"Master's and 3 years" are often two lines."""

_OTHER_WAY = re.compile(
    r"(?<!foreign )(?<!foreign degree )\bequivalen(?:t|ce|cy)\b(?! (?:foreign|degree from))|\bin lieu\b|\bsubstitut|\binstead of\b|\bcommensurate\b"
    # "or 3+ years", "or relevant work experience"; not "or a related field and 3+ years of experience",
    # nor "2 years of industry or research experience".
    r"|(?<!industry )(?<!academic )\bor\b(?:(?!\b(?:and|with|plus|fields?|disciplines?)\b)[^.;\n•]){0,70}?\b(?:experience|years?|yrs)\b"
    r"|\bor\b[^.;\n•]{0,40}\b(?:work history|certifi(?:ed|cations?))\b"
    # "5 years of experience (3 with a master's)".
    r"|\b(?:\d{1,2}\+?|years?|experience) with an? §"
    # The other way round: "3+ years of experience ... or a PhD".
    r"|^[^§]*\b(?:experience|years?|yrs)\b[^.;\n•§]{0,120}\bor\b(?:\s+\w+){0,3}\s*§",
    re.IGNORECASE,
)
"""Another way in, in the same item ("§" stands for the graduate degree)."""

_SOFT = re.compile(
    r"\bprefer|\brecommended|\ba plus\b|\bplus(?:es)?\s*(?:[.!)]|$)|\bbonus|\bnice[- ]to[- ]have|\bgood to have|\bideal|\bdesir|\badvantage|\bhelpful|\bbeneficial"
    r"|\bwelcome|\bencouraged|\boptional|\bnot (?:required|necessary|needed)|\bno degree|\bconsidered\b|\bmay (?:be|have|also)\b|\bstrongly\b|\bvalued\b",
    re.IGNORECASE,
)
_SOFT_HEADING = re.compile(
    r"prefer|\bplus|bonus|nice|good to have|ideal|desir|stand out|set you apart|sets you apart|extra|might|may be|"
    r"strong candidates|benefits|perks|about (?:us|the team)|who we are|our team|we offer|pay\b|compensation",
    re.IGNORECASE,
)
_ASKS = re.compile(
    r"\brequire|\bmust\b|\bminimum|\bmandatory|\bneed|\bqualifi|\byou have\b|\byou(?:['’]ve| hold| possess)|\beducation\b|\bhave an?\b|"
    r"\bhold(?:s|ing)?\b|\bpossess|\bcompleted\b|\bwill graduate\b",
    re.IGNORECASE,
)
_NOT_ASK = re.compile(
    r"\btuition|\breimburse|\bpay for\b|\bif you\b|\bearning\b|\bour (?:team|(?:co-?)?founders?|ceo|cto|leaders?|staff|researchers|people|engineers)\b|\bfounded\b|\bfounders?\b|\balongside\b|\bteam of\b|"
    r"\bcollaborat|\bmentor|\bsalary|\bcompensation|\bpay (?:range|band)|\bstudents?\b|\bmembers\b|"
    r"\b(?:do not|don['’]t|doesn['’]t|not|never|no|without)\s+(?:(?:need|require|have|necessarily|to|be|for)\s)*(?:an?\s)?§|§[^.;,\n•]{0,30}\bnot\b|"
    # People with one, or what they know: "partner with PhD researchers", "PhD-level understanding".
    r"§[\s-]{0,3}(?:level\b(?! degree)|(?:scientists|researchers|engineers|experts|mathematicians|statisticians|holders|candidates|interns)\b)",
    re.IGNORECASE,
)
_ITEM_END = re.compile(r"\n|•|(?<=[a-z)\]]{2})[.!?](?=\s+[A-Z0-9])|;")
"""Where one item ends. Not the full stops in "M.S." and "Ph.D."."""
_RUN_ON_LABEL = re.compile(
    r"\b(?:(?P<soft>Preferred|Desired|Nice[- ]to[- ][Hh]ave|Bonus|Ideally|Pluses)|(?P<hard>Required|Requirements|Minimum|Basic|Mandatory))"
    r"(?:\s+(?:Qualifications|Skills|Experience|Education|Requirements))*\s*:?(?=\s+[A-Z0-9])"
)
"""A heading inside a posting that is all one line (every Indeed one)."""
_ASIDE = re.compile(r",\s*(?:ideally|preferably)\b.*$", re.IGNORECASE | re.DOTALL)
"""After the degree: "PhD in Biology, with 2 years of work experience, ideally customer facing"."""
_REQUIRED_AFTER = re.compile(r"(?:(?!\bprefer|\bnot\b|\bplus\b|\bnice\b|\brecommend)[^,;.\n•]){0,60}\brequired\b", re.IGNORECASE)
"""Right after the degree, it settles it: "Master's degree required, PhD preferred"."""
_OR_NEXT = re.compile(r"[\s•*·–—-]{0,8}or\b", re.IGNORECASE)
_NEAR = 90
"""How close the words that make it no ask must be: "join our team" further along doesn't count."""
_RUN_ON_BEFORE, _RUN_ON_AFTER = 160, 260
"""A posting on one line can go on for pages without a full stop: only this much around the degree
counts as its item."""
_HEADING_LENGTH = 160
_START_ROOM = 45
"""An item that opens with the degree (within this many characters: "Education: Master's in ...") is
an ask by itself."""
SENTENCE_LIMIT = 220


@dataclass(frozen=True)
class DegreeAsk:
    level: str
    """"master's degree", "PhD" or "graduate degree"."""
    sentence: str
    """The posting's own words."""

    @property
    def flag(self) -> str:
        """The red flag, with the posting's words: "Requires a PhD: “PhD in Statistics”". The dashboard splits
        it at the ": “" (web/lib/data.ts splitDegree), so lists show only the first part."""
        return f"Requires a {self.level}: “{self.sentence}”"


def required_degree(description: str) -> DegreeAsk | None:
    """The degree above a bachelor's that the posting requires, or None."""
    if not description:
        return None
    mentions = list(_GRADUATE.finditer(description))
    if not mentions or _LOWER_DEGREE.search(description):
        return None
    for m in mentions:
        start, end = _item(description, m.start(), m.end())
        if _is_required(description, m, start, end):
            found = [g for g in _GRADUATE.finditer(description, start, end)]
            kinds = {g.lastgroup for g in found}
            level = "master's degree" if "master" in kinds else "graduate degree" if "advanced" in kinds else "PhD"
            return DegreeAsk(level, _quote(description, m.start(), m.end(), start, end))
    return None


def _item(text: str, start: int, end: int) -> tuple[int, int]:
    """The bullet, sentence or line the degree is in, without its heading in a run-on."""
    left = floor = max(0, start - _RUN_ON_BEFORE)
    for b in _ITEM_END.finditer(text, max(0, start - 1500), start):
        left = b.end() if b.end() >= floor else left
    if left == floor and left > 0:
        left = text.find(" ", left, start) + 1 or start
    right = _ITEM_END.search(text, end, end + _RUN_ON_AFTER)
    return left, right.start() if right else min(len(text), end + _RUN_ON_AFTER)


def _is_required(text: str, m: re.Match[str], start: int, end: int) -> bool:
    item = text[start:end]
    after = m.end() - start
    near = text[max(start, m.start() - _NEAR) : min(end, m.end() + _NEAR)]
    if _NOT_ASK.search(_GRADUATE.sub("§", near)) or _OTHER_WAY.search(_GRADUATE.sub("§", item)) or _or_next(text, item, end):
        return False
    if _REQUIRED_AFTER.match(item, after):
        return True
    if _SOFT.search(item[:after] + _ASIDE.sub("", item[after:])):
        return False
    if _is_preferred(text, m.start(), m.end(), start, end) or _soft_heading_above(text, start):
        return False
    opens = len(text[start : m.start()].strip(" \t-–—*·:")) <= _START_ROOM
    return opens or bool(_ASKS.search(item))


def _or_next(text: str, item: str, end: int) -> bool:
    """The next item is another way in ("Master's degree, or" / "6+ years of experience"), unless it's another graduate degree."""
    if not re.search(r"\bor\W*$", item, re.IGNORECASE) and not _OR_NEXT.match(text, end + 1):
        return False
    return not _GRADUATE.search(text, end, end + 60)


def _soft_heading_above(text: str, start: int) -> bool:
    """The nearest heading above says nice-to-have, or isn't about the applicant."""
    line_start = text.rfind("\n", 0, start) + 1
    label = None
    for label in _RUN_ON_LABEL.finditer(text, max(line_start, start - 3000), start):
        pass
    if label is not None:
        return label.group("soft") is not None
    for line in reversed(text[max(0, start - 2500) : line_start].splitlines()):
        line = line.strip()
        if _looks_like_heading(line) or (line.endswith(":") and len(line) <= _HEADING_LENGTH):
            return bool(_SOFT_HEADING.search(line))
    return False


def _quote(text: str, m_start: int, m_end: int, start: int, end: int) -> str:
    """The item in the posting's words, cut around the degree when it's a run-on."""
    left, right = start, end
    if end - start > SENTENCE_LIMIT:
        if m_start - start > 80:
            left = text.find(" ", m_start - 80) + 1
        if end - left > SENTENCE_LIMIT:
            right = max(m_end, text.rfind(" ", left, left + SENTENCE_LIMIT))
    quote = " ".join(text[left:right].split()).strip(" •-–—*·:;,")
    return ("… " if left > start else "") + quote + (" …" if right < end else "")
