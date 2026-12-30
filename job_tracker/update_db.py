"""python -m job_tracker.update_db [--db FILE]: bring the database up to this code's schema version.

The only thing that upgrades an existing database. Opening one that's older is refused everywhere
else (db.SchemaOutdated), so new code never changes the real database by itself.

What it does, in order:
1. Takes the locks of everything that writes (a run, an email check, tailoring, drafts). If one is
   going, it says so and changes nothing. While it holds them, none of those can start.
2. Takes the database's own write lock, so the dashboard can't save meanwhile (it says the database
   is busy) and what's backed up is exactly what's updated.
3. Makes a backup next to the database with SQLite's own backup, and checks it.
4. Runs the migrations, then compares every row of every table with before. A new column is left out
   of the comparison; a table a migration means to change (Migration.changes) only may not lose
   rows. Then SQLite's own integrity and reference checks.
5. Saves only if everything matches. On any difference or error it's all rolled back, and the
   database is as it was. Other programs see the old version or the finished one, never half.

`--undo VERSION` goes back to an older schema the same way: locks, backup, and a full comparison of every
column that stays. Only what the newer migrations added goes. Every change made since stays.

It also limits the database and every backup next to it to your Mac account (chmod 600).

Exit codes: 0 updated, or nothing to do; 1 it couldn't be (the database is as it was); 3 something is
going, try again later.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import os
import sqlite3
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from . import db

LOCKS: tuple[tuple[str, str], ...] = (
    ("run.lock", "a job check"),
    ("email.lock", "an email check"),
    ("tailor-queue.lock", "tailoring your To apply list"),
    ("tailor.lock", "tailoring a resume"),
    ("outreach.lock", "writing drafts"),
)
"""(file next to the database, what holds it). The same names those programs use (tests check it)."""
WRITE_WAIT_MS = 10_000
BUSY = 3


class UpdateError(Exception):
    """The update didn't happen; the database is as it was."""


class SomethingGoing(UpdateError):
    pass


class HalfDone(Exception):
    """A migration ended the transaction itself, so part of the update is already saved."""


@contextmanager
def _everything_stopped(folder: Path) -> Iterator[None]:
    held: list[int] = []
    try:
        for name, what in LOCKS:
            fd = os.open(folder / name, os.O_RDWR | os.O_CREAT, 0o644)
            held.append(fd)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SomethingGoing(f"{what} is going; wait for it to finish and try again") from None
        yield
    finally:
        for fd in held:
            os.close(fd)  # also lets go of the lock


Contents = dict[str, tuple[tuple[str, ...], int, str]]
"""For each table: its columns, how many rows, and a fingerprint of every value in them."""


def _tables(conn: sqlite3.Connection) -> list[str]:
    return [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]


def _columns(conn: sqlite3.Connection, table: str) -> tuple[str, ...]:
    return tuple(r[1] for r in conn.execute(f'PRAGMA table_info("{table}")'))


def contents(conn: sqlite3.Connection, like: Contents | None = None) -> Contents:
    """Every table read in full. With `like`, only its tables and columns, so the two can be compared
    after a migration that adds some."""
    out: Contents = {}
    for table in like or _tables(conn):
        columns = like[table][0] if like else _columns(conn, table)
        have = _columns(conn, table)
        if missing := [c for c in columns if c not in have]:
            raise UpdateError(f"{table} lost {', '.join(missing)}")
        names = ", ".join(f'"{c}"' for c in columns)
        digest, rows = hashlib.sha256(), 0
        for row in conn.execute(f'SELECT {names} FROM "{table}" ORDER BY {names if _without_rowid(conn, table) else "rowid"}'):
            digest.update(repr(tuple(row)).encode("utf-8", "surrogatepass"))
            rows += 1
        out[table] = (columns, rows, digest.hexdigest())
    return out


def _without_rowid(conn: sqlite3.Connection, table: str) -> bool:
    try:
        conn.execute(f'SELECT rowid FROM "{table}" LIMIT 0')
    except sqlite3.OperationalError:
        return True
    return False


def _differences(before: Contents, after: Contents, may_change: frozenset[str]) -> list[str]:
    out = []
    for table, (_, rows, digest) in before.items():
        _, rows_now, digest_now = after[table]
        if table in may_change:
            if rows_now < rows:
                out.append(f"{table} had {rows} rows and would have {rows_now}")
        elif rows_now != rows:
            out.append(f"{table} had {rows} rows and would have {rows_now}")
        elif digest_now != digest:
            out.append(f"rows in {table} would change")
    return out


def _backup(source: Path, version: int) -> Path:
    """A new file next to the database, made by SQLite's own backup and checked. Never overwrites one.
    It's named .unchecked until the caller has compared it too (_update), so one that failed can't be
    taken for a good one."""
    stem = f"{source.stem}.backup-v{version}-{date.today().isoformat()}"
    path = source.with_name(f"{stem}.db")
    n = 2
    while path.exists() or _unchecked(path).exists():
        path, n = source.with_name(f"{stem}-{n}.db"), n + 1
    path = _unchecked(path)
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))  # yours only, from its first byte
    reader, copy = sqlite3.connect(source), sqlite3.connect(path)
    try:
        reader.backup(copy)
        if (result := copy.execute("PRAGMA integrity_check").fetchone()[0]) != "ok":
            raise UpdateError(f"the backup {path} didn't pass SQLite's check: {result}")
    finally:
        copy.close()
        reader.close()
    return path


def _unchecked(path: Path) -> Path:
    return path.with_name(f"{path.name}.unchecked")


def update(path: Path, *, say=print, undo_to: int | None = None) -> int:
    """Update the database at `path`, or take it back to version `undo_to`. Returns the version it ends at.
    Raises UpdateError (or sqlite3.Error) with the database as it was."""
    if not path.is_file():
        raise UpdateError(f"no database at {path}")
    with _everything_stopped(path.parent):
        for file in (path, *path.parent.glob(f"{path.stem}.backup-*")):
            if not file.name.endswith(("-wal", "-shm")):  # done with their database
                db.make_private(file)
        # autocommit=True: only the BEGIN and COMMIT below count, executescript can't commit halfway.
        conn = sqlite3.connect(path, autocommit=True)
        try:
            return _update(conn, path, say) if undo_to is None else _undo(conn, path, undo_to, say)
        finally:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            conn.close()


def _update(conn: sqlite3.Connection, path: Path, say) -> int:
    conn.execute(f"PRAGMA busy_timeout = {WRITE_WAIT_MS}")
    conn.execute("PRAGMA foreign_keys = OFF")  # a table rebuild would cascade; the references are checked below
    conn.execute("BEGIN IMMEDIATE")
    version, wanted = conn.execute("PRAGMA user_version").fetchone()[0], len(db.MIGRATIONS)
    if version > wanted:
        raise UpdateError(f"the database is schema v{version}, newer than this code (v{wanted})")
    if version == 0:
        raise UpdateError(f"{path} isn't a job tracker database (or it's empty)")
    if version == wanted:
        say(f"already up to date (schema v{version}); nothing changed")
        return version
    pending = db.MIGRATIONS[version:]
    say(f"updating schema v{version} to v{wanted}")
    before = contents(conn)
    saved = _checked_backup(path, version, before, say)
    for target, migration in enumerate(pending, start=version + 1):
        conn.executescript(f"{migration.script}\nPRAGMA user_version = {target};")
        if not conn.in_transaction:
            raise HalfDone(f"the migration to v{target} saved itself before it was compared. The database as it was is in {saved}")
    may_change = frozenset().union(*(m.changes for m in pending))
    _compare_and_save(conn, before, may_change)
    rows = sum(n for _, n, _ in before.values())
    say(f"updated to schema v{wanted}: {len(before)} tables and {rows} rows compared, nothing lost")
    return wanted


def _checked_backup(path: Path, version: int, before: Contents, say) -> Path:
    saved = _backup(path, version)
    copy = sqlite3.connect(saved)
    try:
        if contents(copy) != before:
            raise UpdateError(f"the backup {saved} isn't the same as the database")
    finally:
        copy.close()
    saved = saved.rename(saved.with_suffix(""))
    say(f"backup: {saved}")
    return saved


def _undo(conn: sqlite3.Connection, path: Path, target: int, say) -> int:
    conn.execute(f"PRAGMA busy_timeout = {WRITE_WAIT_MS}")
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("BEGIN IMMEDIATE")
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version == target:
        say(f"already at schema v{version}; nothing changed")
        return version
    if not 0 < target < version <= len(db.MIGRATIONS):
        raise UpdateError(f"the database is schema v{version}; this code can't take it to v{target}")
    scripts = []
    for v in range(version, target, -1):
        if (undo := db.MIGRATIONS[v - 1].undo) is None:
            raise UpdateError(f"the update to v{v} can't be undone")
        scripts.append(undo)
    script = "\n".join((*scripts, f"PRAGMA user_version = {target};"))
    say(f"taking schema v{version} back to v{target}")
    full = contents(conn)
    # Once to see which columns stay, then for real.
    conn.execute("SAVEPOINT looking")
    conn.executescript(script)
    stays: Contents = {t: (_columns(conn, t), 0, "") for t in _tables(conn)}
    if not conn.in_transaction:
        raise HalfDone(f"undoing v{version} saved itself before it was compared")
    conn.execute("ROLLBACK TO looking")
    conn.execute("RELEASE looking")
    if lost := set(full) - set(stays):
        raise UpdateError(f"it would drop {', '.join(sorted(lost))}")
    before = contents(conn, stays)
    _checked_backup(path, version, full, say)
    conn.executescript(script)
    _compare_and_save(conn, before, frozenset())
    gone = [f"{t}.{c}" for t, (columns, _, _) in full.items() for c in columns if c not in stays[t][0]]
    say(f"back at schema v{target}: {len(before)} tables and {sum(n for _, n, _ in before.values())} rows compared, nothing else changed. Removed: {', '.join(gone)}")
    return target


def _compare_and_save(conn: sqlite3.Connection, before: Contents, may_change: frozenset[str]) -> None:
    if differences := _differences(before, contents(conn, before), may_change):
        raise UpdateError("; ".join(differences))
    if broken := conn.execute("PRAGMA foreign_key_check").fetchall():
        raise UpdateError(f"it would leave {len(broken)} broken references (first: table {broken[0][0]}, row {broken[0][1]} -> {broken[0][2]})")
    if (result := conn.execute("PRAGMA integrity_check").fetchone()[0]) != "ok":
        raise UpdateError(f"SQLite's check failed: {result}")
    conn.execute("COMMIT")


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m job_tracker.update_db", description="Update the job tracker database to this code's version.")
    p.add_argument("--db", default=str(db.DEFAULT_DB_PATH), help="SQLite file (default: data/job_tracker.db)")
    p.add_argument("--undo", type=int, metavar="VERSION", help="take the database back to this older schema version; every change made since stays")
    args = p.parse_args(argv)
    path = Path(args.db).expanduser().resolve()
    try:
        update(path, undo_to=args.undo)
    except SomethingGoing as exc:
        print(f"update: {exc}", file=sys.stderr)
        return BUSY
    except (UpdateError, sqlite3.Error, OSError, RuntimeError) as exc:
        print(f"update: not done, the database is as it was: {exc}", file=sys.stderr)
        return 1
    except HalfDone as exc:
        print(f"update: STOPPED PARTWAY, the database was changed: {exc}", file=sys.stderr)
        return 1
    if args.undo is not None:
        return 0  # only the older code can open it now
    try:
        db.connect(path).close()  # brings the labels in step, and shows the rest of the app can open it
    except (sqlite3.Error, OSError, RuntimeError) as exc:
        print(f"update: the database is at this code's version, but opening it again failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
