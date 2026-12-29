"""One feed run: collect → normalize → store → dedupe → filter → staleness → counts. (Scoring comes
in a later phase.)

Order within a run:
1. Every active company board (Greenhouse, Lever, Ashby, Workable, Workday), one at a time. A
   company paused because its site kept blocking us is skipped (db._count_block).
2. Indeed (if an `indeed_fn` is given and "indeed" is in `sources`).
3. Short links: Greenhouse short apply links (grnh.se) on Indeed jobs are looked up once each (at
   most MAX_SHORT_LINKS_PER_RUN new ones per run; db.short_links remembers the answer), so harvest
   and dedupe can read the board they point at.
4. Harvest: boards named in Indeed apply links that we don't know yet (never Workday ones). Each one is collected right
   away; if that works the company is added (added_via 'harvest'), so its ATS copies are in the
   database before dedupe runs and win over the Indeed copies in this same run.
5. `db.process_run`: board staleness, filters, dedupe links, Indeed closures, per-source stage counts.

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
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Literal

from . import db, dedupe, filters
from .collectors import collect
from .collectors._common import BoardJobs, BoardStopped
from .collectors.indeed import IndeedResult
from .discovery import boards_in, is_short_link, parse_board_url
from .fetch import Blocked, BoardNotFound, Fetcher, FetchError, HostDown, RedirectResolver, RobotsDisallowed
from .models import ATS_NAMES, UNKNOWN_COMPANY, CollectorError, NormalizedJob, Skipped, StoredPosting
from .targeting import DEFAULT as DEFAULT_TARGETING
from .targeting import Targeting

log = logging.getLogger(__name__)

CollectFn = Callable[..., list[NormalizedJob]]
"""(ats, slug, fetcher, company name), plus `category=` for a company that has one, and `stored=` for a Workday one with
postings that needn't be opened again."""
IndeedFn = Callable[..., IndeedResult]
"""`collectors.indeed.collect_all`, or a fake in tests. Called with no arguments, or with
`searches=` (run_feed.py passes the searches Settings still wants), so it must accept that keyword
whenever Settings leaves out the Phoenix search (Phoenix Metro and Casa Grande & Maricopa both off)
or the remote one."""
ProgressFn = Callable[[str, "int | None", "int | None"], None]
"""(stage, done, total): told where a run is, for the dashboard's Refresh button (see runlock)."""
RunStatus = Literal["running", "ok", "partial", "failed"]

ALL_SOURCES: tuple[str, ...] = (*ATS_NAMES, "indeed")
MAX_HARVEST_PER_RUN = 25
"""At most this many new boards are tried per run, so one big Indeed day can't double the run time."""
MAX_SHORT_LINKS_PER_RUN = 50
"""At most this many short links are looked up per run (about one second each). The rest wait."""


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
    short_links_looked_up: int = 0
    short_links_to_boards: int = 0
    """Short links looked up this run, and how many of those pointed at a board we can read."""
    not_missed: set[int] = field(default_factory=set)
    """Stored jobs a board may still list as a posting without a link (db.could_be_skipped)."""
    checks: int = 0
    failed_checks: int = 0
    """Boards plus Indeed: how many were checked and how many of those failed."""

    def finish_status(self) -> RunStatus:
        if self.failed_checks and self.failed_checks == self.checks:
            return "failed"
        return "partial" if self.errors else "ok"


def _describe(exc: Exception) -> tuple[str, int | None]:
    if isinstance(exc, BoardStopped):
        what, status = _describe(exc.cause)
        return f"{what}, after {len(exc.jobs)} jobs" if exc.jobs else what, status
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
    progress: ProgressFn | None = None,
    on_run_id: Callable[[int], None] | None = None,
) -> RunSummary:
    _check_sources(sources)
    tell = progress or (lambda stage, done, total: None)
    companies = spread_workday([c for c in db.active_companies(conn) if c.ats in sources], lambda c: (c.ats, c.slug))
    for name, ats, _slug in db.paused_companies(conn):
        if ats in sources:
            log.info("%s (%s) is paused: its site kept blocking us. Turn it back on in Settings", name, ats)
    run_id = db.start_run(conn, now=now())
    if on_run_id is not None:
        on_run_id(run_id)
    summary = RunSummary(run_id=run_id, status="running")
    log.info("run %s: checking %d companies%s", run_id, len(companies), " + Indeed" if _wants_indeed(indeed_fn, sources) else "")
    fatal: str | None = None
    try:
        asked: list[_BoardResult] = []
        for i, company in enumerate(companies):
            tell("boards", i, len(companies))
            result = _collect_board(company, fetcher, collect_fn, now, stored=_stored(conn, company, now()))
            _store_board(conn, summary, company, result)
            if company.ats == "workday":
                asked.append(result)
                log.info("  workday    %-24s %d requests", company.slug, result.requests)
        if asked:
            log.info("workday: %d requests to %d companies in %.0f s, %d blocked", sum(r.requests for r in asked),
                     len(asked), sum(r.duration_ms for r in asked) / 1000, sum(r.blocked for r in asked))  # fmt: skip

        if _wants_indeed(indeed_fn, sources):
            tell("indeed", None, None)
            result = _run_indeed(conn, summary, indeed_fn, now)
            known = db.short_link_targets(conn, (j.apply_url for j in result.jobs if is_short_link(j.apply_url)))
            looked_up = _resolve_short_links(summary, result.jobs, fetcher, known)
            for url, (status, target) in looked_up.items():
                if remember_short_link(status, target):
                    db.save_short_link(conn, url, target, http_status=status, now=now())
            jobs = _with_resolved_links(result.jobs, {**known, **{u: t for u, (_, t) in looked_up.items()}})
            tell("harvest", None, None)
            _harvest(conn, summary, jobs, fetcher, collect_fn, sources, now)

        tell("processing", None, None)
        summary.stages = db.process_run(conn, run_id, now=now(), not_missed=summary.not_missed)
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


@dataclass
class _BoardResult:
    started: str
    jobs: list[NormalizedJob] = field(default_factory=list)
    """With an error: what was read before it (Workday only; the others are all or nothing)."""
    error: str | None = None
    http_status: int | None = None
    note: str | None = None
    """Why a board that answered wasn't read to the end."""
    skipped: tuple[Skipped, ...] = ()
    """Postings it listed that couldn't be stored (no link)."""
    blocked: bool = False
    duration_ms: int = 0
    requests: int = 0
    """How many this company got, robots.txt included."""


def spread_workday[T](companies: Iterable[T], board: Callable[[T], tuple[str, str]]) -> list[T]:
    """The same companies, with the Workday ones spread evenly among the others and their servers taking
    turns ("wd1", "wd5"), so no server gets one company after another. Every other order stays."""
    servers: dict[str, list[T]] = {}
    others: list[T] = []
    for c in companies:
        ats, slug = board(c)
        if ats == "workday":
            servers.setdefault(slug.partition("/")[0].rpartition(".")[2], []).append(c)
        else:
            others.append(c)
    turns: list[T] = []
    count = sum(map(len, servers.values()))
    share = {name: len(left) for name, left in servers.items()}
    credit = dict.fromkeys(servers, 0)
    for _ in range(count):  # the server furthest behind its share goes next, so a big one doesn't bunch up
        for name in servers:
            credit[name] += share[name]
        name = max((n for n in servers if servers[n]), key=lambda n: credit[n])
        credit[name] -= count
        turns.append(servers[name].pop(0))
    out: list[T] = []
    for i, c in enumerate(turns):
        out += others[len(others) * i // count : len(others) * (i + 1) // count]
        out.append(c)
    return out if turns else others


def _stored(conn: sqlite3.Connection, company: db.Company, now: str) -> dict[str, StoredPosting]:
    """What needn't be opened again. Only Workday opens a page for each posting."""
    if company.ats != "workday":
        return {}
    return db.stored_postings(conn, company.id, today=datetime.fromisoformat(now).astimezone().date())


def _collect_board(
    company: db.Company,
    fetcher: Fetcher,
    collect_fn: CollectFn,
    now: Callable[[], str],
    *,
    stored: dict[str, StoredPosting] | None = None,
) -> _BoardResult:
    result = _BoardResult(started=now())
    t0 = time.monotonic()
    asked_before = getattr(fetcher, "requests_made", 0)
    extra: dict[str, object] = {"category": company.category} if company.category else {}
    if stored:
        extra["stored"] = stored
    try:
        result.jobs = collect_fn(company.ats, company.slug, fetcher, company.name, **extra)
        if isinstance(result.jobs, BoardJobs):
            result.note, result.skipped = result.jobs.note, result.jobs.skipped
    except Exception as exc:  # one board failing must never stop the run
        result.error, result.http_status = _describe(exc)
        cause = exc.cause if isinstance(exc, BoardStopped) else exc
        result.jobs = exc.jobs if isinstance(exc, BoardStopped) else []
        result.blocked = isinstance(cause, Blocked)
        if not isinstance(cause, (FetchError, CollectorError)):
            log.exception("%s/%s crashed", company.ats, company.slug)
    result.duration_ms = int((time.monotonic() - t0) * 1000)
    result.requests = getattr(fetcher, "requests_made", 0) - asked_before
    return result


def _store_board(
    conn: sqlite3.Connection,
    summary: RunSummary,
    company: db.Company,
    result: _BoardResult,
) -> None:
    jobs, error = result.jobs, result.error
    new = 0
    try:
        new = db.record_board_result(
            conn,
            summary.run_id,
            company_id=company.id,
            source=company.ats,
            started_at=result.started,
            duration_ms=result.duration_ms,
            jobs=jobs,
            http_status=result.http_status,
            error=error,
            keep_jobs_on_error=bool(jobs),
            note=result.note,
            blocked=result.blocked,
        )
    except sqlite3.Error as exc:
        # The whole board's write rolled back. Try to at least record the failure; if the DB
        # is still unavailable, log it and move on to the next board.
        error, jobs, new = f"could not save jobs: {exc}", [], 0
        log.error("run %s: %s/%s %s", summary.run_id, company.ats, company.slug, error)
        try:
            db.record_board_result(
                conn,
                summary.run_id,
                company_id=company.id,
                source=company.ats,
                started_at=result.started,
                duration_ms=result.duration_ms,
                jobs=None,
                error=error,
                blocked=result.blocked,
            )
        except sqlite3.Error:
            log.exception("run %s: could not record the failure either", summary.run_id)
    if error is None and result.skipped:
        kept = db.could_be_skipped(conn, summary.run_id, company.id, result.skipped)
        summary.not_missed |= kept
        log.info("  %s/%s: %d skipped; %d stored jobs could be one of them and stay as they are", company.ats, company.slug, len(result.skipped), len(kept))
    summary.companies_checked += 1
    summary.checks += 1
    summary.jobs_found += len(jobs)
    summary.jobs_new += new
    if error is None:
        note = f"; not read to the end: {result.note}" if result.note else ""
        log.info("  %-10s %-24s %4d jobs (%d new)%s", company.ats, company.slug, len(jobs), new, note)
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


def _resolve_short_links(
    summary: RunSummary, jobs: Iterable[NormalizedJob], fetcher: Fetcher, known: dict[str, str | None]
) -> dict[str, tuple[int, str | None]]:
    """Look up short links not in `known`: {url: (http status, target)}. A link whose lookup failed
    (network, robots, 5xx) is left out, so it is tried again next run. Never raises."""
    if not callable(getattr(fetcher, "redirect_target", None)):
        return {}
    resolver: RedirectResolver = fetcher  # type: ignore[assignment]
    todo = list(dict.fromkeys(j.apply_url for j in jobs if is_short_link(j.apply_url) and j.apply_url not in known))
    if len(todo) > MAX_SHORT_LINKS_PER_RUN:
        log.info("short links: %d new; looking up %d now, the rest next run", len(todo), MAX_SHORT_LINKS_PER_RUN)
    found: dict[str, tuple[int, str | None]] = {}
    for url in todo[:MAX_SHORT_LINKS_PER_RUN]:
        try:
            found[url] = _follow_short_link(resolver, url)
        except FetchError as exc:
            log.info("  a short link wasn't looked up (%s)", exc)
            if isinstance(exc, (RobotsDisallowed, HostDown)):
                break  # the host is off limits or down for this run; don't try the rest
        except Exception:  # one odd link must never stop the run
            log.exception("a short link crashed")
    to_boards = sum(1 for _, t in found.values() if parse_board_url(t) is not None)
    summary.short_links_looked_up += len(found)
    summary.short_links_to_boards += to_boards
    return found


SHORT_LINK_HOPS = 3
"""A short link can point at another one first (http://grnh.se/x -> https://grnh.se/x)."""


def _follow_short_link(resolver: RedirectResolver, url: str) -> tuple[int, str | None]:
    """(status, target) after following short-link hops; the target is never itself a short link."""
    status, target = resolver.redirect_target(url)
    for _ in range(SHORT_LINK_HOPS - 1):
        if not is_short_link(target):
            break
        status, target = resolver.redirect_target(target)  # type: ignore[arg-type]
    return (status, None) if is_short_link(target) else (status, target)


def remember_short_link(status: int, target: str | None) -> bool:
    """Keep the answer for good only when it is one: a redirect, or the link is gone (404 / 410).
    Anything else (a 403 bot check, an odd 200 page) is tried again next run."""
    return target is not None or status in (404, 410)


def _with_resolved_links(jobs: Iterable[NormalizedJob], targets: dict[str, str | None]) -> list[NormalizedJob]:
    """The jobs with each short apply link replaced by where it points (when that's known)."""
    return [replace(j, apply_url=targets[j.apply_url]) if targets.get(j.apply_url or "") else j for j in jobs]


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
        result = _collect_board(probe, fetcher, collect_fn, now)
        if result.error is not None:
            # Not added: the link was off, or the board is down. A later Indeed result can try again.
            log.info("  harvest    %-24s not added (%s)", f"{ats}/{slug}", result.error)
            continue
        # With no name from Indeed, use the board's own (the collector falls back to the slug).
        name = known_name or (result.jobs[0].company if result.jobs else slug)
        try:
            company = db.add_harvested_company(conn, name=name, ats=ats, slug=slug, now=result.started)
        except sqlite3.Error as exc:
            log.error("  harvest    %-24s could not be saved: %s", f"{ats}/{slug}", exc)
            continue
        summary.boards_added.append(f"{ats}/{slug}")
        log.info("  harvest    %-24s added %s", f"{ats}/{slug}", name)
        _store_board(conn, summary, company, result)


# ---------------- Dry run ----------------


def dry_run(
    companies: list[dict],
    fetcher: Fetcher,
    *,
    collect_fn: CollectFn = collect,
    indeed_fn: IndeedFn | None = None,
    sources: Collection[str] = ALL_SOURCES,
    known_short_links: dict[str, str | None] | None = None,
    targeting: Targeting = DEFAULT_TARGETING,
) -> RunSummary:
    """Collect without touching the database, and work out stage counts from this run's jobs alone
    (no history, so nothing is linked to past records). Short links already in
    `known_short_links` (read from the DB by the caller) are reused; others are looked up (up to
    MAX_SHORT_LINKS_PER_RUN, not stored). Boards found in Indeed links are listed in `boards_added`
    but not fetched."""
    _check_sources(sources)
    summary = RunSummary(run_id=None, status="ok")
    collected: list[tuple[NormalizedJob, str | None]] = []
    for c in spread_workday(companies, lambda c: (c["ats"], c["slug"])):
        if c["ats"] not in sources:
            continue
        summary.companies_checked += 1
        summary.checks += 1
        try:
            extra = {"category": c["category"]} if c.get("category") else {}
            jobs = collect_fn(c["ats"], c["slug"], fetcher, c["name"], **extra)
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
        # Short links are looked up here too (nothing is stored), so the preview matches a real run.
        known_links = known_short_links or {}
        looked_up = _resolve_short_links(summary, result.jobs, fetcher, known_links)
        indeed_jobs = _with_resolved_links(result.jobs, {**known_links, **{u: t for u, (_, t) in looked_up.items()}})
        collected.extend((j, None) for j in indeed_jobs)
        known = {(c["ats"], c["slug"].lower()) for c in companies}
        summary.boards_added = [
            f"{ats}/{slug}" for (ats, slug) in boards_in(indeed_jobs) if (ats, slug.lower()) not in known and ats in sources
        ]
    summary.stages = stage_counts_in_memory(collected, targeting)
    summary.status = summary.finish_status()
    return summary


def stage_counts_in_memory(
    collected: list[tuple[NormalizedJob, str | None]], targeting: Targeting = DEFAULT_TARGETING
) -> list[db.StageCounts]:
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
            title=j.title,
            employment_type=j.employment_type,
            locations=j.locations,
            remote=j.remote,
            description=j.description,
            targeting=targeting,
        )
        if result.excluded_reason is None and result.move_for is None:
            t[2] += 1
    order = {name: k for k, name in enumerate(ALL_SOURCES)}
    return [
        db.StageCounts(source, found, deduped, kept, kept)
        for source, (found, deduped, kept) in sorted(totals.items(), key=lambda kv: order.get(kv[0], len(order)))
    ]
