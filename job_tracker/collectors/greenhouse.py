"""Greenhouse public job board API.

GET https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true&pay_transparency=true

- `content` is entity-escaped HTML.
- No employment type in the board API, so it is "unknown" (the filter phase falls back to the title).
- `pay_input_ranges` (cents) may hold several ranges for different locations. A range whose title
  mentions remote wins; otherwise we keep the overall min and max for the first currency. Ranges
  without a currency are skipped. The API gives no period: under 200 is hourly, 10,000 and up is
  yearly, anything in between is left without a period. $1-style placeholders are dropped.
"""

from __future__ import annotations

from ..fetch import Fetcher
from ..models import NormalizedJob, SalaryPeriod, Skipped, clean_title, html_to_text, mentions_remote, safe_url, to_utc_iso, unique_locations
from ._common import BoardJobs, as_number, as_str, board_jobs, require_list, slug_path

BASE = "https://boards-api.greenhouse.io/v1/boards"


def board_url(slug: str) -> str:
    return f"{BASE}/{slug_path(slug)}/jobs?content=true&pay_transparency=true"


def collect(slug: str, fetcher: Fetcher, company_name: str | None = None) -> BoardJobs:
    data = fetcher.get_json(board_url(slug))
    jobs, skipped = [], []
    for raw in require_list(data, "jobs", "greenhouse"):
        job = parse_job(raw, slug, company_name)
        if job:
            jobs.append(job)
        elif not isinstance(raw, dict):
            skipped.append(Skipped())
        else:
            skipped.append(Skipped(as_str(raw.get("id")), clean_title(raw.get("title"))))
    return board_jobs(f"greenhouse {slug}", jobs, skipped)


def parse_job(raw: object, slug: str, company_name: str | None) -> NormalizedJob | None:
    if not isinstance(raw, dict):
        return None
    external_id = as_str(raw.get("id"))
    title = clean_title(raw.get("title"))
    if not external_id or not title:
        return None

    location_name = as_str((raw.get("location") or {}).get("name")) if isinstance(raw.get("location"), dict) else None
    parts = [p for p in (location_name or "").replace("|", ";").split(";")]
    locations = unique_locations(parts)

    salary_min, salary_max, currency, period = _pay(raw.get("pay_input_ranges"))
    url = safe_url(raw.get("absolute_url"))
    departments = [d.get("name") for d in raw.get("departments") or [] if isinstance(d, dict)]

    return NormalizedJob(
        source="greenhouse",
        ats="greenhouse",
        external_id=external_id,
        company=company_name or as_str(raw.get("company_name")) or slug,
        title=title,
        locations=locations,
        remote=mentions_remote(location_name),
        employment_type="unknown",
        salary_min=salary_min,
        salary_max=salary_max,
        salary_currency=currency,
        salary_period=period,
        posted_at=to_utc_iso(raw.get("first_published")) or to_utc_iso(raw.get("updated_at")),
        url=url,
        apply_url=url,
        description=html_to_text(raw.get("content"), unescape_first=True),
        extra={"departments": [d for d in departments if d]},
    )


def _pay(ranges: object) -> tuple[float | None, float | None, str | None, SalaryPeriod | None]:
    none = (None, None, None, None)
    if not isinstance(ranges, list):
        return none
    usable = []
    for r in ranges:
        if not isinstance(r, dict):
            continue
        cur = as_str(r.get("currency_type"))
        lo, hi = as_number(r.get("min_cents")), as_number(r.get("max_cents"))
        if cur is None or (lo is None and hi is None):
            continue
        usable.append((as_str(r.get("title")) or "", cur, lo, hi))
    if not usable:
        return none

    # Tiers are per location. Kumal targets remote, so a tier that names remote wins; otherwise
    # take the overall span of the first currency's tiers.
    remote_tiers = [u for u in usable if mentions_remote(u[0])]
    picked = remote_tiers[:1] or [u for u in usable if u[1] == usable[0][1]]
    currency = picked[0][1]
    lows = [u[2] / 100 for u in picked if u[2] is not None]
    highs = [u[3] / 100 for u in picked if u[3] is not None]
    lo = min(lows) if lows else None
    hi = max(highs) if highs else None
    top = hi if hi is not None else lo
    if top is None or top <= 1:
        return none  # placeholder ranges like $1–$1
    return lo, hi, currency, _guess_period(top)


def _guess_period(top: float) -> SalaryPeriod | None:
    """The board API gives no period. Hourly and yearly are clear from size; in between (e.g.
    170–255, likely meant as thousands, or a monthly figure) we don't guess."""
    if top < 200:
        return "hour"
    if top >= 10_000:
        return "year"
    return None
