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
_NUM = r"(\d{1,2}|\b(?:" + "|".join(_NUMBER_WORDS) + r")\b)"
_YEARS = re.compile(
    r"(?<![\d.,$/-])\+?\s*" + _NUM + r"(?![.,]\d)\s*(?:\(\s*\d{1,2}\s*\)\s*)?\+?\s*"
    r"(?:(?:-|–|—|to|or)\s*\+?" + _NUM + r"\s*\+?\s*)?(?:(?:or more|or greater|plus)\s+)?(?P<unit>years?|yrs?|yoe)\b\s*\+?"
    r"(?:\s*(?:or (?:more|greater|longer)|minimum|plus)\b)?",
    re.IGNORECASE,
)
_LABEL_END = (
    r"(?=[ \t]*(?:$|[\n.,;|()]|(?-i:[A-Z])|(?:preferred|required|minimum|desired|or more|plus|of experience)\b))"
)
"""After a label's number only the end of the line, punctuation or the next label may follow, so
"Experience: 3+ customers", "Years of experience - 2 locations" and "3-5 days onsite" aren't read."""
_LABEL_NUMBER = (
    r"\+?[ \t]*(?P<n>" + _NUM + r")(?!\d)(?![.,]\d)[ \t]*\+?"
    r"(?:[ \t]*(?:-|–|to)[ \t]*" + _NUM + r"(?!\d)(?![.,]\d)[ \t]*\+?)?" + _LABEL_END
)
_YEARS_LABEL = re.compile(
    r"\b(?:(?P<pre>minimum|min\.?|required|preferred|desired|total)\s+)?"
    r"(?:(?:years?|yrs?)\s+(?:of\s+)?(?:\w+\s+){0,2}?(?:experience|exp\b\.?)|yoe|experience\s*\(\s*(?:years?|yrs?)\s*\))"
    r"(?:\s+(?P<post>required|preferred|needed|desired))?[ \t]*[:=–-][ \t]*" + _LABEL_NUMBER,
    re.IGNORECASE,
)
"""The number after the words: "Years of Experience: 5+", "YOE: 4+", "Experience (years): 3-5",
"Minimum Years of Work Experience: 7". When "years" follows the number too ("Years of experience:
5+ years"), _YEARS reads it instead."""
_EXPERIENCE_COUNT = re.compile(
    r"(?<!customer )(?<!user )(?<!guest )(?<!patient )(?<!employee )(?<!client )(?<!member )(?<!candidate )"
    r"(?<!student )(?<!shopping )(?<!dining )\b(?:experience|exp|yoe)[ \t]*[:=]?[ \t]*"
    r"(?=\+?[ \t]*\w+[ \t]*(?:\+|(?:-|–|to)[ \t]*\w))" + _LABEL_NUMBER,
    re.IGNORECASE,
)
"""A bare "Experience: 5+", "Exp: 3-5", "YOE 5+": only with a plus or a range (the lookahead), and
"Customer / User / Patient ... Experience" labels aren't about years."""
_TEAM_YEARS = re.compile(r"\b(?:average|averaging|team|our|combined|collective|together)\b", re.IGNORECASE)
_ASK_AFTER = re.compile(
    r"^[\s,:)–-]*(?:of\b|in\b|as\b|with\b|on\b|at\b|across\b|working|experience|exp\b|background|professional|"
    r"industry|relevant|related|hands[- ]on|direct|progressive|recent|post|required|preferred|minimum|"
    r"(?:building|developing|designing|operating|managing|leading|delivering|shipping|supporting|implementing|"
    r"administering|training|deploying|taking|writing|coding|programming|engineering|maintaining|creating|"
    r"running|using|owning|architecting|testing|analyzing|doing|selling|consulting|handling|performing|"
    r"providing|configuring|troubleshooting|automating|integrating|modeling|teaching|serving)\b|\(|[-–]\s*\w)",
    re.IGNORECASE,
)
"""What follows "N years" when it is an ask: "of experience", "in software", "building ...", "required".
Only work verbs count after it, so "5 years running." or "5 years ago" don't."""
_ASK_BEFORE = re.compile(
    r"\b(?:experience|exp|yoe|minimum|min|at least|requires?|required|preferred|must have|you have|have|having|"
    r"possess|bring|with|qualifications?|requirements?|ideally|plus)\b[^.;\n•]{0,25}$",
    re.IGNORECASE,
)
"""What comes just before an ask that names no work after it: "Experience: 3-5 years", "Minimum 3 years"."""
_DEGREE_AND = re.compile(r"\b(?:degree|diploma|bachelor'?s|master'?s|ph\.?d|ba|bs|ms)\b[^.;\n•]{0,30}\band\s*$", re.IGNORECASE)
"""A degree route: "Bachelor's degree and 3+ years, or Master's and 1+ year"."""
_NOT_BEFORE = re.compile(
    r"\b(?:within|after|every|up to|for more than|over the|in the|next|past|last|first|coming|vests? over|"
    r"over a)\s*$",
    re.IGNORECASE,
)
"""Right before the number: a time limit, a period or a benefit ("within 2 years", "after 5 years",
"the next 3 years", "vest over 4 years"), not an ask."""
_NOT_AFTER = re.compile(
    r"^[\s)+]*(?:ago|old|of age|running(?=\s*[.,;!)]|\s*$)|in a row|straight|of service|of employment|"
    r"(?:with|at) (?:the|our) company|in business(?=\s*[.,;!]|\s+for\b|\s*$)|warranty|of runway|cliff|of (?:company )?history|"
    r"(?:\w+\s+){0,2}(?:degree|program|college|university)\b)",
    re.IGNORECASE,
)
"""Right after the number: age, tenure, a streak or a degree's length, not an ask."""
_NOT_AN_ASK = re.compile(
    r"\b(?:founded|been in business|in business for|our (?:company|team|founders?|history)|we have been|we've|"
    r"count for|anniversary|residing|lived|long[- ]term|sabbatical|vest\w*|pto|paid time off|401\(?k|"
    r"parental leave|tuition|eligible|eligibility)",
    re.IGNORECASE,
)
"""Near the number (25 characters before to 20 after): company history and benefits, not an ask."""
_IN_LIEU = re.compile(r"\b(?:in lieu of|instead of a degree|without a degree|no degree)\b", re.IGNORECASE)
"""The years that stand in for a degree: Kumal has one, so they don't apply."""
_PREFERRED = re.compile(
    r"\b(preferred|preferably|a (?:big |huge |strong |definite )?plus|nice[- ]to[- ]have|ideally|ideal(?: candidate)?|"
    r"bonus|desired|desirable)\b",
    re.IGNORECASE,
)
_INLINE_HEADING = re.compile(
    r"\b(required|minimum|basic|preferred|desired|nice[- ]to[- ]have|bonus)\s*(?:skills|qualifications|experience|requirements)?\s*:",
    re.IGNORECASE,
)
"""A heading inside one long line ("REQUIRED SKILLS: ... PREFERRED SKILLS: ...")."""
_REQUIRED = re.compile(r"\b(required|requirements?|minimum|basic qualifications|must|you have|what you need)\b", re.IGNORECASE)
FIVE_PLUS = 5
_MAX_SENSIBLE_YEARS = 30


@dataclass(frozen=True)
class YearsAsk:
    years: int
    """A range counts by its low end ("3-5 years" is 3)."""
    sentence: str
    preferred: bool
    """Asked as a nice-to-have ("5+ years preferred", or under a "Preferred qualifications" heading)."""


def _num(token: str) -> int:
    token = token.lower()
    return _NUMBER_WORDS[token] if token in _NUMBER_WORDS else int(token)


def years_asks(description: str) -> list[YearsAsk]:
    """Every "N years" in the description that asks for experience, in order."""
    if not description:
        return []
    out: list[tuple[int, YearsAsk]] = []
    matches = _year_matches(description)
    for m in matches:
        low = _num(m.group(1))
        if low > _MAX_SENSIBLE_YEARS:
            continue
        start, end = _clause(description, m.start(), m.end())
        before, after = description[start : m.start()], description[m.end() : end]
        near = description[max(start, m.start() - 25) : min(end, m.end() + 20)]
        if (
            _NOT_BEFORE.search(before[-25:])
            or _NOT_AFTER.match(after)
            or _NOT_AN_ASK.search(near)
            or _stands_in_for_a_degree(description, start, m.start(), m.end(), end)
            or re.search(r"\bdegree\s*\(\s*$", before)  # "Bachelor's degree (4 years)"
            or (m.group("unit").lower() == "yoe" and _TEAM_YEARS.search(before[-40:] + " " + after[:20]))
        ):
            continue
        asks = (
            m.group("unit").lower() == "yoe"  # "3–5 YOE" is years of experience by definition
            or _ASK_AFTER.match(after)
            or _ASK_BEFORE.search(before)
            or _DEGREE_AND.search(before)
            or re.search(r"\bexperience\b", after, re.I)
            or not before.strip(" \t-*–•")  # the line starts with it: "- 5+ years SQL", "6–9 years"
            or (before.rstrip().endswith("(") and after.lstrip().startswith(")"))  # "SCRUM (3 years+)"
        )
        if not asks:
            continue
        sentence = _sentence_around(description, m.start(), m.end())
        out.append((m.start(), YearsAsk(low, sentence, _is_preferred(description, m.start(), m.end(), start, end))))
    out += _label_asks(description, [m.span() for m in matches])
    return [ask for _, ask in sorted(out, key=lambda pa: pa[0])]


def _label_asks(text: str, taken: list[tuple[int, int]]) -> list[tuple[int, YearsAsk]]:
    """Asks written label first ("Years of Experience: 5+", "YOE: 4+", "Experience: 3-5"). A match
    overlapping one already read (by _YEARS, or the other label pattern) is skipped."""
    out = []
    taken = list(taken)
    for a_start, a_end in _label_words(text):  # only near "experience" / "YOE", as _year_matches does
        after = text[a_end : a_end + 25]
        if not any(c in after for c in ":=-–") and not re.match(r"\s*\+?\d", after):
            continue  # every label form has a separator, or ("YOE 5+") the number, just after the word
        lo, hi = max(0, a_start - 50), a_end + 45
        for pattern in (_YEARS_LABEL, _EXPERIENCE_COUNT):
            m = next((m for m in pattern.finditer(text, lo, hi) if m.start() <= a_start < m.end()), None)
            if m is None or any(m.start() < e and s < m.end() for s, e in taken):
                continue
            taken.append(m.span())
            years = _num(m.group("n"))
            start, end = _clause(text, m.start(), m.end())
            if years > _MAX_SENSIBLE_YEARS or _stands_in_for_a_degree(text, start, m.start(), m.end(), end):
                continue
            # The label's own word decides ("Preferred Years of Experience", "... required: 3"); "Total" and
            # "Minimum" don't say, so the heading above does.
            said = [w.lower() for w in (m.groupdict().get("pre"), m.groupdict().get("post")) if w]
            if said and said[-1] in ("preferred", "desired"):
                preferred = True
            elif said and said[-1] in ("required", "needed"):
                preferred = False
            elif re.match(r"[ \t]*(?:\((?i:preferred|desired)|preferred|desired|a plus)\b", text[m.end() :]):
                preferred = True  # "Years of experience: 3-5 (preferred)"
            else:
                # Not the text after it: on one line that is the next label ("... : 7 Preferred Years ...").
                preferred = _is_preferred(text, m.start(), m.end(), start, m.end())
            out.append((m.start(), YearsAsk(years, _sentence_around(text, m.start(), m.end()), preferred)))
    return out


def _label_words(text: str) -> list[tuple[int, int]]:
    """Where "experience" and "yoe" appear (plain str.find on the lowercased text: far faster than a
    regex over every description)."""
    low = text.lower()
    spans = []
    for word in ("experience", "yoe", "exp"):
        i = low.find(word)
        while i != -1:
            j = i + len(word)
            whole = not low[i - 1 : i].isalpha() and not low[j : j + 1].isalpha()  # not "employee", "expert"
            if word == "experience" or whole:
                spans.append((i, j))
            i = low.find(word, i + 1)
    return sorted(spans)


def _stands_in_for_a_degree(text: str, clause_start: int, pos: int, end: int, clause_end: int) -> bool:
    """Years that replace a degree, in the same phrase as an "in lieu of":
    - after it: "In lieu of a degree, ... experience totaling seven (7) years", unless a new phrase
      starts in between (a ")", an "and", or a fresh "at least" / "minimum" / "required");
    - or just before it: "4 years of experience in lieu of a degree"."""
    if re.match(r"[^.;\n()]{0,40}?\bin lieu of\b", text[end:clause_end], re.IGNORECASE):
        return True
    window = text[max(clause_start, pos - 160) : pos]
    lieu = None
    for lieu in _IN_LIEU.finditer(window):
        pass
    if lieu is None:
        return False
    between = window[lieu.end() :]
    return not re.search(r"\)|\band\b(?!/)|\b(?:minimum|at least|required)\b", between, re.IGNORECASE)


_YEAR_WORD = re.compile(r"(?:years?|yrs?|yoe)\b", re.IGNORECASE)


def _year_matches(text: str) -> list[re.Match[str]]:
    """_YEARS matches, tried only around each "year" word (the full pattern is slow to try at
    every character of a long description)."""
    out: list[re.Match[str]] = []
    for anchor in _YEAR_WORD.finditer(text):
        if out and anchor.start() < out[-1].end():
            continue  # already inside the last match ("3 years to 5 years" style)
        m = next((m for m in _YEARS.finditer(text, max(0, anchor.start() - 45), anchor.end() + 40)
                  if m.start() <= anchor.start() < m.end()), None)  # fmt: skip
        if m is not None:
            out.append(m)
    return out


def _clause(text: str, start: int, end: int) -> tuple[int, int]:
    left = max(text.rfind(c, 0, start) for c in ".;\n•") + 1
    rights = [i for i in (text.find(c, end) for c in ".;\n•") if i != -1]
    return left, min(rights) if rights else len(text)


def _is_preferred(text: str, start: int, end: int, clause_start: int, clause_end: int) -> bool:
    """Preferred when said right at the ask, else when the nearest heading above says so.

    - Right at the ask: just before it ("Ideally 5+ years", "Preferred: 5+ years") or after it up
      to the next comma or "and"/"with" ("5+ years of experience preferred"), so "5+ years of SQL
      required, Tableau preferred" stays required.
    - Heading: an inline one in the same line ("PREFERRED SKILLS: ..."), the closest wins; else the
      nearest heading-like line above (within ~600 characters): preferred only if it says so; a
      neutral heading ("Qualifications") or one naming both ("Required and Preferred") is required.
    """
    tail = re.split(r",|;|\band\b|\bwith\b|\bbut\b", text[end:clause_end], maxsplit=1)[0][:80]
    if (next_heading := _INLINE_HEADING.search(tail)) is not None:
        tail = tail[: next_heading.start()]  # "6-8 years ... Nice to Have: X" — that heading starts the next list
    head = text[max(clause_start, start - 30) : start]
    if _PREFERRED.search(tail) or _PREFERRED.search(head):
        return True
    line_start = text.rfind("\n", 0, start) + 1
    inline = None
    for inline in _INLINE_HEADING.finditer(text, max(line_start, start - 2000), start):
        pass
    if inline is not None:
        return bool(_PREFERRED.search(inline.group(1)) or re.match(r"(?i)nice|bonus", inline.group(1)))
    above = text[max(0, start - 600) : line_start]
    if start > 600:
        above = above[above.find("\n") + 1 :]  # whole lines only
    for line in reversed(above.splitlines()):
        line = line.strip()
        if not _looks_like_heading(line):
            continue
        # The nearest heading decides; a neutral one ("Qualifications", "What You Bring") means required.
        return bool(_PREFERRED.search(line)) and not _REQUIRED.search(line)
    return False


def _looks_like_heading(line: str) -> bool:
    """A short line that isn't a bullet and either ends with ":" or has at most five words."""
    if not line or len(line) > 60 or line[0] in "-*•·–" or re.match(r"\d+[.)]\s", line):
        return False
    return line.endswith(":") or len(line.split()) <= 5


def years_asked(description: str) -> tuple[int, str] | None:
    """The most years of experience the description asks for (required or preferred), and the
    sentence that asks. None if it asks for no number of years."""
    asks = years_asks(description)
    if not asks:
        return None
    best = max(asks, key=lambda a: a.years)  # first of the highest
    return best.years, best.sentence


def years_flag(description: str) -> str | None:
    """The sentence asking for the most years, if that's FIVE_PLUS or more. A range counts by its
    low end, so "3-5 years" is not flagged and "5-7 years" is."""
    asked = years_asked(description)
    if asked is None or asked[0] < FIVE_PLUS:
        return None
    return asked[1]


def _sentence_around(text: str, start: int, end: int, limit: int = 180) -> str:
    left = max(text.rfind(".", 0, start), text.rfind("\n", 0, start), text.rfind("•", 0, start)) + 1
    right_candidates = [i for i in (text.find(".", end), text.find("\n", end)) if i != -1]
    right = min(right_candidates) if right_candidates else len(text)
    sentence = re.sub(r"\s+", " ", text[left:right]).strip(" •-–—*:;,")
    if len(sentence) > limit:  # a run-on: keep the words around the match instead
        a, b = text.rfind(" ", 0, max(0, start - 60)) + 1, text.find(" ", end + 100)
        sentence = re.sub(r"\s+", " ", text[a : b if b != -1 else len(text)]).strip(" •-–—*:;,")
        sentence = ("… " if a > left else "") + sentence + (" …" if b != -1 and b < right else "")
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
