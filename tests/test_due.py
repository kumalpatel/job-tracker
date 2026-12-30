"""Which companies a run reads (job_tracker/due.py): the plan's rules, and 30 days of them."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest

from job_tracker import db, due, limits
from job_tracker.feed import ALL_SOURCES, run_feed
from job_tracker.fetch import Blocked, FetchError
from job_tracker.models import NormalizedJob

START = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)


def at(day: float) -> str:
    return (START + timedelta(days=day)).isoformat(timespec="seconds")


def a_job(slug: str, title: str = "Forklift Operator", ats: str = "lever", n: int = 0, **more) -> NormalizedJob:
    return NormalizedJob(**{"source": ats, "ats": ats, "external_id": f"{slug}/{n}", "company": slug, "title": title, "locations": ("Phoenix, AZ",),
                            "description": "x" if title != "Forklift Operator" else "", "url": "https://example.com/j", **more})  # fmt: skip


class World:
    """What each company's board says. Counts who was read on which day."""

    def __init__(self, conn, sizes: dict[str, int]):
        self.conn, self.jobs, self.errors, self.read = conn, {}, {}, []
        rows = [{"name": f"{ats}{i}", "ats": ats, "slug": f"{ats}{i}" + (f".wd{i % 2 + 1}/x" if ats == "workday" else ""), "tags": []} for ats, n in sizes.items() for i in range(n)]
        db.sync_seed_companies(conn, rows)

    def collect(self, ats, slug, fetcher, name=None, **_):
        self.read.append(slug)
        if slug in self.errors:
            raise self.errors[slug]
        return self.jobs.get(slug, [a_job(slug, ats=ats)])

    def run(self, day: float) -> list[str]:
        self.read = []
        run_feed(self.conn, object(), collect_fn=self.collect, now=lambda: at(day))
        return self.read


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "d.db")
    yield c
    c.close()


def settle(world: World) -> int:
    """Everything read once (day 0), then until the turns are spread out. Returns the next day."""
    for day in range(8):
        world.run(day)
    return 8


def test_thirty_days_are_even_and_nobody_waits_too_long(conn):
    w = World(conn, {"greenhouse": 20, "lever": 7, "workday": 16})
    w.jobs["greenhouse3"] = [a_job("greenhouse3", "Software Engineer", "greenhouse")]
    first = settle(w)
    last: dict[str, int] = {}
    for day in range(first, first + 30):
        read = w.run(day)
        assert len(read) == len(set(read)) and "greenhouse3" in read
        per = Counter(s.rstrip("0123456789").partition(".")[0].rstrip("0123456789") for s in read)
        assert per["greenhouse"] in (7, 8) and per["lever"] == 3 and per["workday"] == 3  # 1 daily + 19/3, 7/3, 16/7
        for slug in read:
            last[slug] = day
        if day >= first + 7:
            for ats, slug in conn.execute("SELECT ats, slug FROM companies"):
                assert day - last[slug] <= limits.LESS_OFTEN_DAYS[ats]


def test_after_a_week_off_no_day_gets_a_big_batch(conn):
    w = World(conn, {"lever": 9})
    day = settle(w)
    assert [len(w.run(day + 10 + d)) for d in range(3)] == [3, 3, 3]


def test_a_refresh_the_same_day_adds_nobody(conn):
    w = World(conn, {"lever": 9, "workday": 7})
    w.jobs["lever1"] = [a_job("lever1", "Software Engineer")]
    day = settle(w)
    assert len(w.run(day)) == 1 + 3 + 1
    assert w.run(day + 0.1) == ["lever1"]


def test_back_to_daily_as_soon_as_a_job_passes_and_for_60_days(conn):
    w = World(conn, {"lever": 6})
    day = settle(w)
    w.jobs["lever4"] = [a_job("lever4", "Software Engineer", n=1)]
    while "lever4" not in w.run(day):
        day += 1
    assert "lever4" in w.run(day + 1) and "lever4" in w.run(day + 2)
    w.jobs["lever4"] = []  # it closes after 3 missed reads, but was seen lately
    days = [d for d in range(day + 3, day + 70) if "lever4" in w.run(d)]
    assert days[: 60 - 3] == list(range(day + 3, day + 60)) and len(days) < 67


@pytest.mark.parametrize("how", ["saved", "applied", "interviewing", "offer", "added"])
def test_one_kumal_did_something_with_is_daily(conn, how):
    w = World(conn, {"lever": 6})
    day = settle(w)
    job = conn.execute("SELECT id FROM jobs WHERE external_id = 'lever2/0'").fetchone()[0]
    with conn:
        if how == "added":
            conn.execute("INSERT INTO added_jobs (job_id, link, how, added_at) VALUES (?, 'x', 'lever', ?)", (job, at(0)))
        else:
            conn.execute("INSERT INTO status_history (job_id, status, changed_at) VALUES (?, ?, ?)", (job, how, at(0)))
    assert all("lever2" in w.run(day + d) for d in range(4))


def test_a_failed_read_is_tried_the_next_day_once_a_day(conn):
    w = World(conn, {"lever": 6})
    day = settle(w)
    slug = w.run(day)[0]
    w.errors[slug] = FetchError("HTTP 500", url="u", status=500)
    while slug not in w.run(day := day + 1):
        pass
    assert slug not in w.run(day + 0.1)
    assert slug in w.run(day + 1) and len(w.read) == 3  # on top of the day's share (2)


def test_closing_takes_three_reads_not_three_days(conn):
    w = World(conn, {"lever": 6})
    day = settle(w)
    w.jobs["lever0"] = []
    reads = 0
    closed = "SELECT listing_closed_at IS NOT NULL FROM jobs WHERE external_id = 'lever0/0'"
    for d in range(day, day + 12):
        reads += "lever0" in w.run(d)
        assert bool(conn.execute(closed).fetchone()[0]) == (reads >= 3)
    assert reads >= 3


def test_a_paused_company_gets_one_try_after_seven_days(conn):
    w = World(conn, {"workday": 3})
    slug, block = "workday0.wd1/x", Blocked("the site showed a security check (HTTP 429)", url="u", status=429)
    w.jobs[slug] = [a_job(slug, "Software Engineer", "workday")]
    w.run(0)
    w.errors[slug] = block
    for day in (1, 2, 3):
        assert slug in w.run(day)
    row = lambda: conn.execute("SELECT paused_at, blocked_runs FROM companies WHERE slug = ?", (slug,)).fetchone()  # noqa: E731
    assert tuple(row()) == (at(3), 3)
    assert not any(slug in w.run(d) for d in range(4, 10))
    assert w.run(10)[-1] == slug and row()["paused_at"] == at(10)  # one block, paused again
    assert slug not in w.run(11)
    w.errors[slug] = FetchError("HTTP 500", url="u", status=500)
    assert slug in w.run(17) and row()["paused_at"] == at(10) and slug not in w.run(17.1)
    del w.errors[slug]
    assert slug in w.run(18) and tuple(row()) == (None, 0)
    assert slug in w.run(19)


def test_a_changed_role_rule_reads_who_has_a_title_it_wants(conn, monkeypatch):
    w = World(conn, {"lever": 9, "workday": 2})
    w.jobs["lever5"] = [a_job("lever5", "Widget Whisperer")]
    monkeypatch.setattr(w, "jobs", {**w.jobs, "lever5": [a_job("lever5", "Widget Whisperer", description="")]})
    day = settle(w)
    while "lever5" not in w.run(day):
        day += 1
    assert "lever5" not in w.run(day + 1)
    real = due.filters.may_be_tech
    monkeypatch.setattr(due.filters, "may_be_tech", lambda t: t == "Widget Whisperer" or real(t))
    monkeypatch.setattr(due, "_rules_now", lambda: "changed")
    assert "lever5" in w.run(day + 1.1)
    assert "lever5" not in w.run(day + 1.2)  # read since: once is enough
    monkeypatch.setattr(due, "_rules_now", lambda: "changed again")
    monkeypatch.setattr(due.filters, "may_be_tech", real)
    assert "lever5" not in w.run(day + 1.3)


def test_unreadable_note_about_the_rules_is_made_again(conn):
    due.rules_changed_at(conn, at(0))
    with conn:
        conn.execute("UPDATE app_settings SET value = '[1]' WHERE key = ?", (due.RULES_KEY,))
    assert due.rules_changed_at(conn, at(1)) is None and due.rules_changed_at(conn, at(2)) is None


def test_only_the_sources_asked_for(conn):
    World(conn, {"lever": 2, "ashby": 2})
    assert {c.ats for c in due.pick(conn, ["ashby"], at(0)).companies} == {"ashby"}
    assert len(due.pick(conn, ALL_SOURCES, at(0)).companies) == 4


def test_leftovers_go_first_with_their_servers_taking_turns(conn):
    World(conn, {"workday": 6})
    with conn:
        conn.execute("UPDATE companies SET left_over_at = ? WHERE id != 6", (at(1),))
        conn.execute("UPDATE companies SET left_over_at = ? WHERE id = 5", (at(0),))
    order = [c.id for c in due.pick(conn, ["workday"], at(2)).companies]
    assert order[0] == 5 and order[-1] == 6
    servers = [i % 2 for i in order[1:5]]
    assert servers in ([0, 1, 0, 1], [1, 0, 1, 0])


def test_a_company_read_weekly_opens_each_posting_again_within_two_weeks(conn):
    w = World(conn, {"workday": 7})
    opened: dict[int, list[int]] = {}
    slug = "workday0.wd1/x"
    company = conn.execute("SELECT id FROM companies WHERE slug = ?", (slug,)).fetchone()[0]
    for day in range(80):
        if slug in w.run(day):
            before = conn.execute("SELECT MAX(id) FROM run_sources WHERE company_id = ?", (company,)).fetchone()[0]
            with conn:  # as it was when this run asked
                row = conn.execute("SELECT * FROM run_sources WHERE id = ?", (before,)).fetchone()
                conn.execute("UPDATE run_sources SET company_id = NULL WHERE id = ?", (before,))
            real, db.reopen_turn = db.reopen_turn, lambda x: int(x)
            try:
                with conn:
                    conn.executemany("INSERT OR IGNORE INTO jobs (source, external_id, company, title, company_id, description, first_seen_at, last_seen_at, status_changed_at) VALUES ('workday', ?, 'A', 'T', ?, 'x', 't', 't', 't')", [(str(t), company) for t in range(14)])
                stored = db.stored_postings(conn, company, today=datetime.fromisoformat(at(day)).astimezone().date())
            finally:
                db.reopen_turn = real
            with conn:
                conn.execute("DELETE FROM jobs WHERE external_id IN (" + ",".join(f"'{t}'" for t in range(14)) + ")")
                conn.execute("UPDATE run_sources SET company_id = ? WHERE id = ?", (company, row["id"]))
            for key, posting in stored.items():
                if posting.due:
                    opened.setdefault(int(key), []).append(day)
    assert len(opened) == 14
    for days in opened.values():
        assert max(b - a for a, b in zip(days, days[1:])) <= 14 + 7
        assert (days[-1] - days[0]) / (len(days) - 1) <= 15


def test_a_paused_company_in_a_line_that_is_always_full_still_gets_its_try(conn):
    World(conn, {"workday": 4})
    with conn:
        conn.execute("UPDATE companies SET paused_at = ? WHERE id = 1", (at(0),))
    assert due.pick(conn, ["workday"], at(7)).companies[-1].id == 1
    with conn:
        conn.execute("UPDATE companies SET left_over_at = ? WHERE id = 1", (at(7),))
    assert due.pick(conn, ["workday"], at(8)).companies[0].id == 1


def test_a_run_past_midnight_counts_for_the_day_it_began(conn):
    w = World(conn, {"lever": 9})
    settle(w)
    conn.execute("UPDATE companies SET last_read_at = ?", (at(8),))
    stamps = iter([at(9), *[at(9.9)] * 200])
    run_feed(conn, object(), collect_fn=w.collect, now=lambda: next(stamps))
    assert {r[0] for r in conn.execute("SELECT last_read_at FROM companies")} == {at(8), at(9)}


def test_a_clock_that_was_a_year_ahead_once_doesnt_keep_a_company_waiting(conn):
    World(conn, {"lever": 3})
    with conn:
        conn.execute("UPDATE companies SET last_read_at = ?", (at(400),))
    assert len(due.pick(conn, ["lever"], at(1)).companies) == 3
