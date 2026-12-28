"""Lever public postings API.

GET https://api.lever.co/v0/postings/{slug}?mode=json

- `categories.commitment` is free text ("Full-time (remote)", "Temp Full-time").
- `salaryRange` = {min, max, currency, interval: "per-year-salary" | "per-hour-wage" | ...}.
- `createdAt` is epoch milliseconds.
- Description = descriptionPlain + each list (heading + items) + additionalPlain.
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

BASE = "https://api.lever.co/v0/postings"

_INTERVALS = {
    "per-year-salary": "year",
    "per-month-salary": "month",
    "per-week-salary": "week",
    "per-day-wage": "day",
    "per-hour-wage": "hour",
    # "bi-week-salary" is left without a period on purpose: seen live on a $290k–322k range, so
    # the label can't be trusted, and there's no bi-weekly period to store it under.
}


def board_url(slug: str) -> str:
    return f"{BASE}/{slug_path(slug)}?mode=json"


def collect(slug: str, fetcher: Fetcher, company_name: str | None = None) -> BoardJobs:
    data = fetcher.get_json(board_url(slug))
    jobs, skipped = [], []
    for raw in require_list(data, None, "lever"):
        job = parse_job(raw, slug, company_name)
        if job:
            jobs.append(job)
        elif not isinstance(raw, dict):
            skipped.append(Skipped())
        else:
            skipped.append(Skipped(as_str(raw.get("id")), clean_title(raw.get("text"))))
    return board_jobs(f"lever {slug}", jobs, skipped)


def parse_job(raw: object, slug: str, company_name: str | None) -> NormalizedJob | None:
    if not isinstance(raw, dict):
        return None
    external_id = as_str(raw.get("id"))
    title = clean_title(raw.get("text"))
    if not external_id or not title:
        return None

    cats = raw.get("categories") if isinstance(raw.get("categories"), dict) else {}
    all_locations = cats.get("allLocations") if isinstance(cats.get("allLocations"), list) else []
    locations = unique_locations([cats.get("location"), *all_locations])
    commitment = as_str(cats.get("commitment"))
    workplace = as_str(raw.get("workplaceType"))

    salary = raw.get("salaryRange") if isinstance(raw.get("salaryRange"), dict) else {}
    lo, hi = as_number(salary.get("min")), as_number(salary.get("max"))
    has_salary = lo is not None or hi is not None

    return NormalizedJob(
        source="lever",
        ats="lever",
        external_id=external_id,
        company=company_name or slug,
        title=title,
        locations=locations,
        remote=(workplace or "").lower() == "remote" or mentions_remote(*locations),
        employment_type=normalize_employment_type(commitment),
        salary_min=lo,
        salary_max=hi,
        salary_currency=as_str(salary.get("currency")) if has_salary else None,
        salary_period=_INTERVALS.get(as_str(salary.get("interval")) or "") if has_salary else None,
        posted_at=to_utc_iso(raw.get("createdAt")),
        url=safe_url(raw.get("hostedUrl")),
        apply_url=safe_url(raw.get("applyUrl")) or safe_url(raw.get("hostedUrl")),
        description=_description(raw),
        extra={"team": as_str(cats.get("team")), "commitment": commitment},
    )


def _description(raw: dict) -> str:
    parts = [as_str(raw.get("descriptionPlain")) or html_to_text(raw.get("description"))]
    for item in raw.get("lists") or []:
        if not isinstance(item, dict):
            continue
        heading = as_str(item.get("text"))
        body = html_to_text(f"<ul>{item.get('content') or ''}</ul>")
        parts.append("\n".join(p for p in (heading, body) if p))
    parts.append(as_str(raw.get("additionalPlain")) or html_to_text(raw.get("additional")))
    return tidy_text("\n\n".join(p for p in parts if p))
