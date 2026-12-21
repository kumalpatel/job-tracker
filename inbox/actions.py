"""What an email does to its job (SPEC.md, Email watcher). Shared by the check and by the dashboard
picking a job for an unmatched email (web/lib/email-actions.ts follows the same rules).

- confirmation: a job in New or To apply moves to Applied (dated by the email, undoable from the
  job page and Home), when the email came from an applicant tracking system's domain. From any other
  sender (anyone can write "Thanks for applying", and a From line can be forged) it's a suggestion.
  One that's skipped or closed gets a suggestion instead; one already applied or further, nothing.
- interview / offer: a suggestion (Move to Interviewing? / Move to Offer?) unless the job is there
  or further already. Never a change by itself.
- rejection: a suggestion (Move to Closed?) unless it's closed or skipped already.
- A repost of a job you acted on can only be skipped (never apply twice): nothing.
- One waiting suggestion per job and kind: a second email in the same thread adds nothing.
"""

from __future__ import annotations

import json
import sqlite3
import uuid

from .gmail import ATS_DOMAINS

TARGET = {"confirmation": "applied", "interview": "interviewing", "offer": "offer", "rejection": "closed"}
RANK = {"new": 0, "saved": 1, "applied": 2, "interviewing": 3, "offer": 4}


def locked_repost(conn: sqlite3.Connection, job_id: int) -> bool:
    """The dashboard's rule (web/lib/actions.ts lockedRepost): a new repost of a job you applied to
    or still have saved."""
    row = conn.execute(
        """SELECT t.status AS target,
                  EXISTS (SELECT 1 FROM status_history h WHERE h.job_id = t.id AND h.status IN ('applied', 'interviewing', 'offer')) AS applied
           FROM jobs j JOIN jobs t ON t.id = j.repost_of WHERE j.id = ? AND j.status = 'new'""",
        (job_id,),
    ).fetchone()
    return bool(row) and row["target"] != "new" and (bool(row["applied"]) or row["target"] == "saved")


def decide(kind: str, status: str, locked: bool, trusted: bool = True) -> str:
    """'applied' (move it now), 'suggested' or 'none'. `trusted`: the sender is an ATS (see module doc)."""
    if kind not in TARGET or locked:
        return "none"
    if kind == "rejection":
        return "none" if status in ("closed", "skipped") else "suggested"
    target = TARGET[kind]
    if status in RANK and RANK[status] >= RANK[target]:
        return "none"
    if kind == "confirmation" and status in ("new", "saved") and trusted:
        return "applied"
    return "suggested"


def bump(conn: sqlite3.Connection, now: str) -> None:
    """The dashboard's write counter (web/lib/db.ts bumpWriteCounter), so its cached reads refresh."""
    conn.execute(
        "INSERT INTO app_settings (key, value, updated_at) VALUES ('write_counter', '1', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = CAST(CAST(value AS INTEGER) + 1 AS TEXT), updated_at = excluded.updated_at",
        (now,),
    )


def from_ats(address: str) -> bool:
    """The sender's domain is an ATS's (or a subdomain of one: hire.lever.co, acme.myworkday.com)."""
    domain = address.rpartition("@")[2].lower()
    return any(domain == d or domain.endswith("." + d) for d in ATS_DOMAINS)


def act(conn: sqlite3.Connection, email_id: int, job_id: int, kind: str, received_at: str, now: str, trusted: bool = True) -> str:
    """Apply an email to its job, inside the caller's transaction. Returns the outcome it stored."""
    row = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if row is None:
        conn.execute("UPDATE email_messages SET job_id = NULL, outcome = 'unmatched', updated_at = ? WHERE id = ?", (now, email_id))
        return "unmatched"
    outcome = decide(kind, row["status"], locked_repost(conn, job_id), trusted)
    if outcome == "suggested":
        waiting = conn.execute(
            "SELECT 1 FROM email_messages WHERE job_id = ? AND kind = ? AND outcome = 'suggested' AND id != ?",
            (job_id, kind, email_id),
        ).fetchone()
        if waiting:
            outcome = "none"
    action_id = opened = None
    if outcome == "applied":
        action_id = str(uuid.uuid4())
        # Dated by the email, but never before the job's latest history row, so the history still
        # ends with Applied (Undo and the timeline read it in order).
        last = conn.execute("SELECT MAX(changed_at) AS t FROM status_history WHERE job_id = ?", (job_id,)).fetchone()["t"]
        when = max(received_at, last) if last else received_at
        conn.execute("UPDATE jobs SET status = 'applied', status_changed_at = ? WHERE id = ?", (when, job_id))
        conn.execute(
            "INSERT INTO status_history (job_id, status, changed_at, note, action_id) VALUES (?, 'applied', ?, 'From an email', ?)",
            (job_id, when, action_id),
        )
        o = conn.execute("SELECT opened_on, answer FROM posting_opens WHERE job_id = ?", (job_id,)).fetchone()
        opened = json.dumps({"opened_on": o["opened_on"], "answer": o["answer"]}) if o else None
        conn.execute("DELETE FROM posting_opens WHERE job_id = ?", (job_id,))
    conn.execute(
        "UPDATE email_messages SET job_id = ?, outcome = ?, action_id = ?, opened = ?, updated_at = ? WHERE id = ?",
        (job_id, outcome, action_id, opened, now, email_id),
    )
    return outcome
