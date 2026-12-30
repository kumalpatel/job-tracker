"""Indeed, through the open-source `python-jobspy` library (Indeed only; SPEC.md Sources #2).

One run = the daily search terms, then that day's third of the wider ones (TURNS), × every place. Results from different searches that share an Indeed
job key are folded into one job.

- JobSpy talks to Indeed's own API, so it does not go through `PoliteFetcher` (no robots.txt
  check). Kept polite by volume instead: one search at a time with a pause between them (39 terms ×
  2 places = 78 searches, about 6 minutes).
- JobSpy reports a failed search in `df.attrs["errors"]` instead of raising; that becomes an error.
- The first error stops Indeed for the rest of the run, with no retry: it may be a block. What the
  earlier searches found is kept. The daily terms go first, so a stop costs the wider ones first.
- `job_url_direct` is the employer's own apply link when Indeed has one. It goes in `apply_url`,
  where discovery reads it.
- Searches only ask for postings from the last `HOURS_OLD` hours. That keeps the feed fresh, but it
  also means an Indeed job stops showing up in results once it is older than that, even while it is
  still open. So Indeed jobs are not closed by missed runs (see INDEED_MAX_AGE in db.py).
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from typing import Any

from ..fetch import Stop
from ..models import UNKNOWN_COMPANY, EmploymentType, NormalizedJob, SalaryPeriod, clean_title, safe_url, tidy_text, unique_locations
from ._common import as_number, as_str

log = logging.getLogger(__name__)

SEARCH_TERMS: dict[str, tuple[str, ...]] = {
    "software": ("software engineer", "full stack developer", "backend developer", "python developer"),
    "web": ("frontend developer", "web developer"),
    "mobile": ("mobile developer",),
    "ai_ml": ("machine learning engineer", "ai engineer"),
    "data": ("data analyst", "data engineer", "analytics engineer", "business intelligence analyst", "data scientist"),
    "devops_cloud": ("devops engineer", "cloud engineer", "site reliability engineer"),
    "qa": ("qa engineer",),
    "security": ("security analyst", "security engineer", "soc analyst"),
    "it_systems": ("it specialist", "it analyst", "help desk technician", "systems administrator"),
    "networks": ("network engineer",),
    "solutions_support": ("solutions engineer", "technical support engineer"),
    # "product engineer" is not searched: around Phoenix it mostly finds manufacturing and chip jobs.
    # The family still catches software product engineer titles found by other searches and boards.
    "product_platform": ("platform engineer",),
}
"""The terms searched every day, per role family (models.ROLE_FAMILIES). Searches only find
candidates: the filters decide the family from each job's title."""
TERMS: tuple[str, ...] = tuple(t for terms in SEARCH_TERMS.values() for t in terms)

TURNS: tuple[tuple[str, ...], ...] = (
    (  # Day A
        "technical business analyst", "data operations", "solutions consultant", "embedded software engineer", "technical writer",
        "network technician", "it support specialist", "grc analyst", "test automation engineer", "data center technician",
    ),
    (  # Day B
        "sales engineer", "ux designer", "firmware engineer", "database administrator", "application support analyst",
        "scrum master", "telecommunications technician", "information security analyst", "salesforce administrator",
        "cloud administrator",
    ),
    (  # Day C
        "implementation specialist", "business systems analyst", "hardware engineer", "electronics technician",
        "it project coordinator", "desktop support technician", "noc technician", "erp analyst", "software tester",
        "information system security officer",
    ),
)  # fmt: skip
"""The wider terms (docs/TECH_ROLES_PLAN.md), one group a day in turn. A search covers HOURS_OLD
(7 days), so a group that comes round every 3 days misses nothing unless a search hits
RESULTS_PER_SEARCH, even if the Mac was off on its last day."""
_FIRST_DAY_A = date(2026, 12, 28)


def turn_terms(day: date) -> tuple[str, ...]:
    """The wider terms for that day. By the calendar, so nothing has to be stored and a second run
    on the same day searches the same ones."""
    return TURNS[(day - _FIRST_DAY_A).days % len(TURNS)]


@dataclass(frozen=True)
class Place:
    label: str
    location: str
    remote: bool
    distance: int | None = None


PLACES: tuple[Place, ...] = (
    Place("Phoenix Metro", "Phoenix, AZ", remote=False, distance=50),
    Place("Remote (US)", "United States", remote=True),
)

HOURS_OLD = 168
"""Only postings from the last 7 days."""
RESULTS_PER_SEARCH = 50
PAUSE_SECONDS = 4.0


@dataclass(frozen=True)
class Search:
    term: str
    place: Place

    @property
    def label(self) -> str:
        return f"{self.term!r} in {self.place.label}"


def default_searches(day: date | None = None) -> list[Search]:
    """The daily terms, then the day's turn (today's by default), each in every place."""
    return [Search(term, place) for term in (*TERMS, *turn_terms(day or date.today())) for place in PLACES]


def searches_for(*, phoenix: bool, remote: bool, day: date | None = None) -> list[Search]:
    """The searches Settings wants: the Phoenix one while Phoenix Metro or Casa Grande & Maricopa is
    on (its 50 miles reach both towns; checked against Indeed, Dec 2026), the Remote (US) one while
    remote is on. Tucson and Prescott have no search of their own (they're outside those 50 miles),
    so they only decide what passes the filter."""
    return [s for s in default_searches(day) if (s.place.remote and remote) or (not s.place.remote and phoenix)]


@dataclass
class IndeedResult:
    jobs: list[NormalizedJob] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    searches_run: int = 0

    @property
    def complete(self) -> bool:
        """Every search answered. Only then may a job missing from the results count as missed."""
        return self.searches_run > 0 and not self.errors


ScrapeFn = Callable[..., Any]
"""`jobspy.scrape_jobs`, or a fake in tests. Returns a DataFrame (or anything with
`to_dict("records")` and `.attrs`), or a plain list of row dicts."""


def _real_scrape(**kwargs: Any) -> Any:
    from jobspy import scrape_jobs  # imported lazily: pandas is slow to import

    return scrape_jobs(**kwargs)


def collect_all(
    *,
    scrape_fn: ScrapeFn = _real_scrape,
    searches: Iterable[Search] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    pause: float = PAUSE_SECONDS,
    results_wanted: int = RESULTS_PER_SEARCH,
    hours_old: int | None = HOURS_OLD,
    stop: Stop | None = None,
    into: IndeedResult | None = None,
) -> IndeedResult:
    """Every search, one at a time. Stops at the first error, or when `stop` says the run is out of time;
    either way what the earlier searches found is kept and the result says it isn't complete. `into` is filled in after each search, so whoever gave it has the
    earlier searches' jobs even if a later one never answers."""
    result = into if into is not None else IndeedResult()
    by_key: dict[str, NormalizedJob] = {}
    planned = list(searches if searches is not None else default_searches())
    for i, search in enumerate(planned):
        if i:
            (stop.wait if stop else sleep)(pause)
        if stop and stop.over():
            left = len(planned) - i
            result.errors.append(f"indeed: out of time, {left} {'search' if left == 1 else 'searches'} not run")
            log.warning("  indeed     out of time, %d searches not run", left)
            break
        result.searches_run += 1
        try:
            rows = _scrape(search, scrape_fn, results_wanted=results_wanted, hours_old=hours_old)
        except Exception as exc:  # maybe a block: don't push on, and don't retry (Kumal, Dec 2026)
            left = len(planned) - i - 1
            stopped = f" (stopped there, {left} {'search' if left == 1 else 'searches'} not run)" if left else ""
            result.errors.append(f"indeed {search.label}: {type(exc).__name__}: {exc}{stopped}")
            log.warning("  indeed     %-40s ERROR %s%s", search.label, exc, stopped)
            break
        jobs = [j for j in (parse_row(r) for r in rows) if j]
        for job in jobs:
            first = by_key.get(job.external_id)
            if first is None:
                by_key[job.external_id] = job
            else:
                by_key[job.external_id] = replace(
                    first,
                    locations=unique_locations([*first.locations, *job.locations]),
                    remote=first.remote or job.remote,
                )
        result.jobs = list(by_key.values())
        log.info("  indeed     %-40s %4d jobs", search.label, len(jobs))
    return result


class IndeedSearchError(Exception):
    pass


def _scrape(search: Search, scrape_fn: ScrapeFn, *, results_wanted: int, hours_old: int | None) -> list[dict]:
    kwargs: dict[str, Any] = {
        "site_name": ["indeed"],
        "search_term": search.term,
        "location": search.place.location,
        "is_remote": search.place.remote,
        "results_wanted": results_wanted,
        "country_indeed": "usa",
        "description_format": "plain",
        "verbose": 0,
    }
    if search.place.distance is not None:
        kwargs["distance"] = search.place.distance
    if hours_old:
        kwargs["hours_old"] = hours_old
    frame = scrape_fn(**kwargs)
    errors = (getattr(frame, "attrs", None) or {}).get("errors") or {}
    if errors:
        raise IndeedSearchError("; ".join(f"{site}: {msg}" for site, msg in errors.items()))
    if isinstance(frame, list):
        return frame
    return frame.to_dict("records")


# ---------------- One row → NormalizedJob ----------------

_PERIODS: dict[str, SalaryPeriod] = {
    "yearly": "year",
    "monthly": "month",
    "weekly": "week",
    "daily": "day",
    "hourly": "hour",
}


def _value(v: object) -> object:
    """Enums to their value; pandas' NaN / NaT to None."""
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    if type(v).__name__ in ("NaTType", "NAType"):
        return None
    if hasattr(v, "value") and type(v).__module__.startswith("jobspy"):
        return v.value
    return v


def parse_row(raw: object) -> NormalizedJob | None:
    if not isinstance(raw, dict):
        return None
    row = {k: _value(v) for k, v in raw.items()}
    key = as_str(row.get("id"))
    if key and key.startswith("in-"):
        key = key[3:]
    title = clean_title(row.get("title"))
    url = safe_url(row.get("job_url"))
    if not key or not title:
        return None

    remote = bool(row.get("is_remote"))
    location = _location(row.get("location"))
    locations = unique_locations([location] if location else [])
    if remote and not locations:
        locations = ("Remote",)

    period = _PERIODS.get(str(_value(row.get("interval")) or "").lower())
    lo, hi = as_number(row.get("min_amount")), as_number(row.get("max_amount"))
    currency = as_str(row.get("currency")) if (lo is not None or hi is not None) else None

    return NormalizedJob(
        source="indeed",
        ats=None,
        external_id=key,
        company=as_str(row.get("company")) or UNKNOWN_COMPANY,
        title=title,
        locations=locations,
        remote=remote,
        employment_type=employment_type(row.get("job_type")),
        salary_min=lo,
        salary_max=hi,
        salary_currency=currency,
        salary_period=period if (lo is not None or hi is not None) else None,
        posted_at=_posted(row.get("date_posted")),
        url=url,
        apply_url=safe_url(row.get("job_url_direct")) or url,
        description=tidy_text(as_str(row.get("description")) or ""),
    )


def _location(value: object) -> str | None:
    """JobSpy gives {city, state, country} (country "usa" or a name), or sometimes a string."""
    if isinstance(value, str):
        return value.strip() or None
    if not isinstance(value, dict):
        return None
    city, state = as_str(value.get("city")), as_str(value.get("state"))
    country = _value(value.get("country"))
    country = as_str(country)
    parts = [p for p in (city, state) if p]
    if country and country.lower() not in ("usa", "us", "united states"):
        parts.append(country.title())
    elif country and not parts:
        parts.append("United States")
    return ", ".join(parts) or None


_JOB_TYPES: dict[str, EmploymentType] = {
    "fulltime": "full_time",
    "parttime": "part_time",
    "contract": "contract",
    "temporary": "temporary",
    "internship": "internship",
    "perdiem": "temporary",
}


def employment_type(value: object) -> EmploymentType:
    """Indeed tags a job with one or more types. Any contract / temporary / internship tag wins (the
    spec excludes contract-to-hire), then full-time, then part-time."""
    if value is None:
        return "unknown"
    items = value if isinstance(value, (list, tuple)) else [value]
    found = {_JOB_TYPES.get(str(_value(v) or "").lower()) for v in items} - {None}
    for t in ("contract", "temporary", "internship", "full_time", "part_time"):
        if t in found:
            return t  # type: ignore[return-value]
    return "unknown"


def _posted(value: object) -> str | None:
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=UTC)
        return dt.astimezone(UTC).isoformat(timespec="seconds")
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=UTC).isoformat(timespec="seconds")
    if isinstance(value, str) and value.strip():
        try:
            d = date.fromisoformat(value.strip()[:10])
        except ValueError:
            return None
        return datetime(d.year, d.month, d.day, tzinfo=UTC).isoformat(timespec="seconds")
    return None
