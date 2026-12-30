"""Asking Workday less: stored postings aren't opened again, companies take turns, one gap for all of them."""

from __future__ import annotations

import logging
import sqlite3
from collections import Counter
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest

from job_tracker import db
from job_tracker.collectors import workday
from job_tracker.feed import run_feed, spread_workday

from .workday_site import SECURITY_CHECK, Site, page_of, posting

SLUG = "acme.wd1/External"
START = datetime(2026, 12, 1, 14, tzinfo=UTC)
TITLES = ("Software Engineer", "Data Engineer", "DevOps Engineer", "IT Support Specialist", "Test Engineer", "Forklift Operator")


def site_of(count: int, **more) -> Site:
    rows = [posting(n, f"{TITLES[n % len(TITLES)]}, Team {n}") for n in range(count)]
    details = {r["externalPath"]: page_of({"title": r["title"], "jobDescription": f"<p>Build services in Go and Python. Number {n}.</p>"})
               for n, r in enumerate(rows)}  # fmt: skip
    return Site(rows=rows, details=details, **more)


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "w.db")
    db.sync_seed_companies(c, [{"name": "Acme", "ats": "workday", "slug": SLUG, "tags": []}])
    yield c
    c.close()


def run(conn, site: Site, day: int = 0):
    """A 7:00 run `day` days after the first. The site's own record of requests starts again."""
    site.requests.clear()
    return run_feed(conn, site.fetcher(), sources=("workday",), now=lambda: (START + timedelta(days=day)).isoformat(timespec="seconds"))


def stored(conn) -> dict[str, dict]:
    return {r["external_id"]: dict(r) for r in conn.execute("SELECT * FROM jobs ORDER BY external_id")}


def unstamped(rows: dict[str, dict]) -> dict[str, dict]:
    return {k: {c: v for c, v in r.items() if c not in ("last_seen_at", "last_seen_run_id")} for k, r in rows.items()}


def turn_of(n: int) -> int:
    """How many days after the first run this posting's turn first comes (1 to 14)."""
    first = START.astimezone().date().toordinal()
    return next(d for d in range(1, 15) if (first + d) % 14 == db.reopen_turn(f"acme/R-{n}"))


# ---------------- Stored postings ----------------


def test_a_second_read_opens_only_the_ones_whose_turn_it_is(conn):
    site = site_of(60)
    run(conn, site)
    assert len(site.opened) == 50  # all but the forklift operators
    before = stored(conn)
    run(conn, site, 1)
    assert {p.rpartition("_R-")[2] for p in site.opened} == {str(n) for n in range(60) if n % 6 != 5 and turn_of(n) == 1}
    after = stored(conn)
    assert unstamped(after) == unstamped(before)
    assert {r["last_seen_run_id"] for r in after.values()} == {2} and {r["missed_runs"] for r in after.values()} == {0}


def test_every_posting_gets_its_turn_once_in_14_days(conn):
    site = site_of(60)
    run(conn, site)
    opened = Counter()
    for day in range(1, 15):
        run(conn, site, day)
        opened.update(site.opened)
    assert len(opened) == 50 and set(opened.values()) == {1}


def test_the_turns_spread_evenly():
    turns = Counter(db.reopen_turn(f"acme/R-{n:05}") for n in range(2800))
    assert len(turns) == 14 and min(turns.values()) > 140 and max(turns.values()) < 260


def test_an_edited_posting_is_noticed_on_its_turn(conn):
    site = site_of(1)
    run(conn, site)
    path = site.rows[0]["externalPath"]
    site.details[path] = page_of({"title": site.rows[0]["title"], "jobDescription": "<p>Now in Rust.</p>", "location": "Reno, NV"})
    for day in range(1, turn_of(0)):
        run(conn, site, day)
        assert "Rust" not in stored(conn)["acme/R-0"]["description"]
    run(conn, site, turn_of(0))
    job = stored(conn)["acme/R-0"]
    assert "Rust" in job["description"] and "Reno" in job["locations"]


def test_a_new_title_opens_the_posting_that_day(conn):
    site = site_of(3)
    run(conn, site)
    site.rows[0]["title"] = "Platform Engineer, Team 0"
    site.details[site.rows[0]["externalPath"]] = page_of({"title": "Platform Engineer, Team 0", "jobDescription": "<p>Kubernetes.</p>"})
    run(conn, site, 1)
    assert site.rows[0]["externalPath"] in " ".join(site.opened)
    assert (stored(conn)["acme/R-0"]["title"], stored(conn)["acme/R-0"]["description"]) == ("Platform Engineer, Team 0", "Kubernetes.")


def test_one_without_a_description_is_still_opened(conn):
    site = site_of(2)
    run(conn, site)
    with conn:
        conn.execute("UPDATE jobs SET description = '' WHERE external_id = 'acme/R-1'")
    run(conn, site, 1)
    assert any(p.endswith("R-1") for p in site.opened) and stored(conn)["acme/R-1"]["description"]


def test_nothing_stored_changes_when_its_list_entry_says_less(conn):
    site = site_of(1)
    site.details[site.rows[0]["externalPath"]] = page_of(
        {"title": site.rows[0]["title"], "location": "Reno, NV", "additionalLocations": ["Phoenix, AZ"], "remoteType": "Remote"})  # fmt: skip
    run(conn, site)
    with conn:
        conn.execute("UPDATE jobs SET salary_min = 90000, salary_max = 120000, salary_currency = 'USD', salary_period = 'year'")
    before = stored(conn)
    site.rows[0] |= {"locationsText": "2 Locations", "timeType": "Part time", "externalPath": "/job/Elsewhere/Job-0_R-0"}
    day = next(d for d in range(1, 15) if d != turn_of(0))
    run(conn, site, day)
    assert site.opened == [] and unstamped(stored(conn)) == unstamped(before)


def test_a_title_only_read_never_blanks_stored_pay(conn, monkeypatch):
    run(conn, site_of(1))
    with conn:
        conn.execute("UPDATE jobs SET salary_min = 90000, salary_period = 'year'")
    monkeypatch.setattr(workday, "worth_opening", lambda title: False)
    run(conn, site_of(1), 1)
    assert (stored(conn)["acme/R-0"]["salary_min"], stored(conn)["acme/R-0"]["salary_period"]) == (90000, "year")


def test_filters_and_links_come_out_the_same_as_opening_everything(tmp_path, monkeypatch):
    def after(open_all: bool) -> dict[str, dict]:
        c = db.connect(tmp_path / f"{open_all}.db")
        db.sync_seed_companies(c, [{"name": "Acme", "ats": "workday", "slug": SLUG, "tags": []}])
        site = site_of(60)
        with monkeypatch.context() as m:
            if open_all:
                m.setattr(db, "stored_postings", lambda *a, **k: {})
            for day in range(4):
                run(c, site, day)
        rows = stored(c)
        c.close()
        return rows

    assert after(True) == after(False)


@pytest.mark.parametrize("answer", [lambda: httpx.Response(404, json={}), lambda: httpx.Response(200, json={"odd": 1})])
def test_a_stored_posting_whose_page_fails_on_its_turn_was_still_seen(conn, answer):
    site = site_of(1)
    run(conn, site)
    for earlier in range(1, turn_of(0)):
        run(conn, site, earlier)
    before = stored(conn)
    site.override = lambda r: answer() if "/job/" in r.url.path else None
    run(conn, site, turn_of(0))
    assert len(site.opened) == 1 and unstamped(stored(conn)) == unstamped(before) and stored(conn)["acme/R-0"]["last_seen_run_id"] == turn_of(0) + 1


def test_one_you_added_is_opened_every_time_as_before(conn):
    site = site_of(1)
    run(conn, site)
    with conn:
        conn.execute("INSERT INTO added_jobs (job_id, link, how, added_at, edited) VALUES (1, 'x', 'workday', ?, '[\"title\"]')", (START.isoformat(),))
        conn.execute("UPDATE jobs SET title = 'My title'")
    day = next(d for d in range(1, 15) if d != turn_of(0))
    run(conn, site, day)
    assert len(site.opened) == 1 and stored(conn)["acme/R-0"]["title"] == "My title"
    with conn:
        conn.execute("UPDATE added_jobs SET edited = '[]'")
        conn.execute("UPDATE jobs SET title = ?", (site.rows[0]["title"],))
    run(conn, site, day)  # the same title, and not its turn
    assert len(site.opened) == 1


def test_one_that_was_gone_and_is_back_is_opened(conn):
    site = site_of(2)
    run(conn, site)
    with conn:
        conn.execute("UPDATE jobs SET listing_closed_at = ?, closed_reason = 'missed_runs' WHERE external_id = 'acme/R-0'", (START.isoformat(),))
    run(conn, site, next(d for d in range(1, 15) if d not in (turn_of(0), turn_of(1))))
    assert [p[-3:] for p in site.opened] == ["R-0"] and stored(conn)["acme/R-0"]["listing_closed_at"] is None


def test_a_number_listed_twice_is_opened_twice_or_not_at_all(conn):
    site = site_of(1)
    other = {**site.rows[0], "externalPath": "/job/Reno-NV/Job-0_R-0", "locationsText": "Reno, NV"}
    site.rows.append(other)
    site.details[other["externalPath"]] = page_of({"title": other["title"], "location": "Reno, NV"})
    run(conn, site)
    both = stored(conn)["acme/R-0"]["locations"]
    assert "Phoenix" in both and "Reno" in both
    opened = []
    for day in range(1, 15):
        run(conn, site, day)
        opened.append(len(site.opened))
        assert stored(conn)["acme/R-0"]["locations"] == both
    assert sorted(opened) == [0] * 13 + [2]


@pytest.mark.parametrize("answer", [lambda: httpx.Response(200, json={}), lambda: httpx.Response(429), lambda: httpx.Response(404, json={})])
def test_a_stored_one_listed_twice_never_loses_an_office(conn, monkeypatch, answer):
    site = site_of(1)
    other = {**site.rows[0], "externalPath": "/job/Reno-NV/Job-0_R-0", "locationsText": "Reno, NV"}
    site.rows.append(other)
    site.details[other["externalPath"]] = page_of({"title": other["title"], "location": "Reno, NV"})
    run(conn, site)
    before = stored(conn)
    monkeypatch.setattr(db, "reopen_turns", lambda reads, today, **k: set(range(14)))
    site.override = lambda r: answer() if "Reno" in r.url.path else None
    run(conn, site, 1)
    assert len(site.opened) == 2 and unstamped(stored(conn)) == unstamped(before) and stored(conn)["acme/R-0"]["last_seen_run_id"] == 2
    site.override = None
    monkeypatch.setattr(workday, "MAX_DETAILS", 1)  # the limit falls between its two pages
    run(conn, site, 2)
    assert len(site.opened) == 1 and unstamped(stored(conn)) == unstamped(before)


def test_a_turn_whose_page_was_broken_comes_again_the_next_day(conn):
    site = site_of(1)
    run(conn, site)
    for earlier in range(1, turn_of(0)):
        run(conn, site, earlier)
    site.override = lambda r: httpx.Response(200, json={}) if "/job/" in r.url.path else None
    run(conn, site, turn_of(0))
    site.override = None
    run(conn, site, turn_of(0) + 1)
    assert len(site.opened) == 1


@pytest.mark.parametrize("at", [0, 1])
def test_a_second_entry_with_another_title_never_retitles_a_stored_one(conn, at):
    site = site_of(1)
    run(conn, site)
    before = stored(conn)
    site.rows.insert(at, {**site.rows[0], "title": "Senior Director, Forklifts", "externalPath": "/job/Reno-NV/Other_R-0"})
    for later in range(1, 16):
        run(conn, site, later)
    assert unstamped(stored(conn)) == unstamped(before)


def test_a_busy_site_still_gets_to_the_stored_ones(conn, monkeypatch):
    site = site_of(5)
    run(conn, site)
    monkeypatch.setattr(workday, "MAX_DETAILS", 10)
    monkeypatch.setattr(db, "reopen_turns", lambda reads, today, **k: set(range(14)))
    for n in range(100, 130):
        site.rows.append(posting(n, f"Software Engineer, New {n}"))
        site.details[site.rows[-1]["externalPath"]] = page_of({"title": f"Software Engineer, New {n}"})
    run(conn, site, 1)
    assert len(site.opened) == 10 and sum(int(p.rpartition("-")[2]) < 5 for p in site.opened) == 2


def test_adding_a_stored_job_while_its_company_is_read(conn):
    site = site_of(2)
    run(conn, site)

    def add(r):
        if r.method == "POST":
            other = sqlite3.connect(path)  # the dashboard, while the run's line is reading
            with other as conn:
                conn.execute("INSERT OR IGNORE INTO added_jobs (job_id, link, how, added_at, edited) VALUES (1, 'x', 'workday', ?, '[\"company\"]')", (START.isoformat(),))
                conn.execute("UPDATE jobs SET company = 'Mine' WHERE id = 1")

    path = conn.execute("PRAGMA database_list").fetchone()[2]
    site.override = add
    assert run(conn, site, 1).status == "ok"
    assert conn.execute("SELECT company, last_seen_run_id FROM jobs WHERE id = 1").fetchone()[:] == ("Mine", 2)


def test_new_postings_come_before_the_ones_opened_again(conn, monkeypatch):
    site = site_of(5)
    run(conn, site)
    monkeypatch.setattr(workday, "MAX_DETAILS", 1)
    monkeypatch.setattr(db, "reopen_turns", lambda reads, today, **k: set(range(14)))
    site.rows.append(posting(6, "Software Engineer, New Team"))
    site.details[site.rows[-1]["externalPath"]] = page_of({"title": "Software Engineer, New Team"})
    run(conn, site, 1)
    assert [p[-3:] for p in site.opened] == ["R-6"]
    assert conn.execute("SELECT complete, note FROM run_sources ORDER BY id DESC").fetchone()[:] == (1, None)  # nothing was left out
    assert {r["last_seen_run_id"] for r in stored(conn).values()} == {2}


# ---------------- Blocks and missed days ----------------


def test_a_block_partway_closes_nothing_and_the_missed_turns_come_next_time(conn):
    site = site_of(60)
    run(conn, site)
    due = [n for n in range(60) if n % 6 != 5 and turn_of(n) == 1]
    assert len(due) > 1
    seen = []

    def block(r):
        if "/job/" in r.url.path:
            seen.append(r)
            return httpx.Response(429, html=SECURITY_CHECK) if len(seen) > 1 else None

    site.override = block
    before = stored(conn)
    run(conn, site, 1)
    after = stored(conn)
    assert unstamped(after) == unstamped(before)
    assert all(after[f"acme/R-{n}"]["last_seen_run_id"] == 2 for n in range(60) if n % 6 != 5)  # listed, so seen
    site.override = None
    run(conn, site, 2)
    assert {p.rpartition("_R-")[2] for p in site.opened} == {str(n) for n in range(60) if n % 6 != 5 and turn_of(n) in (1, 2)}


def days(*offsets: int, complete: bool = True) -> list[tuple[str, int]]:
    return [((START + timedelta(days=d)).isoformat(), int(complete)) for d in offsets]


def day(offset: int) -> date:
    return (START + timedelta(days=offset)).astimezone().date()


def test_missed_days_are_caught_up_three_at_a_time():
    reads, got = [0], []
    for today in (6, 7, 8, 9, 10):  # none from day 1 to 5
        turns = db.reopen_turns(days(*reads), day(today))
        assert len(turns) <= db.CATCH_UP
        got += [turns]
        reads.append(today)
    assert [len(t) for t in got] == [3, 3, 2, 1, 1]
    assert set.union(*got) == {day(d).toordinal() % 14 for d in range(1, 11)}


def test_after_a_long_break_everything_gets_one_turn_and_no_more():
    reads, got = [0], Counter()
    for today in range(60, 67):
        turns = db.reopen_turns(days(*reads), day(today))
        got.update(turns)
        reads.append(today)
    assert len(got) == 14 and max(got.values()) <= 2


@pytest.mark.parametrize("every", [1, 2, 3, 5, 7, 14, 21, 28])
def test_every_turn_comes_however_far_apart_the_reads_are(every):
    reads, got = [0], []
    for today in range(every, every * 40, every):
        got.append(db.reopen_turns(days(*reads), day(today)))
        reads.append(today)
    for start in range(0, len(got) - 14, 14):
        assert len(set.union(*got[start : start + 14])) == 14  # each at least once in any 14 reads


def test_a_company_never_read_to_the_end_still_gets_every_turn():
    reads, got = days(0), Counter()
    for today in range(1, 57):
        turns = db.reopen_turns(reads, day(today))
        assert len(turns) <= db.CATCH_UP
        got.update(turns)
        reads += days(today, complete=False)
    assert len(got) == 14 and min(got.values()) >= 6 and max(got.values()) <= 8  # each turn twice, every 14 days


def test_one_page_that_stays_broken_doesnt_hold_up_the_others(conn):
    site = site_of(60)
    run(conn, site)
    site.override = lambda r: httpx.Response(200, json={}) if r.url.path.endswith("_R-0") else None
    opened = Counter()
    for later in range(1, 31):
        run(conn, site, later)
        opened.update(site.opened)
    assert len(opened) == 50


def test_an_edit_gets_through_when_one_of_two_pages_is_gone(conn):
    site = site_of(1)
    other = {**site.rows[0], "externalPath": "/job/Reno-NV/Job-0_R-0", "locationsText": "Reno, NV"}
    site.rows.append(other)
    site.details[other["externalPath"]] = page_of({"title": other["title"], "location": "Reno, NV"})
    run(conn, site)
    before = stored(conn)["acme/R-0"]
    del site.details[other["externalPath"]]
    for row in site.rows:
        row["title"] = "Platform Engineer"
    site.details[site.rows[0]["externalPath"]] = page_of({"title": "Platform Engineer", "jobDescription": "<p>Kubernetes.</p>"})
    run(conn, site, 1)
    job = stored(conn)["acme/R-0"]
    assert (job["title"], job["description"], job["locations"]) == ("Platform Engineer", "Kubernetes.", before["locations"])


def test_a_second_run_the_same_day_opens_nothing_again():
    assert db.reopen_turns(days(0, 1), day(1)) == set()
    assert len(db.reopen_turns([], day(1))) == db.CATCH_UP  # never read to the end: still no big batch


# ---------------- Taking turns ----------------



def test_workday_companies_are_spread_and_their_servers_alternate():
    wd = [("workday", f"a{n}.wd1/x") for n in range(7)] + [("workday", f"b{n}.wd5/x") for n in range(13)] + [("workday", f"c{n}.wd12/x") for n in range(4)]
    rest = [("greenhouse", str(n)) for n in range(375)]
    order = spread_workday([*wd, *rest], lambda c: c)
    assert sorted(order) == sorted([*wd, *rest]) and [c for c in order if c[0] != "workday"] == rest
    at = [i for i, c in enumerate(order) if c[0] == "workday"]
    assert {b - a for a, b in zip(at, at[1:])} <= {16, 17}
    servers = [order[i][1].partition(".")[2] for i in at]
    assert sum(a == b for a, b in zip(servers, servers[1:])) <= 2  # 13 of 24 are on one server
    assert "wd1/x wd1/x" not in " ".join(servers)


def test_a_run_asks_them_in_that_order(conn):
    slugs = ["b.wd1/x", "c.wd5/x"]
    db.sync_seed_companies(conn, [{"name": s, "ats": "workday", "slug": s, "tags": []} for s in slugs]
                           + [{"name": s, "ats": "lever", "slug": s, "tags": []} for s in "stu"])  # fmt: skip
    order = []
    run_feed(conn, object(), collect_fn=lambda ats, slug, *a, **k: order.append(slug) or [], sources=("workday", "lever"))
    assert order == ["s", SLUG, "t", "u", "c.wd5/x", "b.wd1/x"]  # 10 seconds between two of them: "u" doesn't wait for that


def test_nothing_to_spread():
    rest = [("lever", "a"), ("ashby", "b")]
    assert spread_workday(rest, lambda c: c) == rest and spread_workday([], lambda c: c) == []
    only = [("workday", "a.wd1/x"), ("workday", "b.wd1/x"), ("workday", "c.wd5/x")]
    assert [s for _, s in spread_workday(only, lambda c: c)] == ["a.wd1/x", "c.wd5/x", "b.wd1/x"]


def test_one_second_between_any_two_workday_requests():
    site, at = site_of(2), []
    fetcher = site.fetcher()
    site.override = lambda r: at.append((r.url.host, fetcher._clock()))
    for slug in ("acme.wd1/External", "globex.wd1/External", "initech.wd5/External"):
        workday.collect(slug, fetcher)
    times = [t for _, t in at]
    assert len({h for h, _ in at}) == 3 and all(b - a >= 1 for a, b in zip(times, times[1:]))


def test_other_sites_dont_wait_for_workday():
    site, at = site_of(1), []
    fetcher = site.fetcher()
    site.override = lambda r: (at.append((r.url.host, fetcher._clock())), httpx.Response(200, json={}))[1] if "greenhouse" in r.url.host else at.append((r.url.host, fetcher._clock()))
    workday.collect(SLUG, fetcher)
    fetcher.get_json("https://boards-api.greenhouse.io/v1/boards/x/jobs")
    first = next(t for h, t in at if "greenhouse" in h)
    assert first == max(t for h, t in at if "workday" in h)


# ---------------- The log ----------------


@pytest.mark.parametrize("value", ["Mon, 01 Jan 2024 00:00:00 +99999999999999999", "Mon, 01 Jan 20240000000000000000 00:00:00 GMT", "1e999", "nan", "1e308", "soon\x1b[31m", "-5"])
def test_an_odd_retry_after_never_hides_a_block(conn, caplog, value):
    site = site_of(1, override=lambda r: httpx.Response(429, headers={"Retry-After": value}))
    with caplog.at_level(logging.INFO):
        run(conn, site)
    assert conn.execute("SELECT blocked_runs FROM companies").fetchone()[0] == 1
    line = next(r.message for r in caplog.records if r.message.startswith("blocked at"))
    assert len(line) < 160 and line.isprintable()


def test_the_log_counts_requests_and_times_blocks(conn, caplog):
    db.sync_seed_companies(conn, [{"name": "Globex", "ats": "workday", "slug": "globex.wd5/Jobs", "tags": []}])
    site = site_of(3, robots="User-agent: *\nDisallow: /refreshFacet/\n")
    site.override = lambda r: httpx.Response(429, html=SECURITY_CHECK, headers={"Retry-After": "600"}) if r.url.host.startswith("globex") and r.method == "POST" else None
    with caplog.at_level(logging.INFO):
        run(conn, site)
    text = caplog.text
    assert len(site.requests) == 8  # acme: robots, 2 searches, 3 postings; globex: robots, 1 search
    assert "acme.wd1/External        6 requests" in text and "globex.wd5/Jobs          2 requests" in text
    assert "opened 3 postings (0 already stored, on their turn); 0 stored ones not opened" in text
    assert "workday: 8 requests to 2 companies" in text and "1 blocked" in text
    line = next(r.message for r in caplog.records if r.message.startswith("blocked at"))
    assert line[11:19].count(":") == 2 and "globex.wd5.myworkdayjobs.com" in line and "Retry-After: 600 s" in line
