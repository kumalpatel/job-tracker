"""One tailor run at a time, and what the running one is doing (for the job page's Tailor button).

The whole run holds an exclusive lock on `tailor.lock` next to the database. The OS lets go of it
when the process ends, however it ends, so a crashed run never leaves it stuck. A second run that
can't get the lock stops at once with TailorBusy; the CLI turns that into exit code 5. (The
applications folder's own lock in output.py still guards folder choice for anything that calls the
pipeline directly.)

While it holds the lock, a run keeps `tailor-progress.json` (next to the database) up to date:

    {"state": "running", "pid": 123, "job": "12345", "job_id": 12345, "company": "Globex",
     "title": "...", "started_at": "...", "step": 3, "rewrite": 1, "updated_at": "..."}

A run of the tailor queue (tailor/batch.py) holds the lock for every job it tailors and keeps one
"running" file the whole time, with the job it's on and a "batch" field:

    {"job": "batch", "job_id": 12345, ..., "batch": {"id": 4, "trigger": "daily", "index": 3,
     "total": 5, "started_at": "..."}}

A batch that took the lock straight after a single job's run keeps that run's ending as
"previous" ({"job_id", "company", "title", "started_at", "finished_at", "exit_code", "folder",
"error"}), so the dashboard still sees how it ended.

At the end the batch's file has no job in it (job_id null), so no job page takes the batch's ending
as its own; how each job went is in the tailor_batch_jobs table.

and, when it ends, the same with "state": "finished", "finished_at", "exit_code", "folder" (on
success) and "error" (on failure):

    {"kind": "fact_check" | "too_long" | "error", "message": "...",
     "failures": [{"claim_id", "text", "problem"}], "questions": [...], "dropped": [...]}

The file is replaced in one step (temp file, then rename), so a reader never sees half of it. A
"running" file whose pid is gone is a run that crashed; the dashboard says so.
"""

from __future__ import annotations

import fcntl
import json
import os
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from job_tracker.db import utc_now

LOCK_NAME = "tailor.lock"
PROGRESS_NAME = "tailor-progress.json"
STEPS = 6


class LockError(Exception):
    """The lock file couldn't be created (the database's folder is missing or not writable)."""


class TailorBusy(Exception):
    def __init__(self, other: dict[str, Any] | None):
        self.other = other or {}
        what = self.other.get("company") or self.other.get("job")
        super().__init__(
            (f"a tailor run is already going (for {what})" if what else "a tailor run is already going, or answers are being drafted") + "; wait for it to finish"
        )


def lock_path(db_path: str | Path) -> Path:
    return Path(db_path).resolve().parent / LOCK_NAME


def progress_path(db_path: str | Path) -> Path:
    return Path(db_path).resolve().parent / PROGRESS_NAME


def read(path: str | Path) -> dict[str, Any] | None:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


@dataclass
class Progress:
    """Writes the progress file. Never raises: a run must not fail because progress couldn't be shown."""

    path: Path
    job: str
    state: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        now = utc_now()
        # A queue run that waited its turn takes over the file the moment a job page's run lets go:
        # keep how that run ended, so the dashboard can still tell its page (and toast) about it.
        before = read(self.path) if self.job == "batch" else None
        previous = (
            {k: before.get(k) for k in ("job_id", "company", "title", "started_at", "finished_at", "exit_code", "folder", "error")}
            if before and before.get("state") == "finished" and "batch" not in before
            else None
        )
        self.state = {
            "state": "running",
            "pid": os.getpid(),
            "job": self.job,
            "job_id": int(self.job) if self.job.isdigit() else None,
            "company": None,
            "title": None,
            "started_at": now,
            "step": 0,
            "rewrite": None,
            "updated_at": now,
        }
        if previous:
            self.state["previous"] = previous
        self._write()

    def job_found(self, job_id: int | None, company: str | None, title: str | None) -> None:
        self.state.update(job_id=job_id, company=company or None, title=title or None, updated_at=utc_now())
        self._write()

    def batch_started(self, batch_id: int, total: int, trigger: str) -> None:
        self.state.update(
            job_id=None,
            batch={"id": batch_id, "trigger": trigger, "index": 0, "total": total, "started_at": self.state["started_at"]},
            updated_at=utc_now(),
        )
        self._write()

    def next_job(self, index: int, job_id: int, company: str | None, title: str | None, total: int | None = None) -> None:
        """A batch moves on to its `index`-th job (from 1): the step starts again at 0. `total`
        changes as the queue grows (a job saved while the batch runs joins it)."""
        now = utc_now()
        self.state.update(
            job=str(job_id), job_id=job_id, company=company or None, title=title or None,
            started_at=now, step=0, rewrite=None, updated_at=now,
        )  # fmt: skip
        self.state["batch"]["index"] = index
        if total is not None:
            self.state["batch"]["total"] = total
        self._write()

    def between_jobs(self) -> None:
        """A batch's job is done: the file names no job until the next one starts (or the end)."""
        self.state.update(job="batch", job_id=None, company=None, title=None, step=0, rewrite=None, updated_at=utc_now())
        self._write()

    def step(self, n: int, rewrite: int | None = None) -> None:
        self.state.update(step=n, rewrite=rewrite or None, updated_at=utc_now())
        self._write()

    def finish(self, exit_code: int, *, folder: str | None = None, error: dict[str, Any] | None = None) -> None:
        now = utc_now()
        self.state.update(state="finished", exit_code=exit_code, finished_at=now, updated_at=now)
        if folder is not None:
            self.state["folder"] = folder
        if error is not None:
            self.state["error"] = error
        self._write()

    def _write(self) -> None:
        try:
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".tailor-progress-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(self.state, f, ensure_ascii=False)
                os.replace(tmp, self.path)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise
        except OSError:
            pass


@contextmanager
def hold(db_path: str | Path, job: str, *, wait: bool = False, ready: Callable[[], bool] | None = None) -> Iterator[Progress | None]:
    """Take the tailor lock for the whole block, or raise TailorBusy at once (with `wait`, wait
    for its turn instead: the queue worker, behind a job page's run). With `ready`, it's asked
    once the lock is held: False yields None and writes no progress file (a queue that emptied
    while it waited must not take over the file from the run it waited for). The caller marks the
    progress finished; if the block raises first, it's marked finished with exit code 1."""
    lock = lock_path(db_path)
    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o644)
    except OSError as exc:
        raise LockError(f"can't create {lock}: {exc.strerror or exc}") from exc
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            other = read(progress_path(db_path))
            raise TailorBusy(other if other and other.get("state") == "running" else None) from None
        if ready is not None and not ready():
            yield None
            return
        progress = Progress(progress_path(db_path), job)
        try:
            yield progress
        except BaseException as exc:
            if progress.state["state"] == "running":
                code = exc.code if isinstance(exc, SystemExit) and isinstance(exc.code, int) else 1
                progress.finish(code, error={"kind": "error", "message": str(exc) or type(exc).__name__})
            raise
        if progress.state["state"] == "running":
            progress.finish(0)
    finally:
        os.close(fd)
