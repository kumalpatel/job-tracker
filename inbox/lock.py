"""One email check at a time: `email.lock` next to the database, held for the whole check.

Its own lock, not the run lock, so Refresh and the daily run never wait for email (and a check
never waits for them). The OS lets go of it when the process ends, however it ends.
"""

from __future__ import annotations

import fcntl
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

LOCK_NAME = "email.lock"


class EmailBusy(Exception):
    def __init__(self) -> None:
        super().__init__("an email check is already going")


@contextmanager
def hold(db_path: str | Path) -> Iterator[None]:
    path = Path(db_path).resolve().parent / LOCK_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise EmailBusy() from None
        yield
    finally:
        os.close(fd)
