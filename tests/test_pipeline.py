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
    # On-site in another state: kept as Worth moving for, not counted in the daily feed's numbers.
    assert rows["4"]["excluded_reason"] is None and rows["4"]["move_for"] == "Denver, CO"
    assert rows["5"]["excluded_reason"] == "not full-time (contract)"
    assert rows["6"]["excluded_reason"] == "not a tech role we track"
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


def test_indeed_job_never_closes_by_missed_runs(conn):
    clock = Clock()
    _runs(conn, clock, 1, [], indeed_jobs=[job("indeed", "k1")])
    _runs(conn, clock, 20, [], indeed_jobs=[job("indeed", "k2")])  # 20 days, all searches fine
    row = _row(conn, "indeed", "k1")
    assert row["listing_closed_at"] is None and row["missed_runs"] == 0


def test_indeed_job_closes_once_its_posting_is_30_days_old(conn):
    clock = Clock()  # starts 2026-12-01
    posted = "2026-11-03T00:00:00+00:00"
    _runs(conn, clock, 1, [], indeed_jobs=[job("indeed", "k1", posted_at=posted)])  # 29 days old
    assert _row(conn, "indeed", "k1")["listing_closed_at"] is None
    _runs(conn, clock, 1, [], indeed_jobs=[job("indeed", "k1", posted_at=posted)])  # 30 days, seen again
    row = _row(conn, "indeed", "k1")
    # Dated the day it turned 30 days old, not the run that noticed.
    assert (row["listing_closed_at"], row["closed_reason"]) == ("2026-12-03T00:00:00+00:00", "too_old")
    _runs(conn, clock, 1, [], indeed_jobs=[job("indeed", "k1", posted_at=posted)])
    assert _row(conn, "indeed", "k1")["listing_closed_at"] is not None  # seeing it again doesn't reopen it


def test_indeed_age_falls_back_to_first_seen(conn):
    clock = Clock()
    _runs(conn, clock, 1, [], indeed_jobs=[job("indeed", "k1")])
    _runs(conn, clock, 29, [], indeed_jobs=[job("indeed", "k2")])
    assert _row(conn, "indeed", "k1")["listing_closed_at"] is None
    _runs(conn, clock, 1, [], indeed_jobs=[job("indeed", "k2")])
    assert _row(conn, "indeed", "k1")["closed_reason"] == "too_old"


def _indeed_copy(n=1):
    return job("indeed", f"k{n}", apply_url=f"https://boards.greenhouse.io/acme/jobs/{n}")


def test_indeed_copy_closes_with_its_ats_copy_and_reopens_with_it(conn):
    clock = Clock()
    _runs(conn, clock, 1, [job("greenhouse", 1)], indeed_jobs=[_indeed_copy()])
    _runs(conn, clock, 3, [], indeed_jobs=[_indeed_copy()])  # gone from the board, still on Indeed
    board, indeed = _row(conn, "greenhouse", 1), _row(conn, "indeed", "k1")
    assert board["closed_reason"] == "missed_runs"
    assert (indeed["listing_closed_at"], indeed["closed_reason"]) == (board["listing_closed_at"], "ats_closed")
    assert indeed["duplicate_of"] == board["id"]
    _runs(conn, clock, 1, [job("greenhouse", 1)], indeed_jobs=[_indeed_copy()])
    board, indeed = _row(conn, "greenhouse", 1), _row(conn, "indeed", "k1")
    assert board["listing_closed_at"] is None and indeed["listing_closed_at"] is None
    assert indeed["duplicate_of"] == board["id"]


def test_indeed_copy_closes_with_its_ats_copy_by_title_match_too(conn):
    clock = Clock()
    _runs(conn, clock, 1, [job("greenhouse", 1)], indeed_jobs=[job("indeed", "k1")])  # same company, title, place
    assert _row(conn, "indeed", "k1")["duplicate_of"] == _row(conn, "greenhouse", 1)["id"]
    _runs(conn, clock, 3, [], indeed_jobs=[job("indeed", "k1")])
    assert _row(conn, "indeed", "k1")["closed_reason"] == "ats_closed"


def test_indeed_posting_found_after_the_ats_copy_closed_stays_open(conn):
    """A new Indeed posting of a job whose board listing already closed is a repost, not a copy of
    the closed listing; it isn't closed on arrival."""
    clock = Clock()
    _runs(conn, clock, 1, [job("greenhouse", 1)])
    with conn:
        conn.execute("UPDATE jobs SET status = 'applied'")
    _runs(conn, clock, 3, [])
    assert _row(conn, "greenhouse", 1)["listing_closed_at"] is not None
    _runs(conn, clock, 1, [], indeed_jobs=[_indeed_copy()])
    indeed = _row(conn, "indeed", "k1")
    assert indeed["listing_closed_at"] is None
    assert indeed["repost_of"] == _row(conn, "greenhouse", 1)["id"]


def test_ats_closed_indeed_job_stays_closed_when_the_link_goes_away(conn):
    clock = Clock()
    _runs(conn, clock, 1, [job("greenhouse", 1)], indeed_jobs=[_indeed_copy()])
    _runs(conn, clock, 3, [], indeed_jobs=[_indeed_copy()])
    assert _row(conn, "indeed", "k1")["closed_reason"] == "ats_closed"
    with conn:  # the board copy changes title, so dedupe stops linking the two by title
        conn.execute("UPDATE jobs SET title = 'Office Manager' WHERE source = 'greenhouse'")
    _runs(conn, clock, 1, [], indeed_jobs=[job("indeed", "k1")])  # its apply link no longer names the board job
    row = _row(conn, "indeed", "k1")
    assert row["duplicate_of"] is None
    assert (row["closed_reason"], row["listing_closed_at"] is not None) == ("ats_closed", True)


def test_ats_closed_job_that_gets_old_keeps_its_close_date(conn):
    clock = Clock()
    _runs(conn, clock, 1, [job("greenhouse", 1)], indeed_jobs=[_indeed_copy()])
    _runs(conn, clock, 3, [], indeed_jobs=[_indeed_copy()])
    closed_at = _row(conn, "indeed", "k1")["listing_closed_at"]
    _runs(conn, clock, 30, [], indeed_jobs=[_indeed_copy()])
    row = _row(conn, "indeed", "k1")
    assert (row["closed_reason"], row["listing_closed_at"]) == ("too_old", closed_at)


def test_newer_posted_date_reopens_a_too_old_indeed_job(conn):
    clock = Clock()
    _runs(conn, clock, 1, [], indeed_jobs=[job("indeed", "k1", posted_at="2026-10-01T00:00:00+00:00")])
    assert _row(conn, "indeed", "k1")["closed_reason"] == "too_old"
    _runs(conn, clock, 1, [], indeed_jobs=[job("indeed", "k1", posted_at="2026-12-01T00:00:00+00:00")])  # reposted
    row = _row(conn, "indeed", "k1")
    assert row["listing_closed_at"] is None and row["closed_reason"] is None


def test_unparsable_posted_date_falls_back_to_first_seen(conn):
    clock = Clock()
    _runs(conn, clock, 1, [], indeed_jobs=[job("indeed", "k1", posted_at="not a date")])
    assert _row(conn, "indeed", "k1")["listing_closed_at"] is None


def test_applied_indeed_copy_aging_out_keeps_the_ats_copy_hidden(conn):
    """You applied through the Indeed copy; it ages out at 30 days while the board copy is still
    up. The board copy is the same posting, not a repost, so it stays a hidden duplicate."""
    clock = Clock()
    _runs(conn, clock, 1, [], indeed_jobs=[_indeed_copy()])
    with conn:
        conn.execute("UPDATE jobs SET status = 'applied'")
        conn.execute("INSERT INTO status_history (job_id, status, changed_at) SELECT id, 'applied', ? FROM jobs", (clock(),))
    _runs(conn, clock, 1, [job("greenhouse", 1)], indeed_jobs=[_indeed_copy()])
    assert _row(conn, "greenhouse", 1)["duplicate_of"] == _row(conn, "indeed", "k1")["id"]
    _runs(conn, clock, 30, [job("greenhouse", 1)], indeed_jobs=[_indeed_copy()])
    indeed, board = _row(conn, "indeed", "k1"), _row(conn, "greenhouse", 1)
    assert indeed["closed_reason"] == "too_old" and board["listing_closed_at"] is None
    assert (board["duplicate_of"], board["repost_of"]) == (indeed["id"], None)
    state = conn.execute("SELECT feed_state FROM job_feed_state WHERE id = ?", (board["id"],)).fetchone()[0]
    assert state == "duplicate"


def test_board_copy_found_late_but_posted_before_the_indeed_copy_closed_stays_hidden(conn):
    """You applied through an Indeed copy (no board link). It ages out; months later the company's
    board turns up with the same posting, posted back when the Indeed copy was open. Same posting:
    hidden, however late we find it, and not new."""
    clock = Clock()
    _runs(conn, clock, 1, [], indeed_jobs=[job("indeed", "k1")])
    with conn:
        conn.execute("UPDATE jobs SET status = 'applied'")
        conn.execute("INSERT INTO status_history (job_id, status, changed_at) SELECT id, 'applied', ? FROM jobs", (clock(),))
    _runs(conn, clock, 100, [], indeed_jobs=[job("indeed", "k9", title="Data Analyst")])
    assert _row(conn, "indeed", "k1")["closed_reason"] == "too_old"
    _runs(conn, clock, 1, [job("greenhouse", 1, posted_at="2026-11-25T00:00:00+00:00")], indeed_jobs=[])
    board = _row(conn, "greenhouse", 1)
    assert (board["duplicate_of"], board["repost_of"]) == (_row(conn, "indeed", "k1")["id"], None)


def test_board_copy_posted_after_the_indeed_copy_closed_is_a_repost(conn):
    clock = Clock()
    _runs(conn, clock, 1, [], indeed_jobs=[job("indeed", "k1")])
    with conn:
        conn.execute("UPDATE jobs SET status = 'applied'")
        conn.execute("INSERT INTO status_history (job_id, status, changed_at) SELECT id, 'applied', ? FROM jobs", (clock(),))
    _runs(conn, clock, 40, [], indeed_jobs=[job("indeed", "k9", title="Data Analyst")])
    _runs(conn, clock, 1, [job("greenhouse", 1, posted_at="2027-01-08T00:00:00+00:00")], indeed_jobs=[])
    board = _row(conn, "greenhouse", 1)
    assert board["repost_of"] == _row(conn, "indeed", "k1")["id"]
    state = conn.execute("SELECT feed_state FROM job_feed_state WHERE id = ?", (board["id"],)).fetchone()[0]
    assert state == "repost"


def test_future_posted_date_still_ages_out_from_first_seen(conn):
    clock = Clock()
    _runs(conn, clock, 1, [], indeed_jobs=[job("indeed", "k1", posted_at="2027-06-01T00:00:00+00:00")])
    _runs(conn, clock, 30, [], indeed_jobs=[job("indeed", "k2")])
    assert _row(conn, "indeed", "k1")["closed_reason"] == "too_old"


def test_indeed_job_with_no_ats_copy_is_not_closed_by_the_ats_rule(conn):
    clock = Clock()
    _runs(conn, clock, 1, [job("greenhouse", 1, title="Data Analyst")], indeed_jobs=[job("indeed", "k1")])
    _runs(conn, clock, 3, [], indeed_jobs=[job("indeed", "k1")])
    assert _row(conn, "indeed", "k1")["listing_closed_at"] is None


def test_indeed_returning_nothing_at_all_is_a_failed_check(conn):
    clock = Clock()
    _runs(conn, clock, 1, [], indeed_jobs=[job("indeed", "k1")])
    _runs(conn, clock, 6, [], indeed_jobs=[])  # blocked Indeed often looks like empty results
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


# ---------------- Short links (grnh.se) ----------------


class ShortLinkFetcher(FakeFetcher):
    def __init__(self, redirects):
        super().__init__()
        self.redirects = redirects
        self.looked_up: list[str] = []

    def redirect_target(self, url):
        self.looked_up.append(url)
        value = self.redirects[url]
        if isinstance(value, Exception):
            raise value
        return value


def test_short_link_is_followed_to_its_board_harvested_and_matched_exactly(conn):
    lever_like = job("greenhouse", "77", company="Globex", title="Data Analyst")
    indeed_job = job("indeed", "k1", company="Globex", title="Data Analyst", apply_url="https://grnh.se/abc1us")
    fetcher = ShortLinkFetcher({"https://grnh.se/abc1us": (301, "https://job-boards.greenhouse.io/globex/jobs/77?gh_src=abc1us")})
    summary = run_feed(
        conn, fetcher, collect_fn=boards({("greenhouse", "globex"): [lever_like]}), indeed_fn=indeed_of([indeed_job])
    )
    assert summary.boards_added == ["greenhouse/globex"]
    assert (summary.short_links_looked_up, summary.short_links_to_boards) == (1, 1)
    stored = conn.execute("SELECT * FROM short_links").fetchone()
    assert (stored["url"], stored["http_status"]) == ("https://grnh.se/abc1us", 301)
    indeed_row = _row(conn, "indeed", "k1")
    assert indeed_row["apply_url"] == "https://grnh.se/abc1us"  # the stored link is untouched
    assert indeed_row["duplicate_of"] == _row(conn, "greenhouse", "77")["id"]


def test_short_link_is_looked_up_once_and_remembered(conn):
    clock = Clock()
    indeed_job = job("indeed", "k1", apply_url="https://grnh.se/abc1us")
    fetcher = ShortLinkFetcher({"https://grnh.se/abc1us": (301, "https://boards.greenhouse.io/acme/jobs/1")})
    for _ in range(3):
        clock.advance(days=1)
        run_feed(conn, fetcher, collect_fn=boards({("greenhouse", "acme"): [job("greenhouse", 1)]}),
                 indeed_fn=indeed_of([indeed_job]), now=clock)
    assert fetcher.looked_up == ["https://grnh.se/abc1us"]
    # Later runs still match it to the board copy through the remembered target.
    assert _row(conn, "indeed", "k1")["duplicate_of"] == _row(conn, "greenhouse", 1)["id"]


def test_failed_short_link_lookup_is_retried_next_run(conn):
    clock = Clock()
    indeed_job = job("indeed", "k1", apply_url="https://grnh.se/abc1us")
    fetcher = ShortLinkFetcher({"https://grnh.se/abc1us": FetchError("network error", url="u")})
    _runs_with(conn, clock, fetcher, [indeed_job])
    assert conn.execute("SELECT COUNT(*) FROM short_links").fetchone()[0] == 0
    fetcher.redirects["https://grnh.se/abc1us"] = (301, "https://acme.example/careers?gh_jid=1")
    _runs_with(conn, clock, fetcher, [indeed_job])
    assert fetcher.looked_up == ["https://grnh.se/abc1us"] * 2
    # A company careers page names no board: remembered, nothing harvested.
    assert conn.execute("SELECT target FROM short_links").fetchone()[0] == "https://acme.example/careers?gh_jid=1"
    assert conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0] == 1


def test_short_links_are_capped_per_run(conn, monkeypatch):
    import job_tracker.feed as feed

    monkeypatch.setattr(feed, "MAX_SHORT_LINKS_PER_RUN", 2)
    urls = [f"https://grnh.se/l{i}us" for i in range(5)]
    jobs = [job("indeed", f"k{i}", apply_url=u) for i, u in enumerate(urls)]
    fetcher = ShortLinkFetcher({u: (404, None) for u in urls})
    clock = Clock()
    _runs_with(conn, clock, fetcher, jobs)
    assert len(fetcher.looked_up) == 2
    _runs_with(conn, clock, fetcher, jobs)
    assert len(fetcher.looked_up) == 4 and len(set(fetcher.looked_up)) == 4


def test_short_link_host_off_limits_stops_the_lookups_for_the_run(conn):
    from job_tracker.fetch import RobotsDisallowed

    urls = [f"https://grnh.se/l{i}us" for i in range(3)]
    fetcher = ShortLinkFetcher({u: RobotsDisallowed("no", url=u) for u in urls})
    _runs_with(conn, Clock(), fetcher, [job("indeed", f"k{i}", apply_url=u) for i, u in enumerate(urls)])
    assert len(fetcher.looked_up) == 1


def test_a_fetcher_without_redirect_support_skips_short_links(conn):
    summary = run_feed(conn, FakeFetcher(), collect_fn=boards({}),
                       indeed_fn=indeed_of([job("indeed", "k1", apply_url="https://grnh.se/abc1us")]))
    assert summary.short_links_looked_up == 0 and summary.status == "ok"


def test_dry_run_looks_up_short_links_without_storing(conn):
    fetcher = ShortLinkFetcher({"https://grnh.se/abc1us": (301, "https://boards.greenhouse.io/newco/jobs/5")})
    summary = dry_run([], fetcher, collect_fn=boards({}),
                      indeed_fn=indeed_of([job("indeed", "k1", company="NewCo", apply_url="https://grnh.se/abc1us")]))
    assert summary.boards_added == ["greenhouse/newco"]
    assert summary.short_links_looked_up == 1


def _runs_with(conn, clock, fetcher, indeed_jobs):
    clock.advance(days=1)
    return run_feed(conn, fetcher, collect_fn=boards({}), indeed_fn=indeed_of(indeed_jobs), now=clock)


def test_blocked_short_link_answer_is_not_remembered(conn):
    clock = Clock()
    indeed_job = job("indeed", "k1", apply_url="https://grnh.se/abc1us")
    fetcher = ShortLinkFetcher({"https://grnh.se/abc1us": (403, None)})
    _runs_with(conn, clock, fetcher, [indeed_job])
    assert conn.execute("SELECT COUNT(*) FROM short_links").fetchone()[0] == 0
    fetcher.redirects["https://grnh.se/abc1us"] = (404, None)
    _runs_with(conn, clock, fetcher, [indeed_job])
    _runs_with(conn, clock, fetcher, [indeed_job])
    assert len(fetcher.looked_up) == 2  # the 404 is kept, so the third run doesn't ask again


def test_cli_dry_run_reuses_short_links_a_real_run_stored(tmp_path):
    path = tmp_path / "cli.db"
    conn = db.connect(path)
    db.save_short_link(conn, "https://grnh.se/abc1us", "https://boards.greenhouse.io/newco/jobs/5", http_status=301)
    conn.close()
    assert cli._stored_short_links(path) == {"https://grnh.se/abc1us": "https://boards.greenhouse.io/newco/jobs/5"}
    assert cli._stored_short_links(tmp_path / "missing.db") == {}
    assert not (tmp_path / "missing.db").exists()


def test_short_link_pointing_at_another_short_link_is_followed(conn):
    fetcher = ShortLinkFetcher({
        "http://grnh.se/abc1us": (301, "https://grnh.se/abc1us"),
        "https://grnh.se/abc1us": (301, "https://boards.greenhouse.io/acme/jobs/1"),
    })
    _runs_with(conn, Clock(), fetcher, [job("indeed", "k1", apply_url="http://grnh.se/abc1us")])
    assert conn.execute("SELECT target FROM short_links").fetchone()[0] == "https://boards.greenhouse.io/acme/jobs/1"


def test_short_link_loop_is_not_remembered(conn):
    fetcher = ShortLinkFetcher({
        "https://grnh.se/a": (301, "https://grnh.se/b"),
        "https://grnh.se/b": (301, "https://grnh.se/a"),
    })
    _runs_with(conn, Clock(), fetcher, [job("indeed", "k1", apply_url="https://grnh.se/a")])
    assert conn.execute("SELECT COUNT(*) FROM short_links").fetchone()[0] == 0
