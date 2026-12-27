"""python -m inbox --connect | --check [--trigger hourly|daily|manual] | --schedule on|off|status

--connect   sign in to Gmail (read-only) in the browser; saves data/gmail-token.json
--check     one email check (SPEC.md, Email watcher); the Settings button runs this
--schedule  the hourly check (inbox/schedule.py); "on" also checks right after the 7:00 run

Exit codes: 0 done, 1 the check failed (Settings says why) or an error, 2 bad arguments,
5 another email check is going (nothing done).
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from job_tracker import db
from tailor.claude import claude_runner

from . import check, gmail, notify, schedule
from .lock import EmailBusy, hold

DB_WAIT_MS = 120_000
"""A run writes in short bursts all through; wait for a turn rather than fail."""
CLAUDE_TIMEOUT = 300.0
BUSY = 5


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m inbox", description="The email watcher: hiring mail from Gmail, read-only.")
    what = p.add_mutually_exclusive_group(required=True)
    what.add_argument("--connect", action="store_true", help="sign in to Gmail (read-only) in the browser")
    what.add_argument("--check", action="store_true", help="check for new hiring mail now")
    what.add_argument("--schedule", choices=("on", "off", "status"), help="the hourly check (and the one after the 7:00 run)")
    p.add_argument("--trigger", choices=("hourly", "daily", "manual"), default="manual", help="with --check: who started it")
    p.add_argument("--db", default=str(db.DEFAULT_DB_PATH), help="the job tracker database (default: data/job_tracker.db)")
    return p.parse_args(argv)


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    db_path = Path(args.db).expanduser().resolve()
    data_dir = db_path.parent
    if args.trigger != "manual" and not args.check:
        _say("inbox: error: --trigger goes with --check")
        return 2
    if args.connect:
        try:
            return _connect(db_path, data_dir)
        except db.SchemaMismatch as exc:
            _say(f"inbox: error: signed in, but {exc}")
            return 1
    if args.schedule:
        return _schedule(args.schedule, db_path)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        with hold(db_path):
            return _check(db_path, data_dir, args.trigger)
    except EmailBusy as exc:
        _say(f"inbox: {exc}")
        return BUSY
    except db.SchemaMismatch as exc:  # never upgraded here: only job_tracker.update_db does that
        _say(f"inbox: error: {exc}")
        return 1


def _connect(db_path: Path, data_dir: Path) -> int:
    try:
        address = gmail.connect(data_dir)
    except gmail.GmailError as exc:
        _say(f"inbox: error: {exc}")
        return 1
    conn = db.connect(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO app_settings (key, value, updated_at) VALUES (?, json_quote(?), ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (gmail.ACCOUNT_KEY, address, db.utc_now()),
            )
    finally:
        conn.close()
    print(f"Connected to Gmail as {address} (read-only). Turn on the email check in Settings, or run --schedule on.")
    return 0


def _schedule(action: str, db_path: Path) -> int:
    try:
        if action == "on":
            for w in schedule.turn_on(db_path):
                _say(f"warning: {w}")
        elif action == "off":
            schedule.turn_off()
    except schedule.ScheduleError as exc:
        _say(f"inbox: error: {exc}")
        return 1
    print(f"email check {'on: every hour, and right after the 7:00 run' if schedule.is_on() else 'off'}")
    return 0


def _check(db_path: Path, data_dir: Path, trigger: str) -> int:
    if not db_path.is_file():
        _say(f"inbox: error: no database at {db_path} (check --db)")
        return 1
    conn = db.connect(db_path, wait_ms=DB_WAIT_MS)
    try:
        r = check.run(
            conn,
            trigger,
            mailbox=lambda: gmail.Gmail(gmail.access_token(data_dir)),
            runner=claude_runner(timeout=CLAUDE_TIMEOUT),
            notifier=notify.notify,
        )
    finally:
        conn.close()
    if r.state == "ok":
        print(
            f"email check: {r.found} new, {r.sorted} sorted; {r.interviews} interview(s), {r.applied} marked applied, "
            f"{r.suggested} suggestion(s), {r.unmatched} unmatched"
        )
        return 0
    _say(f"email check failed ({r.failed_part}): {r.error}")
    return 1
