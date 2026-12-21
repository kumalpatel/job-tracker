"""One email check: search Gmail, sort what's new with Claude, match it to jobs, act, notify.

- Where it searches from: the last check's `resume_from` (less an hour of overlap; Gmail's ids keep
  an email from being read twice), or the last 30 days on the first check. `resume_from` is the
  oldest email a check couldn't finish (Claude failed, an unusable answer), else the newest one it
  read when it hit its cap of new messages, else when it started. So nothing is ever skipped: what a
  check didn't finish, the next one reads. A check that failed before reading anything leaves it
  unset, and the check before it decides.
- New messages are read oldest first, at most gmail.MAX_MESSAGES a check.
- Each batch of 10 is stored, and its interviews notified, as soon as it's sorted, so a check
  stopped halfway keeps what it did.
- Claude itself failing (usage limit, not signed in) stops the check at once. A batch whose answer
  was unusable is sorted again one email at a time; an email that still can't be sorted is tried
  again by the next checks, and after 3 tries is stored as "other" so it can't hold every later
  check back (logged).
- Only sender, subject, date, the summary, company and role are kept. Never the body. An email
  sorted as "other" keeps only its ids and date, so it's never sent to Claude again.
- Interviews: a Mac notification for each one from the last 2 days (at most 3 a check, then one
  "and N more"), so the first check's 30 days don't ring for old ones.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from job_tracker import runlock
from job_tracker.db import utc_now
from tailor.claude import ClaudeUnavailable, Runner, TailorError, claude_level

from . import actions, classify, gmail
from .match import Jobs

log = logging.getLogger(__name__)

FIRST_DAYS = 30
OVERLAP = timedelta(hours=1)
NOTIFY_WITHIN = timedelta(days=2)
NOTIFY_MAX = 3
UNSORTED_TRIES = 3


@dataclass
class Result:
    check_id: int
    state: str  # ok | failed
    found: int = 0
    sorted: int = 0
    interviews: int = 0
    applied: int = 0
    suggested: int = 0
    unmatched: int = 0
    failed_part: str | None = None
    error: str | None = None
    resume_from: str | None = None
    notified: int = 0
    pending: list[str] = field(default_factory=list)
    """received_at of each email this check read but hasn't stored (it's read again next check)."""


def since(conn: sqlite3.Connection, now: datetime) -> datetime:
    row = conn.execute("SELECT resume_from FROM email_checks WHERE resume_from IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
    if row:
        try:
            return datetime.fromisoformat(row["resume_from"]) - OVERLAP
        except ValueError:
            pass
    return now - timedelta(days=FIRST_DAYS)


def _close_abandoned(conn: sqlite3.Connection) -> None:
    """A check the database still calls running, whose process is gone, ended unexpectedly."""
    for r in conn.execute("SELECT id, pid FROM email_checks WHERE state = 'running'").fetchall():
        if not runlock.pid_alive(r["pid"]):
            conn.execute(
                "UPDATE email_checks SET state = 'failed', finished_at = ?, failed_part = 'other', error = 'the check stopped before it finished' WHERE id = ?",
                (utc_now(), r["id"]),
            )


def _plain(exc: Exception) -> str:
    if isinstance(exc, sqlite3.OperationalError) and "locked" in str(exc).lower():
        return "the database was busy with a job check"
    return f"{type(exc).__name__}: {exc}"[:300]


def run(
    conn: sqlite3.Connection,
    trigger: str,
    *,
    mailbox: Callable[[], gmail.Mailbox],
    runner: Runner,
    notifier: Callable[[str, str], bool],
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> Result:
    """Run one check; the caller holds the email lock. Never raises for Gmail or Claude failing:
    the Result (and the email_checks row) says why."""
    started = now()
    after = since(conn, started)
    with conn:
        _close_abandoned(conn)
        cur = conn.execute(
            "INSERT INTO email_checks (trigger, started_at, state, pid, since) VALUES (?, ?, 'running', ?, ?)",
            (trigger, started.isoformat(timespec="seconds"), os.getpid(), after.isoformat(timespec="seconds")),
        )
    result = Result(check_id=int(cur.lastrowid), state="ok")
    try:
        _check(conn, result, after, started, mailbox, runner, notifier, now)
    except gmail.GmailError as exc:
        result.state, result.failed_part, result.error = "failed", "gmail", str(exc)
    except ClaudeUnavailable as exc:
        result.state, result.failed_part, result.error = "failed", "claude", exc.reason
    except Exception as exc:  # the row must still say how it ended
        log.exception("email check failed")
        result.state, result.failed_part, result.error = "failed", "other", _plain(exc)
    if result.pending and result.resume_from:
        result.resume_from = min([result.resume_from, *result.pending])
    finished = utc_now()
    with conn:
        conn.execute(
            "UPDATE email_checks SET state = ?, finished_at = ?, found = ?, sorted = ?, failed_part = ?, error = ?, resume_from = ? WHERE id = ?",
            (result.state, finished, result.found, result.sorted, result.failed_part, result.error, result.resume_from, result.check_id),
        )
        actions.bump(conn, finished)
    return result


def _check(
    conn: sqlite3.Connection,
    result: Result,
    after: datetime,
    started: datetime,
    mailbox_factory: Callable[[], gmail.Mailbox],
    runner: Runner,
    notifier: Callable[[str, str], bool],
    now: Callable[[], datetime],
) -> None:
    box = mailbox_factory()
    ids = box.search(gmail.query(after))
    known = {r[0] for r in conn.execute("SELECT gmail_id FROM email_messages WHERE gmail_id IN (SELECT value FROM json_each(?))", (json.dumps(ids),))}
    new = [i for i in reversed(ids) if i not in known]  # oldest first
    result.found = len(new)
    todo = new[: gmail.MAX_MESSAGES]
    messages = sorted((box.message(i) for i in todo), key=lambda m: m.received_at)
    # Where the next check starts if this one stores everything it read: the newest email read when
    # there were more than one check reads, else this check's start.
    result.resume_from = messages[-1].received_at if len(new) > len(todo) and messages else started.isoformat(timespec="seconds")
    result.pending = [m.received_at for m in messages]  # each leaves once it's stored
    if not messages:
        return
    jobs = Jobs(conn)
    unusable: str | None = None
    for i in range(0, len(messages), classify.PER_CALL):
        chunk = messages[i : i + classify.PER_CALL]
        try:
            answers = classify.sort(runner, chunk)
        except ClaudeUnavailable:
            raise
        except TailorError as exc:
            log.warning("couldn't sort %d emails together (%s); sorting them one at a time", len(chunk), exc)
            answers = {}
            for m in chunk:
                try:
                    answers |= classify.sort(runner, [m])
                except ClaudeUnavailable:
                    raise
                except TailorError as one:
                    unusable = claude_level(str(one)) or "Claude's answer for them wasn't usable"
                    if _gave_up(conn, m, str(one)):
                        answers[m.id] = {"kind": "other", "company": None, "role": None, "summary": ""}
        _store_batch(conn, result, jobs, [m for m in chunk if m.id in answers], answers, notifier, now())
    if result.pending:
        result.state, result.failed_part = "failed", "claude"
        result.error = f"some emails couldn't be sorted ({unusable or "Claude's answer for them wasn't usable"}); they're tried again on the next check"


def _gave_up(conn: sqlite3.Connection, m: gmail.Message, error: str) -> bool:
    """Count a failed try for `m`; True once it has failed UNSORTED_TRIES times (store it as other)."""
    with conn:
        conn.execute(
            "INSERT INTO email_unsorted (gmail_id, attempts, last_error, updated_at) VALUES (?, 1, ?, ?) "
            "ON CONFLICT(gmail_id) DO UPDATE SET attempts = attempts + 1, last_error = excluded.last_error, updated_at = excluded.updated_at",
            (m.id, error[:300], utc_now()),
        )
        attempts = conn.execute("SELECT attempts FROM email_unsorted WHERE gmail_id = ?", (m.id,)).fetchone()[0]
    if attempts >= UNSORTED_TRIES:
        log.warning("gave up sorting email %s (%r, %s) after %d tries: stored as other", m.id, m.subject, m.received_at[:10], attempts)
        return True
    return False


def _store_batch(
    conn: sqlite3.Connection, result: Result, jobs: Jobs, chunk: list[gmail.Message], answers: dict, notifier: Callable[[str, str], bool], at: datetime
) -> None:
    if not chunk:
        return
    to_notify: list[tuple[int, str, str]] = []
    with conn:
        for m in chunk:
            to_notify += _store(conn, result, jobs, m, answers[m.id], at)
            conn.execute("DELETE FROM email_unsorted WHERE gmail_id = ?", (m.id,))
    for m in chunk:
        result.pending.remove(m.received_at)
    result.sorted += len(chunk)
    _notify(conn, result, to_notify, notifier, at)


def _store(conn: sqlite3.Connection, result: Result, jobs: Jobs, m: gmail.Message, s: dict, at: datetime) -> list[tuple[int, str, str]]:
    stamp = at.isoformat(timespec="seconds")
    kind = s["kind"]
    keep = kind != "other"
    job_id = jobs.match(s["company"], s["role"]) if keep else None
    cur = conn.execute(
        """INSERT INTO email_messages (gmail_id, thread_id, received_at, sender, subject, kind, company, role, summary,
                                       job_id, matched_by, outcome, check_id, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            m.id, m.thread_id, m.received_at,
            m.sender if keep else None, m.subject if keep else None, kind,
            s["company"] if keep else None, s["role"] if keep else None, s["summary"] if keep else None,
            job_id, "auto" if job_id else None,
            "none" if not keep else ("unmatched" if job_id is None else "none"),
            result.check_id, stamp, stamp,
        ),
    )  # fmt: skip
    email_id = int(cur.lastrowid)
    if not keep:
        return []
    trusted = actions.from_ats(m.sender_address)
    outcome = actions.act(conn, email_id, job_id, kind, m.received_at, stamp, trusted) if job_id else "unmatched"
    result.applied += outcome == "applied"
    result.suggested += outcome == "suggested"
    result.unmatched += outcome == "unmatched"
    if kind != "interview":
        return []
    result.interviews += 1
    recent = datetime.fromisoformat(m.received_at) >= at - NOTIFY_WITHIN
    return [(email_id, s["company"] or "a company", s["summary"])] if recent else []


def _notify(conn: sqlite3.Connection, result: Result, items: list[tuple[int, str, str]], notifier: Callable[[str, str], bool], at: datetime) -> None:
    """Notify a stored batch's interviews right away, within the check's cap of NOTIFY_MAX."""
    if not items:
        return
    room = max(0, NOTIFY_MAX - result.notified)
    for _, company, summary in items[:room]:
        notifier(f"Interview: {company}", summary)
    if len(items) > room and result.notified <= NOTIFY_MAX:
        more = len(items) - room
        notifier("More interview emails", f"{more} more. Open the job tracker's Home to see them.")
    result.notified += len(items)
    with conn:
        conn.executemany("UPDATE email_messages SET notified_at = ? WHERE id = ?", [(at.isoformat(timespec="seconds"), i) for i, _, _ in items])
