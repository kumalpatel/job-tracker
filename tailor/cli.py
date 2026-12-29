"""python -m tailor --job <file|url|job-id>
python -m tailor --queue
python -m tailor --batch [--trigger daily|manual] [--count N]
python -m tailor --questions [--blocking-only]

--questions lists every open question from the jobs' questions.md in one numbered list, the ones a job
asks first and the suggestions after them, and saves it to data/open-questions.md
(tailor/questions.py). It changes nothing else. --blocking-only prints only the first part.

--queue tailors the jobs waiting in the tailor queue (saved to To apply), one at a time; --batch
first queues To apply jobs that still have no resume, then does the same (tailor/batch.py, which
lists their exit codes).

Exit codes: 0 done, 1 error (nothing written), 2 bad arguments (argparse), 3 the fact check still
failed after 2 rewrites (nothing written; it lists what it caught), 4 still over one page after
every bullet that can go was dropped (nothing written; it says what to cut), 5 another tailor run
is already going (nothing done).

The whole run holds `tailor.lock` next to the database and keeps `tailor-progress.json` up to date
(tailor/progress.py), so the dashboard's Tailor button can show the step and how it ended.
"""

from __future__ import annotations

import argparse
import contextlib
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from job_tracker import db

from . import batch, build, library, output, pause, pipeline, progress, questions
from .claude import ClaudeUnavailable, TailorError, claude_runner
from .jobinput import load as load_job


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m tailor", description="Tailor the resume for one job (phase 1: resume only).")
    what = p.add_mutually_exclusive_group(required=True)
    what.add_argument("--job", help="a job id from the feed, a job posting URL, or a text file with the description")
    what.add_argument("--queue", action="store_true", help="tailor the jobs waiting in the queue (saved to To apply), oldest first")
    what.add_argument("--batch", action="store_true", help="queue To apply jobs with no resume yet (up to --count), then tailor the queue")
    what.add_argument("--questions", action="store_true", help="list every open question across jobs, numbered (read-only)")
    p.add_argument("--blocking-only", action="store_true", help="with --questions: leave the suggestions out (the saved file keeps them)")
    p.add_argument("--trigger", choices=("daily", "manual"), default="manual", help="with --batch: who started it (default: manual)")
    p.add_argument("--count", type=int, default=None, help=f"with --batch: how many (0 to {batch.MAX_COUNT}; default: what Settings says)")
    p.add_argument("--db", default=str(db.DEFAULT_DB_PATH), help="the job tracker database (default: data/job_tracker.db)")
    p.add_argument("--resume-dir", default=str(library.DEFAULT_RESUME_DIR), help="the resume project (default: ~/Projects/resume); only read")
    p.add_argument("--applications-dir", default=str(output.DEFAULT_APPLICATIONS), help="where job folders go (default: applications/)")
    p.add_argument("--model", default=None, help="Claude model for the headless calls (default: your Claude Code default)")
    return p.parse_args(argv)


DB_WAIT_MS = 120_000
"""How long the run waits for the database when another program is writing (default is 5 s): a
tailor run may go alongside Refresh, and losing 2 minutes of work at the last write would be worse."""


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def report(r: pipeline.Result) -> str:
    lines = [f"\nTailored: {r.folder}  ({r.why_folder})", ""]
    lines.append("Match")
    for req in r.matched["requirements"]:
        evidence = ", ".join(req["evidence"]) or "-"
        lines.append(f"  {req['status']:<7} {req['kind']:<9} {req['requirement']}\n{'':19}{evidence}")
    lines.append("")
    if r.caught:
        lines.append(f"Fact check caught {len(r.caught)} claim(s) (fixed in a rewrite; {r.attempts} tries):")
        for c in r.caught:
            lines.append(f"  - {c['claim_id']}: {c['problem']}")
    else:
        lines.append("Fact check: every claim backed on the first try.")
    if r.dropped:
        lines.append(f"Dropped to fit one page: {', '.join(r.dropped)}")
    lines += [
        "",
        "Keyword match   base  tailored",
        f"  score         {r.base.score:>4}  {r.tailored.score:>8}",
    ]
    gained = sorted({k.term for k in r.tailored.hit} - {k.term for k in r.base.hit})
    lines.append(f"  gained: {', '.join(gained) or 'none'}")
    lines.append("  still missing: " + (", ".join(f"{m['term']} ({m['status']})" for m in r.missing) or "none"))
    asked = sum(len(r.questions.get(h, [])) for h in output.BLOCKING)
    suggested = sum(len(v) for v in r.questions.values()) - asked
    lines.append("")
    state = "needs answers" if output.needs_answers(r.questions) else "for the application; the resume is ready"
    lines.append(f"Questions: {asked} the job asks, in questions.md ({state})" if asked else "Questions: none (ready)")
    if suggested:
        lines.append(f"Suggestions: {suggested} in questions.md")
    lines.append("Linked to the job's record." if r.linked else "Not linked: this input didn't match a job in the database.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    resume_dir = Path(args.resume_dir).expanduser()
    db_path = Path(args.db).expanduser()
    if not db_path.is_file():
        _say(f"tailor: error: no database at {db_path} (check --db)")
        return 1
    if args.count is not None or args.trigger != "manual":
        if not args.batch:
            _say("tailor: error: --trigger and --count go with --batch")
            return 2
    if args.blocking_only and not args.questions:
        _say("tailor: error: --blocking-only goes with --questions")
        return 2
    if args.batch or args.queue:
        code = _batch(args, resume_dir, db_path)
        if args.trigger != "daily":  # the 7:00 run does it itself, last (run_feed.py)
            _draft_next(args, db_path, resume_dir)
        return code
    if args.questions:
        try:
            print(questions.run(db_path, resume_dir, say=_say, blocking_only=args.blocking_only), end="")
        except (TailorError, sqlite3.Error, OSError) as exc:
            _say(f"tailor: error: {exc}")
            return 1
        return 0
    try:
        with _turn(db_path, args.job) as prog:
            code, folder, error = _run(args, resume_dir, db_path, prog)
            prog.finish(code, folder=folder, error=error)
        _draft_next(args, db_path, resume_dir)
        return code
    except progress.TailorBusy as exc:
        _say(f"tailor: {exc}")
        return 5
    except progress.LockError as exc:
        _say(f"tailor: error: {exc}")
        return 1


@contextmanager
def _turn(db_path: Path, job: str) -> Iterator[progress.Progress]:
    """The tailor lock. Answers being drafted by themselves step aside for it; anything else that has it means busy."""
    from answers import auto

    with contextlib.ExitStack() as asking:
        wait = False
        try:
            with contextlib.closing(db.connect(db_path)) as conn:
                wait = auto.drafting(conn, db_path)
            if wait:
                asking.enter_context(auto.ahead(db_path))
                _say("tailor: waiting for the answers being drafted to step aside")
        except (db.SchemaMismatch, sqlite3.Error, OSError):
            wait = False  # the run itself says what's wrong
        with progress.hold(db_path, job, wait=wait) as prog:
            asking.close()
            yield prog


def _draft_next(args, db_path: Path, resume_dir: Path) -> None:
    """Tailoring is over and its lock is free: start drafting what's in line, in its own process (answers/auto.py)."""
    try:
        from answers import auto

        auto.start(db_path, resume_dir, args.model)
    except Exception as exc:
        _say(f"tailor: drafting didn't start ({type(exc).__name__})")


def _batch(args, resume_dir: Path, db_path: Path) -> int:
    try:
        conn = db.connect(db_path)
    except Exception as exc:
        _say(f"tailor: error: can't open the database {db_path}: {exc}")
        return 1
    try:
        conn.execute(f"PRAGMA busy_timeout = {DB_WAIT_MS}")
        settings = batch.load_settings(conn)
        count = settings.count if args.count is None else max(0, min(batch.MAX_COUNT, args.count))
        trigger = "save" if args.queue else args.trigger
        if trigger == "daily" and not settings.on:
            _say("tailor: tailoring your To apply list is off in Settings; nothing to do")
            return 0
        return batch.run(
            db_path,
            conn,
            trigger=trigger,
            count=count,
            runner=claude_runner(args.model),
            builder=build.cli_builder(resume_dir),
            load_library=lambda: library.load(resume_dir),
            applications_root=Path(args.applications_dir).expanduser(),
            say=_say,
        )
    finally:
        conn.close()


def _pause(change) -> None:
    """Start or lift the pause on tailoring saved jobs; how this run went doesn't depend on it."""
    try:
        change()
    except sqlite3.Error as exc:
        _say(f"tailor: couldn't record the usage-limit pause: {exc}")


def _run(args, resume_dir: Path, db_path: Path, prog: progress.Progress) -> tuple[int, str | None, dict | None]:
    try:
        conn = db.connect(db_path)
        conn.execute(f"PRAGMA busy_timeout = {DB_WAIT_MS}")
        lib = library.load(resume_dir)
        job = load_job(args.job, conn)
        prog.job_found(job.job_id, job.company, job.title)
        # Drafting by itself is for a job you just saved, not one you tailor again.
        first = job.job_id is not None and bool(conn.execute("SELECT 1 FROM jobs WHERE id = ? AND status = 'saved' AND id NOT IN (SELECT job_id FROM applications WHERE job_id IS NOT NULL)", (job.job_id,)).fetchone())
        _say(f"tailoring for {job.title or 'the job'}{f' at {job.company}' if job.company else ''} ({job.source})")
        result = pipeline.tailor(
            job,
            conn,
            claude_runner(args.model),
            build.cli_builder(resume_dir),
            lib,
            Path(args.applications_dir).expanduser(),
            log=_say,
            on_step=prog.step,
        )
    except build.StillTooLong as exc:
        _say(f"tailor: {exc}")
        return 4, None, {"kind": "too_long", "message": str(exc), "dropped": exc.dropped}
    except pipeline.FactCheckFailed as exc:
        _say(f"tailor: {exc}")
        failures = [{"claim_id": f["claim_id"], "text": f.get("text", ""), "problem": f.get("problem") or ""} for f in exc.failures]
        return 3, None, {"kind": "fact_check", "message": str(exc), "failures": failures, "questions": exc.questions}
    except TailorError as exc:
        _say(f"tailor: error: {exc}")
        if isinstance(exc, ClaudeUnavailable) and exc.is_limit:
            _pause(lambda: pause.begin(conn, str(exc), datetime.now(UTC)))
        return 1, None, {"kind": "error", "message": str(exc)}
    except db.SchemaMismatch as exc:
        _say(f"tailor: error: {exc}")
        return 1, None, {"kind": "error", "message": str(exc)}
    _pause(lambda: pause.lift(conn, datetime.now(UTC)))
    if first:
        batch.queue_drafts(conn, job.job_id, _say)
    print(report(result))
    return 0, output.rel(result.folder), None


if __name__ == "__main__":
    sys.exit(main())
