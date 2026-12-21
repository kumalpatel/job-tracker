"""One run at a time, and what the running one is doing.

Every command that writes (a collect run, --score-only, --sync-resume) holds an exclusive lock on
`run.lock` next to the database for as long as it runs. The OS lets go of it when the process ends,
however it ends (even SIGKILL), so a crashed run never leaves it stuck. A second command that can't
get the lock stops at once with RunBusy; run_feed.py turns that into exit code 3.

While it holds the lock, a run keeps `run-progress.json` (next to the database) up to date, for the
dashboard's Refresh button:

    {"state": "running", "pid": 123, "kind": "collect", "started_at": "...", "stage": "boards",
     "done": 23, "total": 79, "updated_at": "..."}

and, when it ends, {"state": "finished", ..., "finished_at": "...", "exit_code": 0, "run_id": 5}.
The file is replaced in one step (write a temp file, then rename), so a reader never sees half of it.
The dashboard can't take the lock itself, so it treats "running" with a pid that is no longer alive
as a run that crashed.
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from . import db

log = logging.getLogger(__name__)

LOCK_NAME = "run.lock"
PROGRESS_NAME = "run-progress.json"

Kind = Literal["collect", "score-only", "sync-resume"]
Stage = Literal["starting", "boards", "indeed", "harvest", "processing", "scoring"]


class RunBusy(Exception):
    """Another command holds the lock."""

    def __init__(self, started_at: str | None, kind: str | None):
        self.started_at = started_at
        self.kind = kind
        when = f" (started {_local_time(started_at)})" if started_at else ""
        super().__init__(f"a run is already going{when}; wait for it to finish")


class LockError(Exception):
    """The lock file couldn't be created (the database's folder is missing or not a folder)."""


def _local_time(stamp: str) -> str:
    try:
        return datetime.fromisoformat(stamp).astimezone().strftime("%-I:%M %p")
    except ValueError:
        return stamp


def lock_path(db_path: str | Path) -> Path:
    return Path(db_path).resolve().parent / LOCK_NAME


def progress_path(db_path: str | Path) -> Path:
    return Path(db_path).resolve().parent / PROGRESS_NAME


def read_progress(path: str | Path) -> dict[str, Any] | None:
    """The progress file, or None if it's missing or unreadable."""
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


@dataclass
class Progress:
    """Writes the progress file. Never raises: a run must not fail because progress couldn't be shown."""

    path: Path
    kind: Kind
    started_at: str
    state: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.state = {
            "state": "running",
            "pid": os.getpid(),
            "kind": self.kind,
            "started_at": self.started_at,
            "stage": "starting",
            "done": None,
            "total": None,
            "updated_at": self.started_at,
        }
        self._write()

    def stage(self, stage: Stage, done: int | None = None, total: int | None = None) -> None:
        self.state.update(stage=stage, done=done, total=total, updated_at=db.utc_now())
        self._write()

    def run_id(self, run_id: int | None) -> None:
        self.state["run_id"] = run_id
        self._write()

    def finish(self, exit_code: int) -> None:
        now = db.utc_now()
        self.state.update(state="finished", exit_code=exit_code, finished_at=now, updated_at=now)
        self._write()

    def _write(self) -> None:
        try:
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".run-progress-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(self.state, f)
                os.replace(tmp, self.path)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise
        except OSError as exc:
            log.debug("couldn't write %s: %s", self.path, exc)


@contextmanager
def hold(db_path: str | Path, kind: Kind) -> Iterator[Progress]:
    """Take the run lock for the whole block, or raise RunBusy at once. Yields the progress writer;
    the caller marks it finished (with its exit code) before leaving. If the block raises, it's
    marked finished with exit code 1."""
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
            other = read_progress(progress_path(db_path)) or {}
            running = other.get("state") == "running"
            raise RunBusy(other.get("started_at") if running else None, other.get("kind") if running else None) from None
        progress = Progress(progress_path(db_path), kind, db.utc_now())
        try:
            yield progress
        except BaseException as exc:
            if progress.state["state"] == "running":
                code = exc.code if isinstance(exc, SystemExit) and isinstance(exc.code, int) else 1
                progress.finish(code)
            raise
        if progress.state["state"] == "running":
            progress.finish(0)
    finally:
        os.close(fd)  # also releases the lock



def running(db_path: str | Path, *, max_age_s: float = 2 * 60 * 60) -> bool:
    """Whether a command that writes is going now, read from its progress file without touching the
    lock (taking it even for an instant could turn a run starting that moment away): "running",
    started within the last 2 hours, with a live pid. Like the dashboard's readRunState."""
    p = read_progress(progress_path(db_path)) or {}
    if p.get("state") != "running":
        return False
    try:
        started = datetime.fromisoformat(p["started_at"])
        if (datetime.now(started.tzinfo) - started).total_seconds() > max_age_s:
            return False
    except (KeyError, TypeError, ValueError):
        return False
    return pid_alive(p.get("pid"))


def pid_alive(pid: object) -> bool:
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # alive, just not ours
    return True
