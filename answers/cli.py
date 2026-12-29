"""`python -m answers --job <id> --questions <id,id> [--db PATH]`: draft a job's written questions.
`--waiting [--forms]`: draft for the jobs in line after tailoring (auto.py). `--form <id>`: read one job's
Greenhouse form (form.py), which nothing is ever sent to.

It holds tailor.lock the whole time, so it never runs beside tailoring or another drafting run: a busy lock is
exit 5, and the tailor queue waits for this one. The run is a row in `answer_runs`, whose `error` is a kind from
ERRORS and never a message. Where it is goes to answers-progress.json next to the database: numbers and a step.
What it prints (data/logs/last-answers.log) is job numbers, steps and error types, nothing anyone wrote.

Exit codes: 0 done, 1 error, 5 busy, 6 Claude can't work (usage limit, not signed in).
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import sqlite3
import sys
import tempfile
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from job_tracker import db
from job_tracker.fetch import feed_fetcher
from research import facts as research
from tailor import library, pause
from tailor.claude import ClaudeUnavailable, Runner, TailorError, claude_runner
from tailor.progress import lock_path

from . import ai_rule, drafts
from .form import stored_rule
from .questions import asked as listed
from .questions import from_row

PROGRESS_NAME = "answers-progress.json"
BUSY_TIMEOUT_MS = 120_000
CALL_TIMEOUT_S = 300.0
ERRORS = ("limit", "signed_out", "claude", "timeout", "answer", "error")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m answers", description="Draft a job's written application questions (nothing is sent).")
    what = p.add_mutually_exclusive_group(required=True)
    what.add_argument("--job", type=int, help="the job's id in the database")
    what.add_argument("--waiting", action="store_true", help="draft for the jobs in line after tailoring, and read forms not read yet")
    what.add_argument("--form", type=int, metavar="JOB", help="read this job's public Greenhouse form (0 read, 3 closed, 4 failed)")
    p.add_argument("--forms", action="store_true", help="with --waiting: read every saved Greenhouse job's form again first")
    p.add_argument("--questions", type=lambda v: [int(x) for x in v.split(",")], help="application_questions ids, with commas")
    p.add_argument("--db", default=str(db.DEFAULT_DB_PATH), help="the database file")
    p.add_argument("--resume-dir", default=str(library.DEFAULT_RESUME_DIR), help="the resume project (its library/)")
    p.add_argument("--model", default=None)
    args = p.parse_args(argv)
    if (args.job is None) != (args.questions is None):
        p.error("--job and --questions go together")
    return args


def say(job_id: int, what: str) -> None:
    print(f"answers: job {job_id}: {what}", flush=True)


def error_kind(exc: Exception) -> str:
    if isinstance(exc, ClaudeUnavailable):
        return "limit" if exc.is_limit else "signed_out" if "signed in" in exc.reason else "claude"
    if isinstance(exc, TailorError):
        return "timeout" if "didn't answer within" in str(exc) else "answer"
    return "error"


def _progress(path: Path, run_id: int, job_id: int, step: str, rewrite: int = 0) -> None:
    """Never raises: a run mustn't fail because its progress couldn't be shown."""
    try:
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".answers-progress-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"run_id": run_id, "job_id": job_id, "step": step, "rewrite": rewrite, "updated_at": db.utc_now()}, f)
        os.replace(tmp, path)
    except OSError:
        pass


def show_step(db_path: Path, run_id: int, job_id: int, step: str, rewrite: int) -> None:
    _progress(db_path.resolve().parent / PROGRESS_NAME, run_id, job_id, step, rewrite)
    say(job_id, step + (f" (rewrite {rewrite})" if rewrite else ""))


def load_job(conn: sqlite3.Connection, job_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT id, company, title, description, url, apply_url FROM jobs WHERE id = ?", (job_id,)).fetchone()


def store(conn: sqlite3.Connection, run_id: int, question_id: int, answer: drafts.Answer) -> None:
    """One question's draft, or why there's none. A draft from before stays when this try has none, except when
    the question turns out to be Kumal's alone. A question he answered meanwhile is left alone."""
    keep = "" if answer.text or answer.reason == "personal" else "WHERE answer_drafts.text IS NULL"
    with conn:
        if conn.execute("SELECT 1 FROM answer_edits WHERE question_id = ?", (question_id,)).fetchone():
            return
        conn.execute(
            "INSERT INTO answer_drafts (question_id, run_id, text, reason, sources, created_at) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(question_id) DO UPDATE SET run_id = excluded.run_id, text = excluded.text, reason = excluded.reason, "
            f"sources = excluded.sources, created_at = excluded.created_at {keep}",
            (question_id, run_id, answer.text, answer.reason, json.dumps(answer.sources, ensure_ascii=False), db.utc_now()),
        )


def draft(conn: sqlite3.Connection, run_id: int, job: sqlite3.Row, question_ids: list[int], lib: library.Library, runner: Runner, step: Callable[[str, int], None], research_facts=research.ensure) -> int:
    marks = ",".join("?" * len(question_ids))
    rows = conn.execute(
        f"SELECT q.id, q.text, q.source, q.options FROM application_questions q LEFT JOIN answer_edits e ON e.question_id = q.id "
        f"WHERE q.job_id = ? AND q.id IN ({marks}) AND q.removed_at IS NULL AND e.question_id IS NULL ORDER BY q.id",
        (job["id"], *question_ids),
    ).fetchall()
    questions = [drafts.Question(r["id"], from_row(r).for_claude) for r in rows]
    if not questions:
        return 0
    company, title, posting = job["company"] or "the company", job["title"] or "this role", job["description"] or ""
    step("sort", 0)
    kinds = drafts.sort(runner, questions, company, title)
    for q in questions:
        if kinds[q.id].kind != "written":
            store(conn, run_id, q.id, drafts.Answer(reason=kinds[q.id].kind))
    questions = [q for q in questions if kinds[q.id].kind == "written"]
    about = [q for q in questions if kinds[q.id].about_company]
    known = research.Company(None, None, [])
    if about:
        step("read", 0)
        hints = {w for q in about for p in kinds[q.id].products for w in p.lower().split()}
        known = research_facts(conn, runner, company=company, description=posting, links=(job["url"], job["apply_url"]), hints=hints)
        if not known.facts:
            # Nothing to go on: say so, and don't guess.
            for q in about:
                store(conn, run_id, q.id, drafts.Answer(reason="no_facts" if known.site else "no_site"))
            questions = [q for q in questions if q not in about]
    if questions:
        # Every question the page shows, the posting's too, and a rule found anywhere on the form.
        asked = [q.for_claude for q in listed(conn, job["id"])] + [stored_rule(conn, job["id"]) or ""]
        drafts.write(
            runner, questions, kinds, company=company, title=title, posting=posting, facts=known.facts, lib=lib,
            points=ai_rule.points_only(job["company"], posting, asked), done=lambda q, a: store(conn, run_id, q, a), on_step=step,
        )  # fmt: skip
    return len(rows)


def run(job_id: int, question_ids: list[int], db_path: Path, resume_dir: Path, runner: Runner, research_facts=research.ensure) -> int:
    try:
        lock = os.open(lock_path(db_path), os.O_RDWR | os.O_CREAT, 0o644)
    except OSError as exc:
        say(job_id, f"stopped: {type(exc).__name__}")
        return 1
    conn = run_id = None
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            say(job_id, "stopped: busy")
            return 5
        conn = db.connect(db_path)
        conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        job = load_job(conn, job_id)
        if not job:
            say(job_id, "stopped: no such job")
            return 1
        now = db.utc_now()
        with conn:
            run_id = conn.execute("INSERT INTO answer_runs (job_id, state, pid, queued_at, started_at) VALUES (?, 'running', ?, ?, ?)", (job_id, os.getpid(), now, now)).lastrowid
        if pause.active(conn, datetime.now(UTC)):
            raise ClaudeUnavailable("usage limit")

        def step(what: str, rewrite: int) -> None:
            show_step(db_path, run_id, job_id, what, rewrite)

        n = draft(conn, run_id, job, question_ids, library.load(resume_dir), runner, step, research_facts)
        with conn:
            conn.execute("UPDATE answer_runs SET state = 'done', finished_at = ? WHERE id = ?", (db.utc_now(), run_id))
        say(job_id, f"done, {n} question(s)")
        return 0
    except Exception as exc:  # noqa: BLE001 (its message may quote a question or an answer: only its type is said)
        kind = error_kind(exc)
        say(job_id, f"stopped: {type(exc).__name__} ({kind})")
        if conn is not None and run_id is not None:
            now = datetime.now(UTC)
            if kind == "limit" and not pause.active(conn, now):
                pause.begin(conn, str(exc), now)
            with conn:
                conn.execute("UPDATE answer_runs SET state = 'failed', finished_at = ?, error = ? WHERE id = ?", (db.utc_now(), kind, run_id))
        return 6 if isinstance(exc, ClaudeUnavailable) else 1
    finally:
        if conn is not None:
            conn.close()
        os.close(lock)


def read_form(job_id: int, db_path: Path, fetcher_factory=feed_fetcher) -> int:
    from . import form

    try:
        with closing(db.connect(db_path)) as conn:
            job = next((j for j in form.saved_jobs(conn) if j["id"] == job_id), None)
            if job is None:
                say(job_id, "form: not a saved Greenhouse job")
                return 4
            with fetcher_factory() as fetcher:
                state = form.read(conn, job, fetcher)
    except Exception as exc:  # noqa: BLE001 (its message may quote the form: only its type is said)
        say(job_id, f"form not read: {type(exc).__name__}")
        return 4
    say(job_id, f"form {state}")
    return {"read": 0, "gone": 3}.get(state, 4)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    os.umask(0o077)  # what this makes is Kumal's alone
    db_path, resume_dir = Path(args.db), Path(args.resume_dir).expanduser()
    if args.form is not None:
        return read_form(args.form, db_path)
    runner = claude_runner(args.model, CALL_TIMEOUT_S)
    if args.waiting:
        from . import auto  # it drafts with this module

        return auto.run(db_path, resume_dir, runner, every_form=args.forms)
    return run(args.job, args.questions, db_path, resume_dir, runner)


if __name__ == "__main__":
    sys.exit(main())
