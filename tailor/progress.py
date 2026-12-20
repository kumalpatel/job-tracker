"""One tailor run at a time, and what the running one is doing (for the job page's Tailor button).

The whole run holds an exclusive lock on `tailor.lock` next to the database. The OS lets go of it
when the process ends, however it ends, so a crashed run never leaves it stuck. A second run that
can't get the lock stops at once with TailorBusy; the CLI turns that into exit code 5. (The
applications folder's own lock in output.py still guards folder choice for anything that calls the
pipeline directly.)

While it holds the lock, a run keeps `tailor-progress.json` (next to the database) up to date:

    {"state": "running", "pid": 123, "job": "10765", "job_id": 10765, "company": "Reddit",
     "title": "...", "started_at": "...", "step": 3, "rewrite": 1, "updated_at": "..."}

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
from collections.abc import Iterator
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
            "a tailor run is already going" + (f" (for {what})" if what else "") + "; wait for it to finish"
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
        self._write()

    def job_found(self, job_id: int | None, company: str | None, title: str | None) -> None:
        self.state.update(job_id=job_id, company=company or None, title=title or None, updated_at=utc_now())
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
def hold(db_path: str | Path, job: str) -> Iterator[Progress]:
    """Take the tailor lock for the whole block, or raise TailorBusy at once. The caller marks the
    progress finished; if the block raises first, it's marked finished with exit code 1."""
    lock = lock_path(db_path)
    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o644)
    except OSError as exc:
        raise LockError(f"can't create {lock}: {exc.strerror or exc}") from exc
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            other = read(progress_path(db_path))
            raise TailorBusy(other if other and other.get("state") == "running" else None) from None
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
