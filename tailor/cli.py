"""python -m tailor --job <file|url|job-id>

Exit codes: 0 done, 1 error (nothing written), 2 bad arguments (argparse), 3 the fact check still
failed after 2 rewrites (nothing written; it lists what it caught), 4 still over one page after
every bullet that can go was dropped (nothing written; it says what to cut).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from job_tracker import db

from . import build, library, output, pipeline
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
        conn = db.connect(db_path)
        lib = library.load(resume_dir)
        job = load_job(args.job, conn)
        _say(f"tailoring for {job.title or 'the job'}{f' at {job.company}' if job.company else ''} ({job.source})")
        result = pipeline.tailor(
            job,
            conn,
            claude_runner(args.model),
            build.cli_builder(resume_dir),
            lib,
            Path(args.applications_dir).expanduser(),
            log=_say,
        )
    except build.StillTooLong as exc:
        _say(f"tailor: {exc}")
        return 4
    except pipeline.FactCheckFailed as exc:
        _say(f"tailor: {exc}")
        return 3
    except TailorError as exc:
        _say(f"tailor: error: {exc}")
        return 1
    print(report(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
