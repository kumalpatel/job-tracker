"""The wider title rules: every kind of tech job (docs/TECH_ROLES_PLAN.md, SPEC.md "Role families").

filters._classify reads a title with its own rules first, so a title they know never changes type
because of this module. Only a title they leave out comes here.

A title gets in when it matches a pattern in _RULES, which always needs a tech word next to the job
word ("network technician", never just "technician"), and none of these keep it out:

- _NEVER: a selling, hiring, leadership or office job, or part-time "flexible hours" work.
- _TRADE: another trade ("HVAC", "nurse", "warehouse"), unless the title also has a word that
  settles it as computing (_COMPUTING: "Servicenow Developer - Healthcare Claims").
- _FACTORY: building, factory and plant work, whatever else the title says, for the types whose
  words those jobs share (_SHARED).
- _AEROSPACE: rockets, vehicles, batteries and chip factories, unless the title has a word that
  settles it as electronics or software (_ELECTRONICS).

Too vague to place, so left out on purpose: plain "Test Engineer", "Field Engineer", "Project
Engineer", "Operations Engineer", "Electrical Engineer" (Kumal, Dec 2026).

Every text here is filters._plain'd: lowercase, punctuation as spaces.
"""

from __future__ import annotations

import re

from .models import RoleFamily


def _words(alternatives: str) -> re.Pattern[str]:
    return re.compile(rf"\b(?:{alternatives})\b")


# ---------------- What keeps a title out ----------------

_NEVER = _words(
    # Selling and hiring
    r"account (?:executives?|managers?|development|directors?)|business development|sales development|"
    r"(?<!pre )sales (?:executives?|representatives?|reps?|specialists?|recruiters?|managers?|directors?|trainees?|associates?|"
    r"operations|compensation|consultants?|advisors?|agents?)|bdrs?|sdrs?|sellers?|recruit\w*|sourcers?|talent|join our|"
    r"general (?:application|interest)|future opportunities|submit a|spontaneous applications?|deal desk|"
    r"marketing(?! (?:systems|technology|cloud))|commercial operations|gtm strategy|"
    # Leadership and programs (the level rule catches the usual words; these are the rest)
    r"distinguished|professionals|chief|svp|vp|rvp|avp|head|president|executive|leader|leadership|project manager|program manager|"
    r"partner(?! (?:engineer|solutions?|network))|"
    # Office, legal, money and people work
    r"counsel|attorney|paralegal|legal operations|title administrator|accounts payable|(?<!sap )payroll|benefits|claims|broker|eligibility|(?:sec|tax|financial|finance|regulatory|compliance) reporting|"
    r"credit support|warranty|(?<!sap )procurement|procure|sourcing|buyer|supplier|supply chain|vendor|compounding|fulfillment|"
    r"trust and safety|peer support|child support|receptionist|customer service representative|virtual assistant|"
    r"superintendent|foreman|instructional|quality documentation|writer content|curriculum|exam developer|training for writers|"
    # Guards and paperwork security
    r"(?:physical|industrial|facility|personnel|program|executive|event) (?:protection|security)|"
    r"security technology|gsoc|global security operations center|loss prevention|homeland security program|"
    # Drawing buildings, products and pictures
    r"bim|revit|graphic|motion graphics|game designer|trading card|industrial designer|landscape|interior|architectural|"
    r"apparel|fashion|sportswear|spaceport|sculptor|"
    # Not a full-time job
    r"(?:business|course|training|program|curriculum) developers?|product design engineers?|silicon valley|circuit court|wireless retail|voice ?over|voice (?:actor|coach)|"
    r"network (?:nurse|nursing|pharmacy|contracting|relations|development specialist)|rail network|fiber laser|doors?|roofing|paint|flooring|"
    r"lubricants?|furniture|potato|robotic surgery|electronics department|wireless store|chip scale|analog film|identity theft|"
    r"cloud (?:seeding|kitchen)|mobile home|epic rides|fitness|retail visual|offshore|small business lending|business valuation|"
    r"underwriters?|instructors?|veterinary|kitchen|flexible hours|intern|internship|extern|externship|1099"
)
_OT_SECURITY = _words(r"ot security")
"""Security of the control systems in a building or plant, which is computing."""
_CUSTOMER_SUPPORT = _words(r"customer support")
_TECH_SUPPORT = _words(r"technical|tech support|software|automation|sql|saas")
"""Customer support is a phone job unless the title says it's technical."""

_TRADE = _words(
    # Buildings, vehicles and machines
    r"hvac\w*|plumb\w*|weld\w*|carpent\w*|electricians?|automotive|auto|diesel|vehicles?|car|truck|driver|"
    r"mechanics?|mechanical|civil|structural|structures|geotech\w*|environmental|wastewater|water|chemical|chemistry|materials?|"
    r"composites?|propulsion|thermal|fluids?|aerodynamics|superintendent|estimator|construction|facilities|maintenance|"
    r"janitor\w*|custod\w*|manufacturing|production|assembly|machinist|cnc|cmm|cam|tooling|packaging|warehouse|logistics|"
    r"plc|scada|process controls?|automation and controls|automation controls|controls and automation|instrumentation|industrial|"
    r"power systems?|substation|mep|quality inspector|metrology|ndt|nde|surveillance|mining|geological|"
    # Health
    r"nurse|nursing|clinical|patient|therap\w*|behavioral|pharmacy|phlebotom\w*|medical|dental|surgical|biological|biology|"
    r"imaging|radiolog\w*|patholog\w*|laboratory|coder specialist|"
    # Money, law and people
    r"legal|accounting|accounts|tax|treasury|audit\w*|financial|finance|underwrit\w*|real estate|property|loan|mortgage|"
    r"insurance|billing|sales|guard|protective|patrol|event|teacher|tutor"
)
_COMPUTING = _words(
    r"software|it|cyber\w*|information security|information technology|cloud|data ?center|saas|sap|servicenow|salesforce|"
    r"workday|erp|epic|network|computer|applications?|web|digital forensics?|identity|sql|database|sales engineers?|pre ?sales|statistical programmers?|"
    r"firmware|embedded|technical writers?|ux|business analysts?"
)
"""Words that settle a title as computing even when it names another trade."""

_FACTORY = _words(
    r"mechanical|civil|structural|construction|electricians?|facilities|manufacturing|assembly|welding|cooling|chemical|"
    r"maintenance|automation and controls|automation controls|plc|scada|supplier|industrial|installer|power and infrastructure|"
    r"energy storage|energy management|building|hvac\w*|fire protection|fire alarm|vdc|power generation|battery|bess|solar|"
    r"substation|injection|tooling|packaging|warehouse automation|chassis|nvh|crash\w*|blades and vanes|factory|fastening|closures|"
    r"machine shop|sheet metal|valves|build reliability|build specialist|soldering|harness|optical technician|generators?"
)
_SHARED: frozenset[RoleFamily] = frozenset({"hardware", "networks", "software", "solutions_support", "qa", "ai_ml"})
_DEVICE_SOFTWARE = _words(r"embedded software|firmware")
"""Device software stays in even when it's for a factory ("Embedded Software Engineer, Manufacturing")."""
_GIS = _words(r"gis|arcgis")
"""Mapping software: "GIS Solution Engineer - Defense" sells to that industry, it isn't in it."""
_HARDWARE_SIDE: frozenset[RoleFamily] = frozenset({"hardware", "networks", "security"})

_AEROSPACE = _words(
    r"mission|weapons?|missiles?|spacecraft|flight|payload integration|satellite integration|launch|ground systems|"
    r"aerospace|warfighter|harness|loads|gnc|battery|bess|fuel|actuation|radar systems|power systems?|vehicle|"
    r"homologation|adas|railcar|yield|wafer|fab|module|process integration|safety engineer|electrical integration|"
    r"(?<!middleware )integration and test|build specialist|product (?:quality|safety|compliance|development|test) engineer|cost value|"
    r"capital solutions|targeting|provider network|configuration and change|quality systems|system safety|starlink aviation|"
    r"training specialist|onboarding|business operations analyst|furnace|data ?center (?:electrical|controls|security|cooling|"
    r"mechanical|facilities|reliability)|electrical power|building management|telemedicine|uas|drone|cabinet|calibration|soldering|"
    r"micro ?electronics process|workforce analytics|equipment engineer|appliance|optical|lithography|etch"
)
_ELECTRONICS = _words(r"software|firmware|embedded|avionics|rf|fpga|asic|it|cyber\w*|pcb\w*|electronics?|gis|technical writer")

# ---------------- What lets a title in ----------------

_PERSON = r"(?:engineers?|analysts?|specialists?|administrators?|admins?|technicians?|consultants?|associates?|developers?)"
_SOFTWARE_PRODUCTS = (
    r"sap|oracle|netsuite|workday|salesforce|maximo|servicenow|dynamics|peoplesoft|anaplan|hris|epic|erp|crm"
)

_RULES: tuple[tuple[RoleFamily, re.Pattern[str]], ...] = (
    ("security", _words(
        r"cyber ?security(?: [a-z0-9]+){0,5}|"
        r"cyber(?: [a-z0-9]+){0,3} (?:analysts?|engineers?|specialists?|operators?|assessors?|associates?|investigators?|responders?)|"
        r"information systems? security(?: officers?| specialists?| engineers?)?|information assurance(?: [a-z]+)*|isso|"
        r"(?:information|it|ot|network|cloud|application|data|systems?|platform|product|ai|ai ml|workday|sap|software) security "
        r"(?:[a-z]+ ){0,2}(?:engineers?|analysts?|specialists?|administrators?|consultants?|associates?|testers?|officers?|auditors?)|"
        r"(?:grc|siem|soar|soc(?! dft)|dfir|mdr|pki|iam|icam|dlp|sentinelone|splunk|cyberark|zero trust|edr|rmf|entraid)"
        r"(?: [a-z0-9]+){0,4} (?:engineers?|analysts?|specialists?|developers?|consultants?|administrators?|hunters?)|"
        r"governance risk (?:and )?compliance (?:engineers?|analysts?|specialists?)|"
        r"(?:microsoft )?identity (?:and access )?(?:management )?(?:[a-z]+ )?(?:engineers?|analysts?|administrators?|specialists?|consultants?)|"
        r"malware analysts?|security field engineers?|email security technicians?|cisco identity services(?: [a-z]+)*|"
        r"security controls? assessors?|attack sensing(?: [a-z]+)*|(?:it|soc 2|ot ics scada|cybersecurity) auditors?|"
        r"penetration test(?:er|ing)?(?: engineers?)?|pen ?testers?|red team(?: engineers?)?|"
        r"threat (?:hunt\w*|intel\w*|detection)(?: [a-z]+)? (?:analysts?|engineers?|specialists?|hunters?)|threat hunters?|"
        r"cloud forensic (?:[a-z]+ )?(?:investigators?|responders?|analysts?)|digital forensics?(?: [a-z0-9]+){0,4}|"
        r"incident response(?: [a-z]+){0,2} (?:specialists?|consultants?|engineers?|analysts?)|"
        r"security (?:and firewall )?engineers?|security (?:response|modernization) (?:engineers?|specialists?)|"
        r"security (?:operations|compliance|automation|testing|risk and compliance)(?: [a-z]+){0,2} "
        r"(?:engineers?|analysts?|specialists?|associates?)|security (?:researchers?|scientists?|advisors?)|detection engineers?|"
        r"quantum security(?: [a-z]+)*|enterprise security (?:[a-z]+ )?analysts?|data privacy (?:analysts?|engineers?|specialists?)|"
        r"vuln\w* (?:assessment |remediation |management )?(?:analysts?|engineers?|specialists?)|"
        r"dev ?sec ?ops engineers?|secdevops engineers?|computer network defense analysts?"
    )),
    ("hardware", _words(
        r"(?:embedded|firmware)(?: [a-z0-9+]+){0,4} (?:engineers?|developers?|technicians?)|"
        r"(?:engineers?|developers?)(?: [a-z0-9+]+){0,3} (?:embedded|firmware)|"
        r"(?:hardware|electronics?|fpga|asic|rtl|soc|vlsi|circuit|analog|mixed signal|signal integrity|rf|rfic|"
        r"radio frequency|antenna|microwave|microelectronics|silicon|chip|digital design|digital verification|design verification|"
        r"physical design|dft|emulation|avionics|dsp|wi fi|wireless|robotics?|mechatronics)(?: [a-z0-9+]+){0,4} "
        r"(?:engineers?|engineering|developers?|designers?|technicians?|specialists?)|"
        r"pcba?(?: (?!process|technician)[a-z0-9+]+){0,4} (?:engineers?|designers?)|(?:rfic|analog ic|ic) (?:layout |design )?designers?|engineer (?:i |ii )?(?:pcb|rf|fpga|asic|avionics|electronics)|"
        r"robotics? operator|electrical (?:test|hardware) (?:technician|engineer)|electrical engineering technician|server test engineers?"
    )),
    ("networks", _words(
        r"data ?center(?: [a-z0-9]+){0,2} (?:technicians?|techs?|operators?|administrators?|specialists?|engineers?)|dc tech|dcim [a-z]+|"
        r"engineering operations technicians?(?= .*\b(?:infraops|data ?center)\b)|"
        r"(?:network|networking|wan|sd wan|voip|voice|telecom|telecommunications?|fiber|osp|outside plant|noc|hfc|broadband|cable|"
        r"low voltage|structured cabling)(?: (?!sales\b)[a-z0-9]+){0,4} "
        r"(?:engineers?|technicians?|techs?|administrators?|specialists?|analysts?|installers?|designers?|operators?)|"
        r"(?:ict|information and communications technology) (?:[a-z]+ )?(?:consultants?|designers?|engineers?|technicians?|specialists?)|"
        r"smart hands|field (?:service |support )?(?:network|it|telecom) (?:technician|engineer)s?"
    )),
    ("ux_writing", _words(
        r"(?:ux|ui|user experience|user interface|ui ux|ux ui|interaction|product|web|digital product|servicenow|agent experience) "
        r"(?:[a-z]+ )?(?:designers?|design|researchers?|writers?)|"
        r"web and digital interface designers?|ux ui conversion specialists?|conversation designers?|content designers?|visual designers?|"
        r"service designers?|usability (?:analysts?|specialists?)|"
        r"technical writ(?:ers?|ing)|technical editors?|scientific and technical editors?|"
        r"(?:developer )?documentation (?:writers?|engineers?|specialists?)|api writers?|"
        r"technical (?:documentation|content) (?:specialists?|developers?|writers?|editors?)|"
        r"accessibility (?:specialists?|analysts?|engineers?|testers?)"
    )),
    ("data", _words(
        r"data (?:entry|annotat\w*|and annotation|label\w*|governance|quality|conversion|migration|operations|integrity|reliability|"
        r"visualization|management|modeler|modeling|steward|delivery|infra|infrastructure|platform|reporting|processing|"
        r"specialists?|associates?|technicians?|coordinators?|custodians?|ii|mesh)(?: [a-z0-9]+){0,3} ?"
        r"(?:engineers?|analysts?|specialists?|clerks?|operators?|developers?|consultants?|associates?|technicians?|stewards?|coordinators?|sme)?|"
        r"(?:data |machine learning |generative ai |ai )?annotators?|"
        r"(?:database|databricks|snowflake|sql|oracle database|etl|bi|power bi|tableau|sas|analytics|insights|visualization|reporting)"
        r"(?: [a-z]+){0,2} (?:engineers?|developers?|programmers?|analysts?|admins?|specialists?|consultants?|associates?)|"
        r"(?:clinical )?(?:database|statistical|sas) programmers?|"
        r"data analytics(?: [a-z]+){0,3}|gis (?!solutions?\b)(?:[a-z]+ )?(?:analysts?|specialists?|technicians?|developers?|engineers?)|"
        r"data science (?:[a-z]+ )?(?:practitioners?|associates?)|master data (?:[a-z]+ )?(?:analysts?|specialists?|engineers?|consultants?)"
    )),
    ("ai_ml", _words(
        r"(?:ai|ml|machine learning|llm|agents?|agentic|machine vision|computer vision|perception|knowledge|context) "
        r"(?:[a-z]+ )?(?:engineers?|developers?|scientists?|researchers?)|(?:ai )?machine learning engineering|"
        r"(?:ai|ml) (?:workflow|automation|applications?|implementation|solutions?|quality|and evals|safety|product support)"
        r"(?: [a-z]+){0,2} (?:specialists?|analysts?|consultants?|engineers?)|"
        r"applied ai (?:analysts?|associates?|specialists?|consultants?|rotational [a-z]+)|ai (?:analysts?|specialists?|consultants?)|forward deployed ai accelerators?"
    )),
    ("devops_cloud", _words(
        r"cloud(?: [a-z0-9]+){0,4} (?:engineers?|administrators?|admins?|specialists?|analysts?|consultants?|technicians?)|"
        r"cloudops engineers?|cloud (?:sys|system) admins?|"
        r"(?:openshift|terraform|azure|aws|gcp|virtualization|vmware|virtual machine)(?: [a-z]+){0,3} "
        r"(?:engineers?|administrators?|specialists?|consultants?)|(?:microsoft )?azure infrastructure|"
        r"ci cd (?:[a-z]+ )?engineers?|release train engineers?|"
        r"(?:dynatrace )?deployment automation engineers?|infrastructure (?:specialists?|analysts?)"
    )),
    ("qa", _words(
        r"qa (?:[a-z]+ )?(?:engineers?|engineering|testers?|analysts?|coordinators?)|qe (?:automation )?engineers?|"
        r"test engineers? (?:cloud|data|software)(?: [a-z]+)*|"
        r"(?:software|web|app|application|functional|user acceptance|uat|independent|servicenow|sap|sap functional|aws test auto|cloud|"
        r"firmware|oracle|automation) (?:quality |test |testing )*"
        r"(?:testers?|testing (?:analysts?|engineers?)|test (?:engineers?|analysts?|execution))|"
        r"middleware (?:[a-z]+ ){0,2}test engineers?|quality analysts? testers?|test automation(?: [a-z]+)*|"
        r"software development test engineers?|(?:robotics )?data collection testers?|(?:video )?game testers?"
    )),
    ("web", _words(
        r"(?:magento|webflow|wordpress|ui ux|web|cms|drupal|web sdk|servicenow ui ux) "
        r"(?:developers?|engineers?|administrators?|specialists?|masters?|coordinators?)|webmasters?"
    )),
    ("mobile", _words(r"(?:mobile|android ios|ios android)(?: (?!application|device|technology)[a-z]+){0,2} (?:engineers?|developers?)")),
    ("solutions_support", _words(
        r"(?:(?:technical )?solutions? |implementation |integrations? |data migration |deployment |arcgis )(?:[a-z0-9]+ ){0,3}"
        r"(?:consultants?|engineers?|analysts?|advisors?)|(?:gis|technical|software) (?:[a-z]+ )?(?:solutions?|integration|implementation) specialists?|"
        r"solutions consulting associates?|associate consultants? (?:[a-z]+ ){0,5}(?:technology|crm|data)(?: [a-z]+)*|"
        r"(?:healthcare )?tech(?:nology)? consultants?|client technical solutioners?|"
        r"technical (?:[a-z0-9]+ ){0,3}consultants?|consultants? technical|"
        r"technical (?:services|release|solutions) (?:engineers?|specialists?|analysts?)|technical analysts?|"
        r"(?:pre ?)?sales (?:[a-z]+ )?engineers?|pre ?sales (?:solutions? |technical )?(?:consultants?|specialists?|analysts?)|"
        r"technical presales(?: [a-z]+)?|"
        r"(?:customer(?! engagement)|partner|field applications?|demo(?: experience)?|success|escalation|migration|"
        r"technical services|service activation|deployment|developer relations|developer experience|forward deployed(?: [a-z]+)?|"
        r"gtm|support|healthshare|developer) engineers?|"
        r"(?:enterprise|corporate|gtm|ai|ai native|associate|junior|security|cloud|web) applications? engineers?|applications? engineers? corporate systems|forward deployed (?:developers?|strategists?)|ai forward deployed strategists?|"
        r"developer (?:advocates?|evangelists?)|deployment strategists?|field deployment analysts?|deployment advisors?|"
        r"technical customer support (?:specialists?|representatives?|analysts?|associates?)|"
        r"technical (?:support|solutions?|services?)(?: [a-z]+){0,2} "
        r"(?:agents?|representatives?|experts?|specialists?|reps?|analysts?|assistants?)|"
        r"(?:software|product|customer|applications?|sql|ai product|systems?|platform|platform and operations|technology|pos|gis|client|"
        r"premium|infrastructure) support (?:[a-z]+ )?(?:specialists?|analysts?|technicians?|engineers?|representatives?)|"
        r"(?:level|tier) (?:1|2|i|ii)(?: and 3)? support (?:analysts?|specialists?|technicians?)|"
        r"support analysts? (?:level (?:1|2)|(?:i|ii|l|ll) (?:gis|infrastructure))|"
        r"support engineering(?: [a-z]+)+|solution engineering(?: [a-z]+)*|professional services (?:[a-z]+ ){0,3}(?:consultants?|engineers?)"
    )),
    ("it_systems", _words(
        r"it generalists?|it (?!recruit|procure|vendor|category|sourc|audit)(?:[a-z0-9]+ ){0,3}"
        r"(?:specialists?|technicians?|techs?|engineers?|analysts?|administrators?|admins?|associates?|supporter|assistants?|"
        r"representatives?|consultants?)|managed it services(?: [a-z]+)*|(?:its|(?:its|ot) technology) (?:specialists?|technicians?)|ot technicians?(?= operational technology)|"
        r"information technology(?: [a-z]+){0,3} (?:specialists?|analysts?|technicians?|associates?|engineers?)|"
        r"tech support(?: [a-z]+)?|(?<!veterinary )(?<!kitchen )(?<!store )support tech(?:nicians?)?|technology support (?:specialists?|assistants?|technicians?|analysts?)|"
        r"technology services (?:[a-z]+ )?(?:engineers?|technicians?|specialists?)|"
        r"(?:service|help) ?desk (?:[a-z0-9]+ ){0,4}(?:administrators?|agents?|specialists?|technicians?|analysts?|engineers?)|"
        r"analysts? service desk|citrix system administration|computer operators?|mobile device management specialists?|"
        r"field tech support specialists?|"
        r"(?:sys|linux|unix|windows|exchange|m365|office 365|microsoft 365|sharepoint|storage|backup and storage|citrix|endpoint|"
        r"desktop|workplace|mobile device|mobility|cmdb|itam|servicenow|salesforce|workday|netsuite|peoplesoft|sap|anaplan|erp|crm|"
        r"epic|oracle|procore|systems integration|acas|jira|cad|lms|hmis|splunk|"
        r"runmyjobs)(?: [a-z0-9]+){0,3} (?:administrators?|admins?|engineers?)|"
        r"(?:business )?applications? (?:administrators?|admins?)|(?:sharepoint|systems?) configuration specialists?|(?:ehr|learning technology|legal technology) specialists?|ehr (?:systems? )?administrators?|"
        r"(?:systems? (?:administration|support)|applications? support|computer|desktop|field tech|pc|av|audio ?visual) "
        r"(?:repair )?(?:and )?(?:support )?(?:specialists?|technicians?|techs?)|(?:av|audio ?visual)(?: and event)? (?:engineers?|technicians?)|"
        r"field (?:service|support|tech\w*) (?:it )?(?:computer|desktop) technicians?|is support specialists?|"
        r"mobile technology and support technicians?"
    )),
    ("analysis_projects", _words(
        r"business (?:systems? |process |technology |applications? |requirements |intelligence )?(?!(?:banking|credit|tax|loan|valuation|insurance) )(?:[a-z]+ )?analysts?|"
        r"(?:systems?|applications?|interface|integration|functional|techno functional|implementation|configuration|crm|erp|hris|"
        r"workday|epic|cmdb|platform|software|dms it functional)(?: [a-z0-9]+){0,3} (?:analysts?|consultants?)|ehr clinical apps analysts?|"
        rf"(?:{_SOFTWARE_PRODUCTS})(?: [a-z0-9]+){{0,9}} (?:consultants?|analysts?|testers?|expert)|"
        r"(?:it|technical|technology|software|digital|erp) (?:[a-z]+ )?(?:project|program) (?:[a-z]+ )?"
        r"(?:coordinators?|analysts?|administrators?|specialists?)|(?:it|technical) (?:project|program)s? coordinators?|"
        r"specialist it projects|scrum masters?|product owners?|"
        r"agile (?:[a-z]+ )?(?:coach|analyst|coordinator)|pmo analysts?|integration ba|technology controls (?:[a-z]+ ){0,2}analysts?"
    )),
    ("software", _words(
        r"(?:new graduate |associate |junior )?engineers? (?:i |ii )?(?:security |aerospace )?software(?: [a-z0-9]+)*|"
        r"computer (?:scientists?|programmers?)|power ?apps (?:sme|specialists?)|research computing engineers?|software applications? specialists?|"
        r"software(?: [a-z]+){0,3} (?:engineers?|engineering|developers?|programmers?|analysts?)|computational geometers?|"
        r"founding (?:[a-z]+ )?engineers?|product builders?|"
        r"(?:it |business |software |process |workflow )?automation (?:and orchestration )?engineers?|products? lifecycle developers?|"
        r"(?:it|as400|rpg|edi|hpc|mainframe|cobol|rpa|icertis|ebs|applications?|appian|bmc remedy|cno|microsoft|mixed reality|enterprise|blockchain|pega|powerapps|power apps|power platform|salesforce|servicenow|sap|abap|"
        r"fiori|oracle|soa|nx|mss|facets|murex|unity|gis|splunk|siem|crm|flight software|workday system|peoplesoft|filemaker|etl|"
        r"integration|sharepoint|catalog|graph|digital tools|business automation|business technologies|netsuite|simulation|algorithms?|"
        r"growth|creative technology|platform|privacy|search|data)(?: ?[a-z0-9]+){0,5} (?:developers?|programmers?)|"
        r"(?:blockchain|catalog|graph|digital tools|creative technology|business technologies|netsuite|simulation|algorithms?|growth|privacy|search|rtls) engineers?|"
        r"(?:developers?|programmers?) (?:jr|ii|i|1|2|junior)|creative technologists?"
    )),
)


def family(title: str, head: str, *, ambiguous: bool = False) -> RoleFamily | None:
    """The role type of a title filters' own rules leave out. Both texts are filters._plain'd;
    `head` is the title before its first comma, dash, bracket or |, and is read first. `ambiguous`:
    those rules matched it but it reads as hardware or non-software ("Integration Engineer -
    Defense"), so only the types in _HARDWARE_SIDE may still take it ("Wireless Systems Engineer")."""
    if (_NEVER.search(title) and not _OT_SECURITY.search(title)) or (_CUSTOMER_SUPPORT.search(title) and not _TECH_SUPPORT.search(title)):
        return None
    if _TRADE.search(title) and not _COMPUTING.search(title):
        return None
    factory = bool(_FACTORY.search(title)) and not _DEVICE_SOFTWARE.search(title)
    aerospace = bool(_AEROSPACE.search(title))
    electronics = bool(_ELECTRONICS.search(title))
    for text in (head, title) if head != title else (title,):
        for code, rule in _RULES:
            if not rule.search(text):
                continue
            if ambiguous and code not in _HARDWARE_SIDE and not _GIS.search(title):
                return None
            if factory and (code in _SHARED or (ambiguous and code == "security" and not _OT_SECURITY.search(title))):
                return None
            if aerospace and (not electronics or code == "solutions_support"):
                return None
            return code
    return None
