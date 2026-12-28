"""Targeting filters (SPEC.md "Who it's for / targeting"). Pure functions; db.py applies them.

A job that fails is kept in the database with `excluded_reason` set (never deleted), so changing a
rule here and re-running brings it back. Every rule works from the title, employment type,
locations, remote flag and description.

1. Role family (from the title): one of the tech families in models.ROLE_FAMILIES, or none.
   The first family that matches wins, in this order: QA & testing, Security, AI & ML, Data,
   DevOps & cloud, Mobile, full-stack (Software), Web, Product & platform, Solutions & support,
   Networks, IT & systems, Software. A title these rules leave out goes to wider_roles.py, which
   has every other kind of tech job (hardware, business analysis, UX and the rest). The title's head (before the
   first comma, dash, bracket or |) is read first, so "Software Engineer, Security" is Software;
   only if the head names no family is the whole title read ("Engineer - Machine Learning").
   Ambiguous titles ("Systems Engineer", "Product Engineer", "Support Engineer") don't count when
   the title reads as hardware or non-software ("Mechanical Systems Engineer") and says nothing
   that makes it software ("Support Engineer - Solar Software" still counts).
   A vague title ("Test Engineer", "Support Specialist") is judged by its description instead
   (vague_roles.py), and stays out until there is one.
   Two kinds of title stay out whatever else they say: data collection testers, and sales engineers
   or solutions consultants for factory machines, lab diagnostics or animal health.
2. Level: titles with Senior, Sr., Staff, Principal, Lead, Manager, Supervisor, Director, Head of,
   VP or Architect are excluded, and so are levels III and up ("Engineer III", "Technician 4",
   "Tier 3 Support"). Company levels like "L3" are not read (Google's L3 is entry level).
3. Full-time only: contract, part-time, internship and temporary are excluded. When the source
   gives no type ("unknown"), a title naming one of those excludes it.
4. Location: a Phoenix-metro city, Tucson, Prescott, Casa Grande or Maricopa in Arizona; or remote
   within the US. Remote means a location entry says remote, or the source's remote flag is set and
   the description says remote too (any source, Indeed included). It must not be tied to another
   country or region ("EMEA", "AMER", "North America"); to states other than Arizona, in a location
   ("Remote - New York, USA") or in the title or description ("must reside in MA, NH ..."); or to an
   office outside the places that are on in the description ("This role is hybrid", "3 days a week
   in the office"), unless the description also offers a US-remote option ("or remotely within the United States").
   When no location says where ("Distributed", "Remote"), a place abroad in the title counts
   ("Partner Engineer, Spain").
5. 5+ years: not excluded. The sentence asking for it is stored as a flag.

6. Selling: a job that passes all of the above but whose title is a pure selling job ("Account
   Executive"; not "Sales Engineer") is hidden (is_sales_role). Checked last, so SALES_REASON marks exactly the
   jobs this rule alone keeps out; Settings counts and lists them.

Settings can narrow rules 4 and 5 (targeting.py): turn each of the four places or remote off, and
set the most years a job may *require* (preferred years never drop a job). The defaults are the
rules above, so nothing changes until a setting does.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field

from . import vague_roles, wider_roles
from .models import RoleFamily
from .targeting import DEFAULT as DEFAULT_TARGETING
from .targeting import PLACE_KEYS, PLACE_LABELS, Targeting

# ---------------- Role family ----------------

_EMBEDDED = re.compile(
    r"\b(embedded(?! (?:payments?|banking|finance|financial|analytics|insurance|lending|commerce|payroll|fintech|bi))|firmware)\b"
)
"""Software inside a device. Not "embedded payments" and the like, a feature inside another app."""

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

_DATA_COLLECTION_TESTER = re.compile(r"\bdata collection testers?\b")
"""Being recorded doing chores to train robots, part-time. Not testing software (Kumal, Dec 2026)."""
_SELLS = r"(?:pre ?)?sales (?:[a-z]+ )?(?:engineers?|consultants?|specialists?)|solutions? (?:[a-z]+ )?(?:consultants?|specialists?|advisors?)"
_SELLS_MACHINES = (
    re.compile(rf"\b(?:{_SELLS}|solutions? (?:[a-z]+ )?engineers?)\b"),
    re.compile(
        r"\b(?:machining|machine tools?|machine shop|cnc|metal ?working|metal ?cutting|cutting tools?|"
        r"(?:turning|milling|grinding) (?:machines?|centers?|systems?)|"
        r"(?:factory|industrial|production|manufacturing|packaging) (?:machines?|machinery))\b"
    ),
)
_SELLS_DIAGNOSTICS = (re.compile(rf"\b(?:{_SELLS})\b"), re.compile(r"\b(?:diagnostics?|animal health|veterinary|livestock)\b"))
"""Not "Solutions Engineer - Diagnostics", which can be software."""
_SELLS_SOFTWARE = re.compile(
    r"\b(?:software|saas|cloud|devops|it|web|apps?|data|analytics|api|cyber|cybersecurity|information|informatics|network|"
    r"observability|platform|digital|remote diagnostics|practice management|ai|ml|machine learning|cad|cam|erp|crm|"
    r"salesforce|sap|oracle|servicenow|workday|netsuite|dynamics)\b"
)


def _sells_equipment(t: str) -> bool:
    """A sales engineer or solutions consultant for factory machines, lab diagnostics or animal health
    ("Machining Systems Sales Engineer", "Diagnostics Solutions Consultant"), unless the title says it's
    software ("Sales Engineer - CNC Software"). Only the title decides (Kumal, Dec 2026)."""
    sells = any(role.search(t) and what.search(t) for role, what in (_SELLS_MACHINES, _SELLS_DIAGNOSTICS))
    return sells and not _SELLS_SOFTWARE.search(t)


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
    # Before IT & systems, which these titles were part of until Dec 2026.
    ("networks", re.compile(
        r"\b(network (?:administrator|engineer|analyst|specialist)|"
        r"(?:noc|network operations(?: center)?) (?:technician|engineer|analyst|specialist)|"
        r"data ?center (?:technician|networking technician))\b"
    ), False),
    ("networks", re.compile(r"\b(network technician)\b"), True),
    ("solutions_support", re.compile(r"\b(pre ?sales systems? engineer|systems? engineer pre ?sales)\b"), False),
    ("it_systems", re.compile(
        r"\b(it (?:site |field |onsite |desktop )?(?:support|specialist|analyst|technician|engineer|administrator|associate)|"
        r"it support (?:specialist|technician|analyst|engineer)|it systems|it operations (?:engineer|analyst)|"
        r"information technology (?:specialist|analyst|technician|support)|computer support (?:specialist|technician)|"
        r"(?:help ?desk|service desk) (?:technician|analyst|specialist|support|engineer|associate|agent)|it help ?desk|"
        r"desktop support|technical support (?:specialist|technician|analyst)|"
        r"(?:systems?|linux|windows|unix|m365|microsoft 365|server|database) administrator|sysadmin|dba|"
        r"systems analyst|computer technician)\b"
    ), False),
    ("it_systems", re.compile(r"\b((?<!software )systems? engineer)\b"), True),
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
    wider: bool = False
    """True when only wider_roles knows the title."""
    vague: bool = False
    """True when the title could be any trade's ("Test Engineer"): the description decides (vague_roles)."""


def _classify(title: str) -> _Classified:
    t = _plain(title)
    if not t:
        return _Classified(None)
    if _DATA_COLLECTION_TESTER.search(t) or _sells_equipment(t):
        return _Classified(None, non_software=True)
    head = _plain(_TITLE_HEAD.split(title or "", maxsplit=1)[0])
    if _EMBEDDED.search(t):  # hardware before Software: "Embedded Software Engineer"
        return _Classified(wider_roles.family(t, t), wider=True)
    blocked = bool(_NON_SOFTWARE.search(t)) and not _SOFTWARE_CONTEXT.search(t)
    skipped = False
    for text in (head, t) if head != t else (t,):
        for family, rule, ambiguous in _FAMILY_RULES:
            if rule.search(text):
                if ambiguous and blocked:
                    skipped = True
                    continue
                return _Classified(family)
    if (wider := wider_roles.family(t, head, ambiguous=skipped)) is not None:
        return _Classified(wider, wider=True)
    return _Classified(None, non_software=skipped, vague=vague_roles.is_vague(t, head))


def role_family(title: str) -> RoleFamily | None:
    """The role type the title alone shows."""
    return _classify(title).family


def is_vague(title: str) -> bool:
    """A title that could be any trade's ("Test Engineer"): its description decides (vague_roles)."""
    return _classify(title).vague


def may_be_tech(title: str) -> bool:
    """Whether the description is worth having: the title fits a role type, or is vague enough that
    the description decides. Storage and Workday ask this."""
    classified = _classify(title)
    return classified.family is not None or classified.vague


# ---------------- Sales roles ----------------

SALES_REASON = "sales role"
"""excluded_reason of a job only the sales rule hides. web/lib/data.ts counts and lists by it
(a test keeps the two the same)."""

_SELLING = re.compile(
    r"\b(?<!point of )(?<!pre )("
    r"sales (?:development|representatives?|reps?|executives?|associates?|agents?|specialists?|"
    r"consultants?|advisors?|managers?|directors?|leads?)|"
    r"account (?:executives?|managers?|directors?|representatives?)|business development|bdrs?|sdrs?"
    r")\b"
)
_SALES_ENGINEER = re.compile(r"\b(?:pre ?)?sales engineer(?:s|ing)?\b")
_OTHER_ROLE = re.compile(
    r"\b(?:engineers?|developers?(?! (?:tools?|platforms?|experience|relations|productivity))|programmers?|"
    r"scientists?|analysts?|administrators?|technicians?|testers?|specialists?|sdet|qa|software engineering)\b"
)
"""A role that isn't sales. Looked for in what's left of a title once its sales words are taken out."""


def is_sales_role(title: str) -> bool:
    """Whether the title is a pure selling job. The one place that decides it.

    Technical client-facing roles aren't (Kumal, Dec 2026): sales engineers, presales engineers and
    consultants stay. The title must name a selling role, and nothing else in it may name another
    kind of role: "Software Engineer, SDR Tools" says something else too, so it stays, but a sales
    engineer who is also the account manager is selling ("Account Manager / Sales Engineer").
    "Sales" on its own is never enough ("Data Scientist (Sales)", "Sales Data Analyst"). A title that
    opens with a tech role of its own stays too, whatever the word for it ("SWE, SDR Tools",
    "DevOps, Business Development")."""
    rest, found = _SELLING.subn(" | ", _plain(title))
    if not found or _OTHER_ROLE.search(_SALES_ENGINEER.sub(" | ", rest)):
        return False
    head = _plain(_TITLE_HEAD.split(title, maxsplit=1)[0])
    return not (rest.startswith(head) and not _SALES_ENGINEER.search(head) and role_family(head))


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
_HIGH_LEVEL_WIDER = re.compile(
    r"\b(?:representative|scrum master|designer|writer|product owner|operator|technologist|coordinator)\s+"
    r"(?:iii|iv|v|vi|[3-6])\b(?! (?:months?|weeks?|days?|years?|hours?|openings?|positions?)\b)"
)
"""The job words that came with wider_roles, read only on the titles it let in."""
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
    if m is None and (m := _HIGH_LEVEL_WIDER.search(t)):
        classified = _classify(title)
        if not (classified.wider or classified.vague):
            m = None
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


# ---------------- Negation ----------------

_NEGATED_BEFORE = re.compile(r"\b(?:no|not|non|without|never|nor|cannot|unable)\b|n't\b", re.IGNORECASE)
_NEGATED_AFTER = re.compile(
    r"^[\s:–—-]*(?:none|n/?a|not (?:required|needed|necessary)|is a plus|a plus|preferred|nice to have)\b", re.IGNORECASE
)


def said_match(
    pattern: re.Pattern[str], text: str, *, after: re.Pattern[str] | None = _NEGATED_AFTER
) -> re.Match[str] | None:
    """The first match of the pattern that isn't negated: not "No security clearance required",
    "not a contract role", "Clearance: None" or "... is a plus". `after=None` skips the check
    after the match (for "Remote preferred", which still means remote)."""
    for m in pattern.finditer(text or ""):
        if not negated(text, m, after=after):
            return m
    return None


def negated(text: str, m: re.Match[str], *, after: re.Pattern[str] | None = _NEGATED_AFTER) -> bool:
    """A negation just before the match, back to the start of its clause (a sentence, line, list
    item or tag; at most 40 characters), or, with `after`, just after it."""
    start = max([text.rfind(c, 0, m.start()) for c in ".\n;•|#"] + [m.start() - 40]) + 1
    if _NEGATED_BEFORE.search(text, start, m.start()):
        return True
    return after is not None and bool(after.search(text[m.end() : m.end() + 30]))


def said(pattern: re.Pattern[str], text: str, *, after: re.Pattern[str] | None = _NEGATED_AFTER) -> bool:
    return said_match(pattern, text, after=after) is not None


# ---------------- Location ----------------

_AZ_UNIQUE_PLACES = (
    "phoenix", "scottsdale", "tempe", "chandler", "gilbert", "queen creek", "tolleson",
    "tucson", "prescott", "casa grande",
)  # fmt: skip
"""Arizona cities safe to read without a state ("Chandler", "Scottsdale, Onsite")."""
_AZ_SHARED_PLACES = (
    "glendale", "peoria", "mesa", "goodyear", "avondale", "surprise", "buckeye", "paradise valley", "maricopa",
)  # fmt: skip
"""Arizona cities whose names are also places elsewhere, a company or a word (Glendale, CA; Peoria,
IL; Goodyear the company; Surprise; Buckeye Lake, OH and "the Buckeye State"; Paradise Valley, NV;
Maricopa, CA), so they count only with "AZ" / "Arizona"."""
AZ_PLACES = _AZ_UNIQUE_PLACES + _AZ_SHARED_PLACES
_NOT_FOLLOWED_BY = {"maricopa": r" (?:county|co)\b"}
"""What, after a city name (as a pattern, on the _plain text), makes it something else: "Maricopa
County" / "Maricopa Co" is the Phoenix metro's county, not the city of Maricopa."""


def _city_pattern(names: tuple[str, ...]) -> re.Pattern[str]:
    alts = (re.escape(n) + (f"(?!{_NOT_FOLLOWED_BY[n]})" if n in _NOT_FOLLOWED_BY else "") for n in names)
    return re.compile(r"\b(" + "|".join(alts) + r")\b")


_AZ_PLACE = _city_pattern(AZ_PLACES)
_AZ_STATE = re.compile(r"\b(az|arizona)\b")
_REMOTE = re.compile(r"\b(remote|anywhere|work from home|wfh|distributed)\b")

_US_STATES = (
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND "
    "OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC"
).split()
_US = re.compile(r"\b(us|usa|u s|u s a|united states|united states of america)\b")
_US_STATE_NAMES = re.compile(
    r"\b(alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|hawaii|idaho|"
    r"illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|"
    r"mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|new york|"
    r"north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|"
    r"south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|wisconsin|wyoming)\b"
)
_US_WIDE_REMOTE = re.compile(
    r"\b(?:US|USA|U\.S\.?|United States)\s*[-–(]\s*Remote\b|"
    r"\bRemote\s*(?:[-–(]|in(?: the)?)\s*(?:US|USA|U\.S\.?|United States)\b",
    re.IGNORECASE,
)
"""A US-wide remote marker inside an entry ("..., Chicago, US-Remote", "Seattle, WA, Remote-US"),
unlike a state with its country after it ("Remote - Massachusetts, USA", "Colorado, USA, Remote")."""
_REMOTE_DASH_STATE = re.compile(r"\b(?:" + "|".join(_US_STATES) + r")\s*$")
_US_STATE_ABBR = re.compile(r",\s*(" + "|".join(_US_STATES) + r")\b")
_NON_US = re.compile(
    r"\b("
    # regions
    r"latam|latin america|south america|central america|emea|apac|apj|anz|europe|european union|eu|asia|africa|middle east|oceania|nordics|dach|benelux|"
    # regions that include the US but aren't the US: not enough on their own (Kumal, Dec 2026).
    # "Global" / "Worldwide" are deliberately not here: global remote counts as US remote (Kumal, Dec 2026).
    r"americas|north america|namer|amer|"
    # Americas
    r"canada|mexico|brazil|argentina|colombia|chile|peru|costa rica|uruguay|paraguay|bolivia|ecuador|"
    r"venezuela|guatemala|honduras|el salvador|nicaragua|panama|dominican republic|puerto rico|jamaica|"
    r"toronto|vancouver|montreal|ottawa|calgary|ontario|british columbia|quebec|alberta|mississauga|"
    # Europe
    r"uk|united kingdom|great britain|england|scotland|wales|london|ireland|dublin|germany|berlin|munich|"
    r"france|paris|spain|madrid|barcelona|portugal|lisbon|netherlands|amsterdam|belgium|luxembourg|"
    r"poland|warsaw|krakow|romania|bulgaria|serbia|croatia|slovenia|slovakia|ukraine|moldova|belarus|"
    r"russia|estonia|latvia|lithuania|sweden|stockholm|denmark|copenhagen|norway|oslo|finland|helsinki|"
    r"iceland|switzerland|zurich|austria|vienna|italy|milan|rome|czech|czechia|prague|hungary|budapest|"
    r"kazakhstan|uzbekistan|azerbaijan|albania|bosnia|kosovo|montenegro|edinburgh|glasgow|hamburg|frankfurt|"
    r"greece|athens|turkey|istanbul|cyprus|malta|georgia tbilisi|armenia|"
    # Middle East & Africa
    r"israel|tel aviv|uae|united arab emirates|u k|hanoi|beirut|karachi|dhaka|sao paulo|bogota|medellin|turkiye|kyiv|belgrade|zagreb|riyadh|doha|buenos aires|winnipeg|nova scotia|scandinavia|mena|asean|kuwait|bahrain|tunisia|algeria|ethiopia|uganda|rwanda|dubai|abu dhabi|saudi|ksa|qatar|egypt|cairo|morocco|nigeria|lagos|kenya|nairobi|"
    r"ghana|south africa|cape town|johannesburg|"
    # Asia & Pacific
    r"india|bangalore|bengaluru|hyderabad|pune|chennai|delhi|mumbai|gurgaon|gurugram|noida|pakistan|"
    r"bangladesh|sri lanka|nepal|philippines|manila|vietnam|thailand|bangkok|malaysia|kuala lumpur|"
    r"indonesia|jakarta|singapore|japan|tokyo|osaka|nagoya|korea|seoul|china|shanghai|beijing|shenzhen|"
    r"hong kong|taiwan|taipei|australia|sydney|melbourne|brisbane|perth|new zealand|auckland"
    r")\b"
)


_CANADA_CODE = re.compile(r"[-–,]\s*CAN\s*$")
"""Canada's three-letter code at the end of an entry ("Remote - CAN")."""


def outside_us(location: str) -> bool:
    """Names a place outside the US and no US place ("Remote - Canada", "Paris"; not "US or Canada")."""
    return bool(_NON_US.search(_plain(location)) or _CANADA_CODE.search(location)) and not _mentions_us(location)


_TITLE_WITH_US = re.compile(
    r"\b(?:new england|(?<!latin )(?<!south )(?<!central )americas|north america|namer|amer|"
    r"(?:global|worldwide) (?:or |and )?(?:emea|apac|europe))\b"
)
"""In a title these include the US or are part of it: "Solutions Engineer, North America / EMEA"."""
_TITLE_ABOUT_ABROAD = re.compile(
    r"\b(?:china lake|turkey hill)\b|\bcoverage \w+|"
    r"\b[\w]+ (?:payments?|growth|expansion|compliance|markets?|localization|tax|regulatory)\b"
)
"""A place that is the customers or the product, not where you'd work: "Software Engineer, India Payments"."""
_OPEN_TO_US = re.compile(
    r"\banywhere (?:in|within) the (?:us|u\.s\.|usa|united states)(?!\w)|"
    r"\b(?:us|u\.s\.) remote (?:role|position|job)|"
    r"\bremote(?:,| -| –|:)? ?\(?(?:US|U\.S\.|USA|United States)(?!\w)|"
    r"\b(?:us|u\.s\.|usa|united states)[- ]based (?:role|position|candidates?|applicants?)|"
    r"\b(?:role|position|job|candidates?|applicants?|open to|must be|must|you are|you're)\b[^.\n]{0,40}?"
    r"\b(?:based|located|reside|residing|live|living|candidates|applicants|work(?:ing)?) (?:anywhere )?(?:in|within) the (?:us|u\.s\.|usa|united states)(?!\w)",
    re.IGNORECASE,
)
"""The description says the job itself is open in the US."""


def _title_abroad(title: str) -> str | None:
    """The place outside the US a title names, when it names none in the US ("Partner Engineer,
    Spain" → "spain"; not "Solutions Engineer, US or Canada", "Data Engineer (Chicago / Toronto)")."""
    t = _ascii_plain(title)
    if _TITLE_WITH_US.search(t) or _mentions_us(title) or _US_CITIES.search(t) or _AZ_ONLY_PLACE.search(t):
        return None
    return m.group(0) if (m := _NON_US.search(_TITLE_ABOUT_ABROAD.sub(" | ", t))) else None


_CA_PROVINCE = re.compile(r"\b(?:ON|BC|QC|AB|MB|SK|NS|NB|NL|PE|YT|NT|NU)\s*,\s*CA\b")
"""A Canadian province before "CA" ("Toronto, ON, CA"): CA is Canada there, not California."""
_US_CITIES = re.compile(
    r"\b(new york|nyc|brooklyn|san francisco|sf bay area|bay area|south san francisco|oakland|berkeley|"
    r"san jose|palo alto|mountain view|menlo park|sunnyvale|santa clara|cupertino|redwood city|san mateo|"
    r"seattle|bellevue|redmond|kirkland|los angeles|santa monica|san diego|irvine|chicago|boston|"
    r"austin|dallas|houston|denver|boulder|atlanta|miami|washington dc|washington d c|philadelphia|"
    r"pittsburgh|minneapolis|salt lake city|raleigh|durham|nashville|detroit|portland)\b"
)
"""Big US cities that postings often name without a state ("San Francisco", "NYC-Privy")."""
_DASH_STATE = re.compile(r"[-–—]\s*(?:" + "|".join(_US_STATES) + r")\s*$")
"""A state after a dash at the end ("Remote - CA", "Hybrid – TX")."""


_COUNTRY_CODE_PLACES = {
    code: re.compile(r"\b(?:" + places + r")\b")
    for code, places in {
        "IN": "india|bangalore|bengaluru|hyderabad|pune|chennai|delhi|new delhi|mumbai|gurgaon|gurugram|noida|"
        "ahmedabad|kolkata|kochi|coimbatore|jaipur|uttar pradesh|karnataka|maharashtra|telangana|tamil nadu|haryana|kerala",
        "IL": "israel|tel aviv|herzliya|haifa|jerusalem|petah tikva|ramat gan|netanya",
        "DE": "germany|berlin|munich|hamburg|frankfurt|cologne|stuttgart|dusseldorf|leipzig|dresden",
        "ID": "indonesia|jakarta|bandung|surabaya|bali",
        "CO": "colombia|bogota|medellin|cali|barranquilla",
        "AL": "albania|tirana",
        "MT": "malta|valletta|sliema",
        "AR": "argentina|buenos aires|cordoba",
        "CA": "canada|toronto|vancouver|montreal|ottawa|calgary|edmonton|winnipeg|mississauga|waterloo|"
        "ontario|quebec|british columbia|alberta|manitoba|nova scotia|saskatchewan",
    }.items()
}
"""Country codes that are also state codes, with that country's places: "Hyderabad, IN" is India,
"Medellín, CO" Colombia, "Toronto, Ontario, CA" Canada. Only those pairs, so "Dublin, CA",
"Vienna, VA" and "Paris, TX" stay in the US."""
_CODE_AT = re.compile(r"(?:,|[-–—])\s*([A-Z]{2})\b")


def _ascii_plain(location: str) -> str:
    return _plain(unicodedata.normalize("NFKD", location).encode("ascii", "ignore").decode())


def in_us(location: str) -> bool:
    """Positively names a place in the US: a state, "US" / "USA", or a big US city
    (_US_CITIES). Unlike `not outside_us`, a place we don't know ("Baku", "Malmö") isn't the US,
    and a country code that's also a state code doesn't count next to that country's places
    (_COUNTRY_CODE_PLACES), unless the location also says US or names a state in full."""
    if outside_us(location) or _CA_PROVINCE.search(location):
        return False
    t = _ascii_plain(location)
    if not (_US.search(t) or _US_STATE_NAMES.search(t)):
        for code in _CODE_AT.findall(location):
            if code in _COUNTRY_CODE_PLACES and _COUNTRY_CODE_PLACES[code].search(t):
                return False
    return _mentions_us(location) or bool(_US_CITIES.search(t) or _DASH_STATE.search(location))


_AZ_ONLY_PLACE = _city_pattern(_AZ_UNIQUE_PLACES)
"""The cities that count as Arizona with no state named (_AZ_UNIQUE_PLACES)."""


_PLACE_GROUP = {
    "tucson": "tucson",
    "prescott": "prescott",
    "casa grande": "casa_grande_maricopa",
    "maricopa": "casa_grande_maricopa",
}
"""Which Settings place a city belongs to; every other AZ_PLACES city is the Phoenix metro."""


def az_cities(location: str) -> list[str]:
    """The Arizona cities this location names, in order ("casa grande", "tempe")."""
    t = _plain(location)
    if _AZ_STATE.search(t):
        return _AZ_PLACE.findall(t)
    if not (_US_STATE_ABBR.search(location) or _US_STATE_NAMES.search(t) or _NON_US.search(t)):
        return _AZ_ONLY_PLACE.findall(t)  # a bare city name, with no other state or country named
    return []


def az_place_groups(location: str) -> frozenset[str]:
    """The Settings places (targeting.PLACE_KEYS) this location is in: empty if it isn't in one."""
    return frozenset(_PLACE_GROUP.get(c, "phoenix_metro") for c in az_cities(location))


def local_city(location: str, places: frozenset[str]) -> str | None:
    """The first city in this location that's in a place Settings has on, as it's shown in the
    score's "Local: …" reason ("Queen Creek"); None if there's none."""
    return next((c.title() for c in az_cities(location) if _PLACE_GROUP.get(c, "phoenix_metro") in places), None)


def is_az_place(location: str) -> bool:
    return bool(az_place_groups(location))


def _mentions_us(location: str) -> bool:
    t = _plain(location)
    return bool(_US.search(t) or _US_STATE_NAMES.search(t) or _US_STATE_ABBR.search(location))


def _remote_only_in_another_state(location: str) -> bool:
    """"Remote - CA", "Remote - Must reside in Texas", "Remote - New York, USA": names a US state
    other than Arizona. The country after the state doesn't widen it (Kumal, Dec 2026); an entry
    with a US-wide remote marker still passes ("US-Remote, Chicago", "Seattle, WA, Remote-US")."""
    t = _plain(location)
    if _AZ_STATE.search(t) or is_az_place(location) or _US_WIDE_REMOTE.search(location):
        return False
    if re.search(r"\bpreferred\b", t):
        return False  # "Atlanta, GA preferred, Remote": a preference, not a limit
    return bool(_US_STATE_NAMES.search(t) or _US_STATE_ABBR.search(location) or _REMOTE_DASH_STATE.search(location))


def location_problem(
    locations: Iterable[str],
    remote: bool,
    description: str = "",
    *,
    title: str = "",
    targeting: Targeting = DEFAULT_TARGETING,
) -> str | None:
    """None if the job is in one of the places Settings has on (targeting.PLACE_KEYS),
    or remote within the US while remote is on. Otherwise a short reason."""
    locs = [loc for loc in locations if loc and loc.strip()]
    groups = [(loc, az_place_groups(loc)) for loc in locs]
    if any(g & targeting.places for _, g in groups):
        return None
    off = next(((loc, sorted(g)[0]) for loc, g in groups if g), None)
    problem = remote_problem(locs, remote, description, title=title, places=targeting.places, remote_on=targeting.remote)
    if targeting.remote and problem is None:
        return None
    if off is not None:
        return f"{PLACE_LABELS[off[1]]} is off in Settings ({off[0]})"
    if problem is None:
        return "Remote (US) is off in Settings"
    return problem


def _not_in_places(places: frozenset[str], remote_on: bool = True) -> str:
    """"not in Phoenix Metro, Tucson, Prescott or Casa Grande & Maricopa, and not remote", naming
    only the places that are on in Settings (in Settings' order), and remote only while it's on."""
    names = [PLACE_LABELS[k] for k in PLACE_KEYS if k in places]
    if not names:
        return "not remote" if remote_on else "every place and Remote (US) are off in Settings"
    listed = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}"
    return f"not in {listed}, and not remote" if remote_on else f"not in {listed}"


def remote_problem(
    locations: Iterable[str],
    remote: bool,
    description: str = "",
    *,
    title: str = "",
    places: frozenset[str] = DEFAULT_TARGETING.places,
    remote_on: bool = True,
) -> str | None:
    """None if the job is remote within the US (the module docstring, rule 4). Otherwise a short
    reason. Shared by the location filter and the score's "Remote (US)" boost. The title counts as
    part of the posting when it says remote ("QA Engineer (Remote)", "... - Work at Home")."""
    locs = [loc for loc in locations if loc and loc.strip()]
    remote_locs = [loc for loc in locs if _REMOTE.search(_plain(loc))]
    if not remote_locs:
        if not remote:
            return f"{_not_in_places(places, remote_on)} ({locs[0]})" if locs else "no location given"
        if not said(_DESC_REMOTE, f"{title}\n{description}", after=_REMOTE_DENIED):
            return "remote flag only, the posting never says remote" + (f" ({locs[0]})" if locs else "")
    # Judge the remote entries; if none says remote (the source's flag did), judge them all.
    judged = remote_locs or locs
    foreign = [loc for loc in judged if outside_us(loc)]
    if judged and len(foreign) == len(judged):
        return f"remote outside the US ({foreign[0]})"
    # "Distributed", "Remote", "International Remote" say how you'd work, not where. Then the title's
    # place counts ("Presales Engineer (based in Brisbane)"), unless the posting says the US is fine too.
    if (
        not any(in_us(loc) or is_az_place(loc) for loc in locs)
        and (place := _title_abroad(title)) is not None
        and not said(_US_REMOTE_OPTION, description, after=None)
        and not said(_OPEN_TO_US, description, after=None)
    ):
        return f"remote outside the US (the title says {place.title()})"
    other_state = [loc for loc in judged if _remote_only_in_another_state(loc)]
    if remote_locs and len(other_state) == len(judged):
        return f"remote, but only in another state ({other_state[0]})"
    if (limit := _state_limit(f"{title}\n{description}")) is not None:
        return f"remote, but only in another state ({limit})"
    if (tie := _office_tie(description, places)) is not None and not said(_US_REMOTE_OPTION, description, after=None):
        return f"tied to an office ({tie})"
    return None


def _office_tie(description: str, places: frozenset[str] = DEFAULT_TARGETING.places) -> str | None:
    """The first wording that ties this role to an office that isn't local. An office in a place
    that's on in Settings (every place by default) is fine, and so are rules
    for other postings ("Roles posted in New York are hybrid")."""
    for m in _OFFICE_TIE.finditer(description or ""):
        if negated(description, m):  # "This role is not hybrid"
            continue
        sentence_start = max(description.rfind(".", 0, m.start()), description.rfind("\n", 0, m.start()), m.start() - 250) + 1
        before = description[sentence_start : m.start()]
        if _OTHER_POSTINGS.search(before) or az_place_groups(before + m.group(0) + description[m.end() : m.end() + 40]) & places:
            continue
        return m.group(0).strip()
    return None


def _state_limit(text: str) -> str | None:
    """The wording that limits where you must live to US states other than Arizona ("must reside
    in MA, NH, RI, ME, VT, or CT", "open to candidates residing in Washington (WA) or Oregon (OR)",
    "Remote From Anywhere In Colorado"). None when the limit is the whole US ("must reside in the US
    except Hawaii"), includes Arizona, or is negated. Pay zones ("Based in Colorado ...: $119,600")
    and privacy notices aren't limits, because they don't say you must live there."""
    for m in _RESIDE.finditer(text or ""):
        if negated(text, m):
            continue
        sentence_start = max(text.rfind(".", 0, m.start()), text.rfind("\n", 0, m.start()), m.start() - 200) + 1
        if _CONDITIONAL.search(text[sentence_start : m.start()]):
            continue  # "for candidates living within 35 miles", "the salary range applies only to candidates residing in"
        rest = text[m.end() : m.end() + 400]
        if re.search(r"following states|states listed below", m.group(0) + rest[:80], re.IGNORECASE):
            rest = _list_lines(rest)  # "...the following states:\nCA\nNY" — the list is on the next lines
        span = _LIMIT_END.split(rest[:200], maxsplit=1)[0]
        span = _EXCEPT.split(span, maxsplit=1)[0]  # exceptions aren't where you may live
        plain = _plain(span)
        if re.match(r"\s*(?:the )?continental\b", plain) or _US_REMOTE_TOO.search(span) or _NOT_A_LIMIT.search(span):
            continue  # "... DC Metro Area preferred", "... encouraged to apply", "... or remote", "... MT or PT time zone"
        if re.match(r"[ \t]*[A-Z][\w .]{0,30}:", span):
            continue  # a label: "Residing in California: California Applicant Privacy Policy"
        states = set(_US_STATE_NAMES.findall(plain))
        if not _mostly_capitals(text[sentence_start : m.end()]):  # in ALL-CAPS text "OR" and "IN" are words, not states
            states |= set(_STATE_TOKEN.findall(span))
        if not states or "AZ" in states or _AZ_STATE.search(plain) or _AZ_ONLY_PLACE.search(plain):
            continue  # no state named (the whole US, a US region), or Arizona is one of them
        said_text = re.sub(r"\s+", " ", m.group(0) + span).strip(" ,").strip()
        return said_text + ")" * max(0, said_text.count("(") - said_text.count(")"))
    return None


def _list_lines(text: str) -> str:
    """A list on the lines after "the following states:", joined into one line ("CA, NY, TX")."""
    lines = text.split("\n")
    out = [lines[0]]
    for line in lines[1:]:
        item = line.strip(" \t-*•·")
        if not item or len(item) > 40:
            break
        out.append(item)
    return ", ".join(out)


def _mostly_capitals(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return len(letters) >= 8 and sum(c.isupper() for c in letters) > 0.7 * len(letters)


_RESIDE = re.compile(
    r"\b(?:(?:must|required to|need to|needs to|will need to|should)\s+(?:currently\s+)?(?:be\s+)?"
    r"(?:reside|live|located|based|a resident)\s+(?:in|within|of)|"
    r"(?:candidates|applicants|employees|individuals|those)\s+(?:who\s+(?:reside|live)|residing|living|located)\s+(?:in|within)|"
    r"(?:reside|residing|located|live|living)\s+in\s+(?:one\s+of\s+)?the\s+following\s+states\s*:?|"
    r"(?:open|available|limited|restricted)\s+(?:only\s+)?to\s+(?:residents|candidates|applicants)\s+(?:of|in)|"
    r"anywhere\s+in(?:\s+the\s+state\s+of)?(?=\s+(?:[A-Z]{2}\b|[A-Z][a-z])))",
    re.IGNORECASE,
)
_CONDITIONAL = re.compile(
    r"\b(?:for|if|when)\s+$|"
    r"\b(?:salary|pay|compensation|wage)\s+(?:range|ranges|band|bands|information|zones?)\b[^.]*$|"
    r"\b(?:applies|apply|applicable)(?: only)? to\b[^.]*$",
    re.IGNORECASE,
)
"""Before the limit wording in the same sentence: a condition or a pay-range note, not a limit.
A bare pay word doesn't count ("Due to state compensation laws, candidates must reside in Texas")."""
_NOT_A_LIMIT = re.compile(
    r"\b(?:preferred|preferably|a plus|ideally|privacy|policy|notice|encouraged|encourage|consideration|considered|"
    r"welcome|eligible|covered|paid|pay|salary|compensation|benefits?|leave|enjoy|offices?|time ?zones?|"
    r"business hours|working hours)\b|\$",
    re.IGNORECASE,
)
"""After the limit wording: it's a preference, an invitation, a pay or benefits note, an office or
a time zone ("MT or PT Time Zone"), not a limit on where you live."""
_US_REMOTE_TOO = re.compile(
    r"\bor (?:fully )?remote\b|\bremote (?:candidates |workers |employees )?(?:in|within|across|from) the "
    r"(?:us|u\.s\.?|usa|united states)\b",
    re.IGNORECASE,
)
"""The same sentence also allows US remote ("San Francisco, CA, and to remote candidates in the United States")."""
_EXCEPT = re.compile(r"\b(?:except|exceptions?|excluding|other than|outside of)\b", re.IGNORECASE)
_LIMIT_END = re.compile(
    r"(?<!\b[A-Z])(?<!\bSt)(?<!\bFt)(?<!\bMt)\.(?:\s|$)|[;\n]|\)(?!\s*(?:,|or\b|and\b))|\s(?:and|but)\s+(?:is|are|must|will)\b"
)
_STATE_TOKEN = re.compile(r"(?<![A-Za-z])(?:" + "|".join(_US_STATES) + r")(?![A-Za-z])")
"""A state's two capital letters ("VA", "(WA)"); case-sensitive, so "or" and "in" aren't Oregon and Indiana."""


_N = r"(?:\d|one|two|three|four|five)"
_DAYS = rf"{_N}(?:\s*(?:-|–|to|or)\s*{_N})?\+?\s*days?"
_DESC_REMOTE = re.compile(
    r"(?<!onsite and )(?<!on-site and )(?<!on site and )(?<!onsite or )(?<!on-site or )(?<!onsite/)"
    r"\b(?:remote(?:ly)?|work (?:from|at) home|wfh|telecommut\w*|work from anywhere|"
    r"(?:from )?anywhere in the (?:us|u\.s\.|usa|united states)(?!\w))"
    r"(?![- ](?:support|access|desktop|troubleshooting|assistance|monitoring|sensing|management|tools?|"
    r"connectivity|sessions?|administration|diagnostics?|control|state|repositor(?:y|ies)|branch(?:es)?|"
    r"servers?|hosts?|devices?|sites?|locations?|offices?)\b)"
    r"(?!\s*(?:and|or|/)\s*on[- ]?site\b)",
    re.IGNORECASE,
)
"""The title or description says the job is remote. IT and tech uses ("remote support", "remote
desktop", "Terraform remote state", "onsite and remote users") don't count."""
_REMOTE_DENIED = re.compile(
    r"^[\s:–—-]*(?:(?:work|job|option|position|role)\b[\s:–—-]*)?"
    r"(?:no\b|n/?a\b|none\b|(?:is|are) not\b|isn't\b|aren't\b|not\b|(?:is |are )?unavailable\b|cannot\b)",
    re.IGNORECASE,
)
"""Right after the word: "Remote: No", "Remote work is not available", "Remote job No". "Remote
preferred" still means remote, so this replaces the usual _NEGATED_AFTER."""
_OFFICE_TIE = re.compile(
    r"\b(?:(?<!if )(?:this|the) (?:role|position|job) is (?:a )?hybrid(?! cloud| infrastructure| environment)|"
    r"(?:this|the) (?:role|position|job) is (?:based|located) (?:in|at|out of) (?:our|one of our|the) [\w ,]{0,40}offices?|"
    r"hybrid work model of " + _N + r"|"
    rf"hybrid \(?\s*{_DAYS}|"
    rf"{_DAYS} (?:a |per |each |every )week (?:in|at|from) (?:the|our|an|one of our) (?:\w+ )?office|"
    rf"{_DAYS} (?:in|at) (?:the|our|an|one of our) (?:\w+ )?office (?:a |per |each |every )week|"
    rf"{_DAYS} ?/ ?(?:wk|week)\b|"
    rf"{_DAYS} (?:a|per|each|every) week (?:on[- ]?site|in[- ]office|in[- ]person)|"
    rf"(?:on[- ]?site|in[- ]office|in[- ]person) {_DAYS} (?:a|per|each|every) week|"
    r"(?:located in|live in|reside in) or (?:be )?(?:willing|able) to relocate to (?:the )?[\w ]{0,30}(?:metro|area|office)|"
    r"must (?:be able to )?(?:commute|report) (?:daily |in person )?to (?:the|our|an) (?:\w+ )?office)",
    re.IGNORECASE,
)
"""The description ties this role to an office. Only role-specific wording: company boilerplate like
"we operate as a hybrid workplace", "hybrid cloud" or "5 days in the office per year" doesn't count."""
_OTHER_POSTINGS = re.compile(
    r"\b(?:roles|positions|jobs|employees) (?:posted|based|located|hired) in\b|\bfor (?:hybrid|office) roles\b",
    re.IGNORECASE,
)
"""Office rules written for other postings: "Roles posted in New York ... are hybrid"."""
_US_REMOTE_OPTION = re.compile(
    r"\b(?:or (?:work )?remotely within the (?:us|u\.s\.|usa|united states)|"
    r"remote(?:ly)? (?:within|anywhere in|from anywhere in) the (?:us|u\.s\.|usa|united states))(?!\w)",
    re.IGNORECASE,
)
"""An office role that also offers US remote ("work from our SF office or remotely within the U.S.")."""


# ---------------- Years of experience ----------------

_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
}  # fmt: skip
_NUM = r"(\d{1,2}|\b(?:" + "|".join(_NUMBER_WORDS) + r")\b)"
_YEARS = re.compile(
    r"(?<![\d.,$/-])\+?\s*" + _NUM + r"(?![.,]\d)\s*(?:\(\s*\d{1,2}\s*\)\s*)?\+?\s*"
    r"(?:(?:-|–|—|to|or)\s*\+?" + _NUM + r"\s*(?:\(\s*\d{1,2}\s*\)\s*)?\+?\s*)?(?:(?:or more|or greater|plus)\s+)?(?P<unit>years?|yrs?|yoe)\b\s*\+?"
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
    r"\b(?:within|after|every|up to|for more than|over the|in the|next|past|last|"
    r"first|coming|vests? over|over a|averages?|averaging)\s*$",
    re.IGNORECASE,
)
"""Right before the number: a time limit, a period, a benefit or a team's history ("within 2 years",
"after 5 years", "the next 3 years", "vest over 4 years", "Our employees average 20+ years"), not
an ask."""
_HISTORY_START = re.compile(
    r"(?:(?:^|[.!?\n•]\s*)(?i:for)|\b(?-i:For)) (?i:over|nearly|almost|about|more than)\s*$"
)
"""A sentence that opens with the years is a history ("For over 25 years, we've ...", also a capital
"For" after a run-on field: "Minimum Age: 55 For over 25 years"); mid-sentence ("built software for
over 5 years in ...") it's still an ask."""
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
            or _HISTORY_START.search(description[max(0, m.start() - 40) : m.start()])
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
    if (next_heading := _INLINE_HEADING.search(tail) or _BARE_HEADING.search(tail)) is not None:
        tail = tail[: next_heading.start()]  # "6-8 years ... Nice to Have: X" — that heading starts the next list
    tail = _ASIDE.sub(" ", tail)  # "(... fields preferred but not required)" is about something else
    head = text[max(clause_start, start - 30) : start]
    if _PREFERRED.search(tail) or _PREFERRED_AFTER_COMMA.match(text, end):
        return True
    # Just before the ask, the last label wins: "Required: Python, Preferred: 5+ years" is preferred;
    # "Nice to have: ... Minimum Experience 5 Years" is required. "Preferred: minimum 5 years" is preferred
    # ("minimum" there is a quantity, not a label).
    preferred_at = max((p.start() for p in _PREFERRED.finditer(head) if not _PREFERS_OTHER.match(head, p.end())), default=-1)
    required_at = max((r.start() for r in _REQUIRED_LABEL.finditer(head)), default=-1)
    if preferred_at > required_at:
        return True
    if required_at > preferred_at:
        return False
    quantity = preferred_at < 0 and _BARE_MINIMUM.search(head) is not None  # "Degree and minimum 5 years"
    line_start = text.rfind("\n", 0, start) + 1
    inline = None
    for inline in _INLINE_HEADING.finditer(text, max(line_start, start - 2000), start):
        pass
    if inline is not None:
        if quantity and start - inline.end() > 60:
            return False  # a heading far back in a run-on line doesn't beat "minimum 5 years" at the ask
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


_BARE_HEADING = re.compile(
    r"\s(?:Nice[- ]to[- ][Hh]ave|Preferred (?:Qualifications|Skills|Experience)|Bonus Points|Desired (?:Skills|Qualifications))\b"
)
_PREFERRED_AFTER_COMMA = re.compile(
    r"[^,;.\n]{0,40},\s*(?:preferred|preferably|a plus|desired|nice to have)\s*(?=[.;,)\n]|$)",
    re.IGNORECASE,
)
"""After the ask, past one comma, ending the clause: "6+ years of experience, preferred." Not
"..., preferably within the HR domain", which is about the domain."""
_BARE_MINIMUM = re.compile(r"\b(?:minimum(?: of)?|at least|must have)\s*$", re.IGNORECASE)
_REQUIRED_LABEL = re.compile(
    r"\b(?:required|requirements?|must|basic qualifications|what you need|"
    r"minimum (?:experience|qualifications|requirements|years)\b|^\W*minimum)\b",
    re.IGNORECASE,
)
"""A label that says required, just before the ask. A bare "minimum" counts only when it opens the
clause ("Minimum 5 years ..."), not after another label ("Preferred: minimum 5 years")."""
"""A heading run into the text with no colon or line break (Indeed): "... experience Nice to have
Experience with ...". Capitalised only, so "5+ years, nice to have" isn't one."""
_ASIDE = re.compile(r"\((?!\s*(?:preferred|preferably|desired|a plus|nice|ideally|bonus|strongly preferred)\b)[^)]*\)?", re.IGNORECASE)
"""A bracketed aside after the ask, unless the bracket itself says preferred ("3 years (Preferred)")."""
_PREFERS_OTHER = re.compile(r"\s+(?:with|and|plus|\+)\b")
"""After a "preferred" before the ask: it belongs to what came before ("Bachelor's Degree preferred
with 5-8 years ...")."""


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


def required_years(description: str) -> int | None:
    """The most years the description *requires* (asks marked preferred don't count; a range counts
    by its low end; years in lieu of a degree aren't asks at all). None if it requires none."""
    required = [a.years for a in years_asks(description) if not a.preferred]
    return max(required) if required else None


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


# ---------------- Worth moving for ----------------


MOVE_PROBLEMS = (
    "not in ",
    "not remote",
    "every place and Remote (US) are off",
    "remote flag only",
    "remote, but only in another state",
    "tied to an office",
)
"""The location reasons a move would fix: on-site or hybrid somewhere else, a remote flag the
posting doesn't back up, remote only in another state, or tied to an office elsewhere. Not
"remote outside the US" or "no location given"."""


def _in_arizona(location: str) -> bool:
    """Names Arizona: the state ("Mesa, AZ", "Arizona, USA") or one of its cities (AZ_PLACES)."""
    return bool(_AZ_STATE.search(_plain(location)) or az_place_groups(location))


def move_location(
    locations: Iterable[str],
    remote: bool,
    description: str = "",
    *,
    title: str = "",
    targeting: Targeting = DEFAULT_TARGETING,
) -> str | None:
    """Where you'd move to for a job that fails only on location (location_problem isn't None),
    as the dashboard shows it after "Move to" ("Boston, MA", "San Francisco", "Colorado"); None if
    moving wouldn't fix it. The job must positively be in
    the US (in_us), outside the places Settings lists (a Tucson job while Tucson is off stays
    out: you turned it off), and fail for a reason a move fixes (MOVE_PROBLEMS). A US-remote job
    while Remote (US) is off isn't one: it isn't on-site anywhere. Nor is a job tied to an office
    when the description names an Arizona place (a place you turned off) or no location entry
    says where the office is. Ignores the worth_moving switch."""
    locs = [loc for loc in locations if loc and loc.strip()]
    if any(az_place_groups(loc) & targeting.places for loc in locs):
        return None  # local after all (location_problem would have passed it)
    problem = remote_problem(locs, remote, description, title=title, places=targeting.places, remote_on=targeting.remote)
    if problem is None or not problem.startswith(MOVE_PROBLEMS):
        return None
    # Another state: an Arizona place outside the Settings places (Apache Junction, Flagstaff) is
    # close to home, not a move (Kumal: "another US state").
    us = [loc for loc in locs if in_us(loc) and not _in_arizona(loc)]
    if problem.startswith("remote, but only in another state"):
        # The location ("Remote - CO") or the description's wording ("must reside in MA, NH, RI").
        where = problem[len("remote, but only in another state (") : -1]
        if where in locs and where not in us:
            return None
        return _place_name(where) if where in locs else _limit_place(where)
    if problem.startswith("tied to an office"):
        if az_place_groups(description):
            return None  # most likely an Arizona office in a place you turned off
        us = [loc for loc in us if not _REMOTE.search(_plain(loc))]  # "Remote - US" doesn't say where the office is
    return _place_name(us[0]) if us else None


_WORK_MODE = re.compile(r"\b(?:remote|hybrid|on-?site|in[- ]office|office)\b", re.IGNORECASE)


_STATE_NAMES = dict(
    zip(
        _US_STATES,
        [
            name.replace("_", " ")
            for name in (
                "Alabama Alaska Arizona Arkansas California Colorado Connecticut Delaware Florida Georgia Hawaii "
                "Idaho Illinois Indiana Iowa Kansas Kentucky Louisiana Maine Maryland Massachusetts Michigan "
                "Minnesota Mississippi Missouri Montana Nebraska Nevada New_Hampshire New_Jersey New_Mexico "
                "New_York North_Carolina North_Dakota Ohio Oklahoma Oregon Pennsylvania Rhode_Island "
                "South_Carolina South_Dakota Tennessee Texas Utah Vermont Virginia Washington West_Virginia "
                "Wisconsin Wyoming Washington_DC"
            ).split()
        ],
        strict=True,
    )
)
"""Two-letter states by name, so a chip never says "Move to OK" or "Move to IN"."""
_COUNTRY_TAIL = re.compile(r"[,\s]+(?:US|USA|U\.S\.A?\.?|United States(?: of America)?)\s*$", re.IGNORECASE)
_JOINED = re.compile(r"\s+(?:or|and|&)\s+|\s*[|;/]\s*", re.IGNORECASE)


def _place_name(location: str) -> str:
    """The place in a location entry, as the dashboard shows it after "Move to": without how you'd
    work there ("Hybrid - San Francisco" → "San Francisco", "Denver, CO - Hybrid" → "Denver, CO"),
    the first US place of several ("Europe or US" → the US part, "San Francisco and New York" →
    "San Francisco"), without a trailing country ("Haddonfield, NJ, USA" → "Haddonfield, NJ"), and
    a bare state spelled out ("Remote - OK" → "Oklahoma"). Just the country: "somewhere in the US"."""
    t = re.sub(r"\([^)]*\)", " ", location)  # "(HQ)", "(hybrid)", "(3 days)", "(Working EST core hours…)"
    t = _WORK_MODE.sub(" ", t)
    t = re.sub(r"\b\d{5}(?:-\d{4})?\b", " ", t)  # a ZIP code
    t = re.sub(r"[,\s]+(?:AMER|AMERICAS|NAMER|North America)\s*$", "", t, flags=re.IGNORECASE)
    t = re.sub(r"\s+", " ", t).strip(" -–—,:;|/·")
    parts = [p.strip(" -–—,:;|/·") for p in _JOINED.split(t) if p.strip(" -–—,:;|/·")]
    t = next((p for p in parts if in_us(p) or p.upper() in _STATE_NAMES), parts[0] if parts else t)
    if _US.fullmatch(_plain(t)):
        return "somewhere in the US"
    t = _COUNTRY_TAIL.sub("", t).strip(" -–—,")
    t = re.sub(r"\s*,\s*", ", ", re.sub(r"(?:\s*,\s*){2,}", ", ", t))  # ", ," left by removals
    t = _STATE_NAMES.get(t.upper(), t) if len(t) == 2 else t
    return t or location.strip()


def _limit_place(wording: str) -> str:
    """The states a "must live in …" limit names, for the chip: "must reside in MA, NH or RI" →
    "Massachusetts, New Hampshire or Rhode Island", "Remote From Anywhere In Colorado" →
    "Colorado". Past three, a count ("one of 15 states"). The wording after "in" if it names none."""
    # Names on the lowercased text and codes on the text as written: same positions, so in order.
    found = [(m.start(), m.group(1).title()) for m in _US_STATE_NAMES.finditer(wording.lower())]
    found += [(m.start(), _STATE_NAMES[m.group(0)]) for m in _STATE_TOKEN.finditer(wording)]
    names: list[str] = []
    for _, name in sorted(found):
        if name not in names and name != "Arizona":
            names.append(name)
    if len(names) > 3:
        return f"one of {len(names)} states"
    if names:
        return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}"
    parts = re.split(r"\b(?:in|within)\s+", wording, flags=re.IGNORECASE)
    tail = parts[-1].strip(" .:;,") if len(parts) > 1 else ""
    return tail or wording


# ---------------- All together ----------------


@dataclass(frozen=True)
class FilterResult:
    role_family: RoleFamily | None
    excluded_reason: str | None
    flags: tuple[str, ...] = field(default=())
    move_for: str | None = None
    """Set when the job fails only on location and a move would fix it: where you'd move to
    (move_location). With the Worth moving for switch on it passes (excluded_reason is None);
    off, it's excluded, and move_for stays so a saved one keeps its chip."""


VAGUE_NO_DESCRIPTION = "vague title, no description yet"
VAGUE_NOT_TECH = "vague title, and the description doesn't show tech work"


def evaluate(
    *,
    title: str,
    employment_type: str,
    locations: Iterable[str],
    remote: bool,
    description: str,
    targeting: Targeting = DEFAULT_TARGETING,
) -> FilterResult:
    """The filters for one job. `targeting` is what Settings says to look for; the default is what
    the run did before Settings could change it."""
    classified = _classify(title)
    family = classified.family
    reason: str | None = None
    move: str | None = None
    if classified.vague:
        family = vague_roles.family(_plain(title), description)
    if family is None and classified.vague:
        reason = VAGUE_NOT_TECH if (description or "").strip() else VAGUE_NO_DESCRIPTION
    elif family is None:
        reason = (
            "hardware or non-software role" if classified.non_software else "not a tech role we track"
        )
    elif (senior := too_senior(title)) is not None:
        reason = f"level: title says {senior!r}"
    elif (kind := not_full_time(employment_type, title)) is not None:
        reason = f"not full-time ({kind})"
    elif (limit := targeting.max_required_years) is not None and (asked := required_years(description)) is not None and asked > limit:
        reason = f"requires {asked}+ years (your limit in Settings is {limit})"
    else:
        locs = list(locations)
        reason = location_problem(locs, remote, description, title=title, targeting=targeting)
        if reason is not None and (where := move_location(locs, remote, description, title=title, targeting=targeting)):
            # Stored whatever the switch says, so a job you saved keeps its "Move to …" while the
            # list is off; the switch decides only whether an untouched one passes.
            move = where
            if targeting.worth_moving:
                reason = None
            else:
                reason += " · Worth moving for is off in Settings"
    if reason is None and is_sales_role(title):
        reason = SALES_REASON  # last: only jobs nothing else keeps out
    flag = years_flag(description)
    return FilterResult(role_family=family, excluded_reason=reason, flags=(flag,) if flag else (), move_for=move)


def _plain(text: str) -> str:
    """Lowercase, punctuation to spaces ("Sr." → "sr", "Full-Stack" → "full stack")."""
    t = (text or "").lower().replace("&", " and ")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9+]+", " ", t)).strip()
