"""`python -m outreach --job <id> [--db PATH]`: write a job's networking drafts and store them.

One run at a time (`data/outreach.lock`, its own lock: Refresh, tailoring and the email watcher
never wait for it). Each run is a row in `outreach_runs` (running with its pid, then done or
failed), which the job page polls. Exit codes: 0 done, 1 error, 3 the fact check still rejected a
draft, 5 another drafts run is going, 6 Claude itself failed (usage limit, not signed in...).
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import sqlite3
import sys
from pathlib import Path

from job_tracker import db
from tailor import library
from tailor.claude import ClaudeUnavailable, Runner, TailorError, claude_runner, plain_reason
from tailor.jobinput import load as load_job

from . import drafts

LOCK_NAME = "outreach.lock"
BUSY_TIMEOUT_MS = 120_000
"""Wait up to 2 minutes for another program's write, so the last step doesn't lose the work."""


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m outreach", description="Write a job's networking drafts (nothing is sent).")
    p.add_argument("--job", required=True, help="the job's id in the database")
    p.add_argument("--db", default=str(db.DEFAULT_DB_PATH), help="the database file")
    p.add_argument("--resume-dir", default=str(library.DEFAULT_RESUME_DIR), help="the resume project (its library/)")
    p.add_argument("--model", default=None)
    return p.parse_args(argv)


def my_name(db_path: Path) -> str | None:
    """The name at the top of data/resume.md ("# Alex Example"), for signing the emails."""
    try:
        first = (db_path.resolve().parent / "resume.md").read_text(encoding="utf-8").splitlines()[0]
    except (OSError, IndexError):
        return None
    if not first.startswith("# "):
        return None
    return first[2:].strip() or None


def store(conn: sqlite3.Connection, job_id: int, run_id: int, result: drafts.Result) -> None:
    """Replace the job's drafts and finish the run, in one transaction."""
    now = db.utc_now()
    with conn:
        conn.execute("DELETE FROM outreach_drafts WHERE job_id = ?", (job_id,))
        conn.executemany(
            "INSERT INTO outreach_drafts (job_id, kind, text, original, evidence, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (job_id, k, d["text"].strip(), d["text"].strip(), json.dumps(d["evidence"]), now, now)
                for k, d in result.drafts.items()
            ],
        )
        named = result.named or {}
        conn.execute(
            "UPDATE outreach_runs SET state = 'done', finished_at = ?, named_name = ?, named_role = ? WHERE id = ?",
            (now, named.get("name"), named.get("role"), run_id),
        )


def fail(conn: sqlite3.Connection, run_id: int, kind: str, message: str, failures: list[dict] | None = None) -> None:
    error = {"kind": kind, "message": message, "failures": failures or []}
    with conn:
        conn.execute(
            "UPDATE outreach_runs SET state = 'failed', finished_at = ?, error = ? WHERE id = ?",
            (db.utc_now(), json.dumps(error, ensure_ascii=False), run_id),
        )


def run(job_arg: str, db_path: Path, resume_dir: Path, runner: Runner) -> int:
    if not job_arg.isdigit():
        print("outreach: --job must be a job id", file=sys.stderr)
        return 1
    lock_file = db_path.resolve().parent / LOCK_NAME
    try:
        handle = open(lock_file, "a+")  # noqa: SIM115 (held for the whole run)
    except OSError as exc:
        print(f"outreach: can't create {lock_file}: {exc}", file=sys.stderr)
        return 1
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("outreach: drafts are already being written for another job; try again when that's done", file=sys.stderr)
        handle.close()
        return 5
    try:
        try:
            conn = db.connect(db_path)
        except db.SchemaMismatch as exc:
            print(f"outreach: {exc}", file=sys.stderr)
            return 1
        conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        job_id = int(job_arg)
        if not conn.execute("SELECT 1 FROM jobs WHERE id = ?", (job_id,)).fetchone():
            print(f"outreach: no job with id {job_id} in the database", file=sys.stderr)
            return 1
        with conn:
            run_id = conn.execute(
                "INSERT INTO outreach_runs (job_id, state, pid, started_at) VALUES (?, 'running', ?, ?)",
                (job_id, os.getpid(), db.utc_now()),
            ).lastrowid
        try:
            job = load_job(job_arg, conn)
            lib = library.load(resume_dir)
            result = drafts.write(
                runner,
                title=job.title or "this role",
                company=job.company or "the company",
                description=job.description,
                me=my_name(db_path),
                lib=lib,
                on_step=lambda what, attempt: print(f"outreach: {what}" + (f" (rewrite {attempt})" if attempt else ""), flush=True),
            )
        except drafts.FactCheckFailed as exc:
            fail(conn, run_id, "fact_check", str(exc), exc.failures)
            print(f"outreach: {exc}", file=sys.stderr)
            return 3
        except ClaudeUnavailable as exc:
            fail(conn, run_id, "claude", exc.reason)
            print(f"outreach: {exc}", file=sys.stderr)
            return 6
        except TailorError as exc:
            fail(conn, run_id, "error", plain_reason(str(exc)))
            print(f"outreach: {exc}", file=sys.stderr)
            return 1
        except Exception as exc:
            fail(conn, run_id, "error", f"{type(exc).__name__}: {exc}")
            raise
        try:
            store(conn, job_id, run_id, result)
        except Exception as exc:
            fail(conn, run_id, "error", f"couldn't save the drafts: {exc}")
            raise
        print(f"outreach: 5 drafts written for job {job_id}" + (f" after {result.rewrites} rewrite(s)" if result.rewrites else ""))
        return 0
    finally:
        handle.close()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    return run(args.job, Path(args.db), Path(args.resume_dir).expanduser(), claude_runner(args.model))
