"""The full run: Indeed, harvest, filters in the DB, staleness and the per-source summary."""

import json

import pytest

import run_feed as cli
from job_tracker import db
from job_tracker.collectors.indeed import IndeedResult
from job_tracker.feed import MAX_HARVEST_PER_RUN, dry_run, run_feed
from job_tracker.fetch import BoardNotFound, FetchError
from job_tracker.models import NormalizedJob

from .conftest import FakeFetcher, load_fixture
from .test_dedupe import Clock


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "pipe.db")
    db.sync_seed_companies(c, [{"name": "Acme", "ats": "greenhouse", "slug": "acme"}])
    yield c
    c.close()


def job(source, n, title="Software Engineer", company="Acme", locations=("Phoenix, AZ",), **kw):
    return NormalizedJob(
        source=source,
        ats=None if source == "indeed" else source,
        external_id=str(n),
        company=company,
        title=title,
        locations=locations,
        employment_type=kw.pop("employment_type", "full_time"),
        **kw,
    )


def boards(by_slug):
    def collect(ats, slug, fetcher, name):
        value = by_slug.get((ats, slug), [])
        if isinstance(value, Exception):
            raise value
        return list(value)

    return collect


def indeed_of(jobs, errors=()):
    return lambda: IndeedResult(jobs=list(jobs), errors=list(errors), searches_run=max(1, len(errors)))


# ---------------- Harvest ----------------


def test_indeed_apply_link_adds_the_board_and_collects_it_in_the_same_run(conn):
    lever_job = job("lever", "uuid-1", company="Globex")
    indeed_job = job("indeed", "k1", company="Globex Inc", apply_url="https://jobs.lever.co/globex/uuid-1")
    summary = run_feed(
        conn,
        FakeFetcher(),
        collect_fn=boards({("lever", "globex"): [lever_job]}),
        indeed_fn=indeed_of([indeed_job]),
    )
    assert summary.boards_added == ["lever/globex"]
    company = conn.execute("SELECT * FROM companies WHERE slug = 'globex'").fetchone()
    assert (company["name"], company["ats"], company["added_via"], company["active"]) == ("Globex Inc", "lever", "harvest", 1)
    lever_row = conn.execute("SELECT * FROM jobs WHERE source = 'lever'").fetchone()
    indeed_row = conn.execute("SELECT * FROM jobs WHERE source = 'indeed'").fetchone()
    assert lever_row["company_id"] == company["id"]
    assert indeed_row["duplicate_of"] == lever_row["id"]  # exact link through the apply URL


def test_known_or_dead_boards_are_not_added(conn):
    jobs = [
        job("indeed", "k1", apply_url="https://boards.greenhouse.io/ACME/jobs/1"),  # known, other case
        job("indeed", "k2", company="Gone", apply_url="https://jobs.ashbyhq.com/gone/x"),
        job("indeed", "k3", company="Flaky", apply_url="https://apply.workable.com/flaky/j/AB12"),
    ]
    summary = run_feed(
        conn,
        FakeFetcher(),
        collect_fn=boards(
            {
                ("ashby", "gone"): BoardNotFound("404", url="u", status=404),
                ("workable", "flaky"): FetchError("HTTP 500", url="u", status=500),
            }
        ),
        indeed_fn=indeed_of(jobs),
    )
    assert summary.boards_added == []
    assert [r["slug"] for r in conn.execute("SELECT slug FROM companies")] == ["acme"]
    assert summary.errors == []  # an unverifiable link is not a run error
    assert summary.status == "ok"


def test_harvest_is_capped_per_run(conn):
    jobs = [job("indeed", f"k{i}", company=f"Co{i}", apply_url=f"https://jobs.lever.co/co{i}/x") for i in range(MAX_HARVEST_PER_RUN + 5)]
    summary = run_feed(conn, FakeFetcher(), collect_fn=boards({}), indeed_fn=indeed_of(jobs))
    assert len(summary.boards_added) == MAX_HARVEST_PER_RUN


def test_harvest_skips_ats_left_out_of_sources(conn):
    jobs = [job("indeed", "k1", company="Globex", apply_url="https://jobs.lever.co/globex/1")]
    summary = run_feed(conn, FakeFetcher(), collect_fn=boards({}), indeed_fn=indeed_of(jobs), sources=["greenhouse", "indeed"])
    assert summary.boards_added == []


# ---------------- Filters in the DB ----------------


def test_filters_are_stored_and_nothing_is_deleted(conn):
    jobs = [
        job("greenhouse", 1, title="Software Engineer"),
        job("greenhouse", 2, title="Senior Software Engineer"),
        job("greenhouse", 3, title="Data Analyst", locations=("Remote - US",)),
        job("greenhouse", 4, title="Data Engineer", locations=("Denver, CO",)),
        job("greenhouse", 5, title="Web Developer", employment_type="contract"),
        job("greenhouse", 6, title="Account Executive"),
        job("greenhouse", 7, title="Backend Engineer", description="You have 6+ years of experience with Go."),
    ]
    summary = run_feed(conn, FakeFetcher(), collect_fn=boards({("greenhouse", "acme"): jobs}))
    rows = {r["external_id"]: r for r in conn.execute("SELECT * FROM jobs")}
    assert len(rows) == 7
    assert rows["1"]["excluded_reason"] is None and rows["1"]["role_family"] == "software"
    assert rows["2"]["excluded_reason"].startswith("level")
    assert rows["3"]["excluded_reason"] is None and rows["3"]["role_family"] == "data"
    assert rows["4"]["excluded_reason"].startswith("not in Phoenix metro")
    assert rows["5"]["excluded_reason"] == "not full-time (contract)"
    assert rows["6"]["excluded_reason"] == "not a software or data role"
    assert rows["7"]["excluded_reason"] is None
    assert json.loads(rows["7"]["flags"]) == ["You have 6+ years of experience with Go"]
    [stage] = summary.stages
    assert (stage.source, stage.found, stage.after_dedupe, stage.after_filters, stage.new) == ("greenhouse", 7, 7, 3, 3)


# ---------------- Staleness ----------------


def _runs(conn, clock, n, board_jobs, indeed_jobs=None, **kw):
    for _ in range(n):
        clock.advance(days=1)
        run_feed(
            conn,
            FakeFetcher(),
            collect_fn=boards({("greenhouse", "acme"): board_jobs}),
            indeed_fn=indeed_of(indeed_jobs or [], **kw) if indeed_jobs is not None else None,
            now=clock,
        )


def _row(conn, source, n):
    return conn.execute("SELECT * FROM jobs WHERE source = ? AND external_id = ?", (source, str(n))).fetchone()


def test_board_job_closes_after_missing_three_runs_in_a_row(conn):
    clock = Clock()
    _runs(conn, clock, 1, [job("greenhouse", 1), job("greenhouse", 2)])
    _runs(conn, clock, 2, [job("greenhouse", 2)])
    assert _row(conn, "greenhouse", 1)["missed_runs"] == 2
    assert _row(conn, "greenhouse", 1)["listing_closed_at"] is None
    _runs(conn, clock, 1, [job("greenhouse", 2)])
    closed = _row(conn, "greenhouse", 1)
    assert closed["missed_runs"] == 3 and closed["listing_closed_at"] == clock()
    assert closed["status"] == "new"  # closing the listing never touches your status
    assert _row(conn, "greenhouse", 2)["missed_runs"] == 0


def test_closing_does_not_change_an_applied_job(conn):
    clock = Clock()
    _runs(conn, clock, 1, [job("greenhouse", 1)])
    with conn:
        conn.execute("UPDATE jobs SET status = 'applied'")
    _runs(conn, clock, 3, [])
    row = _row(conn, "greenhouse", 1)
    assert row["listing_closed_at"] is not None and row["status"] == "applied"


def test_a_miss_in_between_resets_the_count(conn):
    clock = Clock()
    _runs(conn, clock, 1, [job("greenhouse", 1)])
    _runs(conn, clock, 2, [])
    _runs(conn, clock, 1, [job("greenhouse", 1)])
    _runs(conn, clock, 2, [])
    row = _row(conn, "greenhouse", 1)
    assert row["missed_runs"] == 2 and row["listing_closed_at"] is None


def test_a_failed_board_does_not_count_as_missed(conn):
    clock = Clock()
    _runs(conn, clock, 1, [job("greenhouse", 1)])
    _runs(conn, clock, 5, FetchError("HTTP 500", url="u", status=500))
    assert _row(conn, "greenhouse", 1)["missed_runs"] == 0


def test_an_inactive_or_unselected_board_does_not_count_as_missed(conn):
    clock = Clock()
    _runs(conn, clock, 1, [job("greenhouse", 1)])
    for _ in range(4):
        clock.advance(days=1)
        run_feed(conn, FakeFetcher(), collect_fn=boards({}), sources=["lever"], now=clock)
    assert _row(conn, "greenhouse", 1)["missed_runs"] == 0


def test_closed_job_seen_again_reopens(conn):
    clock = Clock()
    _runs(conn, clock, 1, [job("greenhouse", 1)])
    _runs(conn, clock, 3, [])
    assert _row(conn, "greenhouse", 1)["listing_closed_at"] is not None
    _runs(conn, clock, 1, [job("greenhouse", 1)])
    row = _row(conn, "greenhouse", 1)
    assert row["listing_closed_at"] is None and row["missed_runs"] == 0


def test_indeed_job_closes_after_five_missed_runs(conn):
    clock = Clock()
    _runs(conn, clock, 1, [], indeed_jobs=[job("indeed", "k1")])
    _runs(conn, clock, 4, [], indeed_jobs=[job("indeed", "k2")])
    assert _row(conn, "indeed", "k1")["listing_closed_at"] is None
    _runs(conn, clock, 1, [], indeed_jobs=[job("indeed", "k2")])
    assert _row(conn, "indeed", "k1")["listing_closed_at"] is not None


def test_indeed_returning_nothing_at_all_counts_as_not_checked(conn):
    clock = Clock()
    _runs(conn, clock, 1, [], indeed_jobs=[job("indeed", "k1")])
    _runs(conn, clock, 6, [], indeed_jobs=[])  # blocked Indeed often looks like empty results
    assert _row(conn, "indeed", "k1")["missed_runs"] == 0
    src = conn.execute("SELECT ok, error FROM run_sources WHERE source = 'indeed' ORDER BY id DESC").fetchone()
    assert src["ok"] == 0 and "0 jobs" in src["error"]


def test_interrupted_run_still_filters_and_links_what_it_stored(conn):
    clock = Clock()
    _runs(conn, clock, 1, [job("greenhouse", 1, title="Software Engineer, Payments")])
    with conn:
        conn.execute("UPDATE jobs SET status = 'applied', status_changed_at = ?", (clock(),))
    db.sync_seed_companies(conn, [{"name": "Later", "ats": "lever", "slug": "later"}])

    def collect(ats, slug, fetcher, name):
        if slug == "later":
            raise KeyboardInterrupt
        return [
            job("greenhouse", 2, title="Senior Software Engineer"),
            job("greenhouse", 3, title="Payments Software Engineer"),
        ]

    clock.advance(days=1)
    with pytest.raises(KeyboardInterrupt):
        run_feed(conn, FakeFetcher(), collect_fn=collect, now=clock)
    assert _row(conn, "greenhouse", 2)["excluded_reason"].startswith("level")
    assert _row(conn, "greenhouse", 3)["repost_of"] == _row(conn, "greenhouse", 1)["id"]
    assert _row(conn, "greenhouse", 1)["missed_runs"] == 0  # no staleness from a half run


def test_harvest_with_no_company_name_uses_the_boards_own(conn):
    board_job = job("lever", "u1", company="Globex Corp")
    indeed_job = job("indeed", "k1", company="Unknown company", apply_url="https://jobs.lever.co/globex/u1")
    seen_names = []

    def collect(ats, slug, fetcher, name):
        seen_names.append(name)
        return [board_job]

    run_feed(conn, FakeFetcher(), collect_fn=collect, indeed_fn=indeed_of([indeed_job]), sources=["lever", "indeed"])
    assert seen_names == [None]
    assert conn.execute("SELECT name FROM companies WHERE slug = 'globex'").fetchone()["name"] == "Globex Corp"


def test_indeed_with_a_failed_search_does_not_count_as_missed(conn):
    clock = Clock()
    _runs(conn, clock, 1, [], indeed_jobs=[job("indeed", "k1")])
    _runs(conn, clock, 6, [], indeed_jobs=[job("indeed", "k2")], errors=["indeed 'x': HTTP 403"])
    assert _row(conn, "indeed", "k1")["missed_runs"] == 0
    assert _row(conn, "indeed", "k2") is not None  # jobs from the searches that worked are kept


def test_indeed_skipped_this_run_does_not_count_as_missed(conn):
    clock = Clock()
    _runs(conn, clock, 1, [], indeed_jobs=[job("indeed", "k1")])
    _runs(conn, clock, 6, [])  # Indeed not run
    assert _row(conn, "indeed", "k1")["missed_runs"] == 0


# ---------------- Run status and summary ----------------


def test_indeed_partly_failing_makes_the_run_partial(conn):
    summary = run_feed(
        conn,
        FakeFetcher(),
        collect_fn=boards({("greenhouse", "acme"): [job("greenhouse", 1)]}),
        indeed_fn=indeed_of([job("indeed", "k1")], errors=["indeed 'x': blocked"]),
    )
    assert summary.status == "partial"
    src = conn.execute("SELECT ok, jobs_found, error FROM run_sources WHERE source = 'indeed'").fetchone()
    assert (src["ok"], src["jobs_found"]) == (0, 1) and "blocked" in src["error"]


def test_indeed_crashing_is_one_failed_source_not_a_crash(conn):
    def boom():
        raise ImportError("no jobspy")

    summary = run_feed(conn, FakeFetcher(), collect_fn=boards({("greenhouse", "acme"): [job("greenhouse", 1)]}), indeed_fn=boom)
    assert summary.status == "partial"
    assert any("no jobspy" in e for e in summary.errors)


def test_stage_counts_are_stored_per_source(conn):
    summary = run_feed(
        conn,
        FakeFetcher(),
        collect_fn=boards({("greenhouse", "acme"): [job("greenhouse", 1), job("greenhouse", 2, title="Recruiter")]}),
        indeed_fn=indeed_of([job("indeed", "k1"), job("indeed", "k2", company="Globex", title="Data Analyst")]),
    )
    rows = conn.execute("SELECT source, found, after_dedupe, after_filters, new FROM run_stage_counts ORDER BY source").fetchall()
    assert [tuple(r) for r in rows] == [("greenhouse", 2, 2, 1, 1), ("indeed", 2, 1, 1, 1)]
    assert [s.source for s in summary.stages] == ["greenhouse", "indeed"]


def test_unknown_source_is_refused(conn):
    with pytest.raises(ValueError, match="unknown sources"):
        run_feed(conn, FakeFetcher(), collect_fn=boards({}), sources=["linkedin"])


# ---------------- Dry run and CLI ----------------


def test_dry_run_counts_in_memory_and_lists_boards_it_would_try():
    companies = [{"name": "Acme", "ats": "greenhouse", "slug": "acme", "tags": []}]
    summary = dry_run(
        companies,
        FakeFetcher(),
        collect_fn=boards({("greenhouse", "acme"): [job("greenhouse", 1), job("greenhouse", 2, title="Recruiter")]}),
        indeed_fn=indeed_of(
            [job("indeed", "k1"), job("indeed", "k2", company="Globex", apply_url="https://jobs.lever.co/globex/1")]
        ),
    )
    assert summary.boards_added == ["lever/globex"]
    counts = {s.source: (s.found, s.after_dedupe, s.after_filters) for s in summary.stages}
    assert counts == {"greenhouse": (2, 2, 1), "indeed": (2, 1, 1)}


@pytest.fixture
def companies_file(tmp_path):
    path = tmp_path / "companies.yaml"
    path.write_text("companies:\n  - { name: Acme, ats: greenhouse, slug: acme }\n")
    return path


def test_cli_prints_the_summary_table(tmp_path, caplog):
    companies = tmp_path / "companies.yaml"
    companies.write_text("companies:\n  - { name: Airtable, ats: greenhouse, slug: airtable }\n")
    url = "https://boards-api.greenhouse.io/v1/boards/airtable/jobs?content=true&pay_transparency=true"
    caplog.set_level("INFO")
    code = cli.main(
        ["--db", str(tmp_path / "c.db"), "--companies", str(companies)],
        fetcher_factory=lambda: FakeFetcher(by_url={url: load_fixture("greenhouse_airtable.json")}),
        indeed_fn=indeed_of([job("indeed", "k1", company="Globex")]),
    )
    assert code == 0
    assert any("after dedupe" in m and "after filters" in m for m in caplog.messages)
    rows = {m.split()[0]: m.split()[1:] for m in caplog.messages if m.split()[:1] in (["greenhouse"], ["indeed"], ["total"])}
    assert rows["greenhouse"][0] == "2"  # found
    assert rows["indeed"] == ["1", "1", "1", "1"]
    assert rows["total"][0] == "3"


def test_cli_sources_option(tmp_path, companies_file):
    assert cli.parse_args(["--sources", "indeed,lever"]).sources == ["indeed", "lever"]
    with pytest.raises(SystemExit):
        cli.parse_args(["--sources", "linkedin"])
