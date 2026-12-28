"""Ashby public job board API.

GET https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true

- `employmentType`: FullTime | PartTime | Intern | Contract | Temporary.
- Salary comes from `compensation.summaryComponents` where compensationType == "Salary";
  `interval` is like "1 YEAR" / "1 HOUR".
- Unlisted postings (`isListed: false`) are skipped.
"""

from __future__ import annotations

from ..fetch import Fetcher
from ..models import (
    NormalizedJob,
    Skipped,
    clean_title,
    html_to_text,
    mentions_remote,
    normalize_employment_type,
    safe_url,
    tidy_text,
    to_utc_iso,
    unique_locations,
)
from ._common import BoardJobs, as_number, as_str, board_jobs, require_list, slug_path

BASE = "https://api.ashbyhq.com/posting-api/job-board"

_INTERVALS = {"YEAR": "year", "MONTH": "month", "WEEK": "week", "DAY": "day", "HOUR": "hour"}


def board_url(slug: str) -> str:
    return f"{BASE}/{slug_path(slug)}?includeCompensation=true"


def collect(slug: str, fetcher: Fetcher, company_name: str | None = None) -> BoardJobs:
    data = fetcher.get_json(board_url(slug))
    jobs, skipped = [], []
    for raw in require_list(data, "jobs", "ashby"):
        job = parse_job(raw, slug, company_name)
        if job:
            jobs.append(job)
        elif not isinstance(raw, dict):
            skipped.append(Skipped())
        elif raw.get("isListed") is not False:
            skipped.append(Skipped(as_str(raw.get("id")), clean_title(raw.get("title"))))
    return board_jobs(f"ashby {slug}", jobs, skipped)


def parse_job(raw: object, slug: str, company_name: str | None) -> NormalizedJob | None:
    if not isinstance(raw, dict):
        return None
    if raw.get("isListed") is False:
        return None
    external_id = as_str(raw.get("id"))
    title = clean_title(raw.get("title"))
    if not external_id or not title:
        return None

    secondary = [s.get("location") for s in raw.get("secondaryLocations") or [] if isinstance(s, dict)]
    locations = unique_locations([raw.get("location"), *secondary])
    workplace = as_str(raw.get("workplaceType")) or ""
    lo, hi, currency, period = _salary(raw.get("compensation"))
    url = safe_url(raw.get("jobUrl"))

    return NormalizedJob(
        source="ashby",
        ats="ashby",
        external_id=external_id,
        company=company_name or slug,
        title=title,
        locations=locations,
        remote=_is_remote(workplace, raw.get("isRemote"), locations),
        employment_type=normalize_employment_type(as_str(raw.get("employmentType"))),
        salary_min=lo,
        salary_max=hi,
        salary_currency=currency,
        salary_period=period,
        posted_at=to_utc_iso(raw.get("publishedAt")),
        url=url,
        apply_url=safe_url(raw.get("applyUrl")) or url,
        description=tidy_text(as_str(raw.get("descriptionPlain"))) or html_to_text(raw.get("descriptionHtml")),
        extra={"department": as_str(raw.get("department")), "team": as_str(raw.get("team"))},
    )


def _salary(comp: object):
    if not isinstance(comp, dict):
        return None, None, None, None
    for c in comp.get("summaryComponents") or []:
        if not isinstance(c, dict) or c.get("compensationType") != "Salary":
            continue
        lo, hi = as_number(c.get("minValue")), as_number(c.get("maxValue"))
        if lo is None and hi is None:
            continue
        interval = (as_str(c.get("interval")) or "").split()
        period = _INTERVALS.get(interval[-1].upper()) if interval else None
        return lo, hi, as_str(c.get("currencyCode")), period
    return None, None, None, None


def _is_remote(workplace: str, is_remote: object, locations: tuple[str, ...]) -> bool:
    """Ashby sets isRemote: true on Hybrid postings too, so workplaceType decides when present."""
    w = workplace.lower()
    if w:
        return w == "remote"
    return is_remote is True or mentions_remote(*locations)
