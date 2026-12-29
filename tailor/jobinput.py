"""The job to tailor for: a job id from the feed, a URL, or a text file."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from job_tracker.fetch import USER_AGENT, PoliteFetcher
from job_tracker.models import html_to_text
from job_tracker.public_net import PublicTransport

from .claude import TailorError

MIN_DESCRIPTION = 200
"""Fewer characters than this isn't a job description (an error page, a login wall)."""


@dataclass
class Job:
    description: str
    job_id: int | None = None
    company: str | None = None
    title: str | None = None
    status: str | None = None
    source: str = ""
    """How it was given, for messages: "job 12345", a URL or a file path."""


def _from_row(row: sqlite3.Row, source: str) -> Job:
    return Job(
        description=row["description"] or "",
        job_id=row["id"],
        company=row["company"],
        title=row["title"],
        status=row["status"],
        source=source,
    )


_JOB_COLUMNS = "id, company, title, status, description"


def load(arg: str, conn: sqlite3.Connection, *, http_get=None) -> Job:
    """`arg` is a job id (digits), an http(s) URL, or a path to a text file."""
    if arg.isdigit() and Path(arg).exists():
        raise TailorError(f"{arg!r} is both a job id and a file here; pass the file as ./{arg}, or run from another folder")
    if not arg.strip():
        raise TailorError("--job is empty (give a job id, a URL or a text file)")
    if arg.isdigit():
        row = conn.execute(f"SELECT {_JOB_COLUMNS} FROM jobs WHERE id = ?", (int(arg),)).fetchone()
        if not row:
            raise TailorError(f"no job with id {arg} in the database")
        job = _from_row(row, f"job {arg}")
    elif arg.startswith(("http://", "https://")):
        row = conn.execute(
            f"SELECT {_JOB_COLUMNS} FROM jobs WHERE url = ? OR apply_url = ? ORDER BY id LIMIT 1", (arg, arg)
        ).fetchone()
        if row and len(row["description"] or "") >= MIN_DESCRIPTION:
            job = _from_row(row, arg)  # the stored text is already clean
        else:
            text = (http_get or _fetch_text)(arg)
            job = _from_row(row, arg) if row else Job(description="", source=arg)
            job.description = text
    else:
        path = Path(arg).expanduser()
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            raise TailorError(f"no such file: {path} (give a job id, a URL or a text file)") from None
        except UnicodeDecodeError:
            raise TailorError(f"{path} isn't a UTF-8 text file") from None
        except OSError as exc:
            raise TailorError(f"can't read {path}: {exc.strerror or exc}") from None
        job = Job(description=text.strip(), source=str(path))
    if len(job.description.strip()) < MIN_DESCRIPTION:
        raise TailorError(
            f"{job.source}: the job description is too short to tailor from "
            f"({len(job.description.strip())} characters); paste it into a text file and pass that"
        )
    return job


MAX_REDIRECTS = 5


def _ordinary(url: str) -> bool:
    """https on its usual port, with no sign-in in it: a router's or a device's own page is rarely that."""
    try:
        parts = httpx.URL(url)
        host = urlsplit(url).hostname
    except (httpx.InvalidURL, ValueError):
        return False
    return bool(host) and parts.scheme == "https" and parts.port is None and not parts.userinfo


def _as_https(url: str) -> str:
    """The link, or the redirect, as one that may be opened."""
    if re.match(r"http://", url, re.IGNORECASE):
        url = re.sub(r"^http://([^/?#]*?)(?::80)?(?=[/?#]|$)", r"https://\1", url, flags=re.IGNORECASE)
    if not _ordinary(url):
        raise TailorError(f"only ordinary https links are opened; paste the description into a file instead of {url}")
    return url


def _fetch_text(url: str) -> str:
    """A polite GET (robots.txt checked for every URL in the redirect chain, real User-Agent),
    HTML turned into plain text. Never from this computer or the home network."""
    client = httpx.Client(transport=PublicTransport(), headers={"User-Agent": USER_AGENT}, timeout=30)
    fetcher = PoliteFetcher(client, may_ask=_ordinary)  # robots.txt and its redirects too
    try:
        for _ in range(MAX_REDIRECTS + 1):
            url = _as_https(url)
            if not fetcher.allowed(url):
                raise TailorError(
                    f"robots.txt disallows fetching {url}, or the site couldn't be reached; "
                    "paste the description into a file instead"
                )
            try:
                client.cookies.clear()
                response = client.get(url)
            except httpx.HTTPError as exc:
                raise TailorError(f"couldn't fetch {url}: {exc}") from None
            if response.is_redirect and response.headers.get("Location"):
                url = str(response.url.join(response.headers["Location"]))
                continue
            break
        else:
            raise TailorError(f"too many redirects from {url}")
    finally:
        client.close()
    if response.status_code >= 400:
        raise TailorError(f"couldn't fetch {url}: HTTP {response.status_code}")
    return html_to_text(response.text)
