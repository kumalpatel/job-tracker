"""The job to tailor for: a job id from the feed, a URL, or a text file."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

import httpx

from job_tracker.fetch import USER_AGENT, PoliteFetcher
from job_tracker.models import html_to_text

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
    """How it was given, for messages: "job 10765", a URL or a file path."""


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


def _fetch_text(url: str) -> str:
    """A polite GET (robots.txt checked for every URL in the redirect chain, real User-Agent),
    HTML turned into plain text."""
    fetcher = PoliteFetcher()
    try:
        for _ in range(MAX_REDIRECTS + 1):
            if not fetcher.allowed(url):
                raise TailorError(
                    f"robots.txt disallows fetching {url}, or the site couldn't be reached; "
                    "paste the description into a file instead"
                )
            try:
                response = httpx.get(url, headers={"User-Agent": USER_AGENT}, follow_redirects=False, timeout=30)
            except httpx.HTTPError as exc:
                raise TailorError(f"couldn't fetch {url}: {exc}") from None
            if response.is_redirect and response.headers.get("Location"):
                url = str(response.url.join(response.headers["Location"]))
                continue
            break
        else:
            raise TailorError(f"too many redirects from {url}")
    finally:
        fetcher.close()
    if response.status_code >= 400:
        raise TailorError(f"couldn't fetch {url}: HTTP {response.status_code}")
    return html_to_text(response.text)
