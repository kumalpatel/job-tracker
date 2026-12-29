"""The normalized job every collector returns, plus the small helpers collectors share.

A collector turns one ATS's JSON into `NormalizedJob`s. `first_seen_at` / `last_seen_at`, status
and history are not here: storage owns those (see `db.py`).
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

Ats = Literal["greenhouse", "lever", "ashby", "workable", "workday"]
ATS_NAMES: tuple[Ats, ...] = ("greenhouse", "lever", "ashby", "workable", "workday")

EmploymentType = Literal["full_time", "part_time", "contract", "internship", "temporary", "unknown"]
EMPLOYMENT_TYPES: tuple[EmploymentType, ...] = (
    "full_time",
    "part_time",
    "contract",
    "internship",
    "temporary",
    "unknown",
)

SalaryPeriod = Literal["year", "month", "week", "day", "hour"]
SALARY_PERIODS: tuple[SalaryPeriod, ...] = ("year", "month", "week", "day", "hour")

RoleFamily = Literal[
    "software",
    "web",
    "mobile",
    "ai_ml",
    "data",
    "devops_cloud",
    "qa",
    "security",
    "it_systems",
    "networks",
    "hardware",
    "solutions_support",
    "analysis_projects",
    "ux_writing",
    "product_platform",
]
ROLE_FAMILIES: tuple[tuple[RoleFamily, str], ...] = (
    ("software", "Software"),
    ("web", "Web"),
    ("mobile", "Mobile"),
    ("ai_ml", "AI & ML"),
    ("data", "Data"),
    ("devops_cloud", "DevOps & cloud"),
    ("qa", "QA & testing"),
    ("security", "Security"),
    ("it_systems", "IT & systems"),
    ("networks", "Networks, telecom & data center"),
    ("hardware", "Hardware & electronics"),
    ("solutions_support", "Solutions & support"),
    ("analysis_projects", "Business analysis & projects"),
    ("ux_writing", "UX & technical writing"),
    ("product_platform", "Product & platform"),
)
"""(key, label) in display order. The key is stored in jobs.role_family and used in ?family= URLs."""

UNKNOWN_COMPANY = "Unknown company"
"""Company name stored when a source gives none (some Indeed results). Never used to match jobs."""


@dataclass(frozen=True)
class NormalizedJob:
    source: str
    """Where it was found: the ATS name for board jobs ("greenhouse"), or "indeed"."""
    ats: Ats | None
    external_id: str
    """The source's own id for the posting. Unique within a source."""
    company: str
    title: str
    locations: tuple[str, ...] = ()
    remote: bool = False
    employment_type: EmploymentType = "unknown"
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = None
    salary_period: SalaryPeriod | None = None
    posted_at: str | None = None
    """ISO-8601 UTC timestamp ("2026-12-18T15:04:05+00:00"), or None if the source gives none."""
    url: str | None = None
    apply_url: str | None = None
    description: str = ""
    """Plain text, paragraphs separated by blank lines."""
    role_family: RoleFamily | None = None
    """Filled by the filter phase, not by collectors."""
    listing_only: bool = False
    """Read from a list that gives only a title and a short location (Workday, for a title the filters
    drop anyway): no description. Never overwrites details stored earlier. Not stored itself."""
    not_reopened: bool = False
    """Still in its board's list, but its page wasn't opened, because it's already stored (Workday). It
    counts as seen, and nothing stored about the posting changes. Not stored itself."""
    half_read: bool = False
    """Listed twice, once per office, and only one of its pages could be read: what's stored about where
    it is stays. Not stored itself."""
    extra: dict = field(default_factory=dict, compare=False, repr=False)
    """Source-specific bits a later phase might want (department, team). Not stored yet."""


class CollectorError(Exception):
    """The board answered, but not in the shape we expect."""


# ---------------- Helpers ----------------

_BLOCK_TAGS = ("p", "div", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section")


def html_to_text(markup: str | None, *, unescape_first: bool = False) -> str:
    """Turn posting HTML into readable plain text.

    `unescape_first` is for Greenhouse, which sends its HTML entity-escaped (`&lt;p&gt;`).
    """
    if not markup:
        return ""
    if unescape_first:
        markup = html.unescape(markup)
    soup = BeautifulSoup(markup, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    for li in soup.find_all("li"):
        li.insert_before("\n• ")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for tag in soup.find_all(_BLOCK_TAGS):
        tag.insert_after("\n\n")
    return tidy_text(soup.get_text())


def tidy_text(text: str | None) -> str:
    """Collapse runs of spaces, trim each line, and keep at most one blank line between paragraphs."""
    if not text:
        return ""
    text = text.replace("\xa0", " ").replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t\f\v]+", " ", line).strip() for line in text.split("\n")]
    out: list[str] = []
    for line in lines:
        if line in ("", "•"):
            if out and out[-1] != "":
                out.append("")
            continue
        out.append(line)
    return "\n".join(out).strip()


def normalize_employment_type(raw: str | None) -> EmploymentType:
    """Map free-text commitment strings ("Full-time (remote)", "FullTime", "Temp Full-time") to one value.

    Matches whole words, so "Full-time - International" is not an internship and "Contemporary"
    is not temporary.
    """
    if not raw:
        return "unknown"
    # Split CamelCase (Ashby's "FullTime") and treat punctuation as spaces.
    t = re.sub(r"([a-z])([A-Z])", r"\1 \2", raw)
    t = re.sub(r"[^a-z]+", " ", t.lower()).strip()

    def has(pattern: str) -> bool:
        return re.search(rf"\b(?:{pattern})\b", t) is not None

    if has(r"intern|internship|co op|coop|apprentice(?:ship)?"):
        return "internship"
    if has(r"temp|temporary|seasonal"):
        return "temporary"
    if has(r"contract|contractor|freelance|contract to hire"):
        return "contract"
    if has(r"part time|parttime|part"):
        return "part_time"
    if has(r"full time|fulltime|full|permanent|regular"):
        return "full_time"
    return "unknown"


def clean_title(value: object) -> str | None:
    """Trim and collapse inner whitespace ("Tech Lead  Manager" → "Tech Lead Manager")."""
    if not isinstance(value, str):
        return None
    cleaned = re.sub(r"\s+", " ", value).strip()
    return cleaned or None


def safe_url(value: object) -> str | None:
    """Keep only absolute http(s) URLs; anything else (javascript:, relative, junk) becomes None."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    if parts.scheme in ("http", "https") and parts.netloc:
        return value
    return None


def to_utc_iso(value: object) -> str | None:
    """Parse an ISO date/datetime string, or epoch milliseconds, into an ISO-8601 UTC string."""
    if value is None or value == "":
        return None
    try:
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            dt = datetime.fromtimestamp(value / 1000, tz=UTC)
        elif isinstance(value, str):
            dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
        else:
            return None
        return dt.astimezone(UTC).isoformat(timespec="seconds")
    except (ValueError, OverflowError, OSError):
        return None


def unique_locations(values: list[object]) -> tuple[str, ...]:
    """Trim, drop empties and exact duplicates, keep order."""
    seen: dict[str, None] = {}
    for v in values:
        if isinstance(v, str):
            s = re.sub(r"\s+", " ", v).strip()
            if s:
                seen.setdefault(s, None)
    return tuple(seen)


def mentions_remote(*texts: str | None) -> bool:
    return any(t and re.search(r"\bremote\b", t, re.IGNORECASE) for t in texts)


@dataclass(frozen=True)
class StoredPosting:
    """A posting we already have the description of, so a run needn't open it again (db.stored_postings)."""

    title: str
    due: bool
    """It's its turn to be opened again, to notice an edit that kept its title."""


@dataclass(frozen=True)
class Skipped:
    """A posting we couldn't store because it came without a link, an id or a title. It's still open,
    so a stored job that could be this one isn't counted as missed (db.could_be_skipped)."""

    external_id: str | None = None
    title: str | None = None


def same_posting(key: str, number: str) -> bool:
    """Whether a posting's id is this number, or the "-1", "-2" a number posted twice gets."""
    return bool(number) and re.fullmatch(re.escape(number) + r"(?:-\d{1,2})?", key, re.IGNORECASE) is not None
