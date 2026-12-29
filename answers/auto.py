"""Drafting by itself after tailoring (docs/ANSWERS_PLAN.md step 8): `python -m answers --waiting`.

Tailoring a saved job's first resume leaves a `queued` row in `answer_runs` (enqueue). Once tailoring has let go
of its lock, this works through them, oldest first: read the job's Greenhouse form if it has one, then draft what
nobody has answered or drafted. It's always its own process, started when tailoring is over, so it can't change
how tailoring or the 7:00 run went.

Before every call to Claude it looks again:
- the job left To apply (Skip, Undo, Applied): the run is `stopped`, and what's finished stays. Saved again, it
  goes back in line (web/lib/drafting-queue.ts).
- a job waits to be tailored, in the queue or by a press of Tailor: drafting steps aside, and carries on after it.
- the usage limit: the run goes back to `queued` until the limit resets.
A run whose process died is tried once more. While it runs, `error` says who runs it: AUTO, or AGAIN the second time.
A question with an answer, a draft or a reason there's none is never picked, so nothing is written over or redone.
"""

from __future__ import annotations

import fcntl
import os
import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from job_tracker import db
from job_tracker.fetch import Fetcher, feed_fetcher
from tailor import batch, library, pause
from tailor.claude import ClaudeUnavailable, Runner
from tailor.progress import lock_path

from . import cli, form, questions

LOCK_NAME = "answers-queue.lock"
NEXT_NAME = "tailor-next.lock"
"""Held by a Tailor press that waits for the drafting to step aside (tailor/cli.py)."""
LOG_NAME = "last-answers.log"
WAIT_S, POLL_S = 900.0, 3.0
"""How long to wait for tailoring, or a press of Draft answers, to finish."""
FORMS_AT_ONCE = 30


AUTO, AGAIN = "auto", "again"


class Left(Exception):
    """The job isn't in To apply any more."""


class StepAside(Exception):
    """A job waits to be tailored."""


def enqueue(conn: sqlite3.Connection, job_id: int) -> bool:
    """A saved job's first resume is ready: put its drafting in line, if the setting is on. If it left To apply
    while it was tailored, that's noted, so an Undo puts it in line (web/lib/drafting-queue.ts)."""
    if not batch.load_settings(conn).draft:
        return False
    with conn:
        return conn.execute(
            "INSERT INTO answer_runs (job_id, state, error, queued_at) SELECT j.id, iif(j.status = 'saved', 'queued', 'stopped'), iif(j.status = 'saved', NULL, 'left'), ? FROM jobs j WHERE j.id = ? "
            "AND NOT EXISTS (SELECT 1 FROM answer_runs r WHERE r.job_id = j.id AND r.state = 'queued')",
            (db.utc_now(), job_id),
        ).rowcount > 0  # fmt: skip


def waiting(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT id, job_id FROM answer_runs WHERE state = 'queued' ORDER BY queued_at, id").fetchall()


def start(db_path: Path, resume_dir: Path, model: str | None = None) -> bool:
    """Start the work in its own process and leave it to it. Only when there's something to do; never raises."""
    try:
        with closing(db.connect(db_path)) as conn:
            if not waiting(conn) and not form.saved_jobs(conn, unread_only=True):
                return False
        logs = db_path.resolve().parent / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        with os.fdopen(os.open(logs / LOG_NAME, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "w") as log:
            subprocess.Popen(
                [sys.executable, "-m", "answers", "--waiting", "--db", str(db_path), "--resume-dir", str(resume_dir), *(["--model", model] if model else [])],
                cwd=Path(__file__).resolve().parents[1], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
            )  # fmt: skip
        return True
    except (OSError, sqlite3.Error, RuntimeError):
        return False


def taken(path: Path) -> bool:
    """Someone holds this lock."""
    try:
        fd = os.open(path, os.O_RDWR)
    except FileNotFoundError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(fd)


def drafting(conn: sqlite3.Connection, db_path: Path) -> bool:
    """This worker is drafting now, so a press of Tailor gets its turn before the next call to Claude."""
    return taken(db_path.resolve().parent / LOCK_NAME) and conn.execute("SELECT 1 FROM answer_runs WHERE state = 'running' AND error IN (?, ?)", (AUTO, AGAIN)).fetchone() is not None


@contextmanager
def ahead(db_path: Path) -> Iterator[None]:
    """Ask the drafting to step aside, for as long as this is open."""
    fd = os.open(db_path.resolve().parent / NEXT_NAME, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH)
        yield
    finally:
        os.close(fd)


def _tailoring_waits(conn: sqlite3.Connection, db_path: Path) -> bool:
    """The queue's worker with jobs to do (a queue nobody works on, after a setup error say, holds nothing up), or a press."""
    folder = db_path.resolve().parent
    try:
        fd = os.open(folder / NEXT_NAME, os.O_RDWR)
    except FileNotFoundError:
        pressed = False
    else:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            pressed = False
        except BlockingIOError:
            pressed = True
        finally:
            os.close(fd)
    return pressed or (bool(batch.queued(conn)) and taken(batch.queue_lock_path(db_path)))


def _pick_up(conn: sqlite3.Connection) -> None:
    """Runs a dead worker left behind (this one holds the only worker's lock): once more, then they've failed."""
    with conn:
        conn.execute("UPDATE answer_runs SET state = 'failed', finished_at = ?, error = 'crashed' WHERE state = 'running' AND error = ?", (db.utc_now(), AGAIN))
        conn.execute("UPDATE answer_runs SET state = 'queued', pid = NULL, started_at = NULL, error = ? WHERE state = 'running' AND error = ?", (AGAIN, AUTO))


def _hold(path: Path, wait_s: float, sleep: Callable[[float], None]) -> int | None:
    """The lock at `path`, or None when it's still taken after `wait_s`."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            if wait_s <= 0:
                os.close(fd)
                return None
            wait_s -= POLL_S
            sleep(POLL_S)


def _end(conn: sqlite3.Connection, run_id: int, state: str, error: str | None = None) -> None:
    with conn:
        if state == "queued":
            conn.execute("UPDATE answer_runs SET state = 'queued', pid = NULL, started_at = NULL, error = ? WHERE id = ?", (error, run_id))
        else:
            conn.execute("UPDATE answer_runs SET state = ?, finished_at = ?, error = ? WHERE id = ?", (state, db.utc_now(), error, run_id))


def _left(conn: sqlite3.Connection, run_id: int) -> None:
    """Stopped because it left. Back already (an Undo since)? In line again, in the same write."""
    with conn:
        conn.execute(
            "UPDATE answer_runs SET (state, error) = (SELECT iif(j.status = 'saved', 'queued', 'stopped'), iif(j.status = 'saved', NULL, 'left') FROM jobs j WHERE j.id = job_id), finished_at = ? WHERE id = ?",
            (db.utc_now(), run_id),
        )


def _in_to_apply(conn: sqlite3.Connection, job_id: int) -> bool:
    return conn.execute("SELECT 1 FROM jobs WHERE id = ? AND status = 'saved'", (job_id,)).fetchone() is not None


def read_forms(conn: sqlite3.Connection, fetcher_factory: Callable[[], Fetcher], every: bool) -> None:
    """The forms of the jobs in To apply that haven't been read; with `every`, all of them, to catch a change.
    A form that can't be read never stops the rest."""
    jobs = form.saved_jobs(conn, unread_only=not every)[:FORMS_AT_ONCE]
    if not jobs:
        return
    with fetcher_factory() as fetcher:
        for job in jobs:
            try:
                cli.say(job["id"], f"form {form.read(conn, job, fetcher)}")
            except Exception as exc:  # noqa: BLE001 (its message may quote the form: only its type is said)
                cli.say(job["id"], f"form not read: {type(exc).__name__}")


def _draft_next(conn: sqlite3.Connection, db_path: Path, resume_dir: Path, runner: Runner, sleep, **research) -> bool:
    """Take the next run in line. False: stop for now (what's left stays in line)."""
    left = waiting(conn)
    if not left or pause.active(conn, datetime.now(UTC)):
        return False
    run_id, job_id = left[0]["id"], left[0]["job_id"]
    if not batch.load_settings(conn).draft:
        _end(conn, run_id, "stopped", "off")
        return True
    if not _in_to_apply(conn, job_id):
        _end(conn, run_id, "stopped", "left")
        return True
    if not questions.to_draft(conn, job_id):
        _end(conn, run_id, "done")
        return True
    lock = _hold(lock_path(db_path), WAIT_S, sleep)
    if lock is None:
        return False
    try:
        # It may have been a while: look again.
        if pause.active(conn, datetime.now(UTC)) or _tailoring_waits(conn, db_path):
            return False
        picked = questions.to_draft(conn, job_id)
        with conn:
            mine = conn.execute("UPDATE answer_runs SET state = 'running', pid = ?, started_at = ?, error = iif(error = ?, error, ?) WHERE id = ? AND state = 'queued'", (os.getpid(), db.utc_now(), AGAIN, AUTO, run_id)).rowcount
        if not mine:
            return True

        def step(what: str, rewrite: int) -> None:
            if not _in_to_apply(conn, job_id):
                raise Left
            if _tailoring_waits(conn, db_path):
                raise StepAside
            cli.show_step(db_path, run_id, job_id, what, rewrite)

        try:
            job = cli.load_job(conn, job_id)
            n = cli.draft(conn, run_id, job, questions.ids(conn, job_id, picked, db.utc_now()), library.load(resume_dir), runner, step, **research)
        except Left:
            _left(conn, run_id)
            cli.say(job_id, "stopped: it left To apply")
            return True
        except StepAside:
            _end(conn, run_id, "queued")
            cli.say(job_id, "waiting: a resume comes first")
            return False
        except Exception as exc:  # noqa: BLE001 (its message may quote a question: only its type is said)
            kind = cli.error_kind(exc)
            cli.say(job_id, f"stopped: {type(exc).__name__} ({kind})")
            if kind == "limit":
                pause.begin(conn, str(exc), datetime.now(UTC))
            _end(conn, run_id, "queued" if kind == "limit" else "failed", kind)
            return not isinstance(exc, ClaudeUnavailable)
        # A long form goes in rounds. Asked again for the same ones would go round forever: then it's done.
        more = questions.to_draft(conn, job_id)
        _end(conn, run_id, "queued" if more and not any(q in picked for q in more) else "done")
        cli.say(job_id, f"done, {n} question(s)")
        return True
    finally:
        os.close(lock)


def run(db_path: Path, resume_dir: Path, runner: Runner, *, every_form: bool = False, fetcher_factory: Callable[[], Fetcher] = feed_fetcher, sleep=time.sleep, **research) -> int:
    with closing(db.connect(db_path)) as conn:
        conn.execute(f"PRAGMA busy_timeout = {cli.BUSY_TIMEOUT_MS}")
        while True:
            only = _hold(db_path.resolve().parent / LOCK_NAME, 0, sleep)
            if only is None:
                return 0  # the one that's going takes these too
            try:
                _pick_up(conn)
                read_forms(conn, fetcher_factory, every_form)
                every_form = False
                going = True
                while going and waiting(conn):
                    going = _draft_next(conn, db_path, resume_dir, runner, sleep, **research)
            finally:
                os.close(only)
            # One put in line just as this let go found the lock still held.
            if not going or not waiting(conn):
                return 0
