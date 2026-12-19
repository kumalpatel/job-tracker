"""Entry point for one feed run.

Pipeline (SPEC.md): collect → normalize → dedupe → filter → score → store → mark new.
Built so far: everything except score (a later phase).

    uv run python run_feed.py                      # every active board + Indeed; store; log the run
    uv run python run_feed.py --dry-run            # collect and count; nothing written
    uv run python run_feed.py --sources indeed     # only some sources (comma-separated)

Ends with a table per source: found / after dedupe / after filters / new.
"""

from __future__ import annotations

import argparse
import logging
import signal
import sqlite3
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from job_tracker import db
from job_tracker.collectors import indeed
from job_tracker.companies import DEFAULT_COMPANIES_PATH, CompaniesFileError, load_companies
from job_tracker.feed import ALL_SOURCES, IndeedFn, RunSummary, dry_run, run_feed
from job_tracker.fetch import PoliteFetcher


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
        default=list(ALL_SOURCES),
        help=f"comma-separated subset of {','.join(ALL_SOURCES)} (default: all)",
    )
    p.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    return p.parse_args(argv)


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
    fetcher_factory: Callable[[], PoliteFetcher] = PoliteFetcher,
    indeed_fn: IndeedFn | None = indeed.collect_all,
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
                summary = dry_run(
                    seeds, fetcher, indeed_fn=indeed_fn, sources=args.sources, known_short_links=_stored_short_links(args.db)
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
                summary = run_feed(conn, fetcher, indeed_fn=indeed_fn, sources=args.sources)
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
    return 1 if summary.status == "failed" else 0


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


if __name__ == "__main__":
    sys.exit(main())
