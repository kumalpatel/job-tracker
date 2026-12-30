"""When a job you added is really closed (docs/ADD_JOB_PLAN.md).

A run never counts these jobs as missed: their company may not be on the daily list, and a Workday list is
only read in part. Instead, at the end of a collect run, each one still waiting in To apply or kept for
later is looked at once a day:

- The run saw it, or a copy of it that's hidden behind yours: it's open.
- Otherwise its own posting is asked, the way it was read when you added it. Only a clear "not found" on
  GONE_DAYS different days in a row of answers closes it, or an end date on its page that has passed since you added it.
- A Workday posting isn't asked while its company is paused, or while its server group rests or is over for the
  day (care.py). That's no answer, so nothing about it changes, and it's asked again once the company is.
- A block, a timeout, an error or a page without job data says nothing, and changes nothing.
- One you pasted, or can only be seen on LinkedIn or Indeed, is never asked. You close it yourself.

Closing marks the listing, like any other job's: your status, resume and answers stay, nothing is deleted.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Callable
from datetime import UTC, date, datetime

from research.pages import TooLong, at_most

from . import care, db, limits, reading
from .discovery import BoardRef, posting_ref
from .models import ATS_NAMES
from .posting import CantRead, Posting, _Elsewhere, one_try_fetcher, read_board, read_page

log = logging.getLogger(__name__)

GONE_DAYS = 3
LONGEST_S = 180.0
"""No new posting is asked after this, so a slow site can't hold up the run. The rest wait a day."""
ONE_S = 30.0
"""The most one posting may take, however slowly its site answers."""


def _today() -> date:
    return datetime.now().astimezone().date()


def _day(stamp: str | None) -> date | None:
    try:
        return datetime.fromisoformat(stamp).date() if stamp else None
    except ValueError:
        return None


def check_closings(
    conn: sqlite3.Connection,
    run_id: int | None,
    *,
    ask: Callable[[sqlite3.Row], Posting] | None = None,
    today: date | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    """Look at every added job that's still waiting. Returns how many listings closed."""
    today = today or _today()
    seen = _seen_copies(conn, run_id)
    _reopen(conn, seen)
    rows = conn.execute(
        "SELECT a.*, j.source, j.external_id, j.last_seen_run_id FROM added_jobs a JOIN jobs j ON j.id = a.job_id "
        "WHERE a.checkable = 1 AND j.listing_closed_at IS NULL AND j.status IN ('new', 'saved') ORDER BY a.checked_at, a.job_id"
    ).fetchall()
    closed, began = 0, clock()
    boards = None
    workday = care.WorkdayCare.from_history(conn, datetime.now(UTC), clock) if any(r["how"] == "workday" for r in rows) else None
    paused = {care.tenant_of(slug) for _, ats, slug in db.paused_companies(conn) if ats == "workday"}
    try:
        for r in rows:
            if run_id is not None and (r["last_seen_run_id"] == run_id or r["job_id"] in seen):
                _record(conn, r, "open", today)
                continue
            if r["checked_at"] and _local_day(r["checked_at"]) == today:
                continue
            if clock() - began > LONGEST_S:
                log.info("added jobs: out of time; the rest are checked tomorrow")
                break
            if r["how"] in reading.left_behind():
                continue  # the run left a request open there; never two at once
            ends_at = r["ends_at"]
            server = care.server_of(r["board"]) if r["how"] == "workday" and r["board"] else None
            if server and care.tenant_of(r["board"]) in paused:
                log.info("added job %d: its company is paused, so it's checked once the company is again", r["job_id"])
                continue
            if server and workday and ((free := workday.free_at(server)) is None or free > clock()):
                log.info("added jobs: %s isn't asked now, so a Workday job on it is checked another day", server)
                continue
            try:
                with at_most(ONE_S):
                    if ask is None:
                        if boards is None:
                            boards = one_try_fetcher()
                            if server:
                                time.sleep(limits.WORKDAY_GAP_S)  # the run may only just have asked Workday
                        found = _ask(r, boards)
                    else:
                        found = ask(r)
                ends_at = found.ends_at
                answer = "ended" if _has_ended(r, ends_at, today) else "open"
            except CantRead as exc:
                answer = "gone" if exc.why == "gone" else "unknown"
                if server and workday and exc.blocked:
                    workday.asked(care.company_of(conn, r["board"]), server, blocked=True, retry_after=exc.retry_after)
                    care.remember(conn, r["board"], datetime.now(UTC), exc.retry_after)
            except (TooLong, _Elsewhere):  # too slow, or its page now leads to another site
                answer = "unknown"
            except Exception as exc:  # one odd page must never stop the run. Never its message: it can hold the link
                log.warning("added job %d: couldn't be checked (%s)", r["job_id"], type(exc).__name__)
                answer = "unknown"
            closed += _record(conn, r, answer, today, ends_at)
    finally:
        if boards is not None:
            boards.close()
    if rows:
        log.info("added jobs: %d looked at, %d closed", len(rows), closed)
    return closed


def _seen_copies(conn: sqlite3.Connection, run_id: int | None) -> set[int]:
    """The added jobs whose hidden copy this run saw on a job board."""
    if run_id is None:
        return set()
    rows = conn.execute(
        "SELECT duplicate_of FROM jobs WHERE last_seen_run_id = ? AND listing_closed_at IS NULL AND duplicate_of IN (SELECT job_id FROM added_jobs)",
        (run_id,),
    )
    return {r[0] for r in rows}


def _reopen(conn: sqlite3.Connection, seen: set[int]) -> None:
    """One marked closed whose hidden copy is open: it's open, and a closed job must never hide an open one."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        opened = 0
        for job_id in seen:
            opened += conn.execute(
                "UPDATE jobs SET listing_closed_at = NULL, closed_reason = NULL WHERE id = ? AND listing_closed_at IS NOT NULL", (job_id,)
            ).rowcount
        if opened:
            db.bump_write_counter(conn)


def _local_day(stamp: str) -> date:
    return datetime.fromisoformat(stamp).astimezone().date()


def _has_ended(row: sqlite3.Row, ends_at: str | None, today: date) -> bool:
    """Some sites leave an old end date on an open job, so one that had passed when you added it says nothing."""
    ends, added = _day(ends_at), _day(row["added_at"])
    return ends is not None and added is not None and added <= ends < today


def _ask(row: sqlite3.Row, boards) -> Posting:
    if row["how"] in ATS_NAMES:
        ref = (row["source"], row["external_id"]) if row["source"] == row["how"] else posting_ref(row["link"])
        if not row["board"] or ref is None or ref[0] != row["how"]:
            raise CantRead("no_data")
        return read_board(BoardRef(row["how"], row["board"], ref[1]), None, boards, look_closer=False)
    return read_page(row["link"])


def _record(conn: sqlite3.Connection, row: sqlite3.Row, answer: str, today: date, ends_at: str | None = None) -> int:
    """Save the answer, and close the listing if that settles it. 1 if it closed."""
    now = db.utc_now()
    days, on = row["gone_days"], row["gone_on"]
    if answer == "gone" and on != today.isoformat():
        days, on = days + 1, today.isoformat()
    elif answer in ("open", "ended"):
        days, on = 0, None
    close = "too_old" if answer == "ended" else "missed_runs" if answer == "gone" and days >= GONE_DAYS else None
    if close:
        days, on = 0, None  # if it's ever open again, the count starts again
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "UPDATE added_jobs SET checked_at = ?, answer = ?, gone_days = ?, gone_on = ?, ends_at = coalesce(?, ends_at) WHERE job_id = ?",
            (now, answer, days, on, ends_at, row["job_id"]),
        )
        if close is None:
            return 0
        done = conn.execute(
            "UPDATE jobs SET listing_closed_at = ?, closed_reason = ? WHERE id = ? AND listing_closed_at IS NULL", (now, close, row["job_id"])
        ).rowcount
        db.bump_write_counter(conn)
    return done
