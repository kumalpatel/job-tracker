"""Entry point for one feed run.

Pipeline (SPEC.md): collect → normalize → dedupe → filter → score → store → mark new.

    uv run python run_feed.py                      # the companies due today (job_tracker/due.py) + Indeed; store; score; log the run
    uv run python run_feed.py --dry-run            # collect and count; nothing written, nothing scored
    uv run python run_feed.py --sources indeed     # only some sources (comma-separated), whatever Settings says
    uv run python run_feed.py --score-only         # re-apply the filters, re-score the stored jobs; collect nothing
    uv run python run_feed.py --score-only --report  # ... and print the top jobs per family and overall
    uv run python run_feed.py --sync-resume        # rebuild data/resume.md from ~/Projects/resume/build/base (asks first), re-filter, re-score
    uv run python run_feed.py --schedule on|off|status|upgrade  # the daily 7:00 run (launchd)
    uv run python run_feed.py --daily              # what the 7:00 run does: a collect run, an email check (if on), then tailoring the To apply list

Only one command that writes runs at a time: a second one stops at once with exit code 3.

Every other run warns in one line when the LaTeX resume changed since data/resume.md was built.

Without --sources, a run checks the sources that are on in Settings (all of them by default), and
the filters follow what Settings says to look for (job_tracker/targeting.py).

Ends with a table per source: found / after dedupe / after filters / new.
"""

from __future__ import annotations

import argparse
import functools
import logging
import os
import signal
import sqlite3
import subprocess
import sys
import traceback
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from job_tracker import added, care, db, reading, resume, resume_sync, runlock, schedule, score, targeting
from job_tracker.collectors import indeed
from job_tracker.companies import DEFAULT_COMPANIES_PATH, CompaniesFileError, load_companies
from job_tracker.feed import ALL_SOURCES, IndeedFn, RunSummary, dry_run, run_feed
from job_tracker.fetch import PoliteFetcher, feed_fetcher
from inbox import schedule as email_schedule
from tailor.batch import load_settings as tailor_settings


def _sources(value: str) -> list[str]:
    names = [v.strip().lower() for v in value.split(",") if v.strip()]
    unknown = [n for n in names if n not in ALL_SOURCES]
    if unknown or not names:
        raise argparse.ArgumentTypeError(f"pick from {', '.join(ALL_SOURCES)} (got {value!r})")
    return names


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Collect jobs from the company boards and store them.")
    p.add_argument("--db", default=str(db.DEFAULT_DB_PATH), help="SQLite file (default: data/job_tracker.db)")
    p.add_argument("--companies", default=str(DEFAULT_COMPANIES_PATH), help="seed list (default: data/companies.yaml)")
    p.add_argument("--dry-run", action="store_true", help="collect and print counts; write nothing")
    p.add_argument(
        "--sources",
        type=_sources,
        default=None,
        help=f"comma-separated subset of {','.join(ALL_SOURCES)} (default: the ones on in Settings)",
    )
    p.add_argument("--resume", default=str(resume.DEFAULT_RESUME_PATH), help="resume to score against (default: data/resume.md)")
    p.add_argument("--score-only", action="store_true", help="re-apply the filters and score the stored jobs; collect nothing")
    p.add_argument("--report", action="store_true", help="after scoring, print the top 10 per family and top 20 overall")
    p.add_argument(
        "--sync-resume",
        action="store_true",
        help="rebuild the resume from the LaTeX source, show the diff, ask, then re-apply the filters and re-score; collect nothing",
    )
    p.add_argument(
        "--resume-source",
        default=str(resume_sync.DEFAULT_SOURCE),
        help="LaTeX resume folder with main.tex (default: ~/Projects/resume/build/base, made by the resume's build command); only read, never changed",
    )
    p.add_argument(
        "--schedule",
        choices=("on", "off", "status", "upgrade"),
        help="turn the daily 7:00 run (a launchd LaunchAgent) on or off, show whether it's on, or bring a file from before overnight tailoring up to date; runs nothing else",
    )
    p.add_argument(
        "--daily",
        action="store_true",
        help="the daily run (launchd passes it): then tailor the To apply jobs that have no resume yet, if Settings says so",
    )
    p.add_argument("-v", "--verbose", action="store_true", help="debug logging, plus the scoring model's own lines (Hub requests, warnings)")
    return p.parse_args(argv)


def _schedule(action: str, db_path: str) -> int:
    """--schedule on|off|status. 0 if it worked, 1 if not."""
    try:
        if action == "on":
            for warning in schedule.turn_on(db_path=Path(db_path)):
                print(f"warning: {warning}", file=sys.stderr)
        elif action == "off":
            schedule.turn_off()
        elif action == "upgrade":
            print("daily run updated for overnight tailoring" if schedule.upgrade() else "daily run already up to date")
    except (schedule.ScheduleError, OSError) as exc:
        print(f"schedule: {exc}", file=sys.stderr)
        return 1
    print(f"daily run {schedule.status().describe()}")
    return 0


def _raise_system_exit(signum, frame):
    raise SystemExit(128 + signum)


def format_stages(summary: RunSummary) -> list[str]:
    """The per-source table: found / after dedupe / after filters / new."""
    header = f"{'source':<11}{'found':>7}{'after dedupe':>14}{'after filters':>15}{'new':>6}"
    lines = [header, "-" * len(header)]
    totals = [0, 0, 0, 0]
    for s in summary.stages:
        row = (s.found, s.after_dedupe, s.after_filters, s.new)
        totals = [a + b for a, b in zip(totals, row)]
        lines.append(f"{s.source:<11}{row[0]:>7}{row[1]:>14}{row[2]:>15}{row[3]:>6}")
    if not summary.stages:
        lines.append("(no jobs collected)")
    lines.append("-" * len(header))
    lines.append(f"{'total':<11}{totals[0]:>7}{totals[1]:>14}{totals[2]:>15}{totals[3]:>6}")
    return lines


def main(
    argv: Sequence[str] | None = None,
    *,
    fetcher_factory: Callable[[], PoliteFetcher] = feed_fetcher,
    indeed_fn: IndeedFn | None = indeed.collect_all,
    embedder_factory: Callable[[], score.Embedder] | None = None,
    confirm: Callable[[str], bool] | None = None,
    tailor_fn: Callable[[str], int] | None = None,
    email_fn: Callable[[str], int] | None = None,
    answers_fn: Callable[[str], int] | None = None,
    added_fn: Callable[[sqlite3.Connection, int | None], int] = added.check_closings,
) -> int:
    args = parse_args(argv)
    tailor_fn = tailor_fn or _start_tailor_batch
    email_fn = email_fn or _start_email_check
    answers_fn = answers_fn or _start_answers
    if args.schedule:
        return _schedule(args.schedule, args.db)
    if args.dry_run and (args.score_only or args.report):
        print("--dry-run writes nothing, so it can't score or report; leave it out", file=sys.stderr)
        return 2
    if args.sync_resume and (args.dry_run or args.score_only):
        print("--sync-resume can't be combined with --dry-run or --score-only (it re-scores by itself)", file=sys.stderr)
        return 2
    if args.daily and (args.dry_run or args.score_only or args.sync_resume or args.sources):
        print("--daily is the full daily run; leave out --dry-run, --score-only, --sync-resume and --sources", file=sys.stderr)
        return 2
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )
    if not args.verbose:
        logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request is noise
        score.quiet_model_logs()  # the model load's Hub requests, warnings and progress bar
    log = logging.getLogger("run_feed")
    make_embedder = embedder_factory or score.default_embedder
    run = lambda progress: _run(args, log, make_embedder, confirm, fetcher_factory, indeed_fn, progress, added_fn)  # noqa: E731

    if args.dry_run:
        return run(None)  # writes nothing, so it needs no lock
    if args.sync_resume:
        # Takes the lock itself, only after you've answered, so a prompt left open blocks nothing.
        return _sync_resume(args, make_embedder, confirm or _ask, log)
    kind: runlock.Kind = "score-only" if args.score_only else "collect"
    code = _locked(args, log, kind, run)
    if args.daily:
        _check_email(args, log, email_fn)
        _tailor_overnight(args, code, log, tailor_fn)
        _answers(args, log, answers_fn)
    return code


def _start_email_check(db_path: str) -> int:
    """`python -m inbox --check --trigger daily` as its own process, output in this run's log."""
    sys.stdout.flush()
    sys.stderr.flush()
    return subprocess.run(
        [sys.executable, "-m", "inbox", "--check", "--trigger", "daily", "--db", str(db_path)],
        cwd=Path(__file__).resolve().parent,
        check=False,
    ).returncode


def _check_email(args: argparse.Namespace, log: logging.Logger, email_fn: Callable[[str], int]) -> None:
    """Right after the daily run, whatever it did (email doesn't need the jobs it collected), and
    before overnight tailoring (which can take half an hour): check email if its Settings switch is
    on. Never changes the run's exit code or stops it; a failure is in Settings and the log."""
    try:
        if not email_schedule.is_on():
            log.info("email check: off in Settings")
            return
        log.info("email check: right after the daily run")
        result = email_fn(args.db)
    except Exception as exc:  # never stop the daily run
        log.error("email check: couldn't start (%s)", exc)
        return
    if result == 5:
        log.info("email check: one was already going")
    elif result != 0:
        log.warning("email check ended with exit code %d (Settings says why; the hourly check tries again)", result)


def _start_tailor_batch(db_path: str) -> int:
    """`python -m tailor --batch --trigger daily` as its own process, so the dashboard sees a tailor
    run (it looks for `-m tailor`), with its output in this run's log (data/logs/daily.log)."""
    sys.stdout.flush()
    sys.stderr.flush()
    return subprocess.run(
        [sys.executable, "-m", "tailor", "--batch", "--trigger", "daily", "--db", str(db_path)],
        cwd=Path(__file__).resolve().parent,
        check=False,
    ).returncode


def _tailor_overnight(args: argparse.Namespace, code: int, log: logging.Logger, tailor_fn: Callable[[str], int]) -> None:
    """After the daily run, once it has let go of the run lock (so Refresh works meanwhile): tailor
    the To apply jobs that still have no resume, if Settings has it on. Whatever the run's result:
    To apply doesn't depend on this morning's scores. Never changes the run's exit code."""
    if code != 0:
        why = "another run was going at 7:00" if code == BUSY else "the run didn't finish"
        log.info("tailoring To apply: going ahead although %s (it doesn't need the new scores)", why)
    try:
        conn = db.connect(args.db)
        try:
            settings = tailor_settings(conn)
        finally:
            conn.close()
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        log.error("tailoring To apply: can't read Settings (%s); not started", exc)
        return
    if not settings.on:
        log.info("tailoring To apply: off in Settings")
        return
    log.info("tailoring To apply: up to %d jobs with no resume yet, plus any still queued", settings.count)
    result = tailor_fn(args.db)
    if result != 0:
        log.warning("tailoring To apply ended with exit code %d (see above)", result)


ANSWERS_LIMIT_S = 3600


def _start_answers(db_path: str) -> int:
    """`python -m answers --waiting --forms` as its own process, output in this run's log."""
    sys.stdout.flush()
    sys.stderr.flush()
    return subprocess.run(
        [sys.executable, "-m", "answers", "--waiting", "--forms", "--db", str(db_path)],
        cwd=Path(__file__).resolve().parent,
        check=False,
        timeout=ANSWERS_LIMIT_S,
    ).returncode


def _answers(args: argparse.Namespace, log: logging.Logger, answers_fn: Callable[[str], int]) -> None:
    """Last of all, when nothing waits for it: read the saved Greenhouse jobs' forms again, then draft the
    answers in line after tailoring (answers/auto.py). Never changes the run's exit code."""
    try:
        log.info("answers: reading saved jobs' forms, then drafting what's in line")
        result = answers_fn(args.db)
    except Exception as exc:  # never stop the daily run
        log.error("answers: didn't finish (%s)", type(exc).__name__)
        return
    if result != 0:
        log.warning("answers ended with exit code %d (each job's page says how its drafting went)", result)


def _locked(args: argparse.Namespace, log: logging.Logger, kind: runlock.Kind, body: Callable[[runlock.Progress], int]) -> int:
    """Run `body` holding the run lock. BUSY if another run holds it. A SIGTERM (launchd, the UI)
    becomes SystemExit, so the progress file still says how it ended."""
    previous = signal.signal(signal.SIGTERM, _raise_system_exit)
    try:
        with runlock.hold(args.db, kind) as progress:
            code = body(progress)
            progress.finish(code)
            return code
    except runlock.RunBusy as exc:
        log.error("%s", exc)
        return BUSY
    except runlock.LockError as exc:
        log.error("can't open the database %s: %s", args.db, exc)
        return 2
    finally:
        signal.signal(signal.SIGTERM, previous)


BUSY = 3
"""Exit code when another run holds the lock."""


def _run(
    args: argparse.Namespace,
    log: logging.Logger,
    make_embedder: Callable[[], score.Embedder],
    confirm: Callable[[str], bool] | None,
    fetcher_factory: Callable[[], PoliteFetcher],
    indeed_fn: IndeedFn | None,
    progress: runlock.Progress | None,
    added_fn: Callable[[sqlite3.Connection, int | None], int] = added.check_closings,
) -> int:
    if warning := resume_sync.staleness(args.resume_source, args.resume):
        log.warning("%s", warning)

    if args.score_only:
        try:
            conn = db.connect(args.db, wait_ms=db.RUN_WAIT_MS)
        except (OSError, sqlite3.Error, RuntimeError) as exc:
            log.error("can't open the database %s: %s", args.db, exc)
            return 2
        try:
            code = _refilter_and_score(conn, args, make_embedder, log, progress)
            if code == 0 and args.report:
                print("\n".join(score.format_report(conn)))
            return code
        finally:
            conn.close()

    try:
        seeds = load_companies(args.companies)
    except CompaniesFileError as exc:
        log.error("%s", exc)
        return 2

    conn = None
    if not args.dry_run:
        try:
            conn = db.connect(args.db, wait_ms=db.RUN_WAIT_MS)
        except (OSError, sqlite3.Error, RuntimeError) as exc:
            log.error("can't open the database %s: %s", args.db, exc)
            return 2

    if conn is not None:
        wanted, on = targeting.load(conn), targeting.enabled_sources(conn)
    else:
        wanted, on = _stored_settings(args.db)
    sources, indeed_fn = _what_to_check(args.sources, on, wanted, indeed_fn, log)

    # launchd, cron wrappers and the UI stop a run with SIGTERM; turn it into SystemExit so the run
    # row is closed as 'interrupted' instead of being left 'running'.
    previous = signal.signal(signal.SIGTERM, _raise_system_exit)
    try:
        fetcher_for = functools.partial(_fetcher_for, fetcher_factory)
        if conn is None:
            paused = _stored_paused(args.db)
            summary = dry_run(
                [s for s in seeds if (s["ats"], s["slug"]) not in paused],
                fetcher_for=fetcher_for,
                workday_care=functools.partial(_stored_care, args.db),
                indeed_fn=indeed_fn,
                sources=sources,
                known_short_links=_stored_short_links(args.db),
                targeting=wanted,
            )
        else:
            added = db.sync_seed_companies(conn, seeds)
            if added:
                log.info("added %d new companies from %s", added, args.companies)
            for ats, slug in db.seed_rows_not_in(conn, seeds):
                log.warning(
                    "%s/%s is in the database but no longer in %s; it is still checked. "
                    "Deactivate it if it should stop.",
                    ats,
                    slug,
                    args.companies,
                )
            summary = run_feed(
                conn,
                fetcher_for=fetcher_for,
                indeed_fn=indeed_fn,
                sources=sources,
                progress=progress.stage if progress else None,
                on_run_id=progress.run_id if progress else None,
            )
        if conn is not None:
            _check_added(conn, summary.run_id, added_fn, log)
        score_code = _score(conn, args, make_embedder, log, progress) if conn is not None else 0
        report = score.format_report(conn) if conn is not None and score_code == 0 and args.report else []
    finally:
        signal.signal(signal.SIGTERM, previous)
        if conn is not None:
            conn.close()

    log.info(
        "run %s %s: %d companies, %d jobs (%d first seen), %d errors",
        summary.run_id if summary.run_id is not None else "(dry run)",
        summary.status,
        summary.companies_checked,
        summary.jobs_found,
        summary.jobs_new,
        len(summary.errors),
    )
    for e in summary.errors:
        log.info("  error: %s", e)
    if summary.short_links_looked_up:
        log.info(
            "short links: looked up %d, %d point at a board", summary.short_links_looked_up, summary.short_links_to_boards
        )
    if summary.boards_added:
        verb = "would try" if summary.run_id is None else "added"
        log.info("discovery %s %d boards: %s", verb, len(summary.boards_added), ", ".join(summary.boards_added))
    for line in format_stages(summary):
        log.info("%s", line)
    if report:
        print("\n".join(report))  # after the run summary, so it reads last
    return 1 if summary.status == "failed" else score_code


def _fetcher_for(fetcher_factory: Callable[[], PoliteFetcher], system: str) -> PoliteFetcher:
    """A fetcher of its own for each job system, that asks nobody else."""
    fetcher = fetcher_factory()
    if hasattr(fetcher, "keep_to"):
        fetcher.keep_to(system)
    return fetcher


def _check_added(conn: sqlite3.Connection, run_id: int | None, added_fn: Callable[[sqlite3.Connection, int | None], int], log: logging.Logger) -> None:
    """Whether the jobs you added yourself are still open (job_tracker/added.py). Never fails the run."""
    try:
        added_fn(conn, run_id)
    except Exception:
        log.exception("couldn't check the jobs you added; the rest of the run goes on")


def _what_to_check(
    flag: list[str] | None,
    on: Sequence[str],
    wanted: targeting.Targeting,
    indeed_fn: IndeedFn | None,
    log: logging.Logger,
) -> tuple[list[str], IndeedFn | None]:
    """The sources this run checks: --sources if given (a one-off, whatever Settings says), else the
    ones on in Settings. Indeed runs only the searches Settings still wants (Phoenix, while Phoenix
    metro or Casa Grande & Maricopa is on, and remote); with neither wanted it isn't searched."""
    if flag is not None:
        sources = list(flag)
    else:
        sources = list(on)
        if off := [s for s in ALL_SOURCES if s not in on]:
            log.info("off in Settings, not checked: %s", ", ".join(off))
    if indeed_fn is not None and "indeed" in sources and (not wanted.phoenix_search or not wanted.remote):
        searches = indeed.searches_for(phoenix=wanted.phoenix_search, remote=wanted.remote)
        if not searches:
            log.info("Indeed not searched: Phoenix Metro, Casa Grande & Maricopa and Remote (US) are all off in Settings")
            sources.remove("indeed")
        else:
            log.info("Indeed: %s search only (the other is off in Settings)", "remote" if wanted.remote else "Phoenix")
            indeed_fn = functools.partial(indeed_fn, searches=searches)
    return sources, indeed_fn


def _stored_settings(path) -> tuple[targeting.Targeting, tuple[str, ...]]:
    """Settings for a dry run, read without changing the database (as _stored_short_links does).
    The defaults if there's no database yet."""
    try:
        raw = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    except (sqlite3.Error, ValueError):
        return targeting.DEFAULT, targeting.SOURCE_KEYS
    try:
        return targeting.load(raw), targeting.enabled_sources(raw)
    except sqlite3.Error:
        return targeting.DEFAULT, targeting.SOURCE_KEYS
    finally:
        raw.close()


def _refilter_and_score(
    conn: sqlite3.Connection, args: argparse.Namespace, make_embedder, log: logging.Logger, progress: runlock.Progress | None
) -> int:
    """Without collecting (--score-only, --sync-resume): re-apply the filters and dedupe links to the
    stored jobs, so a changed rule takes effect, then score. The resume is loaded first, so a run
    that can't score leaves the database as it was. 0 if it worked, 1 if not."""
    try:
        cv = resume.load(args.resume)
    except resume.ResumeError as exc:
        log.error("not scoring: %s", exc)
        return 1
    if progress:
        progress.stage("processing")
    try:
        db.reapply_rules(conn)  # one transaction: a failure rolls it all back
    except Exception:
        log.exception("not scoring: couldn't re-apply the filters; the jobs are as they were")
        return 1
    return _score(conn, args, make_embedder, log, progress, cv=cv)


def _score(
    conn: sqlite3.Connection,
    args: argparse.Namespace,
    make_embedder,
    log: logging.Logger,
    progress: runlock.Progress | None,
    *,
    cv: resume.Resume | None = None,
) -> int:
    """Score the stored feed jobs against `cv` (loaded from args.resume when not given). 0 if it
    worked, 1 if not. A SIGTERM while scoring stops it with SystemExit (handled by the caller's
    finally); scores already saved stay, and the run row, closed before scoring, keeps its
    collection status."""
    if cv is None:
        try:
            cv = resume.load(args.resume)
        except resume.ResumeError as exc:
            log.error("not scoring: %s", exc)
            return 1
    if progress:
        progress.stage("scoring")
    try:
        score.rescore(conn, cv, make_embedder())
    except Exception:
        log.exception("scoring failed; the jobs are stored, but their scores are from the last run that scored")
        return 1
    return 0


def _ask(question: str) -> bool:
    """y/N on the terminal. Refuses (False) when there's no terminal to answer from."""
    if not sys.stdin.isatty():
        print("can't ask: not running in a terminal, so nothing is overwritten", file=sys.stderr)
        return False
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def _sync_resume(
    args: argparse.Namespace,
    make_embedder: Callable[[], score.Embedder],
    confirm: Callable[[str], bool],
    log: logging.Logger,
) -> int:
    """Rebuild the resume from LaTeX, show the diff, ask, then (holding the run lock) write it,
    keeping a .bak, re-apply the filters and re-score. The lock is taken after the answer, so a
    prompt left open never blocks Refresh or the daily run; if a run is going by then, nothing is
    written (BUSY).
    0 if it's synced (or already was) and scored, 1 if it couldn't or wasn't confirmed."""
    target = Path(args.resume)
    try:
        new = resume_sync.build(resume_sync.read_source(args.resume_source))
    except resume_sync.ResumeSyncError as exc:
        log.error("resume sync: %s; %s is unchanged", exc, target)
        return 1
    try:
        current = target.read_text(encoding="utf-8") if target.exists() else ""
    except (OSError, UnicodeDecodeError) as exc:
        log.error("resume sync: can't read %s: %s", target, exc)
        return 1
    if new == current:
        target.touch()  # it matches, so the LaTeX no longer counts as newer
        print(f"{target} is already up to date with {args.resume_source}; nothing to re-filter or re-score")
        return 0
    try:
        resume.parse(new)  # one that can't be scored is never written
    except resume.ResumeError as exc:
        log.error("resume sync: the rebuilt resume can't be scored (%s); %s is unchanged", exc, target)
        return 1
    print("\n".join(resume_sync.diff(current, new, f"{target} (current)", f"{args.resume_source} (rebuilt)")))
    if not confirm(f"Overwrite {target}?"):
        print(f"left {target} as it is")
        return 1
    code = _locked(args, log, "sync-resume", lambda progress: _write_and_rescore(args, make_embedder, log, progress, target, new))
    if code == BUSY:
        print(f"left {target} as it is; sync again once the run is done")
    return code


def _write_and_rescore(
    args: argparse.Namespace, make_embedder, log: logging.Logger, progress: runlock.Progress, target: Path, new: str
) -> int:
    try:
        backup = resume_sync.write(target, new)
    except OSError as exc:
        log.error("resume sync: can't write %s: %s", target, exc)
        return 1
    log.info("resume sync: wrote %s%s", target, f" (old copy in {backup})" if backup else "")
    try:
        conn = db.connect(args.db, wait_ms=db.RUN_WAIT_MS)
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        log.error("can't open the database %s to re-score: %s; %s was updated, so run --score-only", args.db, exc, target)
        return 1
    try:
        code = _refilter_and_score(conn, args, make_embedder, log, progress)
        if code != 0:
            # A second sync would find the resume up to date and do nothing, so say how to finish.
            log.error("%s was updated, but the jobs weren't re-filtered and re-scored; run --score-only", target)
        elif args.report:
            print("\n".join(score.format_report(conn)))
        return code
    finally:
        conn.close()


def _stored_paused(path) -> set[tuple[str, str]]:
    """(ats, slug) of the paused companies, read without changing the database: a dry run doesn't ask
    a site that keeps blocking us either. Empty if there's no database, or one from before pausing."""
    try:
        raw = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    except (sqlite3.Error, ValueError):
        return set()
    try:
        return {(ats, slug) for ats, slug in raw.execute("SELECT ats, slug FROM companies WHERE paused_at IS NOT NULL")}
    except sqlite3.Error:
        return set()
    finally:
        raw.close()


def _stored_care(path, clock: Callable[[], float]) -> care.WorkdayCare:
    """Which Workday servers today's runs left alone, read without changing the database: a dry run keeps to
    it too. Nothing to keep to if there's no database, or one from before Workday care."""
    try:
        raw = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    except (sqlite3.Error, ValueError):
        return care.WorkdayCare(clock)
    try:
        return care.WorkdayCare.from_history(raw, datetime.now(UTC), clock)
    except sqlite3.Error:
        return care.WorkdayCare(clock)
    finally:
        raw.close()


def _stored_short_links(path) -> dict[str, str | None]:
    """Short links a real run already looked up, read without changing the database (no rows, no
    migration; SQLite may leave empty -wal / -shm files beside it), so a dry run doesn't ask grnh.se
    again. Empty if there is no database or no short_links table yet."""
    try:
        raw = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    except (sqlite3.Error, ValueError):
        return {}
    try:
        return {url: target for url, target in raw.execute("SELECT url, target FROM short_links")}
    except sqlite3.Error:
        return {}
    finally:
        raw.close()


def _exit(code: int) -> None:
    """Python waits for a site that never answers before it exits. By now everything is saved and closed, so
    then the process ends without waiting."""
    if reading.still_going():
        logging.shutdown()
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)
    sys.exit(code)


if __name__ == "__main__":
    try:
        result = main()
    except SystemExit as exc:  # stopped by a signal, or wrong options
        result = exc.code if isinstance(exc.code, int) else int(exc.code is not None)
    except BaseException as exc:  # a crash, or Ctrl-C: said the usual way, but without waiting for a stuck site
        if not reading.still_going():
            raise
        traceback.print_exc()
        result = 130 if isinstance(exc, KeyboardInterrupt) else 1
    _exit(result)
