"""Targeting filters (SPEC.md "Who it's for / targeting"). Pure functions; db.py applies them.

A job that fails is kept in the database with `excluded_reason` set (never deleted), so changing a
rule here and re-running brings it back. Every rule works from the title, employment type,
locations, remote flag and description.

1. Role family (from the title): one of the tech families in models.ROLE_FAMILIES, or none.
   Embedded and firmware roles are excluded. The first family that matches wins, in this order:
   QA & testing, Security, AI & ML, Data, DevOps & cloud, Mobile, full-stack (Software), Web,
   Product & platform, Solutions & support, IT & systems, Software. The title's head (before the
   first comma, dash, bracket or |) is read first, so "Software Engineer, Security" is Software;
   only if the head names no family is the whole title read ("Engineer - Machine Learning").
   Ambiguous titles ("Systems Engineer", "Product Engineer", "Sales Engineer") don't count when
   the title reads as hardware or non-software ("Mechanical Systems Engineer") and says nothing
   that makes it software ("Sales Engineer - Solar Software" still counts).
2. Level: titles with Senior, Sr., Staff, Principal, Lead, Manager, Supervisor, Director, Head of,
   VP or Architect are excluded, and so are levels III and up ("Engineer III", "Technician 4",
   "Tier 3 Support"). Company levels like "L3" are not read (Google's L3 is entry level).
3. Full-time only: contract, part-time, internship and temporary are excluded. When the source
   gives no type ("unknown"), a title naming one of those excludes it.
4. Location: a Phoenix-metro city, Tucson or Prescott in Arizona; or remote and not tied to a
   country outside the US.
5. 5+ years: not excluded. The sentence asking for it is stored as a flag.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from .models import RoleFamily

# ---------------- Role family ----------------

_EXCLUDED_TECH = re.compile(r"\b(embedded|firmware)\b")

_NON_SOFTWARE = re.compile(
    r"\b(mechanical|electrical|electronics?|avionics|missiles?|weapons?|propulsion|aerospace|spacecraft|space|"
    r"satellite|flight|radar|payload|mission|defense|autonomy|autonomous|adas|driving|perception|"
    r"manufacturing|semiconductor|wafer|fab|injection molding|molding|plastics|hardware|rf|wireless|analog|"
    r"optical|thermal|hvac|railcar|rail|automotive|vehicle|battery|bess|energy storage|solar|power|lean|"
    r"industrial|chemical|civil|structural|interior trim|design release|motion safety|packaging|equipment|"
    r"plc|controls|fire protection|building|water|facilities|maintenance|plant|logistics|broadband|cable|"
    r"physical|loss prevention|asset protection|payroll|benefits|hr|human resources|tax|accounting)\b"
)
"""Words that make an ambiguous title ("Systems Engineer", "Product Engineer", "Sales Engineer",
"Support Engineer", "Security Analyst") a hardware, factory or non-software job."""
_SOFTWARE_CONTEXT = re.compile(
    r"\b(software|saas|cloud|devops|it|sdet|qa|web|app|apps|application|applications|data|analytics|api|"
    r"cyber|cybersecurity|information|network security|platform software|code|coding)\b"
)
"""Words that settle an ambiguous title as software, whatever else it says ("Sales Engineer - Solar
Software", "Technical Support Engineer, Controls Software")."""

_ROLE = r"(?:engineer|developer|programmer)"
_AI = r"(?:machine learning|ml|artificial intelligence|ai|generative ai|genai|gen ai|deep learning|nlp|llm|computer vision)"
_AI_ROLE = r"(?:engineer|developer|scientist|researcher)"

# (family, pattern, ambiguous). An ambiguous pattern also names non-software jobs, so it doesn't
# count when the title has a _NON_SOFTWARE word and no _SOFTWARE_CONTEXT word.
_FAMILY_RULES: tuple[tuple[RoleFamily, re.Pattern[str], bool], ...] = (
    ("qa", re.compile(
        r"\b(qa (?:engineer|analyst|tester|automation|specialist|developer)|software quality assurance|"
        r"quality assurance (?:engineer|analyst|tester)|sdet|in test|"
        r"(?:software|qa|automation|automated|api|mobile|web|game) test engineer|test automation|"
        r"automation tester|software tester|qa tester|manual tester|software quality (?:engineer|analyst)|"
        r"test analyst|qe engineer)\b"
    ), False),
    ("qa", re.compile(r"\b(performance (?:test )?engineer)\b"), True),
    ("security", re.compile(
        r"\b((?:cyber ?|information |info |it |application |app |cloud |network |product |offensive |"
        r"detection |platform )security (?:engineer|analyst|developer)|(?:cyber ?|information |it |network )security specialist|"
        r"soc (?:analyst|engineer|specialist)|security (?:analyst|specialist) soc|"
        r"security operations (?:center )?(?:analyst|engineer)|secops (?:engineer|analyst)|"
        r"cybersecurity (?:engineer|analyst|specialist)|cyber (?:analyst|engineer)|cyber defense|"
        r"detection (?:and )?response engineer|threat (?:research|detection|hunting) (?:engineer|analyst)|"
        r"penetration tester|pen tester|incident response (?:analyst|engineer)|threat (?:intelligence )?analyst|"
        r"vulnerability (?:analyst|engineer)|iam (?:engineer|analyst)|identity (?:and access )?(?:engineer|analyst))\b"
    ), False),
    ("security", re.compile(r"\b(security (?:engineer|analyst))\b"), True),
    ("ai_ml", re.compile(
        r"\b(" + _AI + r"(?: [a-z0-9+]+){0,2} " + _AI_ROLE + r"|" + _AI_ROLE + r" " + _AI + r"|"
        r"ml ops|mlops|rag engineer|prompt engineer|applied scientist)\b"
    ), False),
    ("ai_ml", re.compile(r"\b(research engineer)\b"), True),
    ("data", re.compile(
        r"\b(data (?:analyst|engineer|scientist|analytics engineer)|data science(?: [a-z]+)? (?:engineer|analyst|scientist)|"
        r"analytics engineer|"
        r"data (?:platform|warehouse|quality|migration|ops|integration|pipeline|infrastructure) (?:engineer|developer)|"
        r"dataops|database (?:engineer|developer)|(?:sql|etl|tableau|looker|power bi) " + _ROLE + "|"
        r"business intelligence(?: [a-z]+)? (?:analyst|developer|engineer|specialist|consultant)|"
        r"bi (?:analyst|developer|engineer)|decision scientist|"
        r"(?<!financial )(?<!finance )(?<!sec )(?<!tax )(?<!regulatory )(?<!compliance )reporting analyst|"
        r"analytics analyst|product analyst)\b"
    ), False),
    ("devops_cloud", re.compile(
        r"\b(devops|devsecops|site reliability|sre|finops (?:engineer|analyst)|ci (?:cd )?engineer|"
        r"cloud (?:platform |infrastructure |operations |devops )?(?:engineer|developer|administrator)|"
        r"(?:aws|azure|gcp) (?:cloud )?(?:engineer|developer|administrator)|"
        r"(?:cloud |platform |it |site )infrastructure engineer|kubernetes (?:engineer|administrator)|"
        r"build and release engineer|platform reliability engineer|database reliability engineer)\b"
    ), False),
    ("devops_cloud", re.compile(
        r"\b((?:network )?infrastructure engineer|(?:software )?build engineer|(?:software )?release engineer)\b"
    ), True),
    ("mobile", re.compile(
        r"\b((?:ios|android|mobile|react native|flutter|swift|xamarin) "
        r"(?:application |app |software |platform )?" + _ROLE + r")\b"
    ), False),
    # Full-stack before Web, so "Full Stack React Developer" stays Software.
    ("software", re.compile(r"\b(full ?stack)\b"), False),
    ("web", re.compile(
        r"\b((?:front ?end|frontend)(?: [a-z0-9+]+){0,2} " + _ROLE + r"|(?:engineer|developer) (?:front ?end|frontend)|"
        r"web (?:application )?" + _ROLE + r"|ui " + _ROLE + r"|ux engineer|"
        r"(?:react|angular|vue|vue js|javascript|typescript|(?<!node )js|wordpress|shopify|drupal) " + _ROLE + r")\b"
    ), False),
    ("product_platform", re.compile(r"\b(product (?:software )?engineer|platform (?:software )?engineer)\b"), True),
    ("solutions_support", re.compile(
        r"\b(application support (?:analyst|specialist)|customer success engineer|"
        r"forward deployed (?:software )?engineer|technical account engineer|escalations? engineer|"
        r"(?:technical |customer |application |product |production |software )support engineer)\b"
    ), False),
    ("solutions_support", re.compile(
        r"\b((?:technical )?solutions? engineer|(?:pre ?)?sales engineer|presales engineer|"
        r"(?<!it )(?<!desktop )(?<!it field )support engineer|implementation (?:engineer|specialist|consultant)|"
        r"integrations? engineer)\b"
    ), True),
    ("it_systems", re.compile(
        r"\b(it (?:site |field |onsite |desktop )?(?:support|specialist|analyst|technician|engineer|administrator|associate)|"
        r"it support (?:specialist|technician|analyst|engineer)|it systems|it operations (?:engineer|analyst)|"
        r"information technology (?:specialist|analyst|technician|support)|computer support (?:specialist|technician)|"
        r"(?:help ?desk|service desk) (?:technician|analyst|specialist|support|engineer|associate|agent)|it help ?desk|"
        r"desktop support|technical support (?:specialist|technician|analyst)|"
        r"(?:systems?|linux|windows|unix|m365|microsoft 365|network|server|database) administrator|sysadmin|dba|"
        r"network (?:engineer|analyst|specialist)|"
        r"(?:noc|network operations(?: center)?) (?:technician|engineer|analyst|specialist)|"
        r"systems analyst|data ?center (?:technician|networking technician)|computer technician)\b"
    ), False),
    ("it_systems", re.compile(r"\b((?<!software )systems? engineer|network technician)\b"), True),
    # A title that is only "Help Desk" / "Service Desk", maybe with a tier or level.
    ("it_systems", re.compile(r"^(?:it )?(?:help ?desk|helpdesk|service desk)(?: (?:tier|level))?(?: (?:i|ii|1|2))?$"), False),
    ("software", re.compile(
        r"\b("
        r"software (?:development |systems? )?(?:engineer|developer)|swe|api (?:engineer|developer)|"
        r"back ?end(?: [a-z0-9+]+){0,2} " + _ROLE + r"|(?:engineer|developer) back ?end|"
        r"python(?: [a-z0-9+]+)? " + _ROLE + "|"
        r"applications? developer|integration developer|programmer analyst|sde|sde i|sde ii|"
        r"(?:java|net|dotnet|c sharp|c\+\+|c|node|node js|nodejs|golang|go|ruby|rails|ruby on rails|php|"
        r"django|rust|scala|elixir|kotlin|salesforce|servicenow|game|dynamics|dynamics 365|crm|workday|appian|"
        r"sharepoint|power platform|power apps|mulesoft|sap|abap) " + _ROLE + "|"
        r"(?:ios|android|mobile) software engineer"
        r")\b"
    ), False),
    # Just "Developer" / "Programmer", maybe with a level word.
    ("software", re.compile(r"^(?:junior |jr |entry level |associate )?(?:developer|programmer)(?: (?:i|ii|1|2))?$"), False),
)


@dataclass(frozen=True)
class _Classified:
    family: RoleFamily | None
    non_software: bool = False
    """True when an ambiguous family matched but the title reads as hardware / non-software."""
    embedded: bool = False


def _classify(title: str) -> _Classified:
    t = _plain(title)
    if not t:
        return _Classified(None)
    if _EXCLUDED_TECH.search(t):
        return _Classified(None, embedded=True)
    head = _plain(_TITLE_HEAD.split(title or "", maxsplit=1)[0])
    blocked = bool(_NON_SOFTWARE.search(t)) and not _SOFTWARE_CONTEXT.search(t)
    skipped = False
    for text in (head, t) if head != t else (t,):
        for family, rule, ambiguous in _FAMILY_RULES:
            if rule.search(text):
                if ambiguous and blocked:
                    skipped = True
                    continue
                return _Classified(family)
    return _Classified(None, non_software=skipped)


def role_family(title: str) -> RoleFamily | None:
    return _classify(title).family


# ---------------- Level ----------------

_TOO_SENIOR = re.compile(
    r"\b(senior|sr|snr|staff|principal|director|head of|vp|vice president|architect|tech lead|team lead|supervisor)\b"
)
_LEAD_OR_MANAGER = re.compile(r"\b(lead|manager|mgr)\b")
_LEAD_ALONE = re.compile(r"^(?:lead|manager|mgr)$")
_HIGH_LEVEL = re.compile(
    r"\b(?:engineer|developer|analyst|programmer|swe|sde|level|tier|administrator|admin|technician|tech|"
    r"specialist|scientist|tester|consultant|associate|support|sdet)\s+(?:iii|iv|v|vi|3|4|5|6)\b"
)
_TITLE_HEAD = re.compile(r"\s(?:[,|(\[]|[-–—]\s)|[,|(\[]")


def too_senior(title: str) -> str | None:
    """"Lead" and "Manager" count in the title's head (before the first comma, dash, bracket or |),
    or as a part on their own ("Software Engineer (Lead)"), so "Engineering Manager, Payments" is
    excluded but "Software Engineer, Ads Manager" and "Data Analyst - Lead Generation" (a team or
    product name) are not. "Tech lead", "team lead" and "supervisor" count anywhere."""
    t = _plain(title)
    parts = [_plain(p) for p in _TITLE_HEAD.split(title or "")]
    head = parts[0] if parts else ""
    m = _TOO_SENIOR.search(t) or _LEAD_OR_MANAGER.search(head) or _HIGH_LEVEL.search(t)
    if m:
        return m.group(0)
    # A later part that is only the level word ("Software Engineer (Lead)", "Data Analyst - Manager").
    alone = next((p for p in parts[1:] if _LEAD_ALONE.match(p)), None)
    return alone


# ---------------- Employment type ----------------

_NOT_FULL_TIME_TITLE = re.compile(
    r"\b(intern|internship|co op|coop|contract|contractor|contract to hire|part time|"
    r"temporary|temp|seasonal|apprentice|apprenticeship|freelance)\b"
)
_TYPE_LABELS = {
    "part_time": "part-time",
    "contract": "contract",
    "internship": "internship",
    "temporary": "temporary",
}


def not_full_time(employment_type: str, title: str) -> str | None:
    if employment_type in _TYPE_LABELS:
        return _TYPE_LABELS[employment_type]
    m = _NOT_FULL_TIME_TITLE.search(_plain(title))
    return m.group(0) if m else None


# ---------------- Location ----------------

AZ_PLACES = ("phoenix", "gilbert", "mesa", "tempe", "chandler", "scottsdale", "glendale", "peoria", "tucson", "prescott")
_AZ_PLACE = re.compile(r"\b(" + "|".join(AZ_PLACES) + r")\b")
_AZ_STATE = re.compile(r"\b(az|arizona)\b")
_REMOTE = re.compile(r"\b(remote|anywhere|work from home|wfh|distributed)\b")

_US_STATES = (
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND "
    "OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC"
).split()
_US = re.compile(r"\b(us|usa|u s|u s a|united states|united states of america|north america|amer)\b")
_US_STATE_NAMES = re.compile(
    r"\b(alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|hawaii|idaho|"
    r"illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|"
    r"mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|new york|"
    r"north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|"
    r"south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|wisconsin|wyoming)\b"
)
_REMOTE_DASH_STATE = re.compile(r"\b(?:" + "|".join(_US_STATES) + r")\s*$")
_US_STATE_ABBR = re.compile(r",\s*(" + "|".join(_US_STATES) + r")\b")
_NON_US = re.compile(
    r"\b("
    # regions
    r"latam|latin america|south america|central america|emea|apac|apj|europe|eu|asia|africa|middle east|oceania|nordics|dach|benelux|"
    # Americas
    r"canada|mexico|brazil|argentina|colombia|chile|peru|costa rica|uruguay|paraguay|bolivia|ecuador|"
    r"venezuela|guatemala|panama|dominican republic|puerto rico|jamaica|"
    r"toronto|vancouver|montreal|ottawa|calgary|ontario|british columbia|quebec|alberta|mississauga|"
    # Europe
    r"uk|united kingdom|great britain|england|scotland|wales|london|ireland|dublin|germany|berlin|munich|"
    r"france|paris|spain|madrid|barcelona|portugal|lisbon|netherlands|amsterdam|belgium|luxembourg|"
    r"poland|warsaw|krakow|romania|bulgaria|serbia|croatia|slovenia|slovakia|ukraine|moldova|belarus|"
    r"russia|estonia|latvia|lithuania|sweden|stockholm|denmark|copenhagen|norway|oslo|finland|helsinki|"
    r"iceland|switzerland|zurich|austria|vienna|italy|milan|rome|czech|czechia|prague|hungary|budapest|"
    r"greece|athens|turkey|istanbul|cyprus|malta|georgia tbilisi|armenia|"
    # Middle East & Africa
    r"israel|tel aviv|uae|dubai|abu dhabi|saudi|qatar|egypt|cairo|morocco|nigeria|lagos|kenya|nairobi|"
    r"ghana|south africa|cape town|johannesburg|"
    # Asia & Pacific
    r"india|bangalore|bengaluru|hyderabad|pune|chennai|delhi|mumbai|gurgaon|gurugram|noida|pakistan|"
    r"bangladesh|sri lanka|nepal|philippines|manila|vietnam|thailand|bangkok|malaysia|kuala lumpur|"
    r"indonesia|jakarta|singapore|japan|tokyo|osaka|nagoya|korea|seoul|china|shanghai|beijing|shenzhen|"
    r"hong kong|taiwan|taipei|australia|sydney|melbourne|brisbane|perth|new zealand|auckland"
    r")\b"
)


def outside_us(location: str) -> bool:
    """Names a place outside the US and no US place ("Remote - Canada", "Paris"; not "US or Canada")."""
    return bool(_NON_US.search(_plain(location))) and not _mentions_us(location)


_AZ_ONLY_PLACE = re.compile(r"\b(phoenix|scottsdale|tempe|chandler|gilbert|tucson|prescott)\b")
"""Metro names safe to read as Arizona without a state ("Chandler", "Scottsdale, Onsite"). Glendale,
Peoria and Mesa also exist elsewhere, so they need "AZ" / "Arizona"."""


def is_az_place(location: str) -> bool:
    t = _plain(location)
    if _AZ_PLACE.search(t) and _AZ_STATE.search(t):
        return True
    # A bare metro name, with no other state or country named.
    return bool(
        _AZ_ONLY_PLACE.search(t)
        and not _US_STATE_ABBR.search(location)
        and not _US_STATE_NAMES.search(t)
        and not _NON_US.search(t)
    )


def _mentions_us(location: str) -> bool:
    t = _plain(location)
    return bool(_US.search(t) or _US_STATE_NAMES.search(t) or _US_STATE_ABBR.search(location))


def _remote_only_in_another_state(location: str) -> bool:
    """"Remote - CA", "Remote - Must reside in Texas": names a US state other than Arizona and does
    not also say US-wide ("US-Remote, Chicago" and "Remote - New York, USA" still pass)."""
    t = _plain(location)
    if _US.search(t) or _AZ_STATE.search(t) or _AZ_PLACE.search(t):
        return False
    return bool(_US_STATE_NAMES.search(t) or _US_STATE_ABBR.search(location) or _REMOTE_DASH_STATE.search(location))


def location_problem(locations: Iterable[str], remote: bool) -> str | None:
    """None if the job is in the Phoenix metro / Tucson / Prescott, or remote within the US.
    Otherwise a short reason."""
    locs = [loc for loc in locations if loc and loc.strip()]
    if any(is_az_place(loc) for loc in locs):
        return None
    remote_locs = [loc for loc in locs if _REMOTE.search(_plain(loc))]
    if remote or remote_locs:
        # Judge the remote entries; if none says remote (the source's flag did), judge them all.
        judged = remote_locs or locs
        foreign = [loc for loc in judged if outside_us(loc)]
        if judged and len(foreign) == len(judged):
            return f"remote outside the US ({foreign[0]})"
        other_state = [loc for loc in judged if _remote_only_in_another_state(loc)]
        if remote_locs and len(other_state) == len(judged):
            return f"remote, but only in another state ({other_state[0]})"
        return None
    if not locs:
        return "no location given"
    return f"not in Phoenix metro or remote ({locs[0]})"


# ---------------- Years of experience ----------------

_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15,
}  # fmt: skip
_NUM = r"(\d{1,2}|" + "|".join(_NUMBER_WORDS) + r")"
_YEARS = re.compile(
    r"(?<![\d.,])" + _NUM + r"(?![.,]\d)\s*(?:\(\s*\d{1,2}\s*\)\s*)?\+?\s*"
    r"(?:(?:-|–|—|to|or)\s*" + _NUM + r"\s*\+?\s*)?(?:(?:or more|or greater|plus)\s+)?(?:years?|yrs?)\b"
    r"(?:\s+(?:in|of|working|developing|building|doing)\b|(?:[^.;\n]{0,80}?)\bexperience)",
    re.IGNORECASE,
)
_YEAR_WORD = re.compile(r"(?:years?|yrs?)\b", re.IGNORECASE)
_COMPANY_HISTORY = re.compile(r"\b(ago|past|last|founded|in business|our company|we have|we've)\b", re.IGNORECASE)
"""Words that make "N years … experience" about the company, not an ask ("Over the past 5 years …")."""
FIVE_PLUS = 5
_MAX_SENSIBLE_YEARS = 15


def _num(token: str) -> int:
    token = token.lower()
    return _NUMBER_WORDS[token] if token in _NUMBER_WORDS else int(token)


def years_flag(description: str) -> str | None:
    """The sentence asking for the most years, if that's FIVE_PLUS or more. A range counts by its
    low end, so "3-5 years" is not flagged and "5-7 years" is."""
    asked = years_asked(description)
    if asked is None or asked[0] < FIVE_PLUS:
        return None
    return asked[1]


def years_asked(description: str) -> tuple[int, str] | None:
    """The most years of experience the description asks for, and the sentence that asks. A range
    counts by its low end ("3-5 years" is 3). None if it asks for no number of years."""
    if not description:
        return None
    best: tuple[int, int, int] | None = None
    # The full pattern is slow to try at every character, so only try it just before each "year".
    for anchor in _YEAR_WORD.finditer(description):
        offset = max(0, anchor.start() - 40)
        m = next(
            (m for m in _YEARS.finditer(description, offset, anchor.end() + 90) if m.start() <= anchor.start() < m.end()),
            None,
        )
        if m is None or _COMPANY_HISTORY.search(description, max(0, m.start() - 25), m.end()):
            continue
        low = _num(m.group(1))
        if low > _MAX_SENSIBLE_YEARS:
            continue
        if best is None or low > best[0]:
            best = (low, m.start(), m.end())
    if best is None:
        return None
    return best[0], _sentence_around(description, best[1], best[2])


def _sentence_around(text: str, start: int, end: int, limit: int = 180) -> str:
    left = max(text.rfind(".", 0, start), text.rfind("\n", 0, start), text.rfind("•", 0, start)) + 1
    right_candidates = [i for i in (text.find(".", end), text.find("\n", end)) if i != -1]
    right = min(right_candidates) if right_candidates else len(text)
    sentence = re.sub(r"\s+", " ", text[left:right]).strip(" •-–—*:;,")
    if len(sentence) > limit:
        sentence = re.sub(r"\s+", " ", text[start:end]).strip()
    return sentence[:1].upper() + sentence[1:]


# ---------------- All together ----------------


@dataclass(frozen=True)
class FilterResult:
    role_family: RoleFamily | None
    excluded_reason: str | None
    flags: tuple[str, ...] = field(default=())


def evaluate(*, title: str, employment_type: str, locations: Iterable[str], remote: bool, description: str) -> FilterResult:
    classified = _classify(title)
    family = classified.family
    reason: str | None = None
    if family is None:
        reason = (
            "embedded or firmware role" if classified.embedded
            else "hardware or non-software role" if classified.non_software
            else "not a tech role we track"
        )
    elif (senior := too_senior(title)) is not None:
        reason = f"level: title says {senior!r}"
    elif (kind := not_full_time(employment_type, title)) is not None:
        reason = f"not full-time ({kind})"
    else:
        reason = location_problem(list(locations), remote)
    flag = years_flag(description)
    return FilterResult(role_family=family, excluded_reason=reason, flags=(flag,) if flag else ())


def _plain(text: str) -> str:
    """Lowercase, punctuation to spaces ("Sr." → "sr", "Full-Stack" → "full stack")."""
    t = (text or "").lower().replace("&", " and ")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9+]+", " ", t)).strip()
