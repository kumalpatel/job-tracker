"""Entry point for one feed run.

Pipeline (SPEC.md): collect → normalize → dedupe → filter → score → store → mark new.
Built so far: collect → normalize → store. Dedupe, filter and score come in later phases.

    uv run python run_feed.py              # collect from every active company, store, log the run
    uv run python run_feed.py --dry-run    # collect only; nothing written
"""

from __future__ import annotations

import argparse
import logging
import signal
import sqlite3
import sys
from collections.abc import Callable, Sequence

from job_tracker import db
from job_tracker.companies import DEFAULT_COMPANIES_PATH, CompaniesFileError, load_companies
from job_tracker.feed import dry_run, run_feed
from job_tracker.fetch import PoliteFetcher


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Collect jobs from the company boards and store them.")
    p.add_argument("--db", default=str(db.DEFAULT_DB_PATH), help="SQLite file (default: data/job_tracker.db)")
    p.add_argument("--companies", default=str(DEFAULT_COMPANIES_PATH), help="seed list (default: data/companies.yaml)")
    p.add_argument("--dry-run", action="store_true", help="collect and print counts; write nothing")
    p.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    return p.parse_args(argv)


def _raise_system_exit(signum, frame):
    raise SystemExit(128 + signum)


def main(
    argv: Sequence[str] | None = None, *, fetcher_factory: Callable[[], PoliteFetcher] = PoliteFetcher
) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )
    if not args.verbose:
        logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request is noise
    log = logging.getLogger("run_feed")

    try:
        seeds = load_companies(args.companies)
    except CompaniesFileError as exc:
        log.error("%s", exc)
        return 2

    conn = None
    if not args.dry_run:
        try:
            conn = db.connect(args.db)
        except (OSError, sqlite3.Error, RuntimeError) as exc:
            log.error("can't open the database %s: %s", args.db, exc)
            return 2

    # launchd, cron wrappers and the UI stop a run with SIGTERM; turn it into SystemExit so the run
    # row is closed as 'interrupted' instead of being left 'running'.
    previous = signal.signal(signal.SIGTERM, _raise_system_exit)
    try:
        with fetcher_factory() as fetcher:
            if conn is None:
                summary = dry_run(seeds, fetcher)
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
                summary = run_feed(conn, fetcher)
    finally:
        signal.signal(signal.SIGTERM, previous)
        if conn is not None:
            conn.close()

    log.info(
        "run %s %s: %d companies, %d jobs (%d new), %d errors",
        summary.run_id if summary.run_id is not None else "(dry run)",
        summary.status,
        summary.companies_checked,
        summary.jobs_found,
        summary.jobs_new,
        len(summary.errors),
    )
    for e in summary.errors:
        log.info("  error: %s", e)
    return 1 if summary.status == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
