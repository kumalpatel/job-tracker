"""Overnight tailoring: tailor the top new matches one at a time, best score first.

    uv run python -m tailor --batch                    # what Settings says (on, 5 jobs by default)
    uv run python -m tailor --batch --trigger daily    # what run_feed.py --daily starts after the 7:00 run

Which jobs: the ones in New matches (the dashboard's rule, web/lib/lifecycle.ts buildLists): an
untouched, open, scored feed job that doesn't need a move, scores at or above the cutoff, and was
found inside the "older after" window (by the Phoenix calendar day, like the dashboard). On top of
that: never tailored (no `applications` row), not a repost of a job you applied to or saved (those
can only be skipped), and not one an earlier batch found it can't tailor (the fact check, or too
long for one page: those would fail the same way again). Best score first, then the newest id, the
same order New matches shows. Each job is checked again just before its turn.

One job failing is recorded and the batch goes on. The fact check and one page are the job's own
problem, so later batches leave it out. Any other error (a build that didn't run, a timeout, the
database busy) may not be: the job is tried again next time, and two such errors in a row stop the
batch, since something is wrong with the setup rather than the jobs. Claude itself failing
(claude.ClaudeUnavailable: a usage limit, not signed in, not installed, unreachable) stops it at
once. A stop records why; the job it was on isn't counted against it. Before the first job it checks
that `claude` and `xelatex` can be found, so a daily check started with a bare PATH says so instead
of failing job by job. The batch never changes a score or a status. It holds tailor.lock for its
whole run (one tailor run at a time), but not the run lock, so Refresh still works while it goes.

Settings (`app_settings` key `tailor_batch`): {"on": bool, "count": 0..15}; missing or unreadable
means on and 5. "on" only decides whether the daily run starts a batch: "Tailor top matches now"
(--trigger manual) runs whatever it says, with the count.

Exit codes: 0 done (every picked job was tried, however each went, or nothing to do), 1 error,
5 another tailor run is going, 6 stopped because Claude failed, 7 a check or re-score is going
(manual only: the scores are half done until it ends).
"""

from __future__ import annotations

import json
import logging
import math
import os
import shutil
import signal
import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from job_tracker import runlock
from job_tracker.db import utc_now
from job_tracker.targeting import decode, raw

from . import build, library, output, pipeline, progress
from .claude import ClaudeUnavailable, Runner, TailorError
from .jobinput import load as load_job

log = logging.getLogger(__name__)

SETTINGS_KEY = "tailor_batch"
DEFAULT_ON = True
DEFAULT_COUNT = 5
MAX_COUNT = 15

DEFAULT_CUTOFF = 60
DEFAULT_OLDER_AFTER = 3
"""web/lib/data.ts DEFAULT_CUTOFF and DEFAULT_AGING.olderAfterDays."""
MAX_AGING_DAYS = 60

STOPPED = 6
SCORING = 7

PERMANENT = ("fact_check", "too_long")
"""Failures that would happen again the same way: a later batch leaves the job out."""
ERRORS_IN_A_ROW = 2
"""Other errors this many jobs in a row stop the batch: the setup is broken, not the jobs."""


@dataclass(frozen=True)
class Settings:
    on: bool = DEFAULT_ON
    count: int = DEFAULT_COUNT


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
    return Settings(on=on if isinstance(on, bool) else DEFAULT_ON, count=max(0, min(MAX_COUNT, count)))


@dataclass(frozen=True)
class Candidate:
    job_id: int
    company: str
    title: str
    score: int


def _js_round(x: float) -> int:
    return math.floor(x + 0.5)


def _cutoff(conn: sqlite3.Connection) -> int:
    v = decode(raw(conn, "cutoff"), "cutoff")
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return DEFAULT_CUTOFF
    return min(100, max(0, _js_round(v)))


def _older_after(conn: sqlite3.Connection) -> int:
    v = decode(raw(conn, "aging"), "aging")
    days = v.get("olderAfterDays") if isinstance(v, dict) else None
    if isinstance(days, bool) or not isinstance(days, (int, float)) or not math.isfinite(days):
        days = DEFAULT_OLDER_AFTER
    return min(MAX_AGING_DAYS - 1, max(1, _js_round(days)))


def time_zone() -> ZoneInfo:
    """The dashboard's time zone (web/lib/db.ts timeZone): JOB_TRACKER_TZ, else Phoenix."""
    return ZoneInfo(os.environ.get("JOB_TRACKER_TZ") or "America/Phoenix")


def _local_day(stamp: str, tz: ZoneInfo) -> date | None:
    try:
        return datetime.fromisoformat(stamp).astimezone(tz).date()
    except (TypeError, ValueError):
        return None


_ELIGIBLE = f"""
    j.status = 'new' AND j.duplicate_of IS NULL AND j.excluded_reason IS NULL AND j.listing_closed_at IS NULL
    AND j.role_family IS NOT NULL AND s.score IS NOT NULL
    AND (j.move_for IS NULL OR trim(j.move_for, ' ' || char(9, 10, 11, 12, 13)) = '')
    AND NOT EXISTS (SELECT 1 FROM applications a WHERE a.job_id = j.id)
    AND NOT EXISTS (
        SELECT 1 FROM tailor_batch_jobs b WHERE b.job_id = j.id AND b.outcome = 'failed'
        AND json_extract(b.error, '$.kind') IN ({", ".join(f"'{k}'" for k in PERMANENT)})
    )
"""


def _repost_ok(conn: sqlite3.Connection, target: int | None) -> bool:
    """A repost is in New matches and worth tailoring only when the earlier record was dismissed
    (skipped or closed, never applied). Applied or saved: it can only be skipped. Moved back to
    New (or no history): the dashboard hides the repost and shows the earlier one."""
    if target is None:
        return True
    rows = [r[0] for r in conn.execute("SELECT status FROM status_history WHERE job_id = ? ORDER BY changed_at, id", (target,))]
    if not rows or any(s in output.SENT_STATUSES for s in rows):
        return False
    return rows[-1] in ("skipped", "closed")


def _eligible(conn: sqlite3.Connection, *, today: date | None, job_id: int | None = None) -> Iterator[Candidate]:
    """Every job that's in New matches and can be tailored (or just `job_id`), best first."""
    tz = time_zone()
    today = today or datetime.now(tz).date()
    cutoff, older_after = _cutoff(conn), _older_after(conn)
    only = "AND j.id = ?" if job_id is not None else ""
    rows = conn.execute(
        f"""SELECT j.id, j.company, j.title, j.first_seen_at, j.repost_of, s.score
            FROM jobs j JOIN job_scores s ON s.job_id = j.id
            WHERE {_ELIGIBLE} AND s.score >= ? {only}
            ORDER BY s.score DESC, j.id DESC""",
        (cutoff, *([job_id] if job_id is not None else [])),
    )
    for r in rows:
        found = _local_day(r["first_seen_at"], tz)
        if found is None or (today - found).days >= older_after:
            continue
        if not _repost_ok(conn, r["repost_of"]):
            continue
        yield Candidate(r["id"], r["company"] or "", r["title"] or "", r["score"])


def candidates(conn: sqlite3.Connection, count: int, *, today: date | None = None) -> list[Candidate]:
    """The top `count` jobs to tailor, best first. Never changes anything."""
    picked: list[Candidate] = []
    if count <= 0:
        return picked
    for c in _eligible(conn, today=today):
        picked.append(c)
        if len(picked) == count:
            break
    return picked


def still_eligible(conn: sqlite3.Connection, job_id: int, *, today: date | None = None) -> bool:
    """Checked again just before a job's turn, by the same rule: you may have saved or skipped it,
    or a re-score may have moved it below the cutoff, meanwhile."""
    return next(iter(_eligible(conn, today=today, job_id=job_id)), None) is not None


def _start(conn: sqlite3.Connection, trigger: str, total: int) -> int:
    with conn:
        cur = conn.execute(
            "INSERT INTO tailor_batches (trigger, started_at, state, total) VALUES (?, ?, 'running', ?)", (trigger, utc_now(), total)
        )
    return int(cur.lastrowid)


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
    """Why a batch can't start: `claude` or `xelatex` isn't on PATH (launchd starts the daily check
    with a bare PATH; job_tracker/schedule.py adds their folders). None when both are there."""
    if not shutil.which("claude"):
        return "the claude command isn't installed (or isn't on the daily check's PATH)"
    if not shutil.which("xelatex"):
        return "xelatex isn't installed (or isn't on the daily check's PATH), so no resume can be built"
    return None


def run(
    db_path: Path,
    conn: sqlite3.Connection,
    *,
    trigger: str,
    count: int,
    runner: Runner,
    builder: build.Builder,
    load_library: Callable[[], library.Library],
    applications_root: Path,
    say: Callable[[str], None] = print,
    tailor: Tailor = pipeline.tailor,
    today: date | None = None,
    check_tools: Callable[[], str | None] = missing_tools,
) -> int:
    """Tailor up to `count` top new matches. Takes tailor.lock for the whole batch. A SIGTERM
    (launchd, a kill) becomes SystemExit, so the batch's row and progress file still say it ended."""
    if trigger == "manual" and runlock.running(db_path):
        say("tailor: a check or re-score is going; tailor top matches once it's done (the scores aren't final yet)")
        return SCORING
    previous = signal.signal(signal.SIGTERM, _raise_system_exit)
    try:
        with progress.hold(db_path, "batch") as prog:
            code = _run_held(prog, conn, trigger, count, runner, builder, load_library, applications_root, say, tailor, today, check_tools)
            prog.between_jobs()
            prog.finish(code)
            return code
    except progress.TailorBusy as exc:
        say(f"tailor: {exc}")
        return 5
    except progress.LockError as exc:
        say(f"tailor: error: {exc}")
        return 1
    finally:
        signal.signal(signal.SIGTERM, previous)


def _run_held(prog, conn, trigger, count, runner, builder, load_library, applications_root, say, tailor, today, check_tools) -> int:
    picked = candidates(conn, count, today=today)
    batch_id = _start(conn, trigger, len(picked))
    prog.batch_started(batch_id, len(picked), trigger)
    try:
        return _tailor_each(prog, conn, batch_id, picked, runner, builder, load_library, applications_root, say, tailor, today, check_tools)
    except BaseException as exc:
        # Stopped from outside (SIGTERM, Ctrl-C) or something unexpected: say so, then let it end.
        prog.between_jobs()
        why = "it was stopped before it finished" if isinstance(exc, (SystemExit, KeyboardInterrupt)) else f"it hit an error: {str(exc).splitlines()[0] if str(exc) else type(exc).__name__}"
        try:
            _finish(conn, batch_id, "failed", why)
        except sqlite3.Error:
            pass
        raise


def _tailor_each(prog, conn, batch_id, picked, runner, builder, load_library, applications_root, say, tailor, today, check_tools) -> int:
    if not picked:
        say("tailor: no new matches to tailor (every one is tailored, saved, skipped or below your cutoff)")
        _finish(conn, batch_id, "done")
        return 0
    if why := check_tools():
        say(f"tailor: stopped: {why}")
        _finish(conn, batch_id, "stopped", why)
        return STOPPED
    say(f"tailoring the top {len(picked)} new match{'es' if len(picked) != 1 else ''}, best first")
    try:
        lib = load_library()
    except Exception as exc:
        say(f"tailor: error: can't read the library: {exc}")
        _finish(conn, batch_id, "failed", f"the library couldn't be read: {str(exc).splitlines()[0] if str(exc) else type(exc).__name__}")
        return 1
    counts = {"ready": 0, "needs_answers": 0, "failed": 0, "skipped": 0}
    errors_in_a_row = 0
    for i, c in enumerate(picked, start=1):
        if not still_eligible(conn, c.job_id, today=today):
            say(f"[{i}/{len(picked)}] skipped {c.title} at {c.company}: saved, skipped or tailored since the batch began")
            _record(conn, batch_id, c.job_id, i, "skipped")
            counts["skipped"] += 1
            continue
        prog.next_job(i, c.job_id, c.company, c.title)
        say(f"[{i}/{len(picked)}] {c.title} at {c.company} (score {c.score})")
        try:
            job = load_job(str(c.job_id), conn)
            result = tailor(job, conn, runner, builder, lib, applications_root, log=say, on_step=prog.step)
        except ClaudeUnavailable as exc:
            say(f"tailor: stopped: {exc}")
            _finish(conn, batch_id, "stopped", exc.reason)
            return STOPPED
        except Exception as exc:  # one job's failure doesn't stop the rest
            if not isinstance(exc, TailorError):
                log.exception("tailoring job %s failed unexpectedly", c.job_id)
            first = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
            error = _failure(exc)
            say(f"tailor: {c.title} at {c.company} wasn't tailored: {first}")
            _record(conn, batch_id, c.job_id, i, "failed", error=error)
            counts["failed"] += 1
            errors_in_a_row = 0 if error["kind"] in PERMANENT else errors_in_a_row + 1
            if errors_in_a_row >= ERRORS_IN_A_ROW:
                why = f"{ERRORS_IN_A_ROW} jobs in a row couldn't be tailored, so something may be wrong with the setup (last: {first})"
                say(f"tailor: stopped: {why}")
                _finish(conn, batch_id, "stopped", why)
                return STOPPED
        else:
            errors_in_a_row = 0
            outcome = "needs_answers" if any(result.questions.values()) else "ready"
            _record(conn, batch_id, c.job_id, i, outcome, folder=output.rel(result.folder))
            counts[outcome] += 1
        prog.between_jobs()
    _finish(conn, batch_id, "done")
    say(
        f"tailored {counts['ready'] + counts['needs_answers']} of {len(picked)}: {counts['ready']} ready, "
        f"{counts['needs_answers']} need answers, {counts['failed']} couldn't be tailored"
        + (f", {counts['skipped']} skipped" if counts["skipped"] else "")
    )
    return 0
