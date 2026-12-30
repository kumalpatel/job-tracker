"""Workday care: which Workday servers may be asked now, and when Workday is over for the day.

Many companies' career sites share a server ("wd1", "wd5"), and when one of them blocks us, the others there
often do too. So (docs/MASTER_LIST_PLAN.md, Workday care; the numbers are in limits.py):

- After a block, its server group rests, for as long as its Retry-After says if that's longer.
- A second block that day ends the group for the day, and a third blocked company ends Workday for the day.
- A Retry-After is remembered (companies.ask_after), so it holds in later runs too. So is a block on a job
  Kumal added himself (remember).

A company that isn't asked for one of these reasons wasn't blocked: nothing about it is counted or closed.
Nothing here ever tries to get past a block.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import limits
from .fetch import BLOCK_WORDS

log = logging.getLogger(__name__)


def server_of(slug: str) -> str:
    """"intel.wd1/External" → "wd1"."""
    return slug.partition("/")[0].rpartition(".")[2]


def tenant_of(slug: str) -> str:
    """"Intel.wd1/External" → "intel": the company, whichever of its career sites or servers."""
    return slug.partition(".")[0].lower()


@dataclass(frozen=True)
class Block:
    company_id: int | str
    run_id: int
    server: str
    at: datetime


def blocks_on_day_of(conn: sqlite3.Connection, now: datetime) -> list[Block]:
    """The Workday blocks of `now`'s calendar day on this Mac, from the run history."""
    rows = conn.execute(
        "SELECT rs.company_id, rs.run_id, rs.started_at, rs.duration_ms, rs.error, c.slug FROM run_sources rs "
        "JOIN companies c ON c.id = rs.company_id WHERE rs.source = 'workday' AND rs.ok = 0 AND rs.started_at >= ? ORDER BY rs.id",
        ((now - timedelta(days=2)).isoformat(timespec="seconds"),),
    )
    found = []
    for company_id, run_id, started_at, duration_ms, error, slug in rows:
        at = datetime.fromisoformat(started_at) + timedelta(milliseconds=duration_ms)
        if (error or "").startswith(BLOCK_WORDS) and at.astimezone().date() == now.astimezone().date():
            found.append(Block(company_id, run_id, server_of(slug), at))
    return found


def ask_after(now: datetime, seconds: float) -> datetime:
    """When a site that sent this Retry-After may be asked again."""
    return now + min(timedelta(days=limits.LONGEST_REST_DAYS), timedelta(seconds=min(seconds, 10**9)))


ADDED_KEY = "workday_added_blocks"
"""app_settings: blocks met while checking the jobs Kumal added, which no run's history holds."""


def _added_blocks(conn: sqlite3.Connection, now: datetime) -> list[tuple[Block, datetime]]:
    """Those that still count (today's, or still resting), each with when its server group may be asked again."""
    row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (ADDED_KEY,)).fetchone()
    try:
        found = [(Block(b["company"], 0, b["server"], datetime.fromisoformat(b["at"])), datetime.fromisoformat(b["until"])) for b in json.loads(row[0])] if row else []
    except (ValueError, KeyError, TypeError):
        return []
    return [(b, until) for b, until in found if until > now or b.at.astimezone().date() == now.astimezone().date()]


def company_of(conn: sqlite3.Connection, board: str) -> int | str:
    """Which company a career site belongs to: its number here, or its name there when it isn't on the list."""
    rows = conn.execute("SELECT id, slug FROM companies WHERE ats = 'workday' ORDER BY id")
    return next((r[0] for r in rows if tenant_of(r[1]) == tenant_of(board)), tenant_of(board))


def remember(conn: sqlite3.Connection, board: str, now: datetime, retry_after: float | None) -> None:
    """A block met outside a run's own reading (a job you added) counts in later runs like any other: its server
    group rests, and it's one of the blocks that end the group or Workday for the day."""
    until = ask_after(now, max(retry_after or 0.0, limits.WORKDAY_REST_S))
    kept = [*_added_blocks(conn, now), (Block(company_of(conn, board), 0, server_of(board), now), until)]
    value = json.dumps([{"company": b.company_id, "server": b.server, "at": b.at.isoformat(), "until": t.isoformat()} for b, t in kept])
    with conn:
        conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (ADDED_KEY, value, now.isoformat(timespec="seconds")),
        )


class WorkdayCare:
    """Used by one line only, so nothing here is locked. Times are the run's own clock, in seconds."""

    def __init__(self, clock: Callable[[], float], blocks: Iterable[Block] = (), rests: Iterable[tuple[str, datetime]] = (), now: datetime | None = None):
        self._clock = clock
        self._blocked: set[int | str] = set()
        self._blocks: Counter[str] = Counter()
        self._rest_until: dict[str, float] = {}
        for b in blocks:
            assert now is not None
            self._count(b.company_id, b.server)
            self._rest(b.server, limits.WORKDAY_REST_S - (now - b.at).total_seconds())
        for server, until in rests:
            assert now is not None
            self._rest(server, (until - now).total_seconds())

    @classmethod
    def from_history(cls, conn: sqlite3.Connection, now: datetime, clock: Callable[[], float] = lambda: 0.0) -> WorkdayCare:
        """As today's earlier runs left it."""
        rests = conn.execute("SELECT slug, ask_after FROM companies WHERE ats = 'workday' AND active = 1 AND ask_after IS NOT NULL")
        added = _added_blocks(conn, now)
        today = [b for b, _ in added if b.at.astimezone().date() == now.astimezone().date()]
        resting = [(server_of(s), datetime.fromisoformat(t)) for s, t in rests] + [(b.server, until) for b, until in added]
        return cls(clock, [*blocks_on_day_of(conn, now), *today], resting, now)

    def _count(self, company_id: int | str, server: str) -> None:
        self._blocked.add(company_id)
        self._blocks[server] += 1

    def _rest(self, server: str, seconds: float) -> None:
        if seconds > 0:
            self._rest_until[server] = max(self._rest_until.get(server, 0.0), self._clock() + seconds)

    @property
    def over(self) -> bool:
        return len(self._blocked) >= limits.WORKDAY_BLOCKED_COMPANIES

    def free_at(self, server: str) -> float | None:
        """When this server group may be asked (now or earlier: go ahead), or None: not today."""
        if self.over or self._blocks[server] >= limits.WORKDAY_GROUP_BLOCKS:
            return None
        return self._rest_until.get(server, 0.0)

    def asked(self, company_id: int | str, server: str, *, blocked: bool, retry_after: float | None) -> None:
        """How asking this company went."""
        if not blocked and retry_after is None:
            return
        rest = min(retry_after or 0.0, limits.LONGEST_REST_DAYS * 86400.0)
        if blocked:
            self._count(company_id, server)
            rest = max(rest, limits.WORKDAY_REST_S)
        self._rest(server, rest)
        if self.over:
            log.warning("workday: %d companies blocked us, so Workday is over for today", len(self._blocked))
        elif self.free_at(server) is None:
            log.warning("workday: a second block on %s, so its companies aren't asked again today", server)
        else:
            log.warning("workday: %s rests for %.0f minutes", server, rest / 60)
