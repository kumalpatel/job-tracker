"""The link checker (job_tracker/add_company.py), the addresses the feed's fetcher may ask, and what a
company that's off means for a run, the YAML sync and harvest. Fake network only."""

import json
import sqlite3

import httpx
import pytest

import run_feed
from job_tracker import add_company, collectors, db
from job_tracker.collectors.indeed import IndeedResult
from job_tracker.companies import DEFAULT_COMPANIES_PATH
from job_tracker.feed import run_feed as feed_run
from job_tracker.fetch import AddressRefused, BoardNotFound, PoliteFetcher, RobotsDisallowed, feed_fetcher, is_board_address
from job_tracker.models import NormalizedJob

from .conftest import load_fixture
from .workday_site import SECURITY_CHECK, Site, posting

GREENHOUSE = "https://boards.greenhouse.io/airtable"


def web(answer, *, robots=None, seen=None):
    """A feed fetcher (the real one, one try) over a pretend internet. `answer(request)`, or one response for all."""

    def route(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(str(request.url))
        if request.url.path == "/robots.txt":
            return robots or httpx.Response(200, text="User-agent: *\nAllow: /\n")
        return answer(request) if callable(answer) else answer

    return lambda: feed_fetcher(client=httpx.Client(transport=httpx.MockTransport(route)), max_retries=0, min_interval=0.0, sleep=lambda s: None)


def workday(site: Site):
    def make():
        fetcher = site.fetcher()
        fetcher.max_retries, fetcher._may_ask = 0, is_board_address
        return fetcher

    return make


def offline_fetcher():
    return feed_fetcher(client=httpx.Client(transport=httpx.MockTransport(lambda r: offline())))


def offline():
    raise AssertionError("nothing should be asked")


@pytest.fixture
def files(tmp_path):
    path = tmp_path / "jobs.db"
    db.connect(path).close()
    yaml = tmp_path / "companies.yaml"
    yaml.write_text("companies:\n  - { name: Listed, ats: lever, slug: listed }\n")
    return {"db_path": path, "companies_path": yaml}


def add(path, slug="airtable", ats="greenhouse", via="manual", **more):
    conn = sqlite3.connect(path)
    row = {"name": "Airtable", "ats": ats, "slug": slug, "added_via": via, "created_at": "t", **more}
    with conn:
        conn.execute(f"INSERT INTO companies ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
    conn.close()


@pytest.mark.parametrize(
    "status, expected",
    [
        (403, {"state": "blocked", "ats": "greenhouse", "why": "refused"}),
        (429, {"state": "blocked", "ats": "greenhouse", "why": "refused"}),
        (404, {"state": "not_found", "ats": "greenhouse"}),
        (410, {"state": "not_found", "ats": "greenhouse"}),
        (200, {"state": "failed", "ats": "greenhouse", "why": "unreadable"}),
        (500, {"state": "failed", "ats": "greenhouse", "why": "no_answer"}),
    ],
)
def test_a_short_link_that_leads_nowhere_says_why(files, status, expected):
    assert add_company.check("https://grnh.se/abc", **files, fetcher_factory=web(httpx.Response(status))) == expected


BAD = httpx.Response(302, headers={"Location": "https://[bad"})


def test_a_redirect_to_a_broken_address_is_a_failed_read(files):
    for link in ("https://jobs.lever.co/acme", "https://grnh.se/abc"):
        assert add_company.check(link, **files, fetcher_factory=web(BAD))["state"] == "failed"


def test_a_robots_txt_that_redirects_to_a_broken_address_closes_the_host():
    seen = []
    fetcher = web(httpx.Response(200, json=[]), robots=BAD, seen=seen)()
    for board in ("a", "b"):
        with pytest.raises(RobotsDisallowed):
            fetcher.get_json(f"https://api.lever.co/v0/{board}")
    assert seen == ["https://api.lever.co/robots.txt"]


def test_rules_that_crash_while_being_read_close_the_host(monkeypatch):
    fetcher = web(httpx.Response(200, json=[]))()
    monkeypatch.setattr(fetcher, "_load_robots", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        fetcher.get_json("https://api.lever.co/v0/a")
    with pytest.raises(RobotsDisallowed):
        fetcher.get_json("https://api.lever.co/v0/b")


def test_two_rows_that_differ_only_by_case(files):
    """The schema allows them. The sync must not crash the run, and one that's on means it's on the list."""
    path = files["db_path"]
    add(path, slug="Acme", ats="lever", via="seed", active=0)
    add(path, slug="acme", ats="lever", via="seed", active=1)
    conn = db.connect(path)
    for slug in ("acme", "Acme", "ACME"):
        assert add_company.check(f"https://jobs.lever.co/{slug}", **files, fetcher_factory=offline_fetcher)["state"] == "already"
        if slug != "ACME":
            db.sync_seed_companies(conn, [{"name": "Acme", "ats": "lever", "slug": slug, "tags": []}])
    assert [tuple(r) for r in conn.execute("SELECT slug, active FROM companies ORDER BY id")] == [("Acme", 0), ("acme", 1)]
    conn.close()


# ---------------- Reading the link ----------------


@pytest.mark.parametrize(
    "link, why",
    [
        ("https://www.linkedin.com/jobs/view/1", "linkedin"),
        ("https://lnkd.in/abc", "linkedin"),
        ("https://www.indeed.com/viewjob?jk=1", "indeed"),
        ("https://uk.indeed.com/viewjob?jk=1", "indeed"),
        ("https://acme.com/careers", "other"),
        ("https://jobs.smartrecruiters.com/acme", "other"),
        ("https://job-boards.eu.greenhouse.io/acme", "other"),
        ("http://localhost:3000/", "other"),
        ("localhost:3000", "other"),
        ("http://127.0.0.1/boards.greenhouse.io/acme", "other"),
        ("http://192.168.1.1/", "other"),
        ("http://[::1]/", "other"),
        ("https://boards.greenhouse.io@evil.example/acme", "other"),
        ("https://boards.greenhouse.io.evil.example/acme", "other"),
        ("file:///etc/passwd", "other"),
        ("javascript:alert(1)", "other"),
        ("", "other"),
        ("not a link", "other"),
        ("https://" + "a" * 3000, "other"),
        ("https://boards.greenhouse.io/", "no_company"),
        ("https://boards.greenhouse.io/embed/job_app?token=1", "no_company"),
        ("https://acme.wd5.myworkdayjobs.com/", "no_company"),
        ("https://acme.myworkdayjobs.com/Careers/job/x/y_R-1", "no_company"),
        ("https://acme.wd5.myworkdayjobs.com/My.Site", "no_company"),
        ("https://acme.wd5.myworkdayjobs.com/My%20Site", "no_company"),
        ("https://jobs.lever.co/listed%0A", "no_company"),
        ("https://indeed.wd5.myworkdayjobs.com/", "no_company"),
    ],
)
def test_links_that_arent_a_company_board_are_refused_without_asking_anyone(files, link, why):
    assert add_company.check(link, **files, fetcher_factory=lambda: feed_fetcher(client=httpx.Client(transport=httpx.MockTransport(lambda r: offline())))) == {
        "state": "unsupported",
        "why": why,
    }


@pytest.mark.parametrize("link", [GREENHOUSE, "boards.greenhouse.io/airtable", " https://job-boards.greenhouse.io/airtable/jobs/123?gh_src=x ",
                                  "https://boards.greenhouse.io/embed/job_board?for=airtable"])  # fmt: skip
def test_found(files, link):
    seen = []
    got = add_company.check(link, **files, fetcher_factory=web(httpx.Response(200, json=load_fixture("greenhouse_airtable.json")), seen=seen))
    jobs = collectors.collect("greenhouse", "airtable", web(httpx.Response(200, json=load_fixture("greenhouse_airtable.json")))())
    assert (got["state"], got["ats"], got["slug"], got["jobs"]) == ("found", "greenhouse", "airtable", len(jobs))
    assert 1 <= len(got["titles"]) <= 5 and set(got["titles"]) <= {j.title for j in jobs}
    assert got["known"] is None and got["source_on"] is True
    # Never the pasted page: robots.txt and the one request a run makes.
    assert len(seen) == 2 and all(u.startswith("https://boards-api.greenhouse.io/") for u in seen)


@pytest.mark.parametrize("ats, link, sample", [
    ("lever", "https://jobs.lever.co/some-co/abc/apply", "lever_mixed.json"),
    ("ashby", "https://jobs.ashbyhq.com/some-co", "ashby_mixed.json"),
    ("workable", "https://apply.workable.com/some-co/j/ABC", "workable_huggingface.json"),
])  # fmt: skip
def test_the_other_boards(files, ats, link, sample):
    body = httpx.Response(200, json=load_fixture(sample))
    got = add_company.check(link, **files, fetcher_factory=web(body))
    assert (got["state"], got["ats"], got["slug"]) == ("found", ats, "some-co")
    assert got["jobs"] == len(collectors.collect(ats, "some-co", web(body)()))
    assert got["name_guessed"] is (ats != "workable") and got["name"]


def test_no_open_jobs_is_still_found(files):
    got = add_company.check("https://jobs.lever.co/quiet-co", **files, fetcher_factory=web(httpx.Response(200, json=[])))
    assert (got["state"], got["jobs"], got["titles"], got["name"], got["name_guessed"]) == ("found", 0, [], "Quiet Co", True)


def test_a_source_thats_off_is_said(files):
    conn = sqlite3.connect(files["db_path"])
    with conn:
        conn.execute("INSERT INTO app_settings VALUES ('sources', ?, 't')", (json.dumps({"lever": False}),))
    conn.close()
    assert add_company.check("https://jobs.lever.co/x-co", **files, fetcher_factory=web(httpx.Response(200, json=[])))["source_on"] is False


@pytest.mark.parametrize(
    "answer, robots, expected",
    [
        (httpx.Response(404), None, {"state": "not_found"}),
        (httpx.Response(403), None, {"state": "blocked", "why": "refused"}),
        (httpx.Response(429), None, {"state": "blocked", "why": "refused"}),
        (httpx.Response(500), None, {"state": "failed", "why": "no_answer"}),
        (httpx.Response(200, text="<html>"), None, {"state": "failed", "why": "unreadable"}),
        (httpx.Response(200, json={"odd": 1}), None, {"state": "failed", "why": "unreadable"}),
        (httpx.Response(200, json={}), httpx.Response(200, text="User-agent: *\nDisallow: /\n"), {"state": "blocked", "why": "robots"}),
        (httpx.Response(200, json={}), httpx.Response(503), {"state": "failed", "why": "rules"}),
        (httpx.Response(302, headers={"Location": "http://127.0.0.1:3000/"}), None, {"state": "failed", "why": "redirected"}),
    ],
)
def test_what_goes_wrong_is_told_apart_after_one_try(files, answer, robots, expected):
    seen = []
    got = add_company.check(GREENHOUSE, **files, fetcher_factory=web(answer, robots=robots, seen=seen))
    assert got == {"ats": "greenhouse", **expected}
    assert len(seen) == len(set(seen)) <= 2


def test_no_connection(files):
    def down(request):
        raise httpx.ConnectError("no")

    assert add_company.check(GREENHOUSE, **files, fetcher_factory=web(down)) == {"state": "failed", "ats": "greenhouse", "why": "no_answer"}


def test_short_links_are_asked_where_they_point_and_nothing_off_a_board_is_opened(files):
    def to(target, seen):
        def answer(request):
            if request.url.host == "grnh.se":
                return httpx.Response(301, headers={"Location": target})
            return httpx.Response(200, json={"jobs": []})

        return web(answer, seen=seen)

    seen = []
    got = add_company.check("https://grnh.se/abc1", **files, fetcher_factory=to("https://boards.greenhouse.io/acme/jobs/1", seen))
    assert (got["state"], got["slug"]) == ("found", "acme")
    for target in ("http://127.0.0.1:3000/x", "https://acme.example/jobs"):
        seen = []
        assert add_company.check("https://grnh.se/abc1", **files, fetcher_factory=to(target, seen)) == {"state": "unsupported", "why": "other"}
        assert all(u.startswith("https://grnh.se/") for u in seen)


# ---------------- Workday ----------------

WORKDAY = "https://acme.wd5.myworkdayjobs.com/en-US/External"


def test_workday_reads_one_page_per_search_and_opens_nothing(files):
    site = Site(rows=[posting(n, title=f"Office Manager {n}") for n in range(45)])
    got = add_company.check(WORKDAY, **files, fetcher_factory=workday(site))
    assert (got["state"], got["slug"], got["jobs"], got["total"], got["at_most"]) == ("found", "acme.wd5/External", 45, 999, False)
    assert len(got["titles"]) == 5 and (got["name"], got["name_guessed"]) == ("Acme", True)
    assert len(site.searches) == 2 and site.opened == []
    # A run on the same site lists the same number.
    assert len(collectors.collect("workday", "acme.wd5/External", Site(rows=site.rows).fetcher())) == 45


REMOTE_TOO = [
    {"facetParameter": "locations", "values": [{"descriptor": "Phoenix, AZ", "id": "phx", "count": 1}]},
    {"facetParameter": "remoteType", "values": [{"descriptor": "Remote", "id": "r", "count": 1}]},
]


@pytest.mark.parametrize("n, jobs, at_most", [(3, 3, False), (30, 60, True)])
def test_workday_counts_a_job_in_two_searches_once_when_it_can(files, n, jobs, at_most):
    site = Site(rows=[posting(i) for i in range(n)], facets=REMOTE_TOO)
    got = add_company.check(WORKDAY, **files, fetcher_factory=workday(site))
    assert (got["jobs"], got["at_most"]) == (jobs, at_most)


def test_workday_with_nothing_in_arizona_or_remote(files):
    site = Site(facets=[{"facetParameter": "locations", "values": [{"descriptor": "Reno, NV", "id": "rno", "count": 9}]}])
    got = add_company.check(WORKDAY, **files, fetcher_factory=workday(site))
    assert (got["state"], got["jobs"], got["total"]) == ("found", 0, 999)


@pytest.mark.parametrize(
    "site, expected",
    [
        (Site(override=lambda r: httpx.Response(429, text=SECURITY_CHECK, headers={"Content-Type": "text/html"}) if r.method == "POST" else None), ("blocked", "refused")),
        (Site(robots="User-agent: *\nDisallow: /External/\n"), ("blocked", "robots")),
        (Site(robots_status=406), ("failed", "rules")),
        (Site(override=lambda r: httpx.Response(302, headers={"Location": "https://community.workday.com/x"}) if r.method == "POST" else None), ("failed", "unreadable")),
    ],
)
def test_workday_stops_like_a_run_does(files, site, expected):
    got = add_company.check(WORKDAY, **files, fetcher_factory=workday(site))
    assert (got["state"], got["why"]) == expected
    assert len(site.requests) <= 2


# ---------------- Already in the database ----------------


def test_already_there_asks_nobody(files):
    add(files["db_path"], slug="AirTable", via="harvest", last_checked_at="2026-12-25T14:00:00+00:00", last_job_count=9)
    got = add_company.check(GREENHOUSE, **files, fetcher_factory=web(lambda r: offline()))
    assert got == {"state": "already", "name": "Airtable", "ats": "greenhouse", "last_checked_at": "2026-12-25T14:00:00+00:00", "last_job_count": 9, "paused": False, "pending": False}
    add(files["db_path"], slug="acme.wd5/External", ats="workday", via="seed", paused_at="t")
    assert add_company.check(WORKDAY, **files, fetcher_factory=web(lambda r: offline()))["paused"] is True


def test_in_companies_yaml_but_not_read_by_a_run_yet(files):
    got = add_company.check("https://jobs.lever.co/Listed", **files, fetcher_factory=web(lambda r: offline()))
    assert (got["state"], got["name"], got["pending"]) == ("already", "Listed", True)


@pytest.mark.parametrize(
    "row, known",
    [
        ({"via": "manual", "last_error": "HTTP 500"}, {"removed": True, "why": None, "error": None}),
        ({"via": "harvest"}, {"removed": False, "why": None, "error": None}),
        ({"via": "harvest", "last_error": "HTTP 500"}, {"removed": False, "why": "error", "error": "HTTP 500"}),
        ({"via": "seed"}, {"removed": False, "why": "not_in_yaml", "error": None}),
        ({"via": "seed", "slug": "listed"}, {"removed": False, "why": None, "error": None}),
        ({"via": "seed", "paused_at": "t", "last_error": "x"}, {"removed": False, "why": "blocked", "error": None}),
    ],
)
def test_a_company_thats_off_gets_the_same_check_and_says_why(files, row, known):
    row = {"slug": "gone-co", **row}
    add(files["db_path"], ats="lever", active=0, **row)
    seen = []
    got = add_company.check(f"https://jobs.lever.co/{row['slug'].upper()}", **files, fetcher_factory=web(httpx.Response(200, json=[]), seen=seen))
    assert (got["state"], got["slug"], got["name"], got["known"]) == ("found", row["slug"], "Airtable", known)
    assert len(seen) == 2  # really checked


def test_an_off_workday_company_is_counted_with_its_own_category(files):
    add(files["db_path"], slug="acme.wd5/External", ats="workday", via="seed", active=0, category="No Such Category")
    site = Site(rows=[posting(1)])
    assert add_company.check(WORKDAY, **files, fetcher_factory=workday(site))["jobs"] == 0


def test_the_check_writes_nothing(files):
    before = files["db_path"].read_bytes(), files["companies_path"].read_bytes()
    add_company.check(GREENHOUSE, **files, fetcher_factory=web(httpx.Response(200, json={"jobs": []})))
    assert (files["db_path"].read_bytes(), files["companies_path"].read_bytes()) == before


def test_the_command_prints_one_json_line(files, capsys):
    argv = ["--url=https://acme.com/", "--db", str(files["db_path"]), "--companies", str(files["companies_path"])]
    assert add_company.main(argv) == 0
    assert json.loads(capsys.readouterr().out) == {"state": "unsupported", "why": "other"}
    assert add_company.main(["--url=" + GREENHOUSE, "--db", str(files["db_path"].parent / "none.db")]) == 2


# ---------------- The addresses the feed may ask ----------------


@pytest.mark.parametrize("url", [
    "https://boards-api.greenhouse.io/v1/boards/x/jobs", "https://api.lever.co/v0/postings/x", "https://api.ashbyhq.com/posting-api/job-board/x",
    "https://apply.workable.com/api/v1/widget/accounts/x", "https://intel.wd1.myworkdayjobs.com/wday/cxs/intel/External/jobs",
    "https://grnh.se/abc", "http://grnh.se/abc", "https://boards-api.greenhouse.io:443/x",
])  # fmt: skip
def test_board_addresses(url):
    assert is_board_address(url)


@pytest.mark.parametrize("url", [
    "http://api.lever.co/x", "https://api.lever.co:8443/x", "https://user@api.lever.co/x", "https://notlever.co/", "https://lever.co.evil.example/",
    "http://localhost/", "http://127.0.0.1/", "http://10.0.0.1/", "http://169.254.169.254/", "https://[::1]/", "https://[bad", "https://api.lever.co:x/", "file:///etc/passwd", "",
])  # fmt: skip
def test_not_board_addresses(url):
    assert not is_board_address(url)


def test_every_company_in_the_list_is_read_from_an_allowed_address():
    asked = []

    class Recorder:
        def get_json(self, url, **_):
            asked.append(url)
            raise BoardNotFound("stop here", url=url)

        def require_allowed(self, url, **_):
            asked.append(url)

        def post_json(self, url, body, **_):
            return self.get_json(url)

    for c in run_feed.load_companies(DEFAULT_COMPANIES_PATH):
        with pytest.raises(BoardNotFound):
            collectors.collect(c["ats"], c["slug"], Recorder())
    assert asked and all(is_board_address(u) for u in asked)


@pytest.mark.parametrize("target", ["http://127.0.0.1:3000/x", "http://192.168.0.1/", "https://evil.example/", "http://api.lever.co/plain"])
def test_a_redirect_off_the_boards_is_never_followed(target):
    seen = []
    fetcher = web(httpx.Response(302, headers={"Location": target}), seen=seen)()
    with pytest.raises(AddressRefused):
        fetcher.get_json("https://api.lever.co/v0/postings/x")
    assert all(u.startswith("https://api.lever.co/") for u in seen)


def test_a_robots_txt_redirect_off_the_boards_is_never_followed():
    seen = []
    fetcher = web(httpx.Response(200, json=[]), robots=httpx.Response(302, headers={"Location": "http://127.0.0.1/robots.txt"}), seen=seen)()
    with pytest.raises(RobotsDisallowed):
        fetcher.get_json("https://api.lever.co/v0/postings/x")
    assert seen == ["https://api.lever.co/robots.txt"]


def test_a_redirect_within_a_board_still_works():
    def answer(request):
        return httpx.Response(200, json=[1]) if request.url.host == "api2.lever.co" else httpx.Response(301, headers={"Location": "https://api2.lever.co/x"})

    assert web(answer)().get_json("https://api.lever.co/x") == [1]


def test_a_plain_fetcher_and_so_the_tailor_has_no_list():
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=[1], text=None)))
    assert PoliteFetcher(client).allowed("https://acme.example/jobs/1")
    assert run_feed.main.__kwdefaults__["fetcher_factory"] is feed_fetcher


# ---------------- Runs ----------------

ONE_JOB = [{"id": "1", "text": "Data Analyst", "hostedUrl": "https://jobs.lever.co/acme/1", "categories": {"location": "Phoenix, AZ"}}]


def run(conn, answer):
    with web(answer)() as fetcher:
        return feed_run(conn, fetcher, sources=("lever",))


def open_jobs(conn):
    return [tuple(r) for r in conn.execute("SELECT missed_runs, listing_closed_at FROM jobs")]


def set_active(conn, active):
    with conn:
        conn.execute("UPDATE companies SET active = ? WHERE slug = 'acme'", (active,))


@pytest.fixture
def conn(files):
    add(files["db_path"], slug="acme", ats="lever")
    c = db.connect(files["db_path"])
    run(c, httpx.Response(200, json=ONE_JOB))
    assert open_jobs(c) == [(0, None)]
    yield c
    c.close()


def test_a_refused_redirect_is_a_failed_read_and_closes_nothing(conn):
    for _ in range(4):
        summary = run(conn, httpx.Response(302, headers={"Location": "https://evil.example/empty"}))
        assert summary.failed_checks == 1 and "evil.example" in summary.errors[0]
    assert open_jobs(conn) == [(0, None)]


def test_a_company_thats_off_keeps_its_jobs_open(conn):
    set_active(conn, 0)
    for _ in range(5):
        assert run(conn, httpx.Response(200, json=[])).companies_checked == 0
    assert open_jobs(conn) == [(0, None)]


def test_a_missing_job_still_closes_while_its_company_is_on(conn):
    for _ in range(3):
        run(conn, httpx.Response(200, json=[]))
    assert open_jobs(conn)[0][1] is not None


@pytest.mark.parametrize("via", ["seed", "harvest", "manual"])
def test_the_yaml_sync_never_turns_a_company_on_or_off_or_doubles_it(files, via):
    add(files["db_path"], slug="Acme", ats="lever", via=via, active=0)
    c = db.connect(files["db_path"])
    seeds = [{"name": "From YAML", "ats": "lever", "slug": "acme", "tags": []}]
    for active in (0, 1):
        with c:
            c.execute("UPDATE companies SET active = ?", (active,))
        assert db.sync_seed_companies(c, seeds) == 0
        rows = [tuple(r) for r in c.execute("SELECT name, active, added_via FROM companies")]
        assert rows == [("From YAML" if via == "seed" else "Airtable", active, via)]
    c.close()


def test_harvest_doesnt_bring_back_a_board_thats_off(files):
    add(files["db_path"], slug="Acme", ats="lever", active=0)
    c = db.connect(files["db_path"])
    lead = NormalizedJob(source="indeed", ats=None, external_id="k1", company="Acme", title="Data Analyst",
                         locations=("Phoenix, AZ",), employment_type="full_time", apply_url="https://jobs.lever.co/acme/1")  # fmt: skip
    seen = []
    with web(httpx.Response(200, json=ONE_JOB), seen=seen)() as fetcher:
        summary = feed_run(c, fetcher, indeed_fn=lambda: IndeedResult(jobs=[lead], errors=[], searches_run=1))
    assert (seen, summary.boards_added) == ([], [])
    assert c.execute("SELECT COUNT(*) FROM jobs WHERE source = 'indeed'").fetchone()[0] == 1  # the lead did come in
    assert [tuple(r) for r in c.execute("SELECT slug, active FROM companies")] == [("Acme", 0)]
    c.close()
