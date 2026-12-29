"""Company discovery: read ATS boards out of apply URLs (SPEC.md Sources #3, "Harvest").

When an Indeed result's apply link is a Greenhouse / Lever / Ashby / Workable posting, we learn the
company's board slug, and usually the posting's own id on that board, which lets dedupe match the
two copies exactly. A Workday link is read for that match only: Workday companies are never added on
their own (Kumal, Dec 2026: Indeed links to over a hundred of them, and each takes a while to read).

Recognised links (anything else is ignored):
- boards.greenhouse.io/{slug}/jobs/{id}, job-boards.greenhouse.io/{slug}/jobs/{id},
  boards.greenhouse.io/embed/job_app?for={slug}&token={id}
- jobs.lever.co/{slug}/{id}[/apply]
- jobs.ashbyhq.com/{slug}/{id}[/application]
- apply.workable.com/{slug}/j/{shortcode}
- {tenant}.{wdN}.myworkdayjobs.com[/{language}]/{site}/job/{place}/{title}_{id}[/apply], and the same
  posting on {wdN}.myworkdaysite.com/recruiting/{tenant}/{site}/job/...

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

_SLUG = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9_. -]{0,98}[A-Za-z0-9_.-])?\Z")
"""Letters, digits, _ . - and inner spaces (Ashby slugs like "PAR Technology", written %20 in links).
\\Z, not $, which also allows a newline at the end."""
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

    return _workday(host, segs)


_WD_HOST = re.compile(r"^(?P<tenant>[a-z0-9_-]+)(?:\.(?P<wd>wd\d+))?\.myworkdayjobs\.com$")
_WD_SHARED_HOST = re.compile(r"^(?P<wd>wd\d+)\.myworkdaysite\.com$")


def _workday(host: str, segs: list[str]) -> BoardRef | None:
    if segs and re.fullmatch(r"[a-z]{2}-[A-Za-z]{2}", segs[0]):
        segs = segs[1:]  # /en-US/
    if m := _WD_HOST.match(host):
        tenant, wd = m["tenant"], m["wd"]
    elif (m := _WD_SHARED_HOST.match(host)) and len(segs) >= 2 and segs[0] == "recruiting":
        tenant, wd, segs = segs[1].lower(), m["wd"], segs[2:]
    else:
        return None
    if not segs or not _SLUG.match(tenant) or not _SLUG.match(segs[0]):
        return None
    job_id = None
    if len(segs) >= 3 and segs[1] in ("job", "details"):
        path = segs[2:]
        while path and path[-1].lower() in ("apply", "applymanually", "autofillwithresume", "login"):
            path = path[:-1]
        tail = path[-1].rpartition("_")[2] if path and "_" in path[-1] else ""
        job_id = f"{tenant}/{tail}" if re.fullmatch(r"[A-Za-z0-9.-]+", tail) else None
    # Without the wdN (some links leave it out) the slug still names the tenant, which is all dedupe uses.
    return BoardRef("workday", f"{tenant}.{wd}/{segs[0]}" if wd else f"{tenant}/{segs[0]}", job_id)


_INDEED_JOB = re.compile(r"[0-9a-f]{16}\Z")


def is_indeed(host: str) -> bool:
    return "indeed" in host.lower().split(".")


def posting_ref(url: str | None) -> tuple[str, str] | None:
    """(source, its own id) for the posting a link names, without opening it: a board link, a company
    page with Greenhouse's number in it (?gh_jid=123), or an Indeed link (?jk=...)."""
    ref = parse_board_url(url)
    if ref is not None:
        return (ref.ats, ref.job_id) if ref.job_id else None
    try:
        parts = urlsplit((url or "").strip())
    except ValueError:
        return None
    host, query = (parts.hostname or "").lower(), parse_qs(parts.query)
    segs = [s for s in parts.path.split("/") if s]
    if host == "apply.workable.com" and len(segs) >= 2 and segs[0] == "j":
        return ("workable", segs[1])
    if is_indeed(host):
        job = next((v[0].lower() for k in ("jk", "vjk") if (v := query.get(k))), "")
        return ("indeed", job) if _INDEED_JOB.match(job) else None
    number = (query.get("gh_jid") or [""])[0]
    return ("greenhouse", number) if number.isdigit() else None


def board_key(ats: str, slug: str) -> str:
    """The company a board belongs to, for matching copies of a job. A Workday company can have
    several sites, so its tenant is the company."""
    slug = slug.lower()
    return f"board:{ats}:{re.split(r'[./]', slug)[0] if ats == 'workday' else slug}"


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
    at, except Workday ones (never added automatically). Slugs are compared case-insensitively; the first spelling and company name seen win."""
    found: dict[tuple[str, str], str] = {}
    seen: set[tuple[str, str]] = set()
    for job in jobs:
        ref = parse_board_url(job.apply_url)
        if ref is None or ref.ats == "workday":
            continue
        key = (ref.ats, ref.slug.lower())
        if key in seen:
            continue
        seen.add(key)
        found[(ref.ats, ref.slug)] = job.company
    return found
