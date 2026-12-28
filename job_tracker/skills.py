"""A fixed vocabulary of tech skills, with aliases, and finding them in text.

Used both ways: on the resume (what Kumal has) and on a job (what it asks for, including skills he
doesn't have). Each skill has one canonical name, shown in reasons and red flags.

Each skill has strong aliases (case-insensitive, always count: "ReactJS", "golang", "Apache Spark")
and weak ones: names that are also everyday words or places ("React to incidents", "Go/No-Go",
"Spark curiosity", "Swift Transportation", "Cypress, TX"). A weak alias is case-sensitive and only
counts when another skill that counted sits within NEAR characters, as in a list of tools
("Python, R and SQL"). A skill whose only mentions are weak, with nothing tech nearby, isn't found.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass, field

NEAR = 60
"""How close (in characters) a weak mention must be to a skill that counted."""


@dataclass(frozen=True)
class Skill:
    name: str
    strong: re.Pattern[str] | None
    weak: re.Pattern[str] | None = field(default=None)
    vouches: bool = True
    """Whether a mention lets the weak names near it count. Not for a skill in everyday words: "Swift
    and accurate data entry" isn't the language."""


_LEFT = r"(?<![A-Za-z0-9+#.\-])"
_RIGHT = r"(?![A-Za-z0-9+#])"
"""Skill boundaries. Wider than \\b so "C#", "C++", ".NET" and "Node.js" match whole, "MySQL" doesn't
count as "SQL" and "Objective-C" isn't "C". (GitHub and GitLab are aliases of Git on purpose.)"""


def _compile(aliases: Iterable[str], flags: int) -> re.Pattern[str] | None:
    alts = "|".join(aliases)
    return re.compile(f"{_LEFT}(?:{alts}){_RIGHT}", flags) if alts else None


def _skill(name: str, *strong: str, weak: Iterable[str] = (), vouches: bool = True) -> Skill:
    if not strong and not weak:
        strong = (re.escape(name),)
    return Skill(name, _compile(strong, re.IGNORECASE), _compile(weak, 0), vouches)


VOCABULARY: tuple[Skill, ...] = (
    # Languages
    _skill("Python", r"python3?"),
    _skill("Java", r"java(?!\s*script)"),
    _skill("JavaScript", r"java\s*script", r"es6", r"ecmascript", weak=[r"JS"]),
    _skill("TypeScript", r"type\s*script"),
    _skill("C#", r"c#", r"c\s+sharp"),
    _skill("C++", r"c\+\+", r"cpp"),
    _skill("C", r"c(?=\s*/\s*c\+\+)", r"c programming", r"c language", weak=[r"C(?![/'’&]|\s*-)"]),
    _skill("Go", r"golang", r"go programming", r"go language", weak=[r"Go(?![/'’-])"]),
    _skill("Rust", weak=[r"Rust"]),
    _skill("Ruby", r"ruby(?! on rails)"),
    _skill("PHP", r"php"),
    _skill("Kotlin", r"kotlin"),
    _skill("Swift", r"swift\s*ui", r"swift programming", weak=[r"Swift"]),
    _skill("Objective-C", r"objective[- ]?c"),
    _skill("Scala", r"scala"),
    _skill("R", r"r programming", r"rstudio", r"r language", weak=[r"(?<!\()R(?![/'’&.)-])"]),
    _skill("SQL", r"sql", r"t-sql", r"pl/sql"),
    _skill("Bash", r"bash", r"shell scripting", r"shell scripts?"),
    _skill("PowerShell", r"powershell"),
    _skill("Dart", weak=[r"Dart"]),
    _skill("Elixir", r"elixir"),
    _skill("Perl", r"perl"),
    _skill("MATLAB", r"matlab"),
    # Web
    _skill("HTML", r"html5?"),
    _skill("CSS", r"css3?", r"scss", r"sass"),
    _skill("React", r"react\.?js", r"react hooks", weak=[r"React(?!\s*native)"]),
    _skill("Next.js", r"next\.?js"),
    _skill("Node.js", r"node\.?js", weak=[r"Node"]),
    _skill("Express", r"express\.?js", weak=[r"Express"]),
    _skill("Angular", r"angular(?:\.?js)?"),
    _skill("Vue", r"vue(?:\.?js)?"),
    _skill("Svelte", r"svelte(?:kit)?"),
    _skill("Tailwind CSS", r"tailwind(?:\s*css)?"),
    _skill("Redux", r"redux"),
    _skill("GraphQL", r"graphql"),
    _skill("REST APIs", r"restful", r"rest\s*apis?", r"rest\s*services?", r"rest\s*endpoints?", weak=[r"REST"]),
    _skill("Django", r"django"),
    _skill("Flask", r"flask"),
    _skill("FastAPI", r"fast\s*api"),
    _skill("Spring", r"spring\s*boot", r"spring\s*framework", r"spring\s*mvc"),
    _skill(".NET", r"\.net(?:\s*core)?", r"asp\.net", r"vb\.net", r"dotnet"),
    _skill("Ruby on Rails", r"ruby on rails", weak=[r"Rails"]),
    _skill("Laravel", r"laravel"),
    _skill("jQuery", r"jquery"),
    _skill("Webpack", r"webpack"),
    _skill("Three.js", r"three\.?js"),
    _skill("WebGL", r"webgl"),
    # Mobile
    _skill("React Native", r"react\s*native"),
    _skill("Flutter", r"flutter"),
    _skill("iOS", r"ios"),
    _skill("Android", r"android"),
    # Data & AI
    _skill("PostgreSQL", r"postgres(?:ql)?"),
    _skill("MySQL", r"mysql"),
    _skill("SQL Server", r"sql\s*server", r"mssql"),
    _skill("Oracle", r"oracle\s*(?:db|database|sql)", weak=[r"Oracle"]),
    _skill("MongoDB", r"mongo(?:db)?"),
    _skill("Redis", r"redis"),
    _skill("Elasticsearch", r"elastic\s*search", r"opensearch"),
    _skill("DynamoDB", r"dynamo\s*db"),
    _skill("Snowflake", weak=[r"Snowflake"]),
    _skill("BigQuery", r"big\s*query"),
    _skill("Redshift", r"redshift"),
    _skill("Databricks", r"databricks"),
    _skill("Spark", r"apache\s*spark", r"pyspark", r"spark\s*(?:sql|streaming)", weak=[r"Spark"]),
    _skill("Kafka", r"kafka"),
    _skill("Airflow", r"apache\s*airflow", weak=[r"Airflow"]),
    _skill("dbt", r"dbt"),
    _skill("Pandas", r"pandas"),
    _skill("NumPy", r"numpy"),
    _skill("scikit-learn", r"scikit[- ]?learn", r"sklearn"),
    _skill("PyTorch", r"pytorch"),
    _skill("TensorFlow", r"tensorflow", r"keras"),
    _skill("LLMs", r"llms?", r"large language models?", r"gpt", r"generative ai", r"gen\s*ai"),
    _skill("Machine learning", r"machine learning"),
    _skill("Tableau", r"tableau"),
    _skill("Power BI", r"power\s*bi"),
    _skill("Looker", weak=[r"Looker"]),
    _skill("Excel", r"microsoft excel", r"ms excel", r"excel spreadsheets?", weak=[r"Excel(?!\s+(?:in|at)\b)"]),
    _skill("ETL", r"etl", r"elt"),
    # Cloud & DevOps
    _skill("AWS", r"aws", r"amazon web services"),
    _skill("Azure", r"azure"),
    _skill("GCP", r"gcp", r"google cloud(?:\s*platform)?"),
    _skill("Docker", r"docker"),
    _skill("Kubernetes", r"kubernetes", r"k8s", r"eks", r"aks", r"gke"),
    _skill("Terraform", r"terraform"),
    _skill("Ansible", r"ansible"),
    _skill("CI/CD", r"ci\s*/\s*cd", r"continuous (?:integration|delivery|deployment)"),
    _skill("Jenkins", weak=[r"Jenkins"]),
    _skill("GitHub Actions", r"github actions"),
    _skill("Git", r"git", r"github", r"gitlab", r"bitbucket"),
    _skill("Linux", r"linux", r"unix", r"ubuntu", r"rhel", r"red\s*hat\s*(?:linux|enterprise)"),
    _skill("Serverless", r"serverless", r"aws lambda", r"lambda functions?", weak=[r"Lambda"]),
    _skill("Prometheus", r"prometheus"),
    _skill("Grafana", r"grafana"),
    _skill("Datadog", r"datadog"),
    # Testing
    _skill("Pytest", r"pytest"),
    _skill("Jest", r"jest"),
    _skill("Selenium", r"selenium"),
    _skill("Cypress", r"cypress\.io", weak=[r"Cypress(?!,\s*(?:TX|Texas|CA|California))"]),
    _skill("Playwright", weak=[r"Playwright"]),
    _skill("JUnit", r"junit"),
    _skill("Postman", weak=[r"Postman"]),
    # IT, security, networking
    _skill("Active Directory", r"active directory", r"entra(?:\s*id)?"),
    _skill("Windows Server", r"windows server"),
    _skill("Microsoft 365", r"microsoft 365", r"office 365", r"m365", r"o365"),
    _skill("Networking", r"tcp/ip", r"dns", r"dhcp", r"vpn", r"lan/wan", r"routing and switching"),
    _skill("Cisco", r"cisco", r"ccna"),
    _skill("ServiceNow", r"servicenow"),
    _skill("SIEM", r"siem", r"splunk", r"microsoft sentinel", weak=[r"Sentinel"]),
    _skill("Jira", r"jira"),
    _skill("Salesforce", r"salesforce"),
    # Security and compliance. Names of standards and tools, not words from every posting's small
    # print ("HIPAA training", "compliance", "security clearance").
    _skill("NIST", r"nist(?:\s*(?:sp\s*)?800-\d+\w*)?", r"800-53", r"800-171", vouches=False),
    _skill("FedRAMP", r"fedramp", vouches=False),
    _skill("CMMC", r"cmmc", vouches=False),
    _skill("SOC 2", r"soc\s*2", vouches=False),
    _skill("ISO 27001", r"iso(?:/iec)?\s*27001", vouches=False),
    _skill("PCI DSS", r"pci[- ]?dss", vouches=False),
    _skill("STIGs", r"stigs", weak=[r"STIG"], vouches=False),
    _skill("Vulnerability scanning", r"vulnerability scan(?:s|ning|ners?)", r"nessus", r"tenable\.(?:io|sc)", r"qualys", weak=[r"Tenable"], vouches=False),
    _skill("Identity & access", r"okta", r"saml", r"identity and access management", r"identity & access management", vouches=False),
    _skill("Firewalls", r"firewalls?", r"palo alto networks", r"fortinet", r"fortigate", vouches=False),
    # Networks, telecom and data centers
    _skill("Routing protocols", r"bgp", r"ospf", r"eigrp"),
    _skill("Juniper", r"junos", r"juniper networks", weak=[r"Juniper"], vouches=False),
    _skill("Fiber optics", r"fib(?:er|re)[- ]optics?", r"otdr", r"fib(?:er|re) splicing", vouches=False),
    _skill("Structured cabling", r"structured cabling", r"cat\s*[56]e?a? cabl(?:e|es|ing)", vouches=False),
    _skill("VoIP", r"voip", r"sip trunk(?:s|ing)?", vouches=False),
    _skill("Wireshark", r"wireshark"),
    # Hardware and electronics
    _skill("Verilog", r"(?:system\s*)?verilog"),
    _skill("VHDL", r"vhdl"),
    _skill("FPGA", r"fpgas?"),
    _skill("PCB design", r"pcb (?:design|layout)", r"altium(?: designer)?", r"kicad", r"orcad"),
    _skill("RTOS", r"(?:free)?rtos", r"real[- ]time operating systems?", r"vxworks", r"zephyr rtos"),
    _skill("Microcontrollers", r"microcontrollers?", r"stm32", r"arm cortex\S*"),
    _skill("I2C/SPI", r"i2c", r"i²c", weak=[r"SPI", r"UART", r"CAN bus"]),
    _skill("Oscilloscopes", r"oscilloscopes?", r"logic analy[sz]ers?", r"spectrum analy[sz]ers?", vouches=False),
    _skill("Soldering", r"soldering", vouches=False),
    _skill("LabVIEW", r"labview"),
    # UX and technical writing
    _skill("Figma", r"figma(?!\s*https?:|\.com)", vouches=False),  # not a customer list ("Ramp, Figma https://…")
    _skill("Wireframing", r"wire\s?fram(?:es?|ing)", vouches=False),
    _skill("User research", r"user research", r"usability (?:testing|tests?|studies)", vouches=False),
    _skill("Adobe Creative Cloud", r"adobe creative (?:cloud|suite)", r"photoshop", r"adobe illustrator", r"adobe xd", r"indesign", vouches=False),
    _skill("Technical documentation", r"technical writing", r"api documentation", r"docs[- ]as[- ]code", r"madcap(?: flare)?", r"framemaker", vouches=False),
    # Business analysis and data entry
    _skill("Requirements gathering", r"requirements? (?:gathering|elicitation)", r"(?:gather|elicit)(?:ing)? (?:\w+ ){0,3}requirements", vouches=False),
    _skill("Process mapping", r"process (?:mapping|maps)", r"bpmn", r"visio", vouches=False),
    _skill("User acceptance testing", r"user acceptance test(?:s|ing)?", weak=[r"UAT"], vouches=False),
    _skill("SAP", r"s/4\s*hana", r"sap (?:erp|ecc|hana|fico|mm|sd|ewm)", weak=[r"SAP"], vouches=False),
    _skill("SharePoint", r"sharepoint", vouches=False),
    _skill("Power Platform", r"power platform", r"power\s*apps", r"power automate", vouches=False),
    _skill("Data entry", r"data entry", vouches=False),
    _skill("Data annotation", r"data (?:annotation|labell?ing)", vouches=False),
    _skill("Data governance", r"data governance", vouches=False),
    _skill("GIS", r"arcgis", r"qgis", r"geographic information systems?", vouches=False),
    # Other
    _skill("Unity", r"unity\s*3d", r"unity engine", weak=[r"Unity"]),
    _skill("Unreal Engine", r"unreal(?:\s*engine)?"),
    _skill("AR/VR", r"ar/vr", r"augmented reality", r"virtual reality", r"hololens", r"mixed reality"),
)

_BY_NAME = {s.name.lower(): s for s in VOCABULARY}


def by_name(name: str) -> Skill | None:
    return _BY_NAME.get(name.lower())


def literal(name: str) -> Skill:
    """A skill the vocabulary doesn't know, matched by its exact name (case-insensitive)."""
    return _skill(name, re.escape(name))


def known(item: str, vocabulary: Iterable[Skill] = VOCABULARY) -> bool:
    """The vocabulary has a skill for this name, by a strong or a weak alias ("React" on its own)."""
    return any(p is not None and p.fullmatch(item.strip()) for s in vocabulary for p in (s.strong, s.weak)) or bool(
        find_skills(item, vocabulary)
    )


def signature(vocabulary: Iterable[Skill]) -> str:
    """Changes whenever any skill or pattern changes (used to invalidate cached matches)."""
    h = hashlib.sha256(str(NEAR).encode())
    for s in vocabulary:
        h.update(b"\1" if s.vouches else b"\0")
        for p in (s.strong, s.weak):
            h.update(f"{s.name}\0{p.pattern if p else ''}\0{p.flags if p else 0}\n".encode())
    return h.hexdigest()


def find_skills(text: str, vocabulary: Iterable[Skill] = VOCABULARY) -> list[str]:
    """Canonical names of the skills the text mentions, in order of first mention."""
    if not text:
        return []
    vocabulary = tuple(vocabulary)
    first: dict[str, int] = {}
    spans: list[tuple[int, int]] = []
    for skill in vocabulary:
        if skill.strong is None:
            continue
        for m in skill.strong.finditer(text):
            first.setdefault(skill.name, m.start())
            if skill.vouches:
                spans.append(m.span())

    # Weak mentions: accepted when near something accepted; repeat so a list of them can chain
    # off one strong mention ("Python, R, Go").
    pending = [
        (skill.name, m.span()) for skill in vocabulary if skill.weak is not None for m in skill.weak.finditer(text)
    ]
    changed = True
    while pending and changed:
        changed = False
        rest = []
        for name, (start, end) in pending:
            if any(s - NEAR <= end and start <= e + NEAR for s, e in spans):
                first[name] = min(first.get(name, start), start)
                spans.append((start, end))
                changed = True
            else:
                rest.append((name, (start, end)))
        pending = rest
    return [name for name, _ in sorted(first.items(), key=lambda kv: kv[1])]
