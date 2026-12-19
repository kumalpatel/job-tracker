"""One feed run: collect → normalize → store → dedupe → filter → staleness → counts. (Scoring comes
in a later phase.)

Order within a run:
1. Every active company board (Greenhouse, Lever, Ashby, Workable).
2. Indeed (if an `indeed_fn` is given and "indeed" is in `sources`).
3. Harvest: boards named in Indeed apply links that we don't know yet. Each one is collected right
   away; if that works the company is added (added_via 'harvest'), so its ATS copies are in the
   database before dedupe runs and win over the Indeed copies in this same run.
4. `db.process_run`: staleness, dedupe links, filters, per-source stage counts.

One failing board or search is logged and the run carries on. The run row is closed even if the
run is interrupted (Ctrl-C, or SIGTERM: run_feed.py turns it into SystemExit). A run killed outright
(SIGKILL) is closed as 'abandoned' by a later run. An interrupted run still filters and links what
it stored, but skips staleness, so nothing is counted as missed from a half-finished run.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from . import db, dedupe, filters
from .collectors import collect
from .collectors.indeed import IndeedResult
from .discovery import boards_in
from .fetch import BoardNotFound, Fetcher, FetchError, RobotsDisallowed
from .models import ATS_NAMES, UNKNOWN_COMPANY, CollectorError, NormalizedJob

log = logging.getLogger(__name__)

CollectFn = Callable[[str, str, Fetcher, str | None], list[NormalizedJob]]
IndeedFn = Callable[[], IndeedResult]
RunStatus = Literal["running", "ok", "partial", "failed"]

ALL_SOURCES: tuple[str, ...] = (*ATS_NAMES, "indeed")
MAX_HARVEST_PER_RUN = 25
"""At most this many new boards are tried per run, so one big Indeed day can't double the run time."""


@dataclass
class RunSummary:
    run_id: int | None
    status: RunStatus
    companies_checked: int = 0
    jobs_found: int = 0
    jobs_new: int = 0
    errors: list[str] = field(default_factory=list)
    stages: list[db.StageCounts] = field(default_factory=list)
    boards_added: list[str] = field(default_factory=list)
    """"ats/slug" for each company harvested this run (in a dry run: each that would be tried)."""
    checks: int = 0
    failed_checks: int = 0
    """Boards plus Indeed: how many were checked and how many of those failed."""

    def finish_status(self) -> RunStatus:
        if self.failed_checks and self.failed_checks == self.checks:
            return "failed"
        return "partial" if self.errors else "ok"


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


def _check_sources(sources: Collection[str]) -> None:
    unknown = set(sources) - set(ALL_SOURCES)
    if unknown:
        raise ValueError(f"unknown sources {sorted(unknown)}; pick from {', '.join(ALL_SOURCES)}")


def run_feed(
    conn: sqlite3.Connection,
    fetcher: Fetcher,
    *,
    collect_fn: CollectFn = collect,
    indeed_fn: IndeedFn | None = None,
    sources: Collection[str] = ALL_SOURCES,
    now: Callable[[], str] = db.utc_now,
) -> RunSummary:
    _check_sources(sources)
    companies = [c for c in db.active_companies(conn) if c.ats in sources]
    run_id = db.start_run(conn, now=now())
    summary = RunSummary(run_id=run_id, status="running")
    log.info("run %s: checking %d companies%s", run_id, len(companies), " + Indeed" if _wants_indeed(indeed_fn, sources) else "")
    fatal: str | None = None
    try:
        for company in companies:
            jobs, error, http_status, duration_ms, started = _collect_board(company, fetcher, collect_fn, now)
            _store_board(conn, summary, company, jobs, error, http_status, duration_ms, started)

        if _wants_indeed(indeed_fn, sources):
            result = _run_indeed(conn, summary, indeed_fn, now)
            _harvest(conn, summary, result.jobs, fetcher, collect_fn, sources, now)

        summary.stages = db.process_run(conn, run_id, now=now())
    except BaseException as exc:  # includes KeyboardInterrupt: still close the run row
        fatal = (
            "interrupted"
            if isinstance(exc, (KeyboardInterrupt, SystemExit))
            else f"{type(exc).__name__}: {exc}"
        )
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            # Jobs stored before the interrupt still get filtered and linked (so a repost or a
            # senior role can't sit in the feed as new); nothing is counted as missed.
            try:
                summary.stages = db.process_run(conn, run_id, now=now(), staleness=False)
            except Exception:
                log.exception("run %s: could not filter and link the jobs stored before the interrupt", run_id)
        raise
    finally:
        summary.status = "failed" if fatal else summary.finish_status()
        if not fatal and summary.companies_checked and not summary.jobs_found and summary.status != "failed":
            log.warning("run %s: every source returned 0 jobs; an API may have changed shape", run_id)
        db.finish_run(
            conn,
            run_id,
            status=summary.status,
            companies_checked=summary.companies_checked,
            jobs_found=summary.jobs_found,
            jobs_new=summary.jobs_new,
            errors=len(summary.errors),
            error=fatal,
            now=now(),
        )
    return summary


def _wants_indeed(indeed_fn: IndeedFn | None, sources: Collection[str]) -> bool:
    return indeed_fn is not None and "indeed" in sources


def _collect_board(company: db.Company, fetcher: Fetcher, collect_fn: CollectFn, now: Callable[[], str]):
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
            log.exception("%s/%s crashed", company.ats, company.slug)
    return jobs, error, http_status, int((time.monotonic() - t0) * 1000), started


def _store_board(
    conn: sqlite3.Connection,
    summary: RunSummary,
    company: db.Company,
    jobs: list[NormalizedJob],
    error: str | None,
    http_status: int | None,
    duration_ms: int,
    started: str,
) -> None:
    new = 0
    try:
        new = db.record_board_result(
            conn,
            summary.run_id,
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
        log.error("run %s: %s/%s %s", summary.run_id, company.ats, company.slug, error)
        try:
            db.record_board_result(
                conn,
                summary.run_id,
                company_id=company.id,
                source=company.ats,
                started_at=started,
                duration_ms=duration_ms,
                jobs=None,
                error=error,
            )
        except sqlite3.Error:
            log.exception("run %s: could not record the failure either", summary.run_id)
    summary.companies_checked += 1
    summary.checks += 1
    if error is None:
        summary.jobs_found += len(jobs)
        summary.jobs_new += new
        log.info("  %-10s %-24s %4d jobs (%d new)", company.ats, company.slug, len(jobs), new)
    else:
        summary.failed_checks += 1
        summary.errors.append(f"{company.ats}/{company.slug}: {error}")
        log.warning("  %-10s %-24s ERROR %s", company.ats, company.slug, error)


def _run_indeed(conn: sqlite3.Connection, summary: RunSummary, indeed_fn: IndeedFn, now: Callable[[], str]) -> IndeedResult:
    started = now()
    t0 = time.monotonic()
    try:
        result = indeed_fn()
    except Exception as exc:  # JobSpy itself blowing up (import error, bad version) is one failed source
        log.exception("indeed crashed")
        result = IndeedResult(errors=[f"indeed: {type(exc).__name__}: {exc}"])
    duration_ms = int((time.monotonic() - t0) * 1000)
    error = "; ".join(result.errors) if result.errors else None
    if result.searches_run == 0 and error is None:
        error = "indeed: no searches ran"
    elif error is None and not result.jobs:
        # Indeed blocking often looks like empty results, not an error. Treat it as not checked,
        # so no Indeed job counts as missed.
        error = f"indeed: all {result.searches_run} searches returned 0 jobs (blocked?)"
    new = 0
    try:
        new = db.record_board_result(
            conn,
            summary.run_id,
            company_id=None,
            source="indeed",
            started_at=started,
            duration_ms=duration_ms,
            jobs=result.jobs,
            error=error,
            keep_jobs_on_error=True,
        )
    except sqlite3.Error as exc:
        error = f"indeed: could not save jobs: {exc}"
        log.error("run %s: %s", summary.run_id, error)
        result = IndeedResult(errors=[error])
    summary.checks += 1
    if error is None or result.jobs:
        summary.jobs_found += len(result.jobs)
        summary.jobs_new += new
    if error is not None:
        summary.errors.extend(result.errors or [error])
        if not result.jobs:
            summary.failed_checks += 1
    log.info("  %-10s %-24s %4d jobs (%d new)%s", "indeed", f"{result.searches_run} searches", len(result.jobs), new,
             f", {len(result.errors)} searches failed" if result.errors else "")
    return result


def _harvest(
    conn: sqlite3.Connection,
    summary: RunSummary,
    indeed_jobs: Iterable[NormalizedJob],
    fetcher: Fetcher,
    collect_fn: CollectFn,
    sources: Collection[str],
    now: Callable[[], str],
) -> None:
    tried = 0
    for (ats, slug), name in boards_in(indeed_jobs).items():
        if ats not in sources or db.find_company(conn, ats, slug) is not None:
            continue
        if tried >= MAX_HARVEST_PER_RUN:
            log.info("harvest: reached %d new boards this run; the rest wait for the next run", MAX_HARVEST_PER_RUN)
            break
        tried += 1
        known_name = name if name and name != UNKNOWN_COMPANY else None
        probe = db.Company(id=0, name=known_name, ats=ats, slug=slug, tags=())  # type: ignore[arg-type]
        jobs, error, http_status, duration_ms, started = _collect_board(probe, fetcher, collect_fn, now)
        if error is not None:
            # Not added: the link was off, or the board is down. A later Indeed result can try again.
            log.info("  harvest    %-24s not added (%s)", f"{ats}/{slug}", error)
            continue
        # With no name from Indeed, use the board's own (the collector falls back to the slug).
        name = known_name or (jobs[0].company if jobs else slug)
        try:
            company = db.add_harvested_company(conn, name=name, ats=ats, slug=slug, now=started)
        except sqlite3.Error as exc:
            log.error("  harvest    %-24s could not be saved: %s", f"{ats}/{slug}", exc)
            continue
        summary.boards_added.append(f"{ats}/{slug}")
        log.info("  harvest    %-24s added %s", f"{ats}/{slug}", name)
        _store_board(conn, summary, company, jobs, None, http_status, duration_ms, started)


# ---------------- Dry run ----------------


def dry_run(
    companies: list[dict],
    fetcher: Fetcher,
    *,
    collect_fn: CollectFn = collect,
    indeed_fn: IndeedFn | None = None,
    sources: Collection[str] = ALL_SOURCES,
) -> RunSummary:
    """Collect without touching the database, and work out stage counts from this run's jobs alone
    (no history, so nothing is linked to past records). Boards found in Indeed links are listed in
    `boards_added` but not fetched."""
    _check_sources(sources)
    summary = RunSummary(run_id=None, status="ok")
    collected: list[tuple[NormalizedJob, str | None]] = []
    for c in companies:
        if c["ats"] not in sources:
            continue
        summary.companies_checked += 1
        summary.checks += 1
        try:
            jobs = collect_fn(c["ats"], c["slug"], fetcher, c["name"])
        except Exception as exc:
            error, _ = _describe(exc)
            summary.failed_checks += 1
            summary.errors.append(f"{c['ats']}/{c['slug']}: {error}")
            log.warning("  %-10s %-24s ERROR %s", c["ats"], c["slug"], error)
            continue
        summary.jobs_found += len(jobs)
        collected.extend((j, c["slug"]) for j in jobs)
        log.info("  %-10s %-24s %4d jobs", c["ats"], c["slug"], len(jobs))
    if _wants_indeed(indeed_fn, sources):
        summary.checks += 1
        try:
            result = indeed_fn()
        except Exception as exc:
            result = IndeedResult(errors=[f"indeed: {type(exc).__name__}: {exc}"])
        summary.errors.extend(result.errors)
        if not result.jobs and (result.errors or result.searches_run == 0):
            summary.failed_checks += 1
        summary.jobs_found += len(result.jobs)
        collected.extend((j, None) for j in result.jobs)
        known = {(c["ats"], c["slug"].lower()) for c in companies}
        summary.boards_added = [
            f"{ats}/{slug}" for (ats, slug) in boards_in(result.jobs) if (ats, slug.lower()) not in known and ats in sources
        ]
    summary.stages = stage_counts_in_memory(collected)
    summary.status = summary.finish_status()
    return summary


def stage_counts_in_memory(collected: list[tuple[NormalizedJob, str | None]]) -> list[db.StageCounts]:
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    records = [
        dedupe.Record(
            id=i,
            source=j.source,
            ats=j.ats,
            external_id=j.external_id,
            company=j.company,
            title=j.title,
            locations=j.locations,
            remote=j.remote,
            apply_url=j.apply_url,
            status="new",
            status_changed_at=stamp,
            first_seen_at=stamp,
            company_slug=slug,
        )
        for i, (j, slug) in enumerate(collected)
    ]
    links = dedupe.link_records(records)
    totals: dict[str, list[int]] = {}
    for i, (j, _) in enumerate(collected):
        t = totals.setdefault(j.source, [0, 0, 0])
        t[0] += 1
        if i in links.duplicate_of:
            continue
        t[1] += 1
        result = filters.evaluate(
            title=j.title, employment_type=j.employment_type, locations=j.locations, remote=j.remote, description=j.description
        )
        if result.excluded_reason is None:
            t[2] += 1
    order = {name: k for k, name in enumerate(ALL_SOURCES)}
    return [
        db.StageCounts(source, found, deduped, kept, kept)
        for source, (found, deduped, kept) in sorted(totals.items(), key=lambda kv: order.get(kv[0], len(order)))
    ]
