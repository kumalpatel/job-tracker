"""Workable public jobs widget.

GET https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true

- `telecommuting` is the remote flag; `employment_type` is "Full-time", "Contract", ...
- `locations` lists every location; `hidden` ones are skipped. Falls back to city/state/country.
- `published_on` is a plain date ("2026-05-29"). No salary fields.
"""

from __future__ import annotations

from ..fetch import Fetcher
from ..models import (
    NormalizedJob,
    Skipped,
    clean_title,
    html_to_text,
    normalize_employment_type,
    safe_url,
    to_utc_iso,
    unique_locations,
)
from ._common import BoardJobs, as_str, board_jobs, require_list, slug_path

BASE = "https://apply.workable.com/api/v1/widget/accounts"


def board_url(slug: str) -> str:
    return f"{BASE}/{slug_path(slug)}?details=true"


def collect(slug: str, fetcher: Fetcher, company_name: str | None = None) -> BoardJobs:
    data = fetcher.get_json(board_url(slug))
    name = company_name or (as_str(data.get("name")) if isinstance(data, dict) else None) or slug
    jobs, skipped = [], []
    for raw in require_list(data, "jobs", "workable"):
        job = parse_job(raw, slug, name)
        if job:
            jobs.append(job)
        elif not isinstance(raw, dict):
            skipped.append(Skipped())
        else:
            skipped.append(Skipped(as_str(raw.get("shortcode")), clean_title(raw.get("title"))))
    return board_jobs(f"workable {slug}", jobs, skipped)


def _place(city: object, region: object, country: object) -> str:
    return ", ".join(p for p in (as_str(city), as_str(region), as_str(country)) if p)


def parse_job(raw: object, slug: str, company_name: str) -> NormalizedJob | None:
    if not isinstance(raw, dict):
        return None
    external_id = as_str(raw.get("shortcode"))
    title = clean_title(raw.get("title"))
    if not external_id or not title:
        return None

    places = [
        _place(loc.get("city"), loc.get("region"), loc.get("country"))
        for loc in raw.get("locations") or []
        if isinstance(loc, dict) and not loc.get("hidden")
    ]
    if not places:
        places = [_place(raw.get("city"), raw.get("state"), raw.get("country"))]
    url = safe_url(raw.get("url")) or safe_url(raw.get("shortlink"))

    return NormalizedJob(
        source="workable",
        ats="workable",
        external_id=external_id,
        company=company_name,
        title=title,
        locations=unique_locations(places),
        remote=raw.get("telecommuting") is True,
        employment_type=normalize_employment_type(as_str(raw.get("employment_type"))),
        posted_at=to_utc_iso(raw.get("published_on")) or to_utc_iso(raw.get("created_at")),
        url=url,
        apply_url=safe_url(raw.get("application_url")) or url,
        description=html_to_text(raw.get("description")),
        extra={"department": as_str(raw.get("department")), "function": as_str(raw.get("function"))},
    )
