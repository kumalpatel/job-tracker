"""Company discovery: read ATS boards out of apply URLs (SPEC.md Sources #3, "Harvest").

When an Indeed result's apply link is a Greenhouse / Lever / Ashby / Workable posting, we learn the
company's board slug, and usually the posting's own id on that board, which lets dedupe match the
two copies exactly.

Recognised links (anything else is ignored):
- boards.greenhouse.io/{slug}/jobs/{id}, job-boards.greenhouse.io/{slug}/jobs/{id},
  boards.greenhouse.io/embed/job_app?for={slug}&token={id}
- jobs.lever.co/{slug}/{id}[/apply]
- jobs.ashbyhq.com/{slug}/{id}[/application]
- apply.workable.com/{slug}/j/{shortcode}

EU-hosted boards (boards.eu.greenhouse.io, jobs.eu.lever.co) use different APIs and are skipped.

Greenhouse short links (grnh.se/{code}) name no board; feed.py asks where each one redirects
(once; db.short_links remembers) and reads the target like any other link. Most go to a
Greenhouse board; some go to the company's own careers page, which names no board.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlsplit

from .models import Ats, NormalizedJob

_SLUG = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9_. -]{0,98}[A-Za-z0-9_.-])?$")
"""Letters, digits, _ . - and inner spaces (Ashby slugs like "PAR Technology", written %20 in links)."""
_RESERVED = frozenset({"embed", "j", "api", "jobs", "v1", "careers", "search"})


@dataclass(frozen=True)
class BoardRef:
    ats: Ats
    slug: str
    job_id: str | None = None


def _slug(value: str | None) -> str | None:
    if not value or not _SLUG.match(value) or value.lower() in _RESERVED:
        return None
    return value


def parse_board_url(url: str | None) -> BoardRef | None:
    if not url:
        return None
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    if parts.scheme not in ("http", "https"):
        return None
    host = (parts.hostname or "").lower()
    segs = [unquote(s) for s in parts.path.split("/") if s]

    if host in ("boards.greenhouse.io", "job-boards.greenhouse.io"):
        if segs[:1] == ["embed"]:
            q = parse_qs(parts.query)
            slug = _slug((q.get("for") or [None])[0])
            token = (q.get("token") or [None])[0]
            return BoardRef("greenhouse", slug, token if token and token.isdigit() else None) if slug else None
        slug = _slug(segs[0]) if segs else None
        if not slug:
            return None
        job_id = segs[2] if len(segs) >= 3 and segs[1] == "jobs" and segs[2].isdigit() else None
        return BoardRef("greenhouse", slug, job_id)

    if host == "jobs.lever.co":
        slug = _slug(segs[0]) if segs else None
        return BoardRef("lever", slug, segs[1] if len(segs) >= 2 else None) if slug else None

    if host == "jobs.ashbyhq.com":
        slug = _slug(segs[0]) if segs else None
        return BoardRef("ashby", slug, segs[1] if len(segs) >= 2 else None) if slug else None

    if host == "apply.workable.com":
        slug = _slug(segs[0]) if segs else None
        job_id = segs[2] if len(segs) >= 3 and segs[1] == "j" else None
        return BoardRef("workable", slug, job_id) if slug else None

    return None


SHORT_LINK_HOSTS = frozenset({"grnh.se", "www.grnh.se"})


def is_short_link(url: str | None) -> bool:
    """grnh.se/{code}: one path segment, nothing else."""
    if not url:
        return False
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return False
    segs = [s for s in parts.path.split("/") if s]
    return parts.scheme in ("http", "https") and (parts.hostname or "").lower() in SHORT_LINK_HOSTS and len(segs) == 1


def boards_in(jobs: Iterable[NormalizedJob]) -> dict[tuple[str, str], str]:
    """{(ats, slug as written): company name} for every distinct board the jobs' apply links point
    at. Slugs are compared case-insensitively; the first spelling and company name seen win."""
    found: dict[tuple[str, str], str] = {}
    seen: set[tuple[str, str]] = set()
    for job in jobs:
        ref = parse_board_url(job.apply_url)
        if ref is None:
            continue
        key = (ref.ats, ref.slug.lower())
        if key in seen:
            continue
        seen.add(key)
        found[(ref.ats, ref.slug)] = job.company
    return found
