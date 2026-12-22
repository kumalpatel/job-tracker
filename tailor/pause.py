"""The pause after Claude's usage limit stops a tailor run.

Starting another run before the limit resets would only hit it again, so a run that hits it (a queue
run, or one job tailored by hand) records until when to wait: the reset time in Claude's message,
or an hour from now when that can't be read. While the pause is on, a save still queues its job but
its worker does nothing, and the 7:00 catch-up queues its jobs and leaves them. Tailoring by hand
(a job page's button, "Tailor my To apply list now", --job) still runs; one that works lifts the pause.

Stored in `app_settings`, key `tailor_pause`: {"until": "<UTC ISO time>", "known": bool}. A pause
whose time has passed stays there until a queue run starts: it's how the dashboard knows the queue
is waiting to be started again (web/lib/tailor-batch.ts reads and clears it the same way).
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from zoneinfo import ZoneInfo

from job_tracker.targeting import decode, raw

SETTINGS_KEY = "tailor_pause"
FALLBACK = timedelta(hours=1)
LONGEST = timedelta(days=8)
"""The weekly limit resets within 7 days; anything further off was misread."""

_EPOCH_RE = re.compile(r"\|\s*(\d{10}|\d{13})\b")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_RESETS_RE = re.compile(
    r"\bresets?\s+(?:at\s+|on\s+)?"
    r"(?:(?P<month>" + "|".join(_MONTHS) + r")[a-z]*\.?\s+(?P<day>\d{1,2})(?:,?\s+(?P<year>\d{4})\b)?(?:,?\s+at\s+|,?\s+))?"
    r"(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<half>[ap])\.?m\b\.?"
    r"(?:\s*\((?P<zone>[A-Za-z0-9_+\-/]+)\))?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Pause:
    until: datetime
    known: bool
    """The limit's own reset time, not the one-hour guess."""


def reset_time(message: str, now: datetime, local: tzinfo | None = None) -> datetime | None:
    """When the limit resets, from Claude's message ("…limit reached|1766300000", "resets 3pm
    (America/Phoenix)", "resets Dec 24 at 3:30pm"), in UTC. None if it doesn't say, or says a time
    that's past or too far off to be right. A time with no zone is this computer's (`local`)."""
    if m := _EPOCH_RE.search(message):
        seconds = int(m[1]) / (1000 if len(m[1]) == 13 else 1)
        return _sane(datetime.fromtimestamp(seconds, UTC), now)
    m = _RESETS_RE.search(message)
    if not m:
        return None
    zone = local
    try:
        if m["zone"]:
            zone = ZoneInfo(m["zone"])
        hour, minute = int(m["hour"]), int(m["minute"] or 0)
        if not 1 <= hour <= 12:
            return None
        here = now.astimezone(zone)
        naive = here.replace(tzinfo=None, hour=hour % 12 + (12 if m["half"].lower() == "p" else 0), minute=minute, second=0, microsecond=0)

        def moment(d: datetime) -> datetime:  # with that day's own offset (daylight saving)
            return (d.replace(tzinfo=zone) if zone else d.astimezone()).astimezone(UTC)

        if m["month"]:
            month, day = _MONTHS.index(m["month"].lower()) + 1, int(m["day"])
            found = moment(naive.replace(year=int(m["year"] or naive.year), month=month, day=day))
            if not m["year"] and found < now - LONGEST:  # "Jan 2" read on Dec 30
                found = moment(naive.replace(year=naive.year + 1, month=month, day=day))
        else:
            found = moment(naive)
            # "resets 3pm" read at 3:01 PM is a limit that just reset, not tomorrow's.
            if found <= now - FALLBACK:
                found = moment(naive + timedelta(days=1))
    except (ValueError, KeyError, OSError):  # Feb 30, an unknown zone
        return None
    return _sane(found, now)


def _sane(found: datetime, now: datetime) -> datetime | None:
    return found if now < found <= now + LONGEST else None


def begin(conn: sqlite3.Connection, message: str, now: datetime) -> Pause:
    """The limit was hit: record until when to wait. A reset time already known isn't swapped for a guess."""
    reset = reset_time(message, now)
    if reset is None and (known := active(conn, now)) and known.known:
        return known
    pause = Pause(reset or now + FALLBACK, reset is not None)
    _store(conn, pause, now)
    return pause


def read(conn: sqlite3.Connection) -> Pause | None:
    """What's recorded, passed or not. None when nothing is, or it can't be read."""
    value = decode(raw(conn, SETTINGS_KEY), SETTINGS_KEY)
    if not isinstance(value, dict):
        return None
    try:
        until = datetime.fromisoformat(value["until"])
    except (KeyError, TypeError, ValueError):
        return None
    return Pause(until, value.get("known") is True) if until.tzinfo else None


def active(conn: sqlite3.Connection, now: datetime) -> Pause | None:
    """The pause, while its time hasn't come."""
    pause = read(conn)
    return pause if pause and now < pause.until <= now + LONGEST else None


def lift(conn: sqlite3.Connection, now: datetime) -> None:
    """A job tailored by hand worked, so the limit is no longer in the way: the pause ends now. It
    stays recorded as passed, so the dashboard starts the waiting queue."""
    if pause := active(conn, now):
        _store(conn, Pause(now, pause.known), now)


def clear(conn: sqlite3.Connection) -> None:
    """The queue is being worked: nothing is left to start again."""
    with conn:
        conn.execute("DELETE FROM app_settings WHERE key = ?", (SETTINGS_KEY,))


def describe(pause: Pause) -> str:
    """For the terminal and the logs: "until 3:00 PM"."""
    at = pause.until.astimezone()
    day = "" if at.date() == datetime.now().astimezone().date() else f"{at:%b} {at.day} at "
    return f"until {day}{at.hour % 12 or 12}:{at:%M %p}" + ("" if pause.known else " (it didn't say when it resets)")


def _store(conn: sqlite3.Connection, pause: Pause, now: datetime) -> None:
    value = json.dumps({"until": pause.until.astimezone(UTC).isoformat(timespec="seconds"), "known": pause.known})
    with conn:
        conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (SETTINGS_KEY, value, now.isoformat(timespec="seconds")),
        )
