"""The Workday source, end to end behind the real fetcher: saved responses, no network."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from job_tracker import db, targeting, update_db
from job_tracker.collectors import collect as collect_any
from job_tracker.collectors import workday
from job_tracker.collectors._common import BoardStopped
from job_tracker.companies import DEFAULT_COMPANIES_PATH, CompaniesFileError, load_companies
from job_tracker.discovery import BoardRef, boards_in, parse_board_url
from job_tracker.feed import run_feed
from job_tracker.fetch import USER_AGENT, Blocked, RobotsDisallowed, RobotsUnreadable
from job_tracker.models import CollectorError, NormalizedJob

from .conftest import load_fixture
from .workday_site import MAINTENANCE, SECURITY_CHECK, Site, page_of, posting

SLUG = "acme.wd1/External"


def saved(name: str) -> Site:
    data = load_fixture(f"workday_{name}.json")
    return Site(rows=data["matches"], details=data["details"], facets=data["first"]["facets"])


def acme(n: int = 3, **more) -> Site:
    """`n` software jobs in Phoenix, each with its own page."""
    rows = [posting(i, f"Software Engineer, Team {i}") for i in range(n)]
    return Site(rows=rows, details={r["externalPath"]: page_of({"title": r["title"]}) for r in rows}, **more)


def html(text: str, status: int = 200) -> httpx.Response:
    return httpx.Response(status, text=text, headers={"Content-Type": "text/html"})


def read(site: Site, slug: str = SLUG, **more):
    return workday.collect(slug, site.fetcher(), "Acme", **more)


# ---------------- Reading ----------------


def test_intel_jobs_are_read_from_their_own_pages():
    site = saved("intel")
    jobs = workday.collect("intel.wd1/External", site.fetcher(), "Intel")
    assert jobs.note is None and len(jobs) == 4
    dba = jobs[0]
    assert (dba.source, dba.ats, dba.company, dba.title) == ("workday", "workday", "Intel", "Database Administrator PL/SQL Developer")
    # The list entry says "2 Locations"; the page names them, and they read as "City, ST".
    assert dba.locations == ("Phoenix, AZ", "Hillsboro, OR")
    # The page's real date, not the list's "Posted 30+ Days Ago".
    assert dba.posted_at == "2026-10-30T00:00:00+00:00"
    assert dba.employment_type == "full_time" and not dba.remote
    assert dba.external_id.startswith("intel/JR")
    assert dba.url.startswith("https://intel.wd1.myworkdayjobs.com/External/job/") and dba.apply_url == dba.url
    assert len(dba.description) > 100 and "<" not in dba.description
    assert all("Locations" not in place for j in jobs for place in j.locations)


def test_only_arizona_and_remote_us_are_asked_for():
    site = saved("intel")
    workday.collect("intel.wd1/External", site.fetcher(), "Intel")
    first, *rest = site.searches
    assert first == {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": ""}
    assert len(rest) == 1
    values = {v["id"]: v["descriptor"] for g in site.facets for sub in g["values"] if "values" in sub for v in sub["values"]}
    assert {values[i] for i in rest[0]["appliedFacets"]["locations"]} == {"US, Arizona, Phoenix", "Virtual US"}


def test_a_state_filter_is_used_over_office_names():
    facets = [{"facetParameter": "locationMainGroup", "values": [
        {"facetParameter": "locationRegionStateProvince", "values": [{"descriptor": "Arizona", "id": "az"}, {"descriptor": "Utah", "id": "ut"}]},
        {"facetParameter": "locations", "values": [{"descriptor": "AZ - Chandler", "id": "ch"}, {"descriptor": "Building 9", "id": "b9"}]},
    ]}]  # fmt: skip
    site = acme(1, facets=facets)
    read(site)
    assert [s["appliedFacets"] for s in site.searches[1:]] == [{"locationRegionStateProvince": ["az"]}]


def test_the_remote_type_and_remote_places_are_searched_apart():
    """Two filters in one search would narrow it to jobs matching both."""
    facets = [{"facetParameter": "remoteType", "values": [{"descriptor": "Fully Virtual Job", "id": "v"}, {"descriptor": "Hybrid", "id": "h"}, {"descriptor": "Onsite", "id": "o"}]},
              {"facetParameter": "locationMainGroup", "values": [{"facetParameter": "locations", "values": [
                  {"descriptor": "Mesa, AZ", "id": "m"}, {"descriptor": "United States - Remote", "id": "r"}, {"descriptor": "Remote - India", "id": "in"}]}]}]  # fmt: skip
    site = acme(1, facets=facets)
    jobs = read(site)
    assert [s["appliedFacets"] for s in site.searches[1:]] == [{"locations": ["m", "r"]}, {"remoteType": ["v"]}]
    assert len(jobs) == 1 and len(site.opened) == 1  # found by both, read once


def test_banner_reads_its_it_category_and_remote_jobs_only():
    site = saved("banner")
    jobs = workday.collect("bannerhealth.wd108/Careers", site.fetcher(), "Banner Health", category="Information Technology")
    searches = [s["appliedFacets"] for s in site.searches[1:]]
    it = next(v["id"] for f in site.facets for v in f["values"] if v.get("descriptor") == "Information Technology")
    assert searches[0]["jobFamilyGroup"] == [it] and "locationHierarchy2" in searches[0]
    # Every other search is a remote one; none is "all of Arizona".
    assert len(searches) > 1 and all("locationHierarchy2" not in s for s in searches[1:])
    # A building's name becomes the city its list entry names, so the location filter can read it.
    assert {p for j in jobs for p in j.locations} <= {"Mesa, AZ", "Glendale, AZ"}
    assert jobs[0].employment_type == "part_time"


def test_a_missing_category_closes_nothing_and_never_reads_everything():
    site = saved("banner")
    jobs = workday.collect("bannerhealth.wd108/Careers", site.fetcher(), "Banner Health", category="Wizardry")
    assert "Wizardry" in jobs.note
    assert all("locationHierarchy2" not in s["appliedFacets"] for s in site.searches)


def test_titles_the_filters_drop_are_kept_without_opening_their_page():
    rows = [posting(1, "Registered Nurse"), posting(2, "Senior Software Engineer"), posting(3, "Software Engineer Intern"),
            posting(4, "Data Analyst"), posting(5, "Sales Engineer")]  # fmt: skip
    site = Site(rows=rows, details={r["externalPath"]: page_of({"title": r["title"]}) for r in rows})
    jobs = read(site)
    assert [p.rpartition("_")[2] for p in site.opened] == ["R-4", "R-5"]  # sales roles too: Settings lists them
    assert len(jobs) == 5
    assert [j.listing_only for j in jobs] == [True, True, True, False, False]


def test_pages_are_read_to_the_end_with_a_pause_between_requests():
    site = Site(rows=[posting(i) for i in range(45)])
    jobs = read(site)
    assert len(jobs) == 45 and jobs.note is None
    assert [s["offset"] for s in site.searches] == [0, 0, 20, 40]
    assert len(site.slept) == len(site.requests) - 1 and all(s == pytest.approx(1.0) for s in site.slept)
    assert all(r.headers["User-Agent"] == USER_AGENT for r in site.requests)


def test_a_posting_taken_down_since_the_list_is_left_out():
    site = acme(2)
    del site.details[site.rows[0]["externalPath"]]
    jobs = read(site)
    assert [j.title for j in jobs] == ["Software Engineer, Team 1"] and jobs.note is None


def test_a_posting_without_a_date_has_none():
    site = acme(1)
    site.details[site.rows[0]["externalPath"]] = page_of({"startDate": None, "postedOn": "Posted 30+ Days Ago"})
    assert read(site)[0].posted_at is None


@pytest.mark.parametrize("answer", [{"jobPostings": []}, {"total": "many", "jobPostings": []}, [1], {"total": 5, "jobPostings": [], "facets": []}])
def test_an_unexpected_list_is_an_error(answer):
    site = Site(override=lambda r: httpx.Response(200, json=answer) if r.method == "POST" else None)
    with pytest.raises((CollectorError, BoardStopped)):
        read(site)


@pytest.mark.parametrize(
    "text, rewritten",
    [
        ("US, Arizona, Phoenix", "Phoenix, AZ"),
        ("United States-Arizona-Gilbert", "Gilbert, AZ"),
        ("United States-Texas-San Antonio", "San Antonio, TX"),
        ("US, New York, New York", "New York, NY"),
        ("AZ - Chandler", "Chandler, AZ"),
        ("AZ - Chandler - Cooper Rd", "Chandler, AZ"),
        ("USA - Mesa, AZ", "Mesa, AZ"),
        ("USA - El Segundo, CA", "El Segundo, CA"),
        ("CHANDLER, AZ", "Chandler, AZ"),
        ("Phoenix, AZ, USA", "Phoenix, AZ"),
        ("Washington, DC", "Washington, DC"),
        ("Virtual US", "Remote - US"),
        # Not certain: kept as the site wrote it.
        ("Phoenix Campus (Main)", "Phoenix Campus (Main)"),
        ("Campus: Tempe", "Campus: Tempe"),
        ("San Antonio Home Office I", "San Antonio Home Office I"),
        ("CA - Toronto", "CA - Toronto"),
        ("IN - Bangalore", "IN - Bangalore"),
        ("Georgia, Tbilisi", "Georgia, Tbilisi"),
        ("Remote - USA", "Remote - USA"),
        ("Remote Arizona", "Remote Arizona"),
        ("2 Locations", "2 Locations"),
    ],
)
def test_locations_are_rewritten_only_when_certain(text, rewritten):
    assert workday.clean_location(text) == rewritten


def test_a_us_posting_makes_a_state_code_certain():
    assert workday.clean_location("CA - San Jose - 3850 N. First St", in_us=True) == "San Jose, CA"


# ---------------- robots.txt and blocks ----------------


def test_robots_that_keep_crawlers_off_the_careers_page_keep_us_out():
    """Arizona State University's robots.txt. Its rule names the page, not the JSON address behind it."""
    site = acme(1, robots="User-agent: *\nDisallow: /External/\nDisallow: /refreshFacet/\n")
    with pytest.raises(RobotsDisallowed):
        read(site)
    assert [r.url.path for r in site.requests] == ["/robots.txt"]


@pytest.mark.parametrize("rules", ["User-agent: *\nDisallow: /External/job/", "\ufeffUser-agent: *\nDisallow: /External/"])
def test_robots_rules_for_the_postings_or_behind_a_byte_order_mark_count_too(rules):
    site = acme(1, robots=rules)
    with pytest.raises(RobotsDisallowed):
        read(site)
    assert len(site.requests) == 1


@pytest.mark.parametrize("rules", ["", "# nothing to see here\n"])
def test_an_empty_robots_has_no_rules(rules):
    assert len(read(acme(1, robots=rules))) == 1


def test_a_host_first_asked_without_the_strict_rules_still_gets_them():
    site = acme(1, override=lambda r: httpx.Response(429) if r.method == "POST" else None)
    fetcher = site.fetcher()
    assert fetcher.allowed("https://acme.wd1.myworkdayjobs.com/External/")
    with pytest.raises(Blocked):
        workday.collect(SLUG, fetcher, "Acme")
    assert len(site.searches) == 1


@pytest.mark.parametrize(
    "more",
    [
        {"robots_status": 406, "robots": "{}", "robots_type": "application/json"},
        {"robots_status": 500, "robots": "oops"},
        {"robots_status": 401, "robots": ""},
        {"robots_status": 422, "robots": ""},
        {"robots": MAINTENANCE, "robots_type": "text/html"},
        {"robots": MAINTENANCE},
        {"robots": '{"error": "x"}', "robots_type": "application/json"},
        {"robots": "Service unavailable"},
    ],
)
def test_unreadable_robots_skips_the_company(more):
    site = acme(1, **more)
    fetcher = site.fetcher()
    for _ in range(2):  # and it isn't asked again this run
        with pytest.raises(RobotsUnreadable):
            workday.collect(SLUG, fetcher, "Acme")
    assert {r.url.path for r in site.requests} == {"/robots.txt"}
    assert len(site.requests) == (4 if more.get("robots_status") == 500 else 1)


def test_no_answer_for_robots_skips_the_company():
    def down(request):
        raise httpx.ConnectError("nope")

    with pytest.raises(RobotsUnreadable):
        read(acme(1, override=down))


def test_a_real_404_for_robots_means_no_rules():
    assert len(read(acme(2, robots_status=404, robots="not found"))) == 2


def test_robots_is_asked_for_as_text():
    site = acme(1)
    read(site)
    assert site.requests[0].headers["Accept"].startswith("text/plain")


BLOCKS = [html(SECURITY_CHECK, 429), html(SECURITY_CHECK, 200), httpx.Response(403), httpx.Response(429, headers={"Retry-After": "1"})]


@pytest.mark.parametrize("answer", BLOCKS)
@pytest.mark.parametrize("where", ["robots", "list", "page"])
def test_a_block_stops_the_company_at_once(where, answer):
    def block(request):
        kind = "robots" if request.url.path == "/robots.txt" else "list" if request.method == "POST" else "page"
        return answer if kind == where else None

    site = acme(3, override=block)
    fetcher = site.fetcher()
    with pytest.raises((Blocked, BoardStopped)) as caught:
        workday.collect(SLUG, fetcher, "Acme")
    assert isinstance(getattr(caught.value, "cause", caught.value), Blocked)
    asked = len(site.requests)
    assert asked == {"robots": 1, "list": 2, "page": 4}[where]  # no retry
    with pytest.raises(Blocked):
        workday.collect(SLUG, fetcher, "Acme")
    assert len(site.requests) == asked  # and nothing more this run


def test_other_hosts_still_retry_a_429():
    """The strict rules are for Workday only: the other boards keep their retries."""
    answers = iter([httpx.Response(200, text=""), httpx.Response(429), httpx.Response(200, json={"jobs": []})])
    from job_tracker.fetch import PoliteFetcher

    fetcher = PoliteFetcher(httpx.Client(transport=httpx.MockTransport(lambda r: next(answers))), sleep=lambda s: None, jitter=lambda: 0.0)
    assert fetcher.get_json("https://api.example.com/x") == {"jobs": []}


def test_a_redirected_search_is_an_error_and_is_never_followed():
    site = acme(1, override=lambda r: httpx.Response(302, headers={"Location": "https://evil.example/x"}) if r.method == "POST" else None)
    with pytest.raises(Exception, match="redirected"):
        read(site)
    assert {r.url.host for r in site.requests} == {"acme.wd1.myworkdayjobs.com"}


# ---------------- What a run does with it ----------------


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "w.db")
    db.sync_seed_companies(c, [{"name": "Acme", "ats": "workday", "slug": SLUG, "tags": []}])
    yield c
    c.close()


def run(conn, site: Site, sources=("workday",), day: int = 0):
    """`day`: how many days from today. A block counts at most once a day."""
    return run_feed(conn, site.fetcher(), sources=sources, now=lambda: (datetime.now(UTC) + timedelta(days=day)).isoformat(timespec="seconds"))


def job(conn, n: int = 0):
    return conn.execute("SELECT * FROM jobs WHERE external_id = ?", (f"acme/R-{n}",)).fetchone()


def source_row(conn):
    return conn.execute("SELECT * FROM run_sources ORDER BY id DESC LIMIT 1").fetchone()


def without_the_first(**more) -> Site:
    site = acme(3, **more)
    site.rows = site.rows[1:]
    return site


def test_an_unseen_job_closes_after_three_complete_reads(conn):
    run(conn, acme(3))
    for missed in (1, 2, 3):
        assert job(conn)["listing_closed_at"] is None
        run(conn, without_the_first())
        assert job(conn)["missed_runs"] == missed
    assert job(conn)["closed_reason"] == "missed_runs"
    assert job(conn, 1)["listing_closed_at"] is None
    run(conn, acme(3))  # back on the site: open again
    assert job(conn)["listing_closed_at"] is None


def _blocked(monkeypatch):
    return without_the_first(override=lambda r: html(SECURITY_CHECK, 429) if r.method == "POST" else None)


def _blocked_partway(monkeypatch):
    return without_the_first(override=lambda r: httpx.Response(403) if r.url.path.endswith("_R-2") else None)


def _errored(monkeypatch):
    return without_the_first(override=lambda r: httpx.Response(500) if r.method == "POST" else None)


def _maintenance(monkeypatch):
    return without_the_first(override=lambda r: html(MAINTENANCE) if r.method == "POST" else None)


def _stopped_partway(monkeypatch):
    """The second list page comes back empty although the site said there were more."""
    site = Site(rows=[posting(i) for i in range(100, 145)])
    site.override = lambda r: httpx.Response(200, json={"total": 0, "jobPostings": []}) if b'"offset":20' in r.content.replace(b" ", b"") else None
    return site


def _paged(change) -> Site:
    """45 other jobs, with `change(offset, answer)` altering the filtered pages."""
    site = Site(rows=[posting(i) for i in range(100, 145)])

    def override(request):
        if request.method != "POST" or not (body := json.loads(request.content))["appliedFacets"]:
            return None
        at = body["offset"]
        return httpx.Response(200, json=change(at, {"total": 45 if at == 0 else 0, "jobPostings": site.rows[at : at + 20]}))

    site.override = override
    return site


def _short_page(monkeypatch):
    return _paged(lambda at, page: {**page, "jobPostings": page["jobPostings"][:5]} if at == 20 else page)


def _repeated_page(monkeypatch):
    first = [posting(i) for i in range(100, 120)]
    return _paged(lambda at, page: {**page, "jobPostings": first} if at == 20 else page)


def _zero_total_with_rows(monkeypatch):
    return _paged(lambda at, page: {**page, "total": 0})


def _empty_against_its_own_filter(monkeypatch):
    return _paged(lambda at, page: {"total": 0, "jobPostings": []})


def _empty_site(monkeypatch):
    return Site(override=lambda r: httpx.Response(200, json={"total": 0, "jobPostings": [], "facets": []}) if r.method == "POST" else None)


def _no_arizona_filter(monkeypatch):
    return Site(facets=[{"facetParameter": "locationCountry", "values": [{"descriptor": "United States of America", "id": "us", "count": 3}]}])


def _every_posting_gone(monkeypatch):
    site = acme(3)
    site.details = {}
    return site


def _one_broken_posting(monkeypatch):
    site = without_the_first()
    site.details[site.rows[0]["externalPath"]] = {}
    return site


def _capped_pages(monkeypatch):
    monkeypatch.setattr(workday, "MAX_PAGES", 2)
    return Site(rows=[posting(i) for i in range(100, 145)])


def _capped_descriptions(monkeypatch):
    monkeypatch.setattr(workday, "MAX_DETAILS", 1)
    return without_the_first()


def _robots_unreadable(monkeypatch):
    return without_the_first(robots_status=406)


@pytest.mark.parametrize(
    "bad, ok",
    [(_blocked, 0), (_blocked_partway, 0), (_errored, 0), (_maintenance, 0), (_robots_unreadable, 0), (_stopped_partway, 1), (_short_page, 1), (_repeated_page, 1), (_zero_total_with_rows, 1),
     (_empty_against_its_own_filter, 1), (_empty_site, 1), (_no_arizona_filter, 1), (_every_posting_gone, 1), (_one_broken_posting, 1), (_capped_pages, 1), (_capped_descriptions, 1)],
)
def test_an_incomplete_read_leaves_the_jobs_alone(conn, monkeypatch, bad, ok):
    run(conn, acme(3))
    for _ in range(db.MISSED_RUNS_TO_CLOSE + 1):
        with conn:  # so their pages are opened every time: stored ones aren't (test_workday_care.py)
            conn.execute("UPDATE jobs SET description = ''")
        run(conn, bad(monkeypatch))
        with conn:  # judge each read on its own, not the pause that follows three blocks
            conn.execute("UPDATE companies SET blocked_runs = 0")
    row = source_row(conn)
    assert (row["ok"], row["complete"]) == (ok, 0)
    assert row["note" if ok else "error"]
    assert (job(conn)["missed_runs"], job(conn)["listing_closed_at"]) == (0, None)


# ---------------- Postings without a link ----------------


def unlinked(*rows, n: int = 4, gone: int = 2) -> Site:
    """`n` software jobs of which the first `gone` aren't listed any more, plus these entries without a link."""
    site = acme(n)
    site.rows = [*site.rows[gone:], *rows]
    return site


def no_link(n: int, *, title: bool = True, number: bool = True) -> dict:
    row = posting(n, f"Software Engineer, Team {n}")
    return {k: v for k, v in row.items() if k != "externalPath" and (title or k != "title") and (number or k != "bulletFields")}


def missed(conn, n: int = 4) -> list[int]:
    return [job(conn, i)["missed_runs"] for i in range(n)]


@pytest.mark.parametrize("row", [no_link(0), no_link(0, title=False), no_link(0, number=False)])
def test_a_posting_without_a_link_is_skipped_and_its_job_stays_open(conn, caplog, row):
    """Jobs 0 and 1 aren't among the linked postings; the one without a link is job 0."""
    run(conn, acme(4))
    for _ in range(db.MISSED_RUNS_TO_CLOSE):
        run(conn, unlinked(row))
    assert (source_row(conn)["complete"], source_row(conn)["note"]) == (1, None)
    assert missed(conn) == [0, 3, 0, 0]
    assert job(conn, 0)["listing_closed_at"] is None and job(conn, 1)["closed_reason"] == "missed_runs"
    assert "skipped a posting without a link" in caplog.text
    run(conn, unlinked())  # not listed at all now: it counts as missed again
    assert missed(conn)[0] == 1


def test_a_posting_without_a_link_that_says_nothing_could_be_any_job(conn):
    run(conn, acme(4))
    for _ in range(db.MISSED_RUNS_TO_CLOSE):
        run(conn, unlinked({"bulletFields": []}))
    assert source_row(conn)["complete"] == 1 and missed(conn) == [0, 0, 0, 0]


def test_a_new_posting_without_a_link_keeps_no_other_job_open(conn):
    run(conn, acme(4))
    run(conn, unlinked(no_link(77)))
    assert missed(conn) == [1, 1, 0, 0]
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 4


def test_a_number_that_isnt_the_postings_own_isnt_trusted(conn):
    """On this site the list's fields don't hold the number its links end in, so the entry could be any job."""
    run(conn, acme(4))
    row = no_link(0, title=False)
    site = unlinked(row)
    site.rows = [{**r, "bulletFields": [f"X{i}"]} for i, r in enumerate(site.rows)]
    run(conn, site)
    assert missed(conn) == [0, 0, 0, 0]


def test_a_place_isnt_taken_for_a_lost_number(conn):
    """The entry lost its number as well as its link, so the next field moved into its spot."""
    run(conn, acme(4))
    for row, kept in ((no_link(0), [0, 1, 0, 0]), (no_link(0, title=False), [0, 1, 0, 0])):
        site = unlinked()
        site.rows = [{**r, "bulletFields": [*r["bulletFields"], "Phoenix"]} for r in site.rows] + [{**row, "bulletFields": ["Phoenix"]}]
        run(conn, site)
        assert source_row(conn)["complete"] == 1 and missed(conn) == kept


def test_a_number_posted_twice_keeps_both_open(conn):
    first = acme(4)
    twin = {**first.rows[0], "externalPath": first.rows[0]["externalPath"] + "-1"}
    first.rows.append(twin)
    first.details[twin["externalPath"]] = page_of({})
    run(conn, first)
    run(conn, unlinked(no_link(0, title=False)))
    rows = dict(conn.execute("SELECT external_id, missed_runs FROM jobs").fetchall())
    assert rows == {"acme/R-0": 0, "acme/R-0-1": 0, "acme/R-1": 1, "acme/R-2": 0, "acme/R-3": 0}


@pytest.mark.parametrize("count, complete", [(1, 1), (2, 1), (3, 0)])
def test_more_than_two_postings_without_a_link_is_a_partial_read(conn, count, complete):
    run(conn, acme(4))
    run(conn, unlinked(*(no_link(70 + i) for i in range(count))))
    row = source_row(conn)
    assert (row["complete"], row["note"]) == (complete, None if complete else "3 postings had no link, id or title")
    assert missed(conn) == ([1, 1, 0, 0] if complete else [0, 0, 0, 0])


def test_the_same_posting_without_a_link_on_two_pages_hides_no_shortfall():
    """The list moved while it was read: the entry came twice and another posting not at all."""
    rows = [posting(i) for i in range(39)]
    rows.insert(20, no_link(99))
    rows[19] = no_link(99)
    jobs = read(Site(rows=rows))
    assert jobs.note == "39 of 40 postings were listed" and len(jobs.skipped) == 1


def test_a_linked_posting_without_a_title_is_skipped_the_same_way(conn):
    run(conn, acme(4))
    run(conn, unlinked({**posting(0), "title": None}))
    assert source_row(conn)["complete"] == 1 and missed(conn) == [0, 1, 0, 0]


def test_a_job_closed_before_isnt_reopened_by_a_posting_without_a_link(conn):
    run(conn, acme(4))
    for _ in range(db.MISSED_RUNS_TO_CLOSE):
        run(conn, unlinked())
    run(conn, unlinked(no_link(0)))
    assert job(conn)["listing_closed_at"] is not None


def test_a_source_switched_off_leaves_the_jobs_alone(conn):
    run(conn, acme(3))
    with conn:
        conn.execute("INSERT INTO app_settings (key, value, updated_at) VALUES ('sources', '{\"workday\": false}', 't')")
    on = targeting.enabled_sources(conn)
    assert "workday" not in on and "lever" in on
    site = without_the_first()
    for _ in range(4):
        run(conn, site, sources=on)
    assert site.requests == []
    assert (job(conn)["missed_runs"], job(conn)["listing_closed_at"]) == (0, None)


def test_jobs_read_before_a_block_are_kept(conn):
    site = acme(3, override=lambda r: httpx.Response(403) if r.url.path.endswith("_R-2") else None)
    summary = run(conn, site)
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 2 == summary.jobs_found
    assert "after 2 jobs" in source_row(conn)["error"] and source_row(conn)["http_status"] == 403


@pytest.mark.parametrize("broken", [httpx.Response(200, json={}), httpx.Response(500), httpx.Response(410), html("<p>Sign in</p>")])
def test_one_broken_posting_doesnt_cost_the_others(conn, broken):
    run(conn, acme(4, override=lambda r: broken if r.url.path.endswith("_R-0") else None))
    assert [r[0] for r in conn.execute("SELECT external_id FROM jobs ORDER BY 1")] == ["acme/R-1", "acme/R-2", "acme/R-3"]
    assert source_row(conn)["note"] == "1 posting couldn't be read"


def test_a_site_whose_postings_are_all_broken_is_given_up_on():
    site = acme(20)
    site.details = {p: {} for p in site.details}
    with pytest.raises(BoardStopped):
        read(site)
    assert len(site.opened) == workday.MAX_BAD_DETAILS


@pytest.mark.parametrize("more, places", [(5, ("Phoenix, AZ",)), ("US, Arizona, Mesa", ("Phoenix, AZ", "Mesa, AZ")), (None, ("Phoenix, AZ",))])
def test_odd_additional_locations(more, places):
    site = acme(1)
    site.details[site.rows[0]["externalPath"]] = page_of({"additionalLocations": more})
    assert read(site)[0].locations == places


@pytest.mark.parametrize(
    "bullets, page, place",
    [
        (["R-0", "Arizona", "Mesa"], "Desert Tower (1 Main St)", "Mesa, AZ"),
        (["R-0", "Arizona", "Phoenix"], "US, Nevada, Reno", "Reno, NV"),  # the page itself says where
        (["R-0", "Arizona", "California"], "Tower 1", "Tower 1"),
        (["R-0", "Arizona", "Full Time"], "Tower 1", "Tower 1"),
    ],
)
def test_the_lists_city_only_fills_in_for_a_buildings_name(bullets, page, place):
    site = acme(1)
    site.rows[0]["bulletFields"] = bullets
    site.details[site.rows[0]["externalPath"]] = page_of({"location": page})
    assert read(site)[0].locations == (place,)


@pytest.mark.parametrize("label, remote", [("Remote", True), ("Fully Virtual Job", True), ("Not Remote", False), ("Non-Remote", False), ("Hybrid Remote", False), ("No Remote Work", False)])
def test_what_counts_as_remote(label, remote):
    site = acme(1)
    site.details[site.rows[0]["externalPath"]] = page_of({"remoteType": label})
    assert read(site)[0].remote is remote


def test_a_job_the_remote_filter_found_is_remote_even_if_its_page_doesnt_say():
    facets = [{"facetParameter": "remoteType", "values": [{"descriptor": "Remote", "id": "v", "count": 1}, {"descriptor": "Not Remote", "id": "n", "count": 9}]},
              {"facetParameter": "locations", "values": [{"descriptor": "Dallas, TX", "id": "d", "count": 9}]}]  # fmt: skip
    site = acme(1, facets=facets)
    assert read(site)[0].remote
    assert [s["appliedFacets"] for s in site.searches[1:]] == [{"remoteType": ["v"]}]


def test_a_block_counts_even_when_saving_the_company_fails(conn, monkeypatch):
    real, calls = db.record_board_result, []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise sqlite3.OperationalError("disk I/O error")
        return real(*a, **k)

    monkeypatch.setattr(db, "record_board_result", flaky)
    run(conn, _blocked(None))
    assert company(conn)["blocked_runs"] == 1


def company(conn):
    return conn.execute("SELECT * FROM companies").fetchone()


def test_three_blocked_runs_in_a_row_pause_the_company(conn):
    for n in (1, 2, 3):
        assert company(conn)["paused_at"] is None
        run(conn, _blocked(None), day=n)
        run(conn, _blocked(None), day=n)  # a Refresh the same day adds nothing
        assert company(conn)["blocked_runs"] == n
    assert company(conn)["paused_at"] is not None
    assert db.paused_companies(conn) == [("Acme", "workday", SLUG)]
    site = acme(3)
    run(conn, site, day=4)
    assert site.requests == []  # not even robots.txt
    with conn:  # what Settings' button does (web/lib/actions.ts resumeCompany)
        conn.execute("UPDATE companies SET paused_at = NULL, blocked_runs = 0, left_over_at = '2026-01-01T00:00:00+00:00'")
    run(conn, site, day=4)
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 3


def test_an_answer_resets_the_count_and_another_error_does_not(conn):
    run(conn, _blocked(None), day=1)
    run(conn, _errored(None), day=2)
    assert company(conn)["blocked_runs"] == 1
    run(conn, _blocked(None), day=3)
    run(conn, acme(1), day=4)
    assert (company(conn)["blocked_runs"], company(conn)["paused_at"]) == (0, None)


def test_a_block_of_one_company_doesnt_stop_the_next(conn):
    db.sync_seed_companies(conn, [{"name": "Globex", "ats": "workday", "slug": "globex.wd5/Jobs", "tags": []}])
    good = acme(2, robots="User-agent: *\nDisallow: /refreshFacet/\n")
    good.override = lambda r: httpx.Response(403) if r.url.host.startswith("acme") else None
    summary = run(conn, good)
    assert [r["ok"] for r in conn.execute("SELECT ok FROM run_sources ORDER BY id")] == [0, 1]
    assert summary.status == "partial"
    # One company at a time: every request to the first comes before the second's.
    hosts = [r.url.host for r in good.requests]
    assert hosts == sorted(hosts)


def test_multiple_locations_are_filtered_by_the_pages_own_list(conn):
    rows = [posting(1, "Software Engineer", locationsText="2 Locations"), posting(2, "Data Engineer", locationsText="3 Locations")]
    site = Site(rows=rows, details={
        rows[0]["externalPath"]: page_of({"location": "US, Oregon, Hillsboro", "additionalLocations": ["US, Arizona, Phoenix"]}),
        rows[1]["externalPath"]: page_of({"title": "Data Engineer", "location": "Berlin", "additionalLocations": ["Munich, Germany"]}),
    })  # fmt: skip
    run(conn, site)
    assert (job(conn, 1)["excluded_reason"], job(conn, 1)["move_for"]) == (None, None)
    assert job(conn, 2)["excluded_reason"] is not None


def test_a_list_only_read_never_blanks_a_stored_description(conn, monkeypatch):
    run(conn, acme(1))
    before = job(conn)["description"]
    monkeypatch.setattr(workday, "worth_opening", lambda title: False)
    run(conn, acme(1))
    assert before and job(conn)["description"] == before and job(conn)["posted_at"]


# ---------------- Copies on Indeed ----------------


def indeed(conn, *, title="Software Engineer, Team 0", locations=("Phoenix, AZ",), company="Acme", apply_url=None):
    run_id = db.start_run(conn)
    with conn:
        conn.execute("UPDATE runs SET status = 'ok'")
    db.upsert_jobs(conn, [NormalizedJob(source="indeed", ats=None, external_id="k1", company=company, title=title, locations=locations,
                                       employment_type="full_time", description="Build services in Go.", apply_url=apply_url)], run_id=run_id, company_id=None)  # fmt: skip


def duplicate_of(conn):
    r = conn.execute("SELECT d.external_id FROM jobs i JOIN jobs d ON d.id = i.duplicate_of WHERE i.source = 'indeed'").fetchone()
    return r[0] if r else None


def test_an_indeed_copy_counts_once_by_its_apply_link(conn):
    link = "https://acme.wd1.myworkdayjobs.com/en-US/External/job/Phoenix-AZ/Job-0_R-0/apply?source=Indeed"
    indeed(conn, title="Engineer, Software (Platform)", company="Acme Holdings of Arizona", apply_url=link)
    run(conn, acme(2))
    assert duplicate_of(conn) == "acme/R-0"


@pytest.mark.parametrize("place", ["US, Arizona, Phoenix", "Phoenix Campus (Main)", "Phoenix, AZ, USA"])
def test_an_indeed_copy_counts_once_by_title_and_city(conn, place):
    indeed(conn)
    site = acme(1)
    site.details[site.rows[0]["externalPath"]]["jobPostingInfo"]["location"] = place
    run(conn, site)
    assert duplicate_of(conn) == "acme/R-0"
    if "Campus" in place:
        assert "Campus" in job(conn)["locations"]  # shown as the site wrote it


def test_the_same_title_in_another_city_is_another_job(conn):
    indeed(conn, locations=("Tucson, AZ",))
    run(conn, acme(1))
    assert duplicate_of(conn) is None


@pytest.mark.parametrize(
    "url, ref",
    [
        ("https://intel.wd1.myworkdayjobs.com/External/job/US-Arizona-Phoenix/Engineer_JR0290307", BoardRef("workday", "intel.wd1/External", "intel/JR0290307")),
        ("https://onehealth.wd3.myworkdayjobs.com/en-US/SHSJB/job/SDE-NO/Quality-Engineer_R-29966-1?src=x", BoardRef("workday", "onehealth.wd3/SHSJB", "onehealth/R-29966-1")),
        ("https://asu.wd1.myworkdayjobs.com/ASUStaffCareers/details/Analyst_JR1/apply/applyManually", BoardRef("workday", "asu.wd1/ASUStaffCareers", "asu/JR1")),
        ("https://wd1.myworkdaysite.com/en-US/recruiting/wf/WellsFargoJobs/job/PHOENIX-AZ/Teller_R-5", BoardRef("workday", "wf.wd1/WellsFargoJobs", "wf/R-5")),
        ("https://wd1.myworkdaysite.com/recruiting/wf/WellsFargoJobs/job/PHOENIX-AZ/Teller_R-5", BoardRef("workday", "wf.wd1/WellsFargoJobs", "wf/R-5")),
        ("https://nxp.myworkdayjobs.com/careers/job/Technician_R-10068561", BoardRef("workday", "nxp/careers", "nxp/R-10068561")),
        ("https://intel.wd1.myworkdayjobs.com/External", BoardRef("workday", "intel.wd1/External", None)),
        ("https://intel.wd1.myworkdayjobs.com/", None),
        ("https://myworkdayjobs.com.evil.example/External/job/x_1", None),
    ],
)
def test_workday_links(url, ref):
    assert parse_board_url(url) == ref


def test_a_link_and_the_collector_agree_on_the_id():
    j = workday.collect("intel.wd1/External", saved("intel").fetcher(), "Intel")[0]
    assert parse_board_url(j.apply_url).job_id == j.external_id


def test_workday_companies_are_never_added_from_indeed():
    j = NormalizedJob(source="indeed", ats=None, external_id="1", company="Intel", title="x",
                      apply_url="https://intel.wd1.myworkdayjobs.com/External/job/a/b_JR1")  # fmt: skip
    assert boards_in([j]) == {}


# ---------------- The companies list ----------------


def test_the_starter_companies():
    rows = {c["name"]: c for c in load_companies(DEFAULT_COMPANIES_PATH) if c["ats"] == "workday"}
    assert rows["Intel"]["slug"] == "intel.wd1/External"
    assert rows["Banner Health"]["category"] == "Information Technology"
    assert [n for n, c in rows.items() if c["category"]] == ["Banner Health"]
    assert not any(c["slug"].startswith("asu.") for c in rows.values())  # its robots.txt keeps crawlers out
    for c in rows.values():
        workday.parse_slug(c["slug"])


@pytest.mark.parametrize(
    "entry, message",
    [
        ("{ name: X, ats: workday, slug: x }", "needs tenant"),
        ("{ name: X, ats: workday, tenant: x, wd: 5, site: y }", "check wd"),
        ("{ name: X, ats: workday, tenant: x/y, wd: wd5, site: y }", "check tenant"),
        ("{ name: X, ats: workday, tenant: x, wd: wd5, site: y, category: '' }", "category"),
        ("{ name: X, ats: lever, slug: x, category: IT }", "only a workday"),
    ],
)
def test_bad_workday_entries(tmp_path, entry, message):
    path = tmp_path / "c.yaml"
    path.write_text(f"companies:\n  - {entry}\n")
    with pytest.raises(CompaniesFileError, match=message):
        load_companies(path)


def test_the_category_reaches_the_collector_and_follows_the_list(conn):
    seed = {"name": "Acme", "ats": "workday", "slug": SLUG, "tags": [], "category": "Technology"}
    db.sync_seed_companies(conn, [seed])
    assert db.active_companies(conn)[0].category == "Technology"
    run(conn, acme(1))  # the site has no such category
    assert "Technology" in source_row(conn)["note"]
    db.sync_seed_companies(conn, [{**seed, "category": None}])
    assert db.active_companies(conn)[0].category is None


def test_only_workday_takes_a_category():
    with pytest.raises(ValueError, match="category"):
        collect_any("lever", "x", None, "X", "IT")


# ---------------- Migration v14 ----------------


def test_v14_keeps_every_row_and_status(tmp_path):
    path = tmp_path / "v13.db"
    raw = sqlite3.connect(path)
    for target, m in enumerate(db.MIGRATIONS[:13], start=1):
        raw.executescript(f"BEGIN;\n{m.script}\nPRAGMA user_version = {target};\nCOMMIT;")
    raw.executescript("""
        INSERT INTO statuses VALUES ('new', 'New', 1), ('applied', 'Applied', 3);
        INSERT INTO companies (id, name, ats, slug, tags, added_via, created_at, last_job_count) VALUES (7, 'Acme', 'lever', 'acme', '["arizona"]', 'seed', 't', 5);
        INSERT INTO runs (id, started_at, status) VALUES (1, 't', 'ok');
        INSERT INTO run_sources (run_id, company_id, source, started_at, duration_ms, ok) VALUES (1, 7, 'lever', 't', 5, 1);
        INSERT INTO jobs (id, source, ats, external_id, company_id, company, title, first_seen_at, last_seen_at, status, status_changed_at, move_for, closed_reason)
        VALUES (4, 'lever', 'lever', 'a', 7, 'Acme', 'Engineer', 't', 't', 'applied', 't', 'Denver, CO', 'too_old'), (9, 'indeed', NULL, 'b', NULL, 'Acme', 'Engineer', 't', 't', 'new', 't', NULL, NULL);
        UPDATE jobs SET duplicate_of = 4 WHERE id = 9;
        INSERT INTO status_history (job_id, status, changed_at) VALUES (4, 'applied', 't');
        INSERT INTO job_scores (job_id, score, scored_at) VALUES (4, 80, 't');
        INSERT INTO posting_opens (job_id, opened_on, updated_at) VALUES (4, 't', 't');
    """)
    raw.row_factory = sqlite3.Row
    old = {t: [dict(r) for r in raw.execute(f"SELECT * FROM {t} ORDER BY 1")] for t in ("jobs", "companies", "run_sources", "status_history", "job_scores", "posting_opens")}
    with pytest.raises(sqlite3.IntegrityError):
        raw.execute("INSERT INTO companies (name, ats, slug, added_via, created_at) VALUES ('I', 'workday', 'i', 'seed', 't')")
    raw.close()

    update_db.update(path)
    conn = db.connect(path)
    for table, rows in old.items():
        now = [dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY 1")]
        assert [{k: r[k] for k in rows[0]} for r in now] == rows, table
    assert conn.execute("SELECT feed_state FROM job_feed_state WHERE id = 9").fetchone()[0] == "duplicate"
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert (conn.execute("SELECT complete FROM run_sources").fetchone()[0], company(conn)["blocked_runs"]) == (1, 0)
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'jobs'")}
    assert {"jobs_status", "jobs_company", "jobs_last_seen_run", "jobs_duplicate_of", "jobs_repost_of"} <= names
    db.sync_seed_companies(conn, [{"name": "I", "ats": "workday", "slug": "i.wd1/x", "tags": []}])
    with conn:  # the references still point at the new tables
        conn.execute("DELETE FROM jobs WHERE id = 4")
    assert conn.execute("SELECT COUNT(*) FROM status_history").fetchone()[0] == 0
    conn.close()



# ---------------- The other saved sites ----------------


@pytest.mark.parametrize("name, slug, count", [("usaa", "usaa.wd1/USAAJOBSWD", 4), ("boeing", "boeing.wd1/EXTERNAL_CAREERS", 2)])
def test_saved_jobs_pass_the_location_filter_as_the_site_words_it(tmp_path, name, slug, count):
    c = db.connect(tmp_path / "s.db")
    db.sync_seed_companies(c, [{"name": name, "ats": "workday", "slug": slug, "tags": []}])
    run_feed(c, saved(name).fetcher(), sources=("workday",))
    rows = c.execute("SELECT excluded_reason, move_for, locations FROM jobs").fetchall()
    assert len(rows) == count and all((r["excluded_reason"], r["move_for"]) == (None, None) for r in rows)
    text = " ".join(r["locations"] for r in rows)
    assert ("Phoenix Campus (Main)" if name == "usaa" else "Mesa, AZ") in text  # the first as written, the second rewritten
    c.close()
