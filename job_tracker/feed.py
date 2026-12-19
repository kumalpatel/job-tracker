"""One feed run. This step covers collect → store; dedupe, filter and score come in later phases.

Every company is collected on its own: one failing board is logged in `run_sources` and the run
carries on. The run row is closed even if the run is interrupted (Ctrl-C, or SIGTERM: run_feed.py turns it into
SystemExit). A run killed outright (SIGKILL) is closed as 'abandoned' by a later run.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from . import db
from .collectors import collect
from .fetch import BoardNotFound, Fetcher, FetchError, RobotsDisallowed
from .models import CollectorError, NormalizedJob

log = logging.getLogger(__name__)

CollectFn = Callable[[str, str, Fetcher, str | None], list[NormalizedJob]]
RunStatus = Literal["running", "ok", "partial", "failed"]


@dataclass
class RunSummary:
    run_id: int | None
    status: RunStatus
    companies_checked: int = 0
    jobs_found: int = 0
    jobs_new: int = 0
    errors: list[str] = field(default_factory=list)


def _describe(exc: Exception) -> tuple[str, int | None]:
    if isinstance(exc, BoardNotFound):
        return "board not found (404); check the slug", 404
    if isinstance(exc, RobotsDisallowed):
        return "blocked by robots.txt", None
    if isinstance(exc, FetchError):
        return str(exc), exc.status
    if isinstance(exc, CollectorError):
        return f"unexpected response: {exc}", None
    return f"{type(exc).__name__}: {exc}", None


def run_feed(
    conn: sqlite3.Connection,
    fetcher: Fetcher,
    *,
    collect_fn: CollectFn = collect,
    now: Callable[[], str] = db.utc_now,
) -> RunSummary:
    companies = db.active_companies(conn)
    run_id = db.start_run(conn, now=now())
    summary = RunSummary(run_id=run_id, status="running")
    log.info("run %s: checking %d companies", run_id, len(companies))
    fatal: str | None = None
    try:
        for company in companies:
            started = now()
            t0 = time.monotonic()
            jobs: list[NormalizedJob] = []
            error: str | None = None
            http_status: int | None = None
            try:
                jobs = collect_fn(company.ats, company.slug, fetcher, company.name)
            except Exception as exc:  # one board failing must never stop the run
                error, http_status = _describe(exc)
                if not isinstance(exc, (FetchError, CollectorError)):
                    log.exception("run %s: %s/%s crashed", run_id, company.ats, company.slug)
            duration_ms = int((time.monotonic() - t0) * 1000)
            new = 0
            try:
                new = db.record_board_result(
                    conn,
                    run_id,
                    company_id=company.id,
                    source=company.ats,
                    started_at=started,
                    duration_ms=duration_ms,
                    jobs=jobs if error is None else None,
                    http_status=http_status,
                    error=error,
                )
            except sqlite3.Error as exc:
                # The whole board's write rolled back. Try to at least record the failure; if the DB
                # is still unavailable, log it and move on to the next board.
                error = f"could not save jobs: {exc}"
                log.error("run %s: %s/%s %s", run_id, company.ats, company.slug, error)
                try:
                    db.record_board_result(
                        conn,
                        run_id,
                        company_id=company.id,
                        source=company.ats,
                        started_at=started,
                        duration_ms=duration_ms,
                        jobs=None,
                        error=error,
                    )
                except sqlite3.Error:
                    log.exception("run %s: could not record the failure either", run_id)
            ok = error is None
            summary.companies_checked += 1
            if ok:
                summary.jobs_found += len(jobs)
                summary.jobs_new += new
                log.info("  %-10s %-24s %4d jobs (%d new)", company.ats, company.slug, len(jobs), new)
            else:
                summary.errors.append(f"{company.ats}/{company.slug}: {error}")
                log.warning("  %-10s %-24s ERROR %s", company.ats, company.slug, error)
    except BaseException as exc:  # includes KeyboardInterrupt: still close the run row
        fatal = (
            "interrupted"
            if isinstance(exc, (KeyboardInterrupt, SystemExit))
            else f"{type(exc).__name__}: {exc}"
        )
        raise
    finally:
        if fatal:
            status = "failed"
        elif summary.errors and len(summary.errors) == summary.companies_checked:
            status = "failed"
        elif summary.errors:
            status = "partial"
        else:
            status = "ok"
        summary.status = status
        if not fatal and summary.companies_checked and not summary.jobs_found and status != "failed":
            log.warning("run %s: every board returned 0 jobs; an API may have changed shape", run_id)
        db.finish_run(
            conn,
            run_id,
            status=status,
            companies_checked=summary.companies_checked,
            jobs_found=summary.jobs_found,
            jobs_new=summary.jobs_new,
            errors=len(summary.errors),
            error=fatal,
            now=now(),
        )
    return summary


def dry_run(companies: list[dict], fetcher: Fetcher, *, collect_fn: CollectFn = collect) -> RunSummary:
    """Collect from every company without touching the database."""
    summary = RunSummary(run_id=None, status="ok")
    for c in companies:
        summary.companies_checked += 1
        try:
            jobs = collect_fn(c["ats"], c["slug"], fetcher, c["name"])
        except Exception as exc:
            error, _ = _describe(exc)
            summary.errors.append(f"{c['ats']}/{c['slug']}: {error}")
            log.warning("  %-10s %-24s ERROR %s", c["ats"], c["slug"], error)
            continue
        summary.jobs_found += len(jobs)
        log.info("  %-10s %-24s %4d jobs", c["ats"], c["slug"], len(jobs))
    if summary.errors:
        summary.status = "failed" if len(summary.errors) == summary.companies_checked else "partial"
    return summary
