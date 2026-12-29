"""What kind of question an application asks, from its wording, on this Mac: which ones are Kumal's alone, which
his saved facts answer, and which may be drafted.

The same check as web/lib/answers-shared.ts askOf, for drafting that starts without the dashboard (answers/auto.py).
tests/test_ask.py keeps the two equal, and both read tests/fixtures/asks.json. Legal and personal wins over
everything else, and the net is wide on purpose: when unsure, it's his.
"""

from __future__ import annotations

import re
from typing import NamedTuple

from tailor.question_kind import PREFIX, question_kind

QUESTION_MAX = 1000
_FLAGS = re.IGNORECASE | re.ASCII

MINE = (
    r"\b(?:gender|transgender|sexual orientation|lgbt\w*|pronouns?|race(?! conditions?| to\b)|racial|ethnic\w*|hispanic|latin[oax]|national origin|foreign (?:nationals?|contacts?)|religio\w*|marital|spouse|family members?|relatives?|(?:have|any) children|pregnan\w*|disabilit\w*|disabled|neurodiver\w*|(?:medical|health) conditions?|physical limitations?|(?:reasonable )?accommodations?|identify (?:as|yourself)|do you identify|social security)\b"
    r"|\bbeen (?:fired|terminated|dismissed|let go|sued)\b|\basked to (?:resign|leave)\b|\blawsuits?\b"
    r"|\b(?:smoke|smoker|nicotine|tobacco|tattoos?|piercings?)\b|\brelated to (?:any(?:one|body)?|some(?:one|body)|a current)\b"
    r"|\badjustments?\b.{0,30}\b(?:interview|hiring|application|recruitment)\b|\b(?:veterans?|armed forces|military|selective service|(?:date|year|place) of birth|birth ?(?:date|year|day)|born|how old|your age|sex|(?:at least|over|are you) (?:18|21)|(?:18|21) (?:years|or older|or over))\b"
    r"|\b(?:convict\w*|felon\w*|misdemeanou?rs?|criminal|crimes?|plea(?:d|ded)?|pled|guilty|arrested|background (?:checks?|investigations?|screening)|in your background|drugs?|marijuana|cannabis|polygraph|credit (?:checks?|history|report)|debar\w*|security clearances?|denied|revoked|renounced?|dual citizen\w*|citizens? of (?:any|another|a country)|(?:countries|other) (?:of )?citizenships?)\b"
    r"|\b(?:agree(?:ments? to)?|acknowledge|attest|consent|permission|certify|signature|sign an?|e-?sign|bound by|terms (?:of|and)|privacy (?:policy|notice)|non-?compete|non-?disclosure|non-?solicit\w*|nda|arbitrat\w*|export controls?|itar|u\.?s\.? persons?|restrictive covenants?|conflicts? of interest|government officials?|true and (?:complete|accurate|correct))\b"
    r"|\b(?:home|street|mailing|postal|residential|permanent|the) address\b|\bwhat is your (?:current )?address\b"
    r"|\bnot (?:be )?us(?:e|ing) (?:any )?(?:ai|chatgpt|generative)\b|\brecord(?:ed|ing)?\b.{0,40}\binterviews?\b"
    r"|\binterviews?\b.{0,40}\brecord(?:ed|ing)?\b|\b(?:ai|a\.i\.|artificial intelligence|chatgpt|claude|copilot|generative|llms?)\b.{0,120}\b(?:polic\w+|guidelines?|rules?|assist\w*|interview\w*|(?:this|your|our|the|these) (?:application|hiring|recruiting|form|answers?|responses?|resume|cover letter)|(?:write|writing|complet\w+|answer\w*) (?:this|these|it))\b"
    r"|\b(?:polic\w+|guidelines?|rules?|interview\w*|assisted|(?:this|your|our|the|these) (?:application|form|answers?|responses?|resume|cover letter))\b.{0,120}\b(?:ai|artificial intelligence|chatgpt|generative|llms?)\b"
)
"""Legal and personal questions."""
NOT_NOW = r"\b(?:ever|previous(?:ly)?|past|last|prior|recent(?:ly)?|former(?:ly)?|(?:has|did|was|were) |have you|do you (?:have|hold|possess)|held|(?:current|present) (?:base |annual )?(?:salary|pay|compensation|job|role|position|employer|company)|employ(?:ed|ee)s?|with any(?:one)?|sanction\w*|expir\w*|documents?|prove|prevent\w*|spouse|world|countries|if your)\b"
"""About the past, someone else, or a paper: no fact answers it."""
US = r"^(?:u\.?s\.?a?\.?|united states|america|alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new (?:hampshire|jersey|mexico|york)|north (?:carolina|dakota)|ohio|oklahoma|oregon|pennsylvania|rhode island|south (?:carolina|dakota)|tennessee|texas|utah|vermont|virginia|washington|west virginia|wisconsin|wyoming|puerto rico|atlanta|austin|baltimore|boston|boulder|charlotte|chicago|cincinnati|cleveland|columbus|dallas|denver|detroit|houston|indianapolis|kansas city|las vegas|los angeles|mesa|miami|milwaukee|minneapolis|nashville|new orleans|nyc|oakland|orlando|philadelphia|phoenix|pittsburgh|raleigh|sacramento|salt lake city|san (?:antonio|diego|francisco|jose|mateo)|scottsdale|seattle|silicon valley|tampa|tempe|tucson|bay area)\b"
NOT_A_PLACE = r"^(?:the|a|an|our|your|this|work|relocate|travel|start|begin|be|do|full|part|january|february|march|april|may|june|july|august|september|october|november|december|and|or|q[1-4])\b"
OPEN_ENDED = r"^(?:why|how would|how do you|how did|describe|explain|tell (?:us|me) (?:about|why|how)|walk (?:us|me)|in \d+ words|give an example|what (?:excites|interests|motivates|draws|attracts|makes))\b"
"""Asks for your own words, whatever it's about."""
CAN = r"\b(?:willing|able|ability|open|comfortable|available|prepared|ready|eligible|(?:can|could|would|will) you|who can)\b"


def _can(what: str) -> str:
    return CAN + "[^?]*" + what


TOPICS: dict[str, tuple[list[str], str | None]] = {
    "work_authorization": (
        [
            r"\b(?:authori[sz]ed|eligible|permitted|allowed|right|legally able) to (?:legally |lawfully )?work(?: (?:in|within|for any)\b|,|$| (?:lawfully|legally|without)\b)",
            r"\bcan you (?:legally|lawfully) work\b",
            r"^(?:(?:what is )?your |current |u\.?s\.? )*(?:work authori[sz]ation|citizenship)(?: status)?$",
            r"\b(?:are you|must be) an? (?:u\.?s\.?|united states|american) citizen\b",
            r"\bpermanent resident\b",
        ],
        r"\b(?:nights?|weekends?|shifts?|overtime|second job|office|remote(?:ly)?|hybrid|on-?site|teams?|environment)\b",
    ),
    "sponsorship": (
        [
            r"\b(?:requir\w+|need\w*|without)\b[^?]*\bsponsor(?:ship|ed)?\b",
            r"^(?:visa |immigration )?sponsorship(?: (?:required|needed|status))?$",
            r"\b(?:require|need) (?:an? )?(?:work |employment |h-?1b )?visa\b",
        ],
        r"\b(?:clearance|events?|licen[sc]e\w*|certif\w*|finra)\b",
    ),
    "relocation": (
        [
            _can(r"\brelocat(?:e|ing|ion)\b"),
        ],
        r"\b(?:assist\w*|help|packages?|expenses?|costs?|reimburse\w*|support|benefits?|without|need|require\w*|when)\b",
    ),
    "travel": (
        [
            _can(r"\btravel\b"),
            r"^travel\s*[:(]",
            r"\d\s*%[^?]*\btravel\b",
            r"\btravel (?:is )?(?:required|anticipated|expected)\b",
        ],
        r"\binternational(?:ly)?\b|\babroad\b|\boverseas\b|\bpassport\b|\bplans?\b|\blicen[sc]e\b|\btransport\w*|\b(?:the|our) office\b|\bdaily\b|\bcommut\w+|\b(?:limit|restrict)\w*|\btravel (?:agen\w+|industry|management|booking|compan\w+|reimburse\w*|expenses?)\b|\breimburse\w*",
    ),
    "location": (
        [
            r"^(?:your )?(?:current )?(?:location|city|residence|city(?:,| and| &|/) ?state)(?: \([\w ,/&]+\))?$",
            r"\bwhere (?:do|are) you (?:currently )?(?:live|living|located|based|resid\w+)\b",
            r"\b(?:do you (?:currently )?(?:live|reside)|are you (?:currently )?(?:located|based|living|residing)) (?:in|within|near)\b",
            r"\bwhat (?:city|state)[^?]*\b(?:do you (?:currently )?(?:live|reside)|are you (?:currently )?(?:located|based|living|residing))\b",
            r"\bwork remotely from (?:within|anywhere in|inside) (?:the )?(?:u\.?s\.?a?\b|united states)",
        ],
        r"\bairport\b|\bhow (?:long|many)\b",
    ),
    "airport": (
        [
            r"\b(?:live|reside|located|based|living)\b[^?]*\bairport\b",
        ],
        None,
    ),
    "public_trust": (
        [
            _can(r"\bpublic trust\b"),
        ],
        r"\b(?:active|level|completed|granted|determination|when)\b",
    ),
    "identity_check": (
        [
            _can(r"(?:\bbiometric|\bverify your identity\b|\bidentity verification\b)"),
        ],
        r"\b(?:systems?|time ?clocks?|software|login|products?|build\w*|implement\w*|develop\w*|design\w*|integrat\w*|test\w*)\b",
    ),
    "camera": (
        [
            _can(r"(?:\bon[- ]camera\b|\bcameras? on\b|\bvideo (?:interviews?|calls?)\b)"),
        ],
        r"\b(?:edit\w*|creat\w*|content|channel|produc\w*|build\w*|host\w*|social)\b",
    ),
    "start_date": (
        [
            r"^(?:what is )?(?:your )?(?:(?:desired|earliest|available|expected|possible|preferred|target|anticipated) )+(?:start(?:ing)? date|date to start)\b",
            r"^(?:what is )?your start date\b|^(?:date available|availability date)\b",
            r"\b(?:when|how soon) (?:can|could|would|will|are) you (?:be )?(?:able to |available to )?(?:start|begin|join)\b",
            r"\b(?:are you )?(?:available|able|ready) to (?:start|begin)(?: work)?(?: (?:immediately|right away|in|on|by|within)\b|$)",
            r"\bearliest (?:date |day )?(?:that )?you (?:can|could|would|will|are able to|want to|(?:would|'d) (?:like|want) to)(?: be able to)? (?:start|begin|join)\b",
            r"\bcan you (?:start|begin) (?:immediately|right away|in|on|by|within)\b",
            r"\bnotice period\b",
            r"\band (?:your )?(?:(?:earliest|available|desired|expected) )?start date$",
        ],
        r"\b(?:interview\w*|assessments?|exercises?|calls?|meetings?|tests?)\b|\b\d{1,2}(?::\d\d)? ?[ap]\.?m\b|\b(?:shifts?|school|degree|project)\b",
    ),
    "salary": (
        [
            r"\b(?:salary|pay|compensation)\b[^?]*\b(?:expectations?|requirements?)\b",
            r"\b(?:desired|expected|expect|target|expectations?|looking for)\b[^?]*\b(?:salary|pay|compensation)\b",
        ],
        r"\b(?:hour\w*|month\w*|daily|day|week\w*|now|chf|aud|nzd|sgd|hkd|jpy|sek|nok|dkk|pln|brl|mxn|euros?|pounds?|rupees?|negotiat\w+|equity|eur|gbp|cad|inr)\b|[€£₹]",
    ),
}
"""What each fact answers, and what rules it out. A question may need more than one."""
ABOUT_THE_US = ("work_authorization", "sponsorship", "relocation", "travel")

_MINE, _NOT_NOW, _US, _NOT_A_PLACE, _OPEN_ENDED = (re.compile(p, _FLAGS) for p in (MINE, NOT_NOW, US, NOT_A_PLACE, OPEN_ENDED))
_TOPICS = {k: ([re.compile(a, _FLAGS) for a in asks], re.compile(no, _FLAGS) if no else None) for k, (asks, no) in TOPICS.items()}
_PREFIX = re.compile(PREFIX, _FLAGS)
_PUBLIC_TRUST = re.compile(r"\bpublic trust\b", _FLAGS)
_BACKGROUND = re.compile(r"\bbackground (?:checks?|investigations?|screening)\b", _FLAGS)
_ELSEWHERE = re.compile(r"\b(?:any other|another|other than|outside)\b", _FLAGS)
_PLACE = re.compile(r"\b(?:[Ii]n|[Tt]o|[Ww]ithin|[Ff]rom|[Ff]or) (?:(?:[Tt]he|[Oo]ur|[Yy]our|an?) )?([A-Z][\w.'-]*(?: [A-Z][\w.'-]*)*)(,? [A-Z]{2}\b)?", re.ASCII)
_ABROAD = re.compile(r"\b(?:canada|mexico|united kingdom|u\.k\.|uk|e\.?u\.?|europe|india|ireland|germany)\b", _FLAGS)
_END = re.compile(r"[\s?.!:*]+\Z")


class Ask(NamedTuple):
    kind: str
    """mine | fact | resume | other (Kumal's to write, and the only kind that may be drafted)"""
    facts: tuple[str, ...] = ()


def question_text(question: str) -> str:
    """The question without "The job asks:", which its heading already says."""
    return _PREFIX.sub("", " ".join(question.split()))


def question_key(text: str) -> str:
    """The wording without case or end punctuation: the same question asked twice is one."""
    return _END.sub("", question_text(text).lower())


def is_mine(text: str) -> bool:
    # The background check in a public trust question is the thing the fact is about.
    return bool(_MINE.search(_BACKGROUND.sub("", text) if _PUBLIC_TRUST.search(text) else text))


def _names_elsewhere(text: str) -> bool:
    if _ELSEWHERE.search(text):
        return True
    if any(not _US.search(m[1]) and not _NOT_A_PLACE.search(m[1]) and not m[2] for m in _PLACE.finditer(text)):
        return True
    return bool(_ABROAD.search(text))


def ask_of(question: str, hint: str | None = None) -> Ask:
    """`hint`: what a form says under the question. It can only make the question Kumal's."""
    text = _END.sub("", question_text(question)[:QUESTION_MAX])
    if is_mine(text) or (hint and is_mine(hint)):
        return Ask("mine")
    if question_kind(text) == "resume":
        return Ask("resume")
    if _OPEN_ENDED.search(text) or _NOT_NOW.search(text):
        return Ask("other")
    elsewhere = _names_elsewhere(text)
    facts = tuple(
        k
        for k, (asks, no) in _TOPICS.items()
        if any(a.search(text) for a in asks) and not (no and no.search(text)) and not (elsewhere and k in ABOUT_THE_US)
    )
    return Ask("fact", facts) if facts else Ask("other")
