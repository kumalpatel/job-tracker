"""python -m tailor --job <file|url|job-id>

Exit codes: 0 done, 1 error (nothing written), 2 bad arguments (argparse), 3 the fact check still
failed after 2 rewrites (nothing written; it lists what it caught), 4 still over one page after
every bullet that can go was dropped (nothing written; it says what to cut), 5 another tailor run
is already going (nothing done).

The whole run holds `tailor.lock` next to the database and keeps `tailor-progress.json` up to date
(tailor/progress.py), so the dashboard's Tailor button can show the step and how it ended.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from job_tracker import db

from . import build, library, output, pipeline, progress
from .claude import TailorError, claude_runner
from .jobinput import load as load_job


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m tailor", description="Tailor the resume for one job (phase 1: resume only).")
    p.add_argument("--job", required=True, help="a job id from the feed, a job posting URL, or a text file with the description")
    p.add_argument("--db", default=str(db.DEFAULT_DB_PATH), help="the job tracker database (default: data/job_tracker.db)")
    p.add_argument("--resume-dir", default=str(library.DEFAULT_RESUME_DIR), help="the resume project (default: ~/Projects/resume); only read")
    p.add_argument("--applications-dir", default=str(output.DEFAULT_APPLICATIONS), help="where job folders go (default: applications/)")
    p.add_argument("--model", default=None, help="Claude model for the headless calls (default: your Claude Code default)")
    return p.parse_args(argv)


DB_WAIT_MS = 120_000
"""How long the run waits for the database when a collect run is writing (default is 5 s): a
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
    n_questions = sum(len(v) for v in r.questions.values())
    lines.append("")
    lines.append(f"Questions: {n_questions} in questions.md (needs answers)" if n_questions else "Questions: none")
    lines.append("Linked to the job's record." if r.linked else "Not linked: this input didn't match a job in the database.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    resume_dir = Path(args.resume_dir).expanduser()
    db_path = Path(args.db).expanduser()
    if not db_path.is_file():
        _say(f"tailor: error: no database at {db_path} (check --db)")
        return 1
    try:
        with progress.hold(db_path, args.job) as prog:
            code, folder, error = _run(args, resume_dir, db_path, prog)
            prog.finish(code, folder=folder, error=error)
            return code
    except progress.TailorBusy as exc:
        _say(f"tailor: {exc}")
        return 5
    except progress.LockError as exc:
        _say(f"tailor: error: {exc}")
        return 1


def _run(args, resume_dir: Path, db_path: Path, prog: progress.Progress) -> tuple[int, str | None, dict | None]:
    try:
        conn = db.connect(db_path)
        conn.execute(f"PRAGMA busy_timeout = {DB_WAIT_MS}")
        lib = library.load(resume_dir)
        job = load_job(args.job, conn)
        prog.job_found(job.job_id, job.company, job.title)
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
        return 1, None, {"kind": "error", "message": str(exc)}
    print(report(result))
    return 0, output.rel(result.folder), None


if __name__ == "__main__":
    sys.exit(main())
