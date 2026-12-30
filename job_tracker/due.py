"""Which companies a run reads (docs/MASTER_LIST_PLAN.md, phase 2; the numbers are in limits.py).

Read in every run, when the company is likely to have a job for Kumal:
- it has an open job that passes the filters (nearby, remote or Worth moving for), or
- it had one first seen in the last LIKELY_FOR_DAYS days, or
- he saved, applied to or went further with one of its jobs, or added one himself.
It's worked out again in every run, so a company is back to daily as soon as one of its jobs passes.

The others take turns: each day the ones that have waited longest, just as many as it takes to get round all of
them in LESS_OFTEN_DAYS. So every day gets the same share, also after days the Mac was off.

On top of that share: what the last run had no time for or wasn't allowed to ask (it goes first), a company
whose last read failed (once a day), one never read, and one with a job that a changed role rule wants the
description of. A paused Workday company is tried again after TRY_PAUSED_AFTER_DAYS days, last in line (first, if that left it over).

A company that isn't picked has no row in run_sources for the run, so nothing of its counts as missed.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from . import db, filters, limits, vague_roles, wider_roles
from .care import server_of
from .collectors import workday

log = logging.getLogger(__name__)

RULES_KEY = "role_rules"
"""app_settings: which role rules (the code) the stored jobs' texts were kept by, and when they last changed."""


@dataclass
class Picked:
    companies: list[db.Company] = field(default_factory=list)
    """In the order they're read. Workday's are in their own order (server groups take turns)."""
    not_due: int = 0


@dataclass(frozen=True)
class _State:
    company: db.Company
    last_read: str
    """"" if it never was."""
    read_on: date | None
    checked_on: date | None
    failed: bool
    left_over: str | None
    paused_on: date | None


def _day(stamp: str | None) -> date | None:
    return datetime.fromisoformat(stamp).astimezone().date() if stamp else None


def pick(conn: sqlite3.Connection, sources: Collection[str], now: str) -> Picked:
    today = datetime.fromisoformat(now).astimezone().date()
    states = [s for s in _states(conn, now) if s.company.ats in sources]
    likely = likely_companies(conn, now)
    wanting = _wanting_text(conn, [s for s in states if s.company.id not in likely], now)
    first: list[_State] = []
    daily: list[_State] = []
    turn: list[_State] = []
    trial: list[_State] = []
    tried = 0
    others: dict[str, list[_State]] = {}
    for s in states:
        if s.paused_on is not None:
            if (today - s.paused_on).days >= limits.TRY_PAUSED_AFTER_DAYS and s.checked_on != today:
                # Last in line, but only once: left over, it goes first like any other, or a full line would never reach it.
                (first if s.left_over else trial).append(s)
                tried += 1
        elif s.left_over:
            first.append(s)
        elif s.company.id in likely or s.company.id in wanting or (not s.last_read and not s.failed):
            daily.append(s)
        elif s.failed:
            if s.checked_on != today:
                daily.append(s)
        else:
            others.setdefault(s.company.ats, []).append(s)
    for ats, waiting in others.items():
        days = limits.LESS_OFTEN_DAYS[ats]
        share = -(-len(waiting) // days) - sum(s.read_on == today for s in waiting)
        longest = sorted((s for s in waiting if s.read_on != today), key=lambda s: (s.last_read, s.company.id))
        turn += longest[: max(share, 0)]
    first.sort(key=lambda s: (s.left_over or "", s.company.id))
    waiting_since = sorted({s.left_over for s in first if s.left_over})
    by_id = lambda states: sorted(states, key=lambda s: s.company.id)  # noqa: E731
    boards = [s.company for s in (*first, *by_id([*daily, *turn])) if s.company.ats != "workday"]
    sites: list[db.Company] = []
    for group in (*([s for s in first if s.left_over == since] for since in waiting_since), daily, turn, trial):
        sites += server_turns([s.company for s in by_id(group) if s.company.ats == "workday"], lambda c: c.slug)
    picked = Picked(spread(sites, boards))
    picked.not_due = sum(s.paused_on is None for s in states) - len(picked.companies) + tried
    return picked


def _states(conn: sqlite3.Connection, now: str) -> list[_State]:
    rows = conn.execute(
        "SELECT id, name, ats, slug, tags, category, last_read_at, last_checked_at, last_error, left_over_at, paused_at "
        "FROM companies WHERE active = 1 ORDER BY id"
    )
    return [
        _State(
            db.Company(r["id"], r["name"], r["ats"], r["slug"], tuple(json.loads(r["tags"])), r["category"]),
            read or "",
            _day(read),
            _day(r["last_checked_at"]),
            r["last_error"] is not None,
            r["left_over_at"],
            _day(r["paused_at"]),
        )
        for r in rows
        # A date still to come (the Mac's clock was wrong once) would keep it waiting until then.
        for read in [r["last_read_at"] if r["last_read_at"] and r["last_read_at"] <= now else None]
    ]


def likely_companies(conn: sqlite3.Connection, now: str) -> set[int]:
    since = (datetime.fromisoformat(now) - timedelta(days=limits.LIKELY_FOR_DAYS)).isoformat(timespec="seconds")
    rows = conn.execute(
        "SELECT company_id FROM jobs WHERE company_id IS NOT NULL AND source != 'indeed' AND role_family IS NOT NULL "
        "AND excluded_reason IS NULL AND (listing_closed_at IS NULL OR first_seen_at >= ?) "
        "UNION SELECT j.company_id FROM status_history h JOIN jobs j ON j.id = h.job_id "
        "WHERE h.status IN ('saved', 'applied', 'interviewing', 'offer') AND j.company_id IS NOT NULL "
        "UNION SELECT j.company_id FROM added_jobs a JOIN jobs j ON j.id = a.job_id WHERE j.company_id IS NOT NULL",
        (since,),
    )
    return {r[0] for r in rows}


# ---------------- A changed role rule ----------------


def _rules_now() -> str:
    """A fingerprint of the code that says which titles are tech."""
    digest = hashlib.sha256()
    for module in (filters, wider_roles, vague_roles):
        digest.update(Path(module.__file__ or "").read_bytes())
    return digest.hexdigest()[:16]


def rules_changed_at(conn: sqlite3.Connection, now: str) -> str | None:
    """When the role rules last changed, or None if they haven't since this was first noted. Notes a change."""
    row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (RULES_KEY,)).fetchone()
    try:
        noted = json.loads(row[0]) if row else None
        known, changed_at = (noted["rules"], noted["changed_at"]) if noted else (None, None)
    except (ValueError, KeyError, TypeError):
        known = changed_at = None
    if (rules := _rules_now()) != known:
        changed_at = now if known else None
        with conn:
            conn.execute(
                "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (RULES_KEY, json.dumps({"rules": rules, "changed_at": changed_at}), now),
            )
    return changed_at


def _wanting_text(conn: sqlite3.Connection, states: Iterable[_State], now: str) -> set[int]:
    """Companies not read since the role rules changed, with an open job stored by title only that the new rules
    want: the next read fills in its description (db._title_only)."""
    changed_at = rules_changed_at(conn, now)
    if changed_at is None:
        return set()
    found = set()
    for s in states:
        if s.last_read >= changed_at:
            continue
        titles = conn.execute(
            "SELECT DISTINCT title FROM jobs WHERE company_id = ? AND source != 'indeed' AND description = '' AND listing_closed_at IS NULL",
            (s.company.id,),
        )
        wants = workday.worth_opening if s.company.ats == "workday" else filters.may_be_tech
        if any(wants(t[0]) for t in titles):
            found.add(s.company.id)
    return found


# ---------------- The order ----------------


def server_turns[T](companies: Iterable[T], slug: Callable[[T], str]) -> list[T]:
    """Workday companies with their servers taking turns ("wd1", "wd5"), so no server gets one after another."""
    servers: dict[str, list[T]] = {}
    for c in companies:
        servers.setdefault(server_of(slug(c)), []).append(c)
    turns: list[T] = []
    count = sum(map(len, servers.values()))
    share = {name: len(left) for name, left in servers.items()}
    credit = dict.fromkeys(servers, 0)
    for _ in range(count):  # the server furthest behind its share goes next, so a big one doesn't bunch up
        for name in servers:
            credit[name] += share[name]
        name = max((n for n in servers if servers[n]), key=lambda n: credit[n])
        credit[name] -= count
        turns.append(servers[name].pop(0))
    return turns


def spread[T](turns: list[T], others: list[T]) -> list[T]:
    """`turns` spread evenly among `others`, each in its own order. It matters when everything is read one at
    a time; side by side, Workday has a line of its own."""
    out: list[T] = []
    for i, c in enumerate(turns):
        out += others[len(others) * i // len(turns) : len(others) * (i + 1) // len(turns)]
        out.append(c)
    return out if turns else others
