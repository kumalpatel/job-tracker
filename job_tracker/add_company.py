"""The link checker: work out the job board behind a link and take one small live look at it.

    python -m job_tracker.add_company --url=<link> [--db FILE] [--companies FILE]

Prints one JSON object (see `check`) and never writes anything: it doesn't add the company. The database
is opened read-only and no run lock is taken.

- The pasted page is never opened. The link is read the way harvest reads Indeed's apply links
  (discovery.parse_board_url), and only the board's own API is asked. A Greenhouse short link
  (grnh.se) is asked where it points, nothing more.
- The look is the feed's own code (collectors.preview) through the feed's own fetcher
  (fetch.feed_fetcher): the same robots.txt rules, blocks and allowed addresses as a run. The one
  difference is patience: one try, no retries.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sqlite3
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import collectors, db, targeting
from .collectors import workday
from .companies import DEFAULT_COMPANIES_PATH, CompaniesFileError, load_companies
from .discovery import BoardRef, is_short_link, parse_board_url
from .feed import _follow_short_link
from .fetch import (
    BLOCK_STATUSES,
    AddressRefused,
    Blocked,
    BoardNotFound,
    FetchError,
    PoliteFetcher,
    RobotsDisallowed,
    RobotsUnavailable,
    RobotsUnreadable,
    feed_fetcher,
)
from .models import CollectorError
from .public_net import PublicTransport

log = logging.getLogger(__name__)

MAX_URL = 2000
_BOARD_LINK_HOSTS = re.compile(
    r"^(?:(?:job-)?boards\.greenhouse\.io|jobs\.lever\.co|jobs\.ashbyhq\.com|apply\.workable\.com"
    r"|.+\.myworkdayjobs\.com|.+\.myworkdaysite\.com)$"
)


def one_try_fetcher() -> PoliteFetcher:
    return feed_fetcher(max_retries=0, timeout=15.0, transport=PublicTransport())


def check(
    link: str,
    *,
    db_path: str | Path,
    companies_path: str | Path = DEFAULT_COMPANIES_PATH,
    fetcher_factory: Callable[[], PoliteFetcher] = one_try_fetcher,
) -> dict[str, Any]:
    """What the link leads to, as {"state": ...}:

    unsupported  why: linkedin | indeed | no_company (a board link that names no company) | other
    already      a run checks it (or its pause ends): name, ats, last_checked_at, last_job_count, paused,
                 and pending when it's in companies.yaml but no run has read that yet
    found        ats, slug, name, name_guessed, jobs, total, at_most, titles, source_on, and `known`:
                 null, or the row that's turned off (see _turned_off)
    not_found    ats
    blocked      ats, why: robots | refused
    failed       ats (or null), why: rules | redirected | unreadable | no_answer
    """
    url = _tidy(link)
    if why := _not_a_board(url):
        return {"state": "unsupported", "why": why}
    with fetcher_factory() as fetcher:
        if is_short_link(url):
            try:
                status, target = _follow_short_link(fetcher, url)
                if target is None:
                    raise (BoardNotFound if status in (404, 410) else FetchError)(f"HTTP {status}", url=url, status=status)
            except FetchError as exc:
                return _went_wrong(exc, "greenhouse")
            url = target
            if why := _not_a_board(url):
                return {"state": "unsupported", "why": why}
        ref = parse_board_url(url)
        if ref is None or (ref.ats == "workday" and not _readable_workday(ref.slug)):
            return {"state": "unsupported", "why": "no_company"}

        conn = sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            # One that's on wins, should two rows differ only by case.
            row = conn.execute(
                "SELECT * FROM companies WHERE ats = ? AND lower(slug) = lower(?) ORDER BY active DESC, slug = ? DESC, id",
                (ref.ats, ref.slug, ref.slug),
            ).fetchone()
            source_on = ref.ats in targeting.enabled_sources(conn)
        finally:
            conn.close()
        listed = _in_yaml(ref, companies_path)
        if row is None and listed:
            return {"state": "already", "name": listed["name"], "ats": ref.ats, "last_checked_at": None,
                    "last_job_count": None, "paused": False, "pending": True}  # fmt: skip
        if row is not None and row["active"]:
            return {"state": "already", "name": row["name"], "ats": ref.ats, "last_checked_at": row["last_checked_at"],
                    "last_job_count": row["last_job_count"], "paused": row["paused_at"] is not None, "pending": False}  # fmt: skip
        slug = row["slug"] if row is not None else ref.slug
        try:
            seen = collectors.preview(ref.ats, slug, fetcher, category=row["category"] if row is not None else None)
        except (FetchError, CollectorError) as exc:
            return _went_wrong(exc, ref.ats)
    return {
        "state": "found",
        "ats": ref.ats,
        "slug": slug,
        "name": row["name"] if row is not None else seen.name or _name_from(slug),
        "name_guessed": row is None and seen.name is None,
        "jobs": seen.jobs,
        "total": seen.total,
        "at_most": seen.at_most,
        "titles": list(seen.titles),
        "source_on": source_on,
        "known": None if row is None else _turned_off(row, listed is not None, companies_path),
    }


def _tidy(link: str) -> str:
    url = link.strip()
    # Browsers hide "https://", so a link typed or copied without it is fine.
    return url if re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", url) and not re.match(r"[^/:]+:\d", url) else f"https://{url}"


def _not_a_board(url: str) -> str | None:
    """Why this link can't be a supported board's, or None if it may be one."""
    if len(url) > MAX_URL:
        return "other"
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return "other"
    if parts.scheme not in ("http", "https"):
        return "other"
    if is_short_link(url) or _BOARD_LINK_HOSTS.match(host):
        return None  # first, so a company called Indeed or LinkedIn can have a Workday site
    names = host.split(".")
    if "linkedin" in names or host == "lnkd.in":
        return "linkedin"
    if "indeed" in names:
        return "indeed"
    return "other"


def _readable_workday(slug: str) -> bool:
    """Whether a run could read this site: some links leave out the wdN, or have an odd site name."""
    try:
        workday.parse_slug(slug)
    except ValueError:
        return False
    return True


def _in_yaml(ref: BoardRef, path: str | Path) -> dict | None:
    try:
        listed = load_companies(path)
    except CompaniesFileError as exc:
        log.warning("%s", exc)  # the next run says so too; it can't add anything from it either
        return None
    return next((c for c in listed if c["ats"] == ref.ats and c["slug"].lower() == ref.slug.lower()), None)


def _turned_off(row: sqlite3.Row, listed: bool, companies_path: str | Path) -> dict[str, Any]:
    """A company that's in the database but turned off, and why as far as the app knows. Nothing in
    the app turns a company off, so all it can say is what it last saw. `removed` is one added by hand
    (added_via 'manual'), so it was turned off on purpose; nothing adds those today."""
    removed = row["added_via"] == "manual"
    why = None
    if not removed:
        if row["paused_at"] is not None:
            why = "blocked"
        elif row["last_error"]:
            why = "error"
        elif row["added_via"] == "seed" and not listed and Path(companies_path).exists():
            why = "not_in_yaml"
    return {"removed": removed, "why": why, "error": row["last_error"] if why == "error" else None}


def _went_wrong(exc: Exception, ats: str) -> dict[str, Any]:
    log.info("%s: %s", type(exc).__name__, exc)
    if isinstance(exc, BoardNotFound):
        return {"state": "not_found", "ats": ats}
    if isinstance(exc, (RobotsUnavailable, RobotsUnreadable)):
        return {"state": "failed", "ats": ats, "why": "rules"}
    if isinstance(exc, RobotsDisallowed):
        return {"state": "blocked", "ats": ats, "why": "robots"}
    if isinstance(exc, Blocked) or (isinstance(exc, FetchError) and exc.status in BLOCK_STATUSES):
        return {"state": "blocked", "ats": ats, "why": "refused"}
    if isinstance(exc, AddressRefused):
        return {"state": "failed", "ats": ats, "why": "redirected"}
    answered = isinstance(exc, CollectorError) or (isinstance(exc, FetchError) and exc.status is not None and exc.status < 500)
    return {"state": "failed", "ats": ats, "why": "unreadable" if answered else "no_answer"}


def _name_from(slug: str) -> str:
    """A first guess to correct: "grafana-labs" → "Grafana Labs", "acme.wd5/Careers" → "Acme"."""
    name = re.sub(r"[-_]+", " ", slug.split(".wd")[0] if "/" in slug else slug).strip()
    return name.title() if name.islower() else name


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m job_tracker.add_company", description="Look at the job board behind a link. Saves nothing.")
    p.add_argument("--url", required=True, help="a careers page or job link on a supported board")
    p.add_argument("--db", default=str(db.DEFAULT_DB_PATH), help="SQLite file, only read (default: data/job_tracker.db)")
    p.add_argument("--companies", default=str(DEFAULT_COMPANIES_PATH), help="seed list, only read (default: data/companies.yaml)")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s", stream=sys.stderr)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        result = check(args.url, db_path=args.db, companies_path=args.companies)
    except sqlite3.Error as exc:
        log.error("can't read the database: %s", exc)
        return 2
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
