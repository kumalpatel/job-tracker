"""Dedupe across sources and "never show twice, never apply twice" (SPEC.md Pipeline).

Pure matching rules first, then the same rules end to end through run_feed and the database.
"""

import pytest

from job_tracker import db
from job_tracker.collectors.indeed import IndeedResult
from job_tracker.dedupe import Record, company_key, link_records, location_keys, title_key, titles_match
from job_tracker.feed import run_feed
from job_tracker.models import NormalizedJob

from .conftest import FakeFetcher

T0 = "2026-12-01T12:00:00+00:00"


def rec(id, source="greenhouse", title="Software Engineer", company="Acme", locations=("Phoenix, AZ",), **kw):
    base = dict(
        id=id,
        source=source,
        ats=None if source == "indeed" else source,
        external_id=str(id),
        company=company,
        title=title,
        locations=tuple(locations),
        remote=False,
        apply_url=None,
        status="new",
        status_changed_at=T0,
        first_seen_at=T0,
        company_slug=None if source == "indeed" else "acme",
    )
    return Record(**{**base, **kw})


# ---------------- Normalizing ----------------


@pytest.mark.parametrize(
    "a, b",
    [("Acme, Inc.", "acme"), ("The Acme Company", "Acme"), ("Acme LLC", "ACME"), ("Acme Corp.", "Acme Corporation")],
)
def test_company_names_normalize_together(a, b):
    assert company_key(a) == company_key(b)


@pytest.mark.parametrize(
    "a, b, same",
    [
        ("Software Engineer", "Software Engineer (Remote)", True),
        ("Front-End Engineer", "Frontend Engineer", True),
        ("Full Stack Developer", "Full-Stack Developer", True),
        ("Backend Engineer, Payments", "Payments Backend Engineer", True),  # word order
        ("Account Excecutive", "Account Executive", True),  # typo
        ("Sr. Data Engineer", "Senior Data Engineer", True),
        ("Software Engineer I", "Software Engineer II", False),  # level words differ
        ("Software Engineer L2", "Software Engineer L3", False),
        ("Risk Engineering", "Risk Data Engineering", False),  # a word added
        ("Frontend Engineer", "Backend Engineer", False),
        ("Software Engineer, Ads", "Software Engineer, Search", False),
        ("Technician (1st Shift)", "Technician (2nd Shift)", False),
        ("データエンジニア", "ソフトウェアエンジニア", False),  # other scripts normalize to nothing
    ],
)
def test_titles_match(a, b, same):
    assert titles_match(title_key(a), title_key(b)) is same


def test_remote_is_keyed_by_country():
    assert location_keys(["Remote - US"], False) == location_keys(["Remote"], False) == location_keys(["Remote - AZ"], False)
    assert location_keys(["Remote - Canada"], False) != location_keys(["Remote - US"], False)
    assert location_keys(["Toronto, Canada"], True) != location_keys(["Remote - US"], False)


# ---------------- Clustering ----------------


def test_indeed_copy_is_a_duplicate_of_the_ats_copy():
    ats = rec(1)
    ind = rec(2, source="indeed", company="Acme Inc.", locations=("Phoenix, AZ",))
    links = link_records([ind, ats])
    assert links.duplicate_of == {2: 1} and links.repost_of == {}


def test_ats_wins_even_when_indeed_was_seen_first():
    ind = rec(1, source="indeed", first_seen_at="2026-11-01T00:00:00+00:00")
    ats = rec(2, first_seen_at="2026-12-01T00:00:00+00:00")
    assert link_records([ind, ats]).duplicate_of == {1: 2}


def test_exact_link_through_the_apply_url_needs_no_title_match():
    ats = rec(1, title="Software Engineer, Payments Platform", external_id="4455")
    ind = rec(
        2,
        source="indeed",
        company="Totally Different Name",
        title="SWE - Payments",
        locations=("Somewhere, TX",),
        apply_url="https://boards.greenhouse.io/acme/jobs/4455",
    )
    assert link_records([ats, ind]).duplicate_of == {2: 1}


def test_different_company_never_matches():
    assert link_records([rec(1), rec(2, source="indeed", company="Globex")]).duplicate_of == {}


def test_same_title_in_different_cities_is_two_jobs():
    assert link_records([rec(1), rec(2, locations=("Denver, CO",))]).duplicate_of == {}


def test_remote_us_and_remote_canada_are_two_jobs():
    links = link_records([rec(1, locations=("Remote - Canada",)), rec(2, locations=("Remote - US",))])
    assert links.duplicate_of == {}


def test_acted_on_indeed_copy_keeps_its_status_and_the_ats_copy_links_to_it():
    ind = rec(1, source="indeed", status="applied", status_changed_at="2026-12-02T00:00:00+00:00")
    ats = rec(2, first_seen_at="2026-12-05T00:00:00+00:00")
    links = link_records([ind, ats])
    assert links.duplicate_of == {2: 1}  # other source: hidden copy of the job you applied to


def test_new_posting_of_an_applied_job_is_a_repost():
    applied = rec(1, status="applied", status_changed_at="2026-12-01T00:00:00+00:00")
    again = rec(2, first_seen_at="2027-01-15T00:00:00+00:00", title="Software Engineer ")
    assert link_records([applied, again]).repost_of == {2: 1}


def test_repost_after_90_days_is_a_new_job():
    applied = rec(1, status="skipped", status_changed_at="2026-01-01T00:00:00+00:00")
    later = rec(2, first_seen_at="2026-04-02T00:00:00+00:00")
    links = link_records([applied, later])
    assert links.repost_of == {} and links.duplicate_of == {}


def test_matching_is_against_the_canonical_only_so_it_cannot_chain():
    a = rec(1, title="Software Engineer, Payments")
    b = rec(2, title="Software Engineer, Payment")  # typo-close to a
    c = rec(3, title="Software Engineer, Pavement")  # close to b, not to a
    links = link_records([a, b, c])
    assert links.duplicate_of == {2: 1}


def test_an_acted_record_is_never_hidden_as_a_duplicate():
    saved = rec(1, source="indeed", status="saved", status_changed_at="2026-12-02T00:00:00+00:00")
    applied = rec(2, status="applied", status_changed_at="2026-12-03T00:00:00+00:00")
    links = link_records([saved, applied])
    assert 1 not in links.duplicate_of and 2 not in links.duplicate_of
    assert links.repost_of == {2: 1}


def test_exact_copy_from_another_source_links_even_long_after_you_acted():
    applied = rec(1, status="applied", status_changed_at="2026-01-02T00:00:00+00:00", external_id="111")
    ind = rec(
        2, source="indeed", first_seen_at="2026-05-01T00:00:00+00:00",
        apply_url="https://boards.greenhouse.io/acme/jobs/111",
    )  # fmt: skip
    assert link_records([applied, ind]).duplicate_of == {2: 1}


def test_copy_of_a_still_open_acted_job_from_another_source_links_after_90_days():
    skipped = rec(1, status="skipped", status_changed_at="2026-01-02T00:00:00+00:00")
    ind = rec(2, source="indeed", first_seen_at="2026-06-01T00:00:00+00:00")
    assert link_records([skipped, ind]).duplicate_of == {2: 1}


def test_new_posting_on_another_source_after_the_acted_listing_closed_is_a_repost():
    applied = rec(1, status="applied", status_changed_at="2026-12-01T00:00:00+00:00", listing_open=False)
    ind = rec(2, source="indeed", first_seen_at="2026-12-20T00:00:00+00:00")
    links = link_records([applied, ind])
    assert links.repost_of == {2: 1} and links.duplicate_of == {}


def test_a_copy_that_passes_the_filters_is_never_hidden_behind_one_that_fails():
    ats = rec(1, locations=("Chandler, Onsite",), passes_filters=False)
    ind = rec(2, source="indeed", locations=("Chandler, AZ",))
    assert link_records([ats, ind]).duplicate_of == {1: 2}


def test_a_daily_copy_is_never_hidden_behind_one_worth_moving_for():
    """Both pass, but the local or remote copy wins over the one elsewhere in the US (which the
    ATS preference would otherwise pick), so turning Worth moving for on never empties the daily feed."""
    ats = rec(1, locations=("Denver, CO", "Phoenix, AZ"), needs_move=True)
    ind = rec(2, source="indeed", locations=("Phoenix, AZ",))
    assert link_records([ats, ind]).duplicate_of == {1: 2}
    # And one worth moving for still wins over a copy that fails.
    failing = rec(3, locations=("Denver, CO",), passes_filters=False)
    moving = rec(4, source="indeed", locations=("Denver, CO",), needs_move=True)
    assert link_records([failing, moving]).duplicate_of == {3: 4}


def test_same_city_in_different_states_is_two_jobs():
    assert link_records([rec(1, locations=("Peoria, IL",)), rec(2, locations=("Peoria, AZ",))]).duplicate_of == {}
    assert link_records([rec(1, locations=("Peoria, Illinois",)), rec(2, locations=("Peoria, IL",))]).duplicate_of == {2: 1}
    assert link_records([rec(1, locations=("Phoenix",)), rec(2, locations=("Phoenix, AZ",))]).duplicate_of == {2: 1}


def test_moving_an_applied_job_along_does_not_flip_its_links():
    a = rec(1, status="interviewing", acted_at="2026-12-01T00:00:00+00:00", status_changed_at="2026-12-10T00:00:00+00:00")
    b = rec(2, status="skipped", acted_at="2026-12-05T00:00:00+00:00", status_changed_at="2026-12-05T00:00:00+00:00")
    assert link_records([a, b]).repost_of == {2: 1}


def test_timestamps_without_a_zone_are_read_as_utc():
    applied = rec(1, status="applied", status_changed_at="2026-12-01 10:00:00")
    again = rec(2, first_seen_at="2026-12-15T00:00:00+00:00")
    assert link_records([applied, again]).repost_of == {2: 1}


def test_unknown_company_never_matches_on_name():
    a = rec(1, source="indeed", company="Unknown company")
    b = rec(2, source="indeed", company="Unknown company")
    assert link_records([a, b]).duplicate_of == {}


# ---------------- Through the database ----------------


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "dedupe.db")
    db.sync_seed_companies(c, [{"name": "Acme", "ats": "greenhouse", "slug": "acme"}])
    yield c
    c.close()


def gh(n, title="Software Engineer", **kw):
    return NormalizedJob(
        source="greenhouse", ats="greenhouse", external_id=str(n), company="Acme", title=title,
        locations=("Phoenix, AZ",), employment_type="full_time", **kw,
    )  # fmt: skip


def ind(key, title="Software Engineer", company="Acme", **kw):
    return NormalizedJob(
        source="indeed", ats=None, external_id=key, company=company, title=title,
        locations=("Phoenix, AZ",), employment_type="full_time", **kw,
    )  # fmt: skip


class Clock:
    def __init__(self, start="2026-12-01T12:00:00+00:00"):
        from datetime import datetime

        self.t = datetime.fromisoformat(start)

    def __call__(self):
        return self.t.isoformat(timespec="seconds")

    def advance(self, **kw):
        from datetime import timedelta

        self.t += timedelta(**kw)


def run(conn, board_jobs, indeed_jobs, clock):
    return run_feed(
        conn,
        FakeFetcher(),
        collect_fn=lambda ats, slug, f, name: list(board_jobs),
        indeed_fn=lambda: IndeedResult(jobs=list(indeed_jobs), searches_run=1),
        now=clock,
    )


def job_row(conn, source, external_id):
    return conn.execute("SELECT * FROM jobs WHERE source = ? AND external_id = ?", (source, external_id)).fetchone()


def set_status(conn, source, external_id, status, at):
    with conn:
        conn.execute(
            "UPDATE jobs SET status = ?, status_changed_at = ? WHERE source = ? AND external_id = ?",
            (status, at, source, external_id),
        )


def test_same_job_on_indeed_and_greenhouse_shows_once_as_the_ats_copy(conn):
    summary = run(conn, [gh(1)], [ind("k1")], Clock())
    a, i = job_row(conn, "greenhouse", "1"), job_row(conn, "indeed", "k1")
    assert a["duplicate_of"] is None and i["duplicate_of"] == a["id"]
    stages = {s.source: s for s in summary.stages}
    assert (stages["indeed"].found, stages["indeed"].after_dedupe, stages["indeed"].new) == (1, 0, 0)
    assert (stages["greenhouse"].found, stages["greenhouse"].after_dedupe, stages["greenhouse"].new) == (1, 1, 1)


@pytest.mark.parametrize("status", ["saved", "applied", "skipped"])
def test_acted_on_job_seen_again_never_comes_back_as_new(conn, status):
    clock = Clock()
    run(conn, [gh(1)], [], clock)
    set_status(conn, "greenhouse", "1", status, clock())
    clock.advance(days=1)
    summary = run(conn, [gh(1)], [], clock)
    row = job_row(conn, "greenhouse", "1")
    assert row["status"] == status
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1
    assert summary.stages[0].new == 0


@pytest.mark.parametrize("status", ["saved", "applied", "skipped"])
def test_acted_on_job_found_again_on_another_source_never_comes_back_as_new(conn, status):
    clock = Clock()
    run(conn, [gh(1)], [], clock)
    set_status(conn, "greenhouse", "1", status, clock())
    clock.advance(days=2)
    summary = run(conn, [gh(1)], [ind("k1", company="ACME, Inc.")], clock)
    i = job_row(conn, "indeed", "k1")
    assert i["duplicate_of"] == job_row(conn, "greenhouse", "1")["id"]
    assert {s.source: s.new for s in summary.stages} == {"greenhouse": 0, "indeed": 0}


@pytest.mark.parametrize("status", ["saved", "applied", "skipped"])
def test_repost_links_to_the_earlier_record_instead_of_being_new(conn, status):
    clock = Clock()
    run(conn, [gh(1, title="Software Engineer, Payments")], [], clock)
    set_status(conn, "greenhouse", "1", status, clock())
    clock.advance(days=30)
    # The old posting is gone; the company posts it again with a new id and a slightly different title.
    summary = run(conn, [gh(2, title="Payments Software Engineer")], [], clock)
    old, new = job_row(conn, "greenhouse", "1"), job_row(conn, "greenhouse", "2")
    assert new["repost_of"] == old["id"]
    assert new["duplicate_of"] is None
    assert old["status"] == status
    gh_stage = next(s for s in summary.stages if s.source == "greenhouse")
    assert gh_stage.after_dedupe == 1 and gh_stage.new == 0  # shown with a label, not as new


def test_repost_more_than_90_days_later_is_new_again(conn):
    clock = Clock()
    run(conn, [gh(1)], [], clock)
    set_status(conn, "greenhouse", "1", "skipped", clock())
    clock.advance(days=91)
    summary = run(conn, [gh(2)], [], clock)
    assert job_row(conn, "greenhouse", "2")["repost_of"] is None
    assert next(s for s in summary.stages if s.source == "greenhouse").new == 1


def test_indeed_job_you_saved_keeps_its_record_when_the_ats_copy_appears(conn):
    clock = Clock()
    run(conn, [], [ind("k1")], clock)
    set_status(conn, "indeed", "k1", "saved", clock())
    clock.advance(days=1)
    run(conn, [gh(1)], [ind("k1")], clock)
    i, a = job_row(conn, "indeed", "k1"), job_row(conn, "greenhouse", "1")
    assert i["status"] == "saved" and i["duplicate_of"] is None
    assert a["duplicate_of"] == i["id"]


def feed_state(conn, source, external_id):
    return conn.execute(
        "SELECT f.feed_state FROM job_feed_state f JOIN jobs j USING (id) WHERE j.source = ? AND j.external_id = ?",
        (source, external_id),
    ).fetchone()[0]


@pytest.mark.parametrize("status", ["saved", "applied", "skipped"])
def test_feed_state_never_shows_an_acted_job_or_its_copies_as_new(conn, status):
    clock = Clock()
    run(conn, [gh(1, title="Software Engineer, Payments")], [], clock)
    assert feed_state(conn, "greenhouse", "1") == "new"
    set_status(conn, "greenhouse", "1", status, clock())
    clock.advance(days=1)
    run(conn, [gh(1, title="Software Engineer, Payments")], [ind("k1", title="Software Engineer, Payments")], clock)
    clock.advance(days=5)
    run(conn, [gh(2, title="Payments Software Engineer")], [], clock)  # old posting gone, reposted
    assert feed_state(conn, "greenhouse", "1") == "acted"
    assert feed_state(conn, "indeed", "k1") == "duplicate"
    assert feed_state(conn, "greenhouse", "2") == "repost"
