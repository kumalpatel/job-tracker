"""Tailoring the To apply list: a queue of saved jobs, tailored one at a time, oldest first.

    uv run python -m tailor --queue                    # what saving a job starts (the dashboard does it)
    uv run python -m tailor --batch --trigger daily    # after the 7:00 run: catch up, then work the queue
    uv run python -m tailor --batch                    # "Tailor my To apply list now" in Settings

The queue (`tailor_queue`): saving a job to To apply adds it (web/lib/actions.ts, while Settings'
switch is on), and Skip, Close, Applied, Move back or an Undo of the save take it out, unless it's
already being tailored. `--batch` first adds up to "How many" To apply jobs that still have no
resume (ones that failed with an error that may go away, or were saved while the switch was off or
the plan was out), oldest saved first, then works the queue like `--queue` does.

Which jobs: in To apply (status saved), the listing not found closed, never tailored (no
`applications` row), and not one an earlier run found it can't tailor (the fact check, or too long
for one page: those would fail the same way again). Each job is checked again just before its turn;
one that no longer fits is dropped from the queue. A skipped job is never tailored.

A job waits GRACE_SECONDS after it was queued before its turn, so Undo on the save's toast (or
a quick Skip) takes it out before any of the plan is spent; it waits before taking tailor.lock, so
a job page's Tailor button isn't held up meanwhile. Jobs a catch-up queues don't wait.

One worker at a time: `tailor-queue.lock` next to the database. A second start (another save, the
7:00 run while a save's worker is going) adds its jobs and leaves them to the one that's going. The
worker waits its turn for `tailor.lock` (a job page's Tailor run, say), then holds it until the
queue is empty, so the job page's button waits. After letting go it looks at the queue once more,
so a job saved at that very moment isn't left waiting. It never holds the run lock, so Refresh
still works while it goes, and it never changes a score or a status.

One job failing is recorded and the queue goes on. The fact check and one page are the job's own
problem, so it's never tried again. Any other error (a build that didn't run, a timeout, the
database busy) may not be: the job leaves the queue and the next 7:00 run tries it again, and two
such errors in a row stop the run, since something is wrong with the setup rather than the jobs.
Claude itself failing (claude.ClaudeUnavailable: a usage limit, not signed in, not installed,
unreachable) stops it at once. A stop records why and leaves the job it was on, and the rest,
queued for the next save or the next morning. A usage limit also pauses tailoring until it resets
(tailor/pause.py): until then a save's worker does nothing, the 7:00 run only queues its catch-up,
and the dashboard starts the queue again once the time has passed. Before the first job it checks that `claude` and
`xelatex` can be found, so a daily run started with a bare PATH says so instead of failing job by job.

Records: each time the worker gets the lock and finds work is a `tailor_batches` row (trigger
save, daily or manual), with a `tailor_batch_jobs` row per job it tried. A daily or manual run
with nothing to do is recorded as done with 0, so Settings can say when it last ran.

After a job's resume is recorded, its written answers are put in line for drafting (answers/auto.py), which
starts once this run is over. Nothing about that can fail or slow a job here.

Settings (`app_settings` key `tailor_batch`): {"on": bool, "count": 0..15, "draft": bool}; missing or
unreadable means on, 5 and on. "draft" is the drafting after tailoring. "on" decides whether a save queues its job and whether the 7:00 run catches up;
"Tailor my To apply list now" (--trigger manual) works either way. "count" is how many To apply
jobs a catch-up adds.

Exit codes: 0 done (every job it took was tried, however each went, or nothing to do, or another
worker took the jobs), 1 error, 6 stopped because Claude failed or the setup looks broken.
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import shutil
import signal
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from job_tracker.db import utc_now
from job_tracker.targeting import decode, raw

from . import build, library, output, pause, pipeline, progress
from .claude import ClaudeUnavailable, Runner, TailorError
from .jobinput import load as load_job

log = logging.getLogger(__name__)

SETTINGS_KEY = "tailor_batch"
DEFAULT_ON = True
DEFAULT_COUNT = 5
MAX_COUNT = 15

QUEUE_LOCK_NAME = "tailor-queue.lock"

STOPPED = 6

GRACE_SECONDS = 15
"""A job waits this long after it was queued before its turn, so Undo on the save's toast (6 s),
or a quick Skip, takes it out before any of the plan is spent."""

PERMANENT = ("fact_check", "too_long")
"""Failures that would happen again the same way: the job is never tried again."""
ERRORS_IN_A_ROW = 2
"""Other errors this many jobs in a row stop the run: the setup is broken, not the jobs."""


@dataclass(frozen=True)
class Settings:
    on: bool = DEFAULT_ON
    count: int = DEFAULT_COUNT
    draft: bool = True
    """Draft a saved job's written answers once its first resume is ready."""


def load_settings(conn: sqlite3.Connection) -> Settings:
    value = decode(raw(conn, SETTINGS_KEY), SETTINGS_KEY)
    if not isinstance(value, dict):
        return Settings()
    on = value.get("on")
    count = value.get("count")
    if isinstance(count, float) and count.is_integer():
        count = int(count)
    if not (isinstance(count, int) and not isinstance(count, bool)):
        count = DEFAULT_COUNT
    draft = value.get("draft")
    return Settings(on=on if isinstance(on, bool) else DEFAULT_ON, count=max(0, min(MAX_COUNT, count)), draft=draft if isinstance(draft, bool) else True)


@dataclass(frozen=True)
class Candidate:
    job_id: int
    company: str
    title: str
    queued_at: str = ""


ELIGIBLE = f"""
    j.status = 'saved' AND j.listing_closed_at IS NULL
    AND NOT EXISTS (SELECT 1 FROM applications a WHERE a.job_id = j.id)
    AND NOT EXISTS (
        SELECT 1 FROM tailor_batch_jobs b WHERE b.job_id = j.id AND b.outcome = 'failed'
        AND json_extract(b.error, '$.kind') IN ({", ".join(f"'{k}'" for k in PERMANENT)})
    )
"""
"""A job the queue may tailor. web/lib/actions.ts (queueing a save) and web/lib/tailor-batch.ts
(the To apply chips, Settings' count) use the same rule; a change to one must change the others."""


def catch_up(conn: sqlite3.Connection, count: int) -> list[int]:
    """Queue up to `count` To apply jobs that can be tailored and aren't queued yet, oldest saved
    first. Returns their ids, in that order."""
    if count <= 0:
        return []
    rows = conn.execute(
        f"""SELECT j.id FROM jobs j
            WHERE {ELIGIBLE} AND NOT EXISTS (SELECT 1 FROM tailor_queue q WHERE q.job_id = j.id)
            ORDER BY j.status_changed_at, j.id LIMIT ?""",
        (count,),
    ).fetchall()
    picked = [r[0] for r in rows]
    if picked:
        # You didn't just save these: no wait for an Undo.
        now = (datetime.now(UTC) - timedelta(seconds=GRACE_SECONDS)).isoformat(timespec="seconds")
        with conn:
            conn.executemany("INSERT OR IGNORE INTO tailor_queue (job_id, queued_at) VALUES (?, ?)", [(i, now) for i in picked])
    return picked


def drop_stale(conn: sqlite3.Connection) -> None:
    """Take out of the queue every job that no longer fits (skipped, applied, tailored by hand)."""
    with conn:
        conn.execute(f"DELETE FROM tailor_queue WHERE job_id NOT IN (SELECT j.id FROM jobs j WHERE {ELIGIBLE})")


def queued(conn: sqlite3.Connection) -> list[Candidate]:
    """The queue as it stands, in turn order: queued first, then oldest saved (a catch-up queues
    its jobs at the same moment)."""
    rows = conn.execute(
        f"""SELECT j.id, j.company, j.title, q.queued_at FROM tailor_queue q JOIN jobs j ON j.id = q.job_id
            WHERE {ELIGIBLE} ORDER BY q.queued_at, j.status_changed_at, j.id"""
    )
    return [Candidate(r["id"], r["company"] or "", r["title"] or "", r["queued_at"]) for r in rows]


def _age(stamp: str, now: datetime) -> float:
    try:
        return (now - datetime.fromisoformat(stamp)).total_seconds()
    except (TypeError, ValueError):
        return GRACE_SECONDS  # unreadable: don't hold it up


def _dequeue(conn: sqlite3.Connection, job_id: int) -> None:
    with conn:
        conn.execute("DELETE FROM tailor_queue WHERE job_id = ?", (job_id,))


def _start(conn: sqlite3.Connection, trigger: str, total: int) -> int:
    with conn:
        cur = conn.execute(
            "INSERT INTO tailor_batches (trigger, started_at, state, total) VALUES (?, ?, 'running', ?)", (trigger, utc_now(), total)
        )
    return int(cur.lastrowid)


def _set_total(conn: sqlite3.Connection, batch_id: int, total: int) -> None:
    with conn:
        conn.execute("UPDATE tailor_batches SET total = ? WHERE id = ?", (total, batch_id))


def _record(conn, batch_id: int, job_id: int, position: int, outcome: str, *, folder: str | None = None, error: dict | None = None) -> None:
    with conn:
        conn.execute(
            "INSERT INTO tailor_batch_jobs (batch_id, job_id, position, outcome, folder, error, finished_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (batch_id, job_id, position, outcome, folder, json.dumps(error, ensure_ascii=False) if error else None, utc_now()),
        )


def _finish(conn, batch_id: int, state: str, stop_reason: str | None = None) -> None:
    with conn:
        conn.execute(
            "UPDATE tailor_batches SET state = ?, finished_at = ?, stop_reason = ? WHERE id = ?",
            (state, utc_now(), stop_reason, batch_id),
        )


def queue_drafts(conn: sqlite3.Connection, job_id: int, say: Callable[[str], None]) -> None:
    """Its resume is ready whatever happens here."""
    try:
        from answers import auto  # it reads this module's settings and queue

        auto.enqueue(conn, job_id)
    except Exception as exc:
        say(f"tailor: couldn't put job {job_id}'s answers in line for drafting ({type(exc).__name__})")


def _failure(exc: Exception) -> dict:
    """The same shape as the single run's progress-file error (tailor/cli.py)."""
    if isinstance(exc, build.StillTooLong):
        return {"kind": "too_long", "message": str(exc), "dropped": exc.dropped}
    if isinstance(exc, pipeline.FactCheckFailed):
        failures = [{"claim_id": f["claim_id"], "text": f.get("text", ""), "problem": f.get("problem") or ""} for f in exc.failures]
        return {"kind": "fact_check", "message": str(exc), "failures": failures, "questions": exc.questions}
    return {"kind": "error", "message": str(exc) or type(exc).__name__}


Tailor = Callable[..., pipeline.Result]


def _raise_system_exit(signum, frame):
    raise SystemExit(128 + signum)


def missing_tools() -> str | None:
    """Why a run can't start: `claude` or `xelatex` isn't on PATH (launchd starts the daily check
    with a bare PATH; job_tracker/schedule.py adds their folders). None when both are there."""
    if not shutil.which("claude"):
        return "the claude command isn't installed (or isn't on the daily check's PATH)"
    if not shutil.which("xelatex"):
        return "xelatex isn't installed (or isn't on the daily check's PATH), so no resume can be built"
    return None


def queue_lock_path(db_path: str | Path) -> Path:
    return Path(db_path).resolve().parent / QUEUE_LOCK_NAME


@contextmanager
def _queue_lock(db_path: Path) -> Iterator[bool]:
    """The one-worker lock: True while this process holds it, False if another worker does."""
    path = queue_lock_path(db_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    except OSError as exc:
        raise progress.LockError(f"can't create {path}: {exc.strerror or exc}") from exc
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            mine = True
        except BlockingIOError:
            mine = False
        yield mine
    finally:
        os.close(fd)


@dataclass
class _Deps:
    runner: Runner
    builder: build.Builder
    load_library: Callable[[], library.Library]
    applications_root: Path
    say: Callable[[str], None]
    tailor: Tailor
    check_tools: Callable[[], str | None]
    sleep: Callable[[float], None] = time.sleep
    now: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))


def _settle(conn: sqlite3.Connection, deps: _Deps, tried: set[int]) -> list[Candidate]:
    """The queue once its first job has waited out GRACE_SECONDS (dropping what no longer fits
    as it goes), less jobs this run already tried. Empty when nothing is left."""
    while True:
        drop_stale(conn)
        waiting = [c for c in queued(conn) if c.job_id not in tried]
        if not waiting:
            return []
        left = GRACE_SECONDS - _age(waiting[0].queued_at, deps.now())
        if left <= 0:
            return waiting
        deps.sleep(left)


def run(
    db_path: Path,
    conn: sqlite3.Connection,
    *,
    trigger: str,
    count: int = 0,
    runner: Runner,
    builder: build.Builder,
    load_library: Callable[[], library.Library],
    applications_root: Path,
    say: Callable[[str], None] = print,
    tailor: Tailor = pipeline.tailor,
    check_tools: Callable[[], str | None] = missing_tools,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], datetime] | None = None,
) -> int:
    """Catch up (daily, manual: up to `count` To apply jobs), then work the queue until it's empty.
    A SIGTERM (launchd, a kill) becomes SystemExit, so the run's row and progress file still say
    it ended."""
    deps = _Deps(runner, builder, load_library, applications_root, say, tailor, check_tools, sleep, now or (lambda: datetime.now(UTC)))
    previous = signal.signal(signal.SIGTERM, _raise_system_exit)
    try:
        if trigger != "save":
            added = catch_up(conn, count)
            if added:
                say(f"queued {len(added)} To apply job{'s' if len(added) != 1 else ''} with no resume yet, oldest saved first")
        first = True
        while True:
            if wait := _paused(conn, trigger, deps):
                say(f"tailor: Claude's usage limit was reached, so nothing new starts {pause.describe(wait)}; {len(queued(conn))} waiting")
                return 0
            with _queue_lock(db_path) as mine:
                if not mine:
                    say("tailor: another tailor run is working through the queue; it takes these too")
                    return 0
                code = _work(db_path, conn, trigger, first, deps)
            if code != 0:
                return code
            # A job saved just as this worker let go: its own start found the lock still held.
            drop_stale(conn)
            if not queued(conn):
                return 0
            first = False
    except progress.LockError as exc:
        say(f"tailor: error: {exc}")
        return 1
    finally:
        signal.signal(signal.SIGTERM, previous)


def _paused(conn: sqlite3.Connection, trigger: str, deps: _Deps) -> pause.Pause | None:
    """The usage-limit pause, for a run nobody asked for by hand."""
    return None if trigger == "manual" else pause.active(conn, deps.now())


def _work(db_path: Path, conn: sqlite3.Connection, trigger: str, first: bool, deps: _Deps) -> int:
    """With the queue lock held: let the first job wait out its grace (Undo), wait for tailor.lock,
    then tailor every queued job."""
    record_empty = first and trigger != "save"
    if not _settle(conn, deps, set()) and not record_empty:
        deps.say("tailor: nothing is waiting to be tailored")
        return 0

    def ready() -> bool:  # again, once it's its turn: it may have waited a while for the lock
        if _paused(conn, trigger, deps):  # the run it waited for hit the limit
            return False
        drop_stale(conn)
        return bool(queued(conn)) or record_empty

    with progress.hold(db_path, "batch", wait=True, ready=ready) as prog:
        if prog is None:
            return 0
        code = _run_held(prog, conn, trigger, record_empty, deps)
        prog.between_jobs()
        prog.finish(code)
        return code


def _run_held(prog, conn, trigger, record_empty, deps: _Deps) -> int:
    waiting = queued(conn)
    batch_id = _start(conn, trigger, len(waiting))
    prog.batch_started(batch_id, len(waiting), trigger)
    try:
        if not pause.active(conn, deps.now()):
            pause.clear(conn)  # one that has passed: this run is the start it was waiting for
        return _tailor_each(prog, conn, batch_id, deps)
    except BaseException as exc:
        # Stopped from outside (SIGTERM, Ctrl-C) or something unexpected: say so, then let it end.
        prog.between_jobs()
        why = "it was stopped before it finished" if isinstance(exc, (SystemExit, KeyboardInterrupt)) else f"it hit an error: {str(exc).splitlines()[0] if str(exc) else type(exc).__name__}"
        try:
            _finish(conn, batch_id, "failed", why)
        except sqlite3.Error:
            pass
        raise


def _tailor_each(prog, conn, batch_id, deps: _Deps) -> int:
    say = deps.say
    if not queued(conn):
        say("tailor: nothing to tailor (every job in To apply has a resume, or can't be tailored)")
        _finish(conn, batch_id, "done")
        return 0
    if why := deps.check_tools():
        say(f"tailor: stopped: {why}")
        _finish(conn, batch_id, "stopped", why)
        return STOPPED
    try:
        lib = deps.load_library()
    except Exception as exc:
        say(f"tailor: error: can't read the library: {exc}")
        _finish(conn, batch_id, "failed", f"the library couldn't be read: {str(exc).splitlines()[0] if str(exc) else type(exc).__name__}")
        return 1
    counts = {"ready": 0, "needs_answers": 0, "failed": 0}
    errors_in_a_row = 0
    index = 0
    # A job tried in this run and saved again meanwhile waits for the next run (a second
    # record of it in this one would break tailor_batch_jobs' one-row-per-job rule).
    tried: set[int] = set()
    while True:
        # Checked again before each turn: you may have skipped or applied to a job meanwhile.
        waiting = _settle(conn, deps, tried)
        if not waiting:
            break
        c = waiting[0]
        index += 1
        total = index - 1 + len(waiting)
        _set_total(conn, batch_id, total)
        tried.add(c.job_id)
        prog.next_job(index, c.job_id, c.company, c.title, total)
        say(f"[{index}/{total}] {c.title} at {c.company}")
        try:
            job = load_job(str(c.job_id), conn)
            result = deps.tailor(job, conn, deps.runner, deps.builder, lib, deps.applications_root, log=say, on_step=prog.step)
        except ClaudeUnavailable as exc:
            # The job stays queued: it isn't its fault.
            say(f"tailor: stopped: {exc}")
            _set_total(conn, batch_id, index - 1 + len(queued(conn)))  # "Stopped after 3 of 7": the rest still wait
            _finish(conn, batch_id, "stopped", exc.reason)
            if exc.is_limit:
                say(f"tailor: jobs you save wait {pause.describe(pause.begin(conn, str(exc), deps.now()))}")
            return STOPPED
        except Exception as exc:  # one job's failure doesn't stop the rest
            if not isinstance(exc, TailorError):
                log.exception("tailoring job %s failed unexpectedly", c.job_id)
            first = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
            error = _failure(exc)
            say(f"tailor: {c.title} at {c.company} wasn't tailored: {first}")
            _record(conn, batch_id, c.job_id, index, "failed", error=error)
            _dequeue(conn, c.job_id)
            counts["failed"] += 1
            errors_in_a_row = 0 if error["kind"] in PERMANENT else errors_in_a_row + 1
            if errors_in_a_row >= ERRORS_IN_A_ROW:
                why = f"{ERRORS_IN_A_ROW} jobs in a row couldn't be tailored, so something may be wrong with the setup (last: {first})"
                say(f"tailor: stopped: {why}")
                _set_total(conn, batch_id, index + len(queued(conn)))
                _finish(conn, batch_id, "stopped", why)
                return STOPPED
        else:
            errors_in_a_row = 0
            pause.clear(conn)  # Claude answers (a run started by hand during a pause)
            outcome = "needs_answers" if output.needs_answers(result.questions) else "ready"
            _record(conn, batch_id, c.job_id, index, outcome, folder=output.rel(result.folder))
            _dequeue(conn, c.job_id)
            counts[outcome] += 1
            queue_drafts(conn, c.job_id, say)
        prog.between_jobs()
    _set_total(conn, batch_id, index)
    _finish(conn, batch_id, "done")
    say(
        f"tailored {counts['ready'] + counts['needs_answers']} of {index}: {counts['ready']} ready, "
        f"{counts['needs_answers']} need answers, {counts['failed']} couldn't be tailored"
    )
    return 0
