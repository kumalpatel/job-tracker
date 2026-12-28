"""Vague titles, judged by their description (docs/TECH_ROLES_PLAN.md, SPEC.md "Vague titles").

"Test Engineer" can mean software, circuit boards or rocket valves. The title alone never lets one of
these in (filters and wider_roles leave them out); the posting's own words can. family() reads the
description a line at a time and counts lines, not words, so a list of tools in one sentence or
"we're a software company" isn't enough. A job gets in when:

- at least MIN_LINES lines are about tech work, and MIN_DUTIES of them are outside the requirements
  (with only one, no line may be about another trade);
- those lines name at least MIN_PHRASES different things (or a line fewer, see SHORT_PHRASES);
- at least MIN_STRONG of those aren't words other work uses too (_EVERYDAY);
- they clearly outnumber the lines about another trade (_OTHER_TRADE, MIN_LEAD).

It gets the role type with the most lines. Lines about the company, pay, benefits and equal
opportunity don't count. With no description yet, the answer is no until a read brings one.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from .models import RoleFamily

MIN_LINES = 4
MIN_DUTIES = 1
MIN_PHRASES = 4
MIN_STRONG = 2
MIN_LEAD = 1.25
SHORT_PHRASES = 6
"""A short posting: one line fewer is enough when it names this many things and no other trade."""


def _words(alternatives: str) -> re.Pattern[str]:
    return re.compile(rf"\b(?:{alternatives})(?!\w)")  # not \b, which never ends "c++"


# ---------------- Which titles ----------------

_LEVEL = r"(?: (?:i|ii|1|2|jr|junior|mid))?"
_VAGUE_HEAD = re.compile(
    r"(?:(?:associate|junior|jr|entry level|new graduate|global|rapid|remote) )*(?:"
    r"(?:(?:development|systems?|product|field|sustaining) )*test engineers?|"
    r"(?:development )?test (?:technician|specialist|operations technician)|"
    r"(?:systems? )?integration and test (?:engineer|specialist|technician)|"
    r"integration (?:technician|specialist|engineer)|"
    r"field (?:engineer|service engineer|operations engineer|technician|service technician|service representative)|"
    r"project engineer|(?:technical )?operations engineer|"
    r"(?:technical |production |customer engagement )?applications? engineer(?:ing)?|"
    r"design engineer|product engineer|systems engineer|engineer|(?:reliability|validation|quality) engineer|"
    r"(?:customer |technical )?support (?:specialist|agent|analyst|representative|associate)|"
    r"technical (?:specialist|trainer)|research scientist|analyst|compliance analyst|"
    r"security (?:specialist|administrator|associate)"
    rf"){_LEVEL}"
)
"""The title up to its first comma, dash or bracket: the list in docs/TECH_ROLES_PLAN.md. "Electrical
Engineer" is on that list too, and stays out whatever its description says (Kumal, Dec 2026)."""

_TITLE_SAYS_NO = _words(
    r"electrical|mechanical|civil|structur\w*|site design|roadway|bridge|water|wastewater|mep|hvac\w*|power|propulsion|"
    r"powerplant|powertrain|battery|fluids?|thermal|chemical|materials?|composites|manufacturing|machining|tooling|warehous\w*|"
    r"facilities|construction|environmental|ehs|(?:operations|equipment and|battery|health and) safety|supply chain operations|finance|fp and a|capital markets|bsa|aml|fair lending|treasury|legal|tax|"
    r"drive unit|turbines?|solar|energetics|warhead|steam|aerospace|flight|crashworthiness|chassis|nvh|biochemistry|chemistry|"
    r"mergers|sales|guard|2nd shift security"
)
"""The title itself names a trade that stays out."""

# ---------------- Lines that are about the work ----------------

_NOT_THE_WORK = re.compile(
    r"equal opportunity|equal employment|accommodation|without regard to|protected veteran|benefits|401 ?\(?k|"
    r"insurance|paid time off|salary|compensation|base pay|export control|\bitar\b|background check|privacy (?:policy|notice)|"
    r"\babout us\b|^about [a-z]+$|founded in|our mission|we(?:'|’)?re (?:a|an|the) |we are (?:a|an|the) |is an? (?:\w+ ){0,4}(?:company|platform|leader)|"
    r"as the world enters|is committed to|third[- ]party service provider|join us\b|^we (?:also )?(?:develop|design|make)\b|"
    r"recruit|applicants?\b|candidates? (?:who|will) apply",
    re.IGNORECASE,
)
_REQUIREMENTS = re.compile(
    r"^\W*(?:(?:basic|preferred|minimum|required|desired|additional|technical|key|other|your) )*"
    r"(?:qualifications?|requirements?|skills?|experience|education|nice to haves?|bonus points|"
    r"what you(?:'|’)?ll (?:bring|need)|what you (?:bring|need)|what we(?:'|’)?re looking for|who you are|"
    r"we(?:'|’)?re looking for|you (?:may|might) be a (?:good )?fit|about you|you have|required qualifications.*|skills and experience.*)\W*$",
    re.IGNORECASE,
)
_DUTIES = re.compile(
    r"^\W*(?:(?:key|core|primary|essential|job|your|main) )*(?:responsibilities|duties|functions|what you(?:'|’)?ll (?:do|be doing)|"
    r"what you will do|the role|about the role|in this role.*|you will|job (?:summary|description)|overview)\W*$",
    re.IGNORECASE,
)

_SPLIT = re.compile(r"[\n\r\u2028\u2029]+|[•●▪◦‣·]|</?(?:li|br|p)\b[^>]*>|\s[-–*o]\s+(?=[A-Z])|(?<=[a-z)]{2}[.;!?])\s+")
"""Lines, bullets and sentences: some postings arrive as one long paragraph with the bullets inside."""
_INLINE_HEADING = re.compile(r"^([^:]{3,60}):\s+(\S.*)$", re.DOTALL)

_EVIDENCE: tuple[tuple[RoleFamily, re.Pattern[str]], ...] = (
    ("web", _words(
        r"front ?end|react|typescript|javascript|css|html|component library|web (?:pages?|apps?|applications?|platform|performance)|"
        r"landing pages?|design systems?|next js|production code|webflow|user interfaces?|ui"
    )),
    ("software", _words(
        r"software (?:engineer\w*|develop\w*|design|tools?|features?)|write code|writing code|coding|code changes?|codebase|full ?stack|back ?end|apis?|"
        r"java|c\+\+|python|golang|rust|microservices|programming|debug\w* code|git|github|internal tools|algorithms?|pull requests?|"
        r"scripts?|scripting|automat\w+ (?:workflows?|processes)"
    )),
    ("ai_ml", _words(
        r"machine learning|deep learning|ml (?:models?|systems?|research)|ai (?:models?|systems?|tools?|research\w*|agents?|safety)|"
        r"llms?|language models?|foundation models?|neural networks?|neural nets?|reinforcement learning|pytorch|jax|tensorflow|"
        r"computer vision|speech recognition|model training|training (?:data|runs?|models?)|fine tun\w+|post training|pre ?training|"
        r"generative|multimodal|transformer (?:models?|architectures?)|diffusion models?|interpretability|world models?|evals|prompt engineering|prompting|nlp"
    )),
    ("data", _words(
        r"sql|datawarehous\w+|data (?:pipelines?|models?|analysis|analytics|integrations?|sources|sets?|quality|products?|science|visuali[sz]ations?|engineering|validation)|"
        r"datasets?|dashboards?|tableau|power bi|looker|databricks|snowflake|etl|statistical (?:analysis|models?|methods?)|"
        r"statistics|pandas|arcgis|gis|geospatial|geodatabases?|databases?"
    )),
    ("qa", _words(
        r"test (?:cases?|scripts?|suites?|automation|coverage)|automated (?:tests?|testing|end to end)|manual test\w*|regression|"
        r"(?:functional|exploratory|system|integration|user acceptance|acceptance|end to end|software) test(?:s|ing)|"
        r"uat|selenium|playwright|cypress|defects?|bug reports?|bugs?|software (?:validation|quality|releases?)|user stories|"
        r"quality assurance|test strateg(?:y|ies)|computer software validation"
    )),
    ("security", _words(
        r"soc 2|soc ?1|iso 27001|iso iec 27001|fedramp|nist|cmmc|information security|cyber ?security|vulnerabilit(?:y|ies)|"
        r"security (?:controls?|compliance|questionnaires?|frameworks?|audits?|incidents?)|siem|penetration test\w*|"
        r"compliance (?:frameworks?|automation)|access reviews?|identity and access"
    )),
    ("devops_cloud", _words(
        r"kubernetes|docker|terraform|ansible|aws|azure|gcp|cloud (?:infrastructure|platforms?|environments?|services?|migrations?|deployments?)|"
        r"ci cd|devops|prometheus|grafana|observability|gpu (?:clusters?|servers?|nodes?|fleet)|data ?cent(?:er|re) (?:hardware|servers?)|"
        r"server (?:nodes?|fleet|hardware)|bare metal|linux|site reliability|uptime|supercomput\w+"
    )),
    ("it_systems", _words(
        r"active directory|windows (?:server|systems?|1[01]|desktop)|group policy|microsoft 365|office 365|m365|intune|jamf|okta|"
        r"service ?desk|help ?desk|it (?:support|services|infrastructure|systems?|teams?|equipment|operations)|desk ?side|"
        r"laptops?|workstations?|virtual (?:desktops?|machines?|workspaces?)|vmware|hyper v|endpoints?|servicenow|"
        r"account (?:access|provisioning)|printers?|mobile devices|backups?|av equipment|conference rooms?"
    )),
    ("networks", _words(
        r"network (?:connectivity|equipment|infrastructure|devices?|issues|switches|configuration|troubleshooting|engineer\w*|performance|design)|"
        r"networking|routers?|switches|firewalls?|vlans?|tcp ip|dns|dhcp|vpns?|wi ?fi|structured cabling|low voltage|fib(?:er|re) optics?|"
        r"cat ?[56]\w?|cellular|telecom(?:munications?)?|access points?|cabling|lan|wan|ip cameras?"
    )),
    ("hardware", _words(
        r"pcbas?|pcbs?|printed circuit \w+|circuit (?:boards?|design|level)|schematics?|firmware|embedded (?:systems?|software|firmware|code|linux|design|interfaces|hardware|c)|fpgas?|microcontrollers?|"
        r"oscilloscopes?|(?:spectrum|network|logic) analy[sz]ers?|multimeters?|rf|electronics?|electronic (?:assemblies|components|systems?)|"
        r"avionics|board (?:level|bring up)|signal integrity|hardware in the loop|hitl|labview|test racks?|semiconductors?|"
        r"power electronics|soldering|i2c|spi|uart|can bus|dft|ict|electrical test (?:systems?|equipment)|diagnostics"
    )),
    ("solutions_support", _words(
        r"support tickets?|tickets?|zendesk|troubleshoot\w* (?:\w+ ){0,3}(?:software|application|technical|product|customer)\w*(?: issues)?|"
        r"technical (?:issues|support|consultations?|troubleshooting|escalations?|questions?)|software (?:issues|support|platform)|"
        r"product (?:issues|knowledge|configuration|training)|saas|knowledge base|solution designs?|technical (?:presentations?|workshops?|demos?|demonstrations?)|connectivity issues|escalat\w+ (?:\w+ ){0,4}(?:engineering|tier|development)|"
        r"customer (?:environments?|integrations?|implementations?|deployments?)|(?:configur\w+|deploy\w*) (?:\w+ ){0,3}(?:software|integrations?|systems)|"
        r"tier (?:1|2|3|i|ii)|remote (?:troubleshooting|support)|root cause|api integrations?|technical training|help articles?"
    )),
)  # fmt: skip

_EVERYDAY = _words(
    r"scripts?|defects?|bugs?|databases?|datasets?|switches|access points?|algorithms?|coding|programming|statistics|"
    r"regression|dashboards?|(?:support )?tickets?|root cause|diagnostics|electronics?|electronic (?:components|systems?)|"
    r"(?:functional|system|acceptance) test(?:s|ing)|quality assurance|data (?:quality|analysis|sources|sets?|models?)|"
    r"technical (?:issues|support|questions?|training|troubleshooting|presentations?)|product (?:issues|knowledge|training)|"
    r"remote support|knowledge base|tier (?:1|2|3|i|ii)|escalat\w+ .*|troubleshoot\w* .*|configur\w+ .*|deploy\w* .*|customer \w+|"
    r"laptops?|printers?|mobile devices|backups?|workstations?|conference rooms?|cellular|cabling|fib(?:er|re) optics?|"
    r"uptime|soldering|semiconductors?|schematics?|endpoints?|help articles?|connectivity issues|telecom(?:munications?)?|account access|zendesk|ai tools|"
    r"web pages?|automated tests?|test (?:strateg(?:y|ies)|cases?)"
)
"""Words other work uses too: call scripts, product defects, gate access points, a customer database.
They count, but a job needs MIN_STRONG others beside them."""

_OTHER_TRADE = _words(
    # Machines, vehicles and buildings
    r"mechanical|hydraulic\w*|pneumatic\w*|plumbing|weld\w*|weldments?|machin(?:ing|ist|ery)|cnc|torque|fixtures?|structural|"
    r"structures|civil (?:engineer\w*|works?|construction)|construction|contractors?|subcontractors?|superintendents?|blueprints?|propulsion|engines?|turbines?|"
    r"thermal|vibration|vacuum|(?:high )?pressure (?:vessels?|systems?|tests?|testing|gas\w*|fluids?|pneumatic)|composites?|adhesives?|forklifts?|cranes?|hoists?|hand tools|power tools|assembly line|"
    r"production (?:line|floor|rate)|manufactur\w+|lean|six sigma|warehouse|logistics|supply chain|supplier|inspections?|"
    r"non ?conform\w+|corrective actions?|iso 9001|as9100|gd and t|cad|solidworks|nx|catia|drawings|"
    r"aerodynamic\w*|flight (?:hardware|test|vehicle)|vehicles?|aircraft|spacecraft|satellites?|rockets?|missiles?|weapons?|"
    r"substations?|switchgear|transformers and|breakers?|high voltage|power distribution|power generation|generators?|grid|"
    r"hvac|cooling|chillers?|fmea|failure modes?|"
    # Labs
    r"wet lab|cancer|tumou?rs?|genom\w+|molecular|biolog\w+|cell culture|assays?|organoids?|antibod\w+|chromatography|synthesis|"
    # Money, law, paper and guards
    r"accounting|bonds?|securities|investment portfolios?|traders?|trading|general ledger|financial (?:statements?|reporting|model\w*|analysis)|budgets?|forecast\w*|treasury|"
    r"fair lending|aml|bsa|anti money laundering|regulatory (?:filings?|exams?)|litigation|subpoenas?|contracts?|"
    r"badge\w*|visitors?|clearance processing|personnel security|physical security|patrol\w*|guards?|opsec|dispatch\w*|"
    r"appliances?|loss prevention|payments? disputes?|refunds?|deliveries|delivery drivers?|policyholders?"
)


_TITLE_HINTS: tuple[tuple[re.Pattern[str], RoleFamily], ...] = (
    (_words(r"test|quality|validation"), "qa"),
    (_words(r"support|trainer|field|applications? engineer"), "solutions_support"),
    (_words(r"design engineer"), "web"),
)


_TITLE_CANT_CHANGE = {"hardware", "it_systems", "networks", "security"}
"""A Test Engineer for circuit boards is hardware, and a Field Engineer who fixes laptops is IT."""

_POWER_GRID = _words(r"substations?|switchgear|electrical distribution|power distribution|(?:power|electric\w*) grid|grid automation")
_POWER_GRID_MANY = 3
"""Technical support for substations reads like technical support. This many mentions and it's
building power, which stays out."""


def is_vague(title: str, head: str) -> bool:
    """Whether the description decides. Both texts are filters._plain'd; `head` is the title before
    its first comma, dash or bracket."""
    return _VAGUE_HEAD.fullmatch(head) is not None and _TITLE_SAYS_NO.search(title) is None


def _lines(description: str) -> list[tuple[str, bool]]:
    """(the line in plain words, whether it's in the requirements), without the lines that aren't
    about the work."""
    out: list[tuple[str, bool]] = []
    requirements = False
    for raw in _SPLIT.split(description or ""):
        raw = raw.strip()
        if not raw:
            continue
        if (inline := _INLINE_HEADING.match(raw)) is not None:  # "Requirements: SQL and Python."
            heading, raw = inline.groups()
            if _DUTIES.match(heading):
                requirements = False
            elif _REQUIREMENTS.match(heading):
                requirements = True
        if len(raw) < 70 and _DUTIES.match(raw):
            requirements = False
            continue
        if len(raw) < 70 and _REQUIREMENTS.match(raw):
            requirements = True
            continue
        if not _NOT_THE_WORK.search(raw):
            text = re.sub(r"[,;:()]+", " , ", raw.lower()).replace("data warehouse", "datawarehouse")
            out.append((re.sub(r"[^a-z0-9+,]+", " ", text).strip(), requirements))
    return out


def family(title: str, description: str) -> RoleFamily | None:
    """The role type the description shows, or None when it doesn't show tech work. `title` (_plain'd)
    only settles close calls: a Test Engineer whose lines are half testing, half databases is qa."""
    if len(_POWER_GRID.findall((description or "").lower())) >= _POWER_GRID_MANY:
        return None
    lines: Counter[RoleFamily] = Counter()
    phrases: defaultdict[RoleFamily, set[str]] = defaultdict(set)
    tech = duties = other = 0
    for text, requirements in dict.fromkeys(_lines(description)):
        found = {code: m for code, rule in _EVIDENCE if (m := set(rule.findall(text)))}
        trade = len(set(_OTHER_TRADE.findall(text)))
        if trade and trade >= sum(len(m) for m in found.values()):
            other += 1
            continue
        if not found:
            continue
        tech += 1
        duties += not requirements
        for code, words in found.items():
            lines[code] += 1
            phrases[code] |= {w.removesuffix("s") for w in words}
    different = {w for words in phrases.values() for w in words}
    if sum(not (_EVERYDAY.fullmatch(w) or _EVERYDAY.fullmatch(w + "s")) for w in different) < MIN_STRONG:
        return None
    enough = tech >= MIN_LINES and len(different) >= MIN_PHRASES
    short = tech == MIN_LINES - 1 and len(different) >= SHORT_PHRASES and not other
    if not (enough or short) or duties < MIN_DUTIES or tech < MIN_LEAD * other or (duties == 1 and other):
        return None
    top = max(lines, key=lambda code: (lines[code], code == "hardware", len(phrases[code])))
    for words_in_title, code in _TITLE_HINTS:
        if top not in _TITLE_CANT_CHANGE and words_in_title.search(title) and lines[code] >= 2 and lines[code] * 2 >= lines[top]:
            return code
    return top
