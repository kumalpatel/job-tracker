"""One feed run: collect → normalize → store → dedupe → filter → staleness → counts. (Scoring comes
after it, in run_feed.py.)

A run:
1. Picks the companies it reads (due.py): the likely ones, and the others' share of the day.
2. Reads the job systems and Indeed side by side, each in a line of its own (reading.py), for at most
   limits.READ_FOR_S. The lines only read. What they find is stored here, one company at a time.
3. Once Indeed is done, its line looks up the Greenhouse short apply links (grnh.se), once each (at most
   MAX_SHORT_LINKS_PER_RUN new ones per run; db.short_links remembers the answer), so harvest and dedupe can
   read the board they point at.
4. Harvest: boards named in Indeed apply links that we don't know yet (never Workday ones) join their own
   system's line. One that can be read is added as a company (added_via 'harvest'), so its ATS copies are in
   the database before dedupe runs and win over the Indeed copies in this same run.
5. Notes which companies there was no time for, or that Workday care kept us from asking: they go first next
   time. They have no run_sources row (or an incomplete one), so none of their jobs counts as missed.
6. `db.process_run`: board staleness, filters, dedupe links, Indeed closures, per-source stage counts.

One failing board or search is logged and the run carries on. The run row is closed even if the
run is interrupted (Ctrl-C, or SIGTERM: run_feed.py turns it into SystemExit). A run killed outright
(SIGKILL) is closed as 'abandoned' by a later run. An interrupted run still filters and links what
it stored, but skips staleness, so nothing is counted as missed from a half-finished run.
"""

from __future__ import annotations

import inspect
import logging
import sqlite3
import time
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Literal

from . import care, db, dedupe, due, filters, limits
from .collectors import collect
from .collectors._common import BoardJobs, BoardStopped
from .collectors.indeed import IndeedResult
from .discovery import boards_in, is_short_link, parse_board_url
from .fetch import Blocked, BoardNotFound, Fetcher, FetchError, HostDown, OutOfTime, RedirectResolver, RobotsDisallowed
from .models import ATS_NAMES, UNKNOWN_COMPANY, CollectorError, NormalizedJob, Skipped, StoredPosting
from .reading import LineStop, Reading, Task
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
    left_over: list[str] = field(default_factory=list)
    """"ats/slug" for each company left for the next run."""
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
    fetcher: Fetcher | None = None,
    *,
    fetcher_for: Callable[[str], Fetcher] | None = None,
    collect_fn: CollectFn = collect,
    indeed_fn: IndeedFn | None = None,
    sources: Collection[str] = ALL_SOURCES,
    now: Callable[[], str] = db.utc_now,
    progress: ProgressFn | None = None,
    on_run_id: Callable[[int], None] | None = None,
    pick: Callable[[sqlite3.Connection, Collection[str], str], due.Picked] = due.pick,
) -> RunSummary:
    """With `fetcher_for` (a new fetcher for each job system) the systems are read side by side; with one
    `fetcher`, everything is read one at a time."""
    _check_sources(sources)
    began = now()
    picked = pick(conn, sources, began)
    day = datetime.fromisoformat(began)
    for name, ats, _slug in db.paused_companies(conn):
        if ats in sources and not any((c.ats, c.slug) == (ats, _slug) for c in picked.companies):
            log.info("%s (%s) is paused: its site kept blocking us. It's tried again after %d days", name, ats, limits.TRY_PAUSED_AFTER_DAYS)
    run_id = db.start_run(conn, now=began)
    if on_run_id is not None:
        on_run_id(run_id)
    summary = RunSummary(run_id=run_id, status="running")
    log.info(
        "run %s: checking %d companies%s; %d more aren't due",
        run_id, len(picked.companies), " + Indeed" if _wants_indeed(indeed_fn, sources) else "", picked.not_due,
    )  # fmt: skip
    fatal: str | None = None
    try:
        with Reading(fetcher, fetcher_for) as reading:
            reading.care = care.WorkdayCare.from_history(conn, day, reading.clock.now)
            _Run(conn, summary, reading, collect_fn, indeed_fn, sources, now, began, progress).read(picked.companies)
        if progress is not None:
            progress("processing", None, None)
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


class _Run:
    """The reading part of one run: what goes into the lines, and storing what comes out."""

    def __init__(
        self, conn: sqlite3.Connection, summary: RunSummary, reading: Reading, collect_fn: CollectFn, indeed_fn: IndeedFn | None,
        sources: Collection[str], now: Callable[[], str], began: str, progress: ProgressFn | None,
    ) -> None:  # fmt: skip
        self._conn, self._summary, self._reading, self._collect, self._indeed_fn = conn, summary, reading, collect_fn, indeed_fn
        self._sources, self._now, self._began = sources, now, began
        self._tell = progress or (lambda stage, done, total: None)
        self._sites: list[_BoardResult] = []
        self._left: list[db.Company] = []
        self._boards_left = 0
        self._so_far = IndeedResult()
        """What Indeed's finished searches found, in case a later one never answers."""
        self._indeed_jobs: list[NormalizedJob] = []
        self._known_links: dict[str, str | None] = {}
        self._probes: dict[db.Company, _BoardResult | None] = {}
        """The boards harvest found, in the order Indeed named them, with what reading each gave."""

    def read(self, companies: list[db.Company]) -> None:
        total = self._boards_left = len(companies)
        today = datetime.fromisoformat(self._began).astimezone().date()
        for c in companies:
            stored = db.stored_postings(self._conn, c.id, today=today) if c.ats == "workday" else {}
            self._reading.add(_board_task(c, self._collect, self._now, stored=stored))
        if _wants_indeed(self._indeed_fn, self._sources):
            assert self._indeed_fn is not None
            self._reading.add(Task("indeed", _search_indeed(self._indeed_fn, self._now, self._so_far), about="searches", longest=None))
        elif not companies:
            return
        self._tell("boards" if companies else "indeed", 0 if companies else None, total or None)
        for task, how, value in self._reading.results():
            if isinstance(task.about, db.Company):
                self._board(task.about, how, value)
                if self._boards_left:
                    self._tell("boards", total - self._boards_left, total)
                elif task.about.id:  # the last of the planned ones
                    self._tell("indeed", None, None)
            elif task.about == "searches":
                self._searched(how, value)
            else:
                self._looked_up(value or {})
        self._add_harvested()
        if self._sites:
            log.info("workday: %d requests to %d companies in %.0f s, %d blocked", sum(r.requests for r in self._sites),
                     len(self._sites), sum(r.duration_ms for r in self._sites) / 1000, sum(r.blocked for r in self._sites))  # fmt: skip
        if self._left:
            self._summary.left_over = [f"{c.ats}/{c.slug}" for c in self._left]
            log.info("left for the next run, where they go first: %d companies: %s", len(self._left), ", ".join(self._summary.left_over))
            db.leave_over(self._conn, self._summary.run_id or 0, [c.id for c in self._left], now=self._began)

    def _board(self, company: db.Company, how: str, result: _BoardResult | None) -> None:
        if not company.id:  # one harvest found: it isn't a company yet
            self._probes[company] = result
            return
        self._boards_left -= 1
        if how == "no_answer":
            result = _BoardResult(started=self._now(), error=f"no answer in the {limits.READ_FOR_S // 60} minutes a run reads")
        if result is None or (result.cut_off and not result.jobs):
            self._left.append(company)  # not a word about how it did: it wasn't asked, or had no chance to answer
            return
        if result.cut_off:
            self._left.append(company)
        _store_board(self._conn, self._summary, company, result, seen_at=self._began)
        if company.ats == "workday":
            self._sites.append(result)
            log.info("  workday    %-24s %d requests", company.slug, result.requests)

    def _searched(self, how: str, found: _Searched | None) -> None:
        if found is None:
            errors = [*self._so_far.errors, "indeed: a search never answered"]
            found = _Searched(self._now(), 0, IndeedResult(jobs=list(self._so_far.jobs), errors=errors, searches_run=self._so_far.searches_run))
        result = _store_indeed(self._conn, self._summary, found, seen_at=self._began)
        self._indeed_jobs = result.jobs
        self._known_links = db.short_link_targets(self._conn, (j.apply_url for j in result.jobs if is_short_link(j.apply_url)))
        known = self._known_links
        self._reading.add(Task("indeed", lambda fetcher, stop: _resolve_short_links(result.jobs, fetcher, known), about="links", longest=None))

    def _looked_up(self, links: dict[str, tuple[int, str | None]]) -> None:
        _count_links(self._summary, links)
        for url, (status, target) in links.items():
            if remember_short_link(status, target):
                db.save_short_link(self._conn, url, target, http_status=status, now=self._now())
        jobs = _with_resolved_links(self._indeed_jobs, {**self._known_links, **{u: t for u, (_, t) in links.items()}})
        if not self._boards_left:
            self._tell("harvest", None, None)
        for board in _new_boards(self._conn, jobs, self._sources):
            self._probes[board] = None
            self._reading.add(_board_task(board, self._collect, self._now))

    def _add_harvested(self) -> None:
        """Once every one has been tried, so they join in the order Indeed named them, whichever answered first."""
        for board, result in self._probes.items():
            where = f"{board.ats}/{board.slug}"
            if result is None or result.error is not None or result.cut_off:
                # Not added: the link was off, the board is down, or there was no time. A later Indeed result can try again.
                log.info("  harvest    %-24s not added (%s)", where, result.error if result and result.error else "no time left")
                continue
            # With no name from Indeed, use the board's own (the collector falls back to the slug).
            name = board.name or (result.jobs[0].company if result.jobs else board.slug)
            try:
                company = db.add_harvested_company(self._conn, name=name, ats=board.ats, slug=board.slug, now=result.started)
            except sqlite3.Error as exc:
                log.error("  harvest    %-24s could not be saved: %s", where, exc)
                continue
            self._summary.boards_added.append(where)
            log.info("  harvest    %-24s added %s", where, name)
            _store_board(self._conn, self._summary, company, result, seen_at=self._began)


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
    retry_after: float | None = None
    """How long its site said to stay away, in seconds."""
    ask_after: str | None = None
    """The same as a moment."""
    cut_off: bool = False
    """The run was out of time before it was read to the end."""


def spread_workday[T](companies: Iterable[T], board: Callable[[T], tuple[str, str]]) -> list[T]:
    """The same companies, with the Workday ones spread evenly among the others and their servers taking
    turns ("wd1", "wd5"), so no server gets one company after another. Every other order stays."""
    sites, others = [], []
    for c in companies:
        (sites if board(c)[0] == "workday" else others).append(c)
    return due.spread(due.server_turns(sites, lambda c: board(c)[1]), others)


def _board_task(
    company: db.Company, collect_fn: CollectFn, now: Callable[[], str], *, stored: dict[str, StoredPosting] | None = None
) -> Task:
    """`stored`: what needn't be opened again. Only Workday opens a page for each posting."""
    return Task(
        company.ats,
        lambda fetcher, stop: _collect_board(company, fetcher, collect_fn, now, stop=stop, stored=stored),
        about=company,
        server=care.server_of(company.slug) if company.ats == "workday" else None,
        company_id=company.id,
    )


def _collect_board(
    company: db.Company,
    fetcher: Fetcher,
    collect_fn: CollectFn,
    now: Callable[[], str],
    *,
    stop: LineStop | None = None,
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
        result.retry_after = getattr(cause, "retry_after", None) if company.ats == "workday" else None
        if isinstance(cause, OutOfTime) and stop is not None and stop.run_over():
            # Nothing is wrong with the board. What was read is kept, and it's read first next time.
            result.cut_off, result.error, result.http_status = True, None, None
            result.note = CUT_OFF
        if not isinstance(cause, (FetchError, CollectorError)):
            log.exception("%s/%s crashed", company.ats, company.slug)
    if result.retry_after is not None:
        result.ask_after = care.ask_after(datetime.fromisoformat(now()), result.retry_after).isoformat(timespec="seconds")
    result.duration_ms = int((time.monotonic() - t0) * 1000)
    result.requests = getattr(fetcher, "requests_made", 0) - asked_before
    return result


def _store_board(
    conn: sqlite3.Connection,
    summary: RunSummary,
    company: db.Company,
    result: _BoardResult,
    *,
    seen_at: str,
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
            seen_at=seen_at,
            cut_off=result.cut_off,
            ask_after=result.ask_after,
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
                ask_after=result.ask_after,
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


CUT_OFF = "the check ran out of time, so it goes first next time"
"""Migration v17 knows a read that was cut off by these words, so don't change them."""


@dataclass
class _Searched:
    started: str
    duration_ms: int
    result: IndeedResult


def _search_indeed(indeed_fn: IndeedFn, now: Callable[[], str], so_far: IndeedResult | None = None) -> Callable[[Fetcher, LineStop], _Searched]:
    def run(fetcher: Fetcher, stop: LineStop) -> _Searched:
        started = now()
        t0 = time.monotonic()
        try:
            takes = inspect.signature(indeed_fn).parameters
            result = indeed_fn(**{k: v for k, v in (("stop", stop), ("into", so_far)) if k in takes})
        except Exception as exc:  # JobSpy itself blowing up (import error, bad version) is one failed source
            log.exception("indeed crashed")
            result = IndeedResult(errors=[f"indeed: {type(exc).__name__}: {exc}"])
        return _Searched(started, int((time.monotonic() - t0) * 1000), result)

    return run


def _store_indeed(conn: sqlite3.Connection, summary: RunSummary, found: _Searched, *, seen_at: str) -> IndeedResult:
    result = found.result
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
            started_at=found.started,
            duration_ms=found.duration_ms,
            jobs=result.jobs,
            error=error,
            keep_jobs_on_error=True,
            seen_at=seen_at,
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


def _count_links(summary: RunSummary, links: dict[str, tuple[int, str | None]]) -> None:
    summary.short_links_looked_up += len(links)
    summary.short_links_to_boards += sum(1 for _, t in links.values() if parse_board_url(t) is not None)


def _resolve_short_links(
    jobs: Iterable[NormalizedJob], fetcher: Fetcher, known: dict[str, str | None]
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
            if isinstance(exc, (RobotsDisallowed, HostDown, OutOfTime)):
                break  # the host is off limits or down for this run; don't try the rest
        except Exception:  # one odd link must never stop the run
            log.exception("a short link crashed")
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


def _new_boards(conn: sqlite3.Connection, indeed_jobs: Iterable[NormalizedJob], sources: Collection[str]) -> list[db.Company]:
    """The boards Indeed's apply links name that we don't know yet, as companies without an id."""
    found: list[db.Company] = []
    for (ats, slug), name in boards_in(indeed_jobs).items():
        if ats not in sources or db.find_company(conn, ats, slug) is not None:
            continue
        if len(found) >= MAX_HARVEST_PER_RUN:
            log.info("harvest: reached %d new boards this run; the rest wait for the next run", MAX_HARVEST_PER_RUN)
            break
        known_name = name if name and name != UNKNOWN_COMPANY else None
        found.append(db.Company(id=0, name=known_name, ats=ats, slug=slug, tags=()))  # type: ignore[arg-type]
    return found


# ---------------- Dry run ----------------


def dry_run(
    companies: list[dict],
    fetcher: Fetcher | None = None,
    *,
    fetcher_for: Callable[[str], Fetcher] | None = None,
    workday_care: Callable[[Callable[[], float]], care.WorkdayCare] = care.WorkdayCare,
    collect_fn: CollectFn = collect,
    indeed_fn: IndeedFn | None = None,
    sources: Collection[str] = ALL_SOURCES,
    known_short_links: dict[str, str | None] | None = None,
    targeting: Targeting = DEFAULT_TARGETING,
) -> RunSummary:
    """Collect without touching the database, and work out stage counts from this run's jobs alone
    (no history, so nothing is linked to past records). Every company given is read, side by side like a real
    run's and within the same limits. Short links already in
    `known_short_links` (read from the DB by the caller) are reused; others are looked up (up to
    MAX_SHORT_LINKS_PER_RUN, not stored). Boards found in Indeed links are listed in `boards_added`
    but not fetched."""
    _check_sources(sources)
    summary = RunSummary(run_id=None, status="ok")
    chosen = spread_workday([c for c in companies if c["ats"] in sources], lambda c: (c["ats"], c["slug"]))
    found: dict[int, list[NormalizedJob]] = {}
    indeed_jobs: list[NormalizedJob] = []
    known_links = known_short_links or {}
    with Reading(fetcher, fetcher_for) as reading:
        reading.care = workday_care(reading.clock.now)
        for i, c in enumerate(chosen, start=1):
            company = db.Company(id=-i, name=c["name"], ats=c["ats"], slug=c["slug"], tags=(), category=c.get("category"))
            reading.add(_board_task(company, collect_fn, db.utc_now))
        if _wants_indeed(indeed_fn, sources):
            assert indeed_fn is not None
            reading.add(Task("indeed", _search_indeed(indeed_fn, db.utc_now), about="searches", longest=None))
        for task, how, value in reading.results():
            if isinstance(task.about, db.Company):
                _count_dry(summary, task.about, how, value, found)
            elif task.about == "searches":
                result = value.result if value else IndeedResult(errors=["indeed: it didn't finish in time"])
                summary.checks += 1
                summary.errors.extend(result.errors)
                if not result.jobs and (result.errors or result.searches_run == 0):
                    summary.failed_checks += 1
                summary.jobs_found += len(result.jobs)
                indeed_jobs = result.jobs
                # Short links are looked up here too (nothing is stored), so the preview matches a real run.
                reading.add(
                    Task("indeed", lambda f, stop, jobs=result.jobs: _resolve_short_links(jobs, f, known_links), about="links", longest=None)
                )
            else:
                _count_links(summary, value or {})
                indeed_jobs = _with_resolved_links(indeed_jobs, {**known_links, **{u: t for u, (_, t) in (value or {}).items()}})
    collected = [(j, c["slug"]) for i, c in enumerate(chosen, start=1) for j in found.get(-i, ())]
    collected.extend((j, None) for j in indeed_jobs)
    known = {(c["ats"], c["slug"].lower()) for c in companies}
    summary.boards_added = [
        f"{ats}/{slug}" for (ats, slug) in boards_in(indeed_jobs) if (ats, slug.lower()) not in known and ats in sources
    ]
    summary.stages = stage_counts_in_memory(collected, targeting)
    summary.status = summary.finish_status()
    return summary


def _count_dry(summary: RunSummary, company: db.Company, how: str, result: _BoardResult | None, found: dict[int, list[NormalizedJob]]) -> None:
    where = f"{company.ats}/{company.slug}"
    if how == "no_answer":
        result = _BoardResult(started="", error="no answer in time")
    if result is None or result.cut_off:
        summary.left_over.append(where)
        log.info("  %-10s %-24s not read: no time left, or Workday is over for today", company.ats, company.slug)
        return
    summary.companies_checked += 1
    summary.checks += 1
    if result.error is not None:
        summary.failed_checks += 1
        summary.errors.append(f"{where}: {result.error}")
        log.warning("  %-10s %-24s ERROR %s", company.ats, company.slug, result.error)
        return
    summary.jobs_found += len(result.jobs)
    found[company.id] = list(result.jobs)
    log.info("  %-10s %-24s %4d jobs", company.ats, company.slug, len(result.jobs))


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
