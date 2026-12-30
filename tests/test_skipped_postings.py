"""Postings a board lists without a link, an id or a title, on the four job systems that answer with the
whole board at once (Workday's are in test_workday.py): skipped, logged, and never the reason a stored
job is closed."""

from __future__ import annotations

import pytest

from job_tracker import db
from job_tracker.feed import run_feed

from .conftest import FakeFetcher, every_company

ID = {"greenhouse": "id", "lever": "id", "ashby": "id", "workable": "shortcode"}
TITLE = {"greenhouse": "title", "lever": "text", "ashby": "title", "workable": "title"}
LINK = {"greenhouse": "absolute_url", "lever": "hostedUrl", "ashby": "jobUrl", "workable": "url"}


def row(ats: str, n: int, *without: str) -> dict:
    out = {"id": (ID[ats], f"j{n}"), "title": (TITLE[ats], f"Software Engineer, Team {n}"), "link": (LINK[ats], f"https://example.com/{n}")}
    return dict(v for k, v in out.items() if k not in without)


@pytest.fixture(params=list(ID))
def ats(request):
    return request.param


@pytest.fixture
def conn(tmp_path, ats):
    c = db.connect(tmp_path / "s.db")
    db.sync_seed_companies(c, [{"name": "Acme", "ats": ats, "slug": "acme"}])
    yield c
    c.close()


def run(conn, ats, *rows):
    run_feed(conn, FakeFetcher(list(rows) if ats == "lever" else {"jobs": list(rows)}), sources=[ats], pick=every_company)
    return conn.execute("SELECT * FROM run_sources ORDER BY id DESC LIMIT 1").fetchone()


def missed(conn) -> dict:
    return dict(conn.execute("SELECT external_id, missed_runs FROM jobs ORDER BY 1").fetchall())


@pytest.mark.parametrize("without", [("link",), ("id",), ("title",), ("id", "link"), ("title", "link")])
def test_the_stored_job_it_could_be_stays_open(conn, ats, without, caplog):
    run(conn, ats, *(row(ats, n) for n in range(4)))
    for _ in range(db.MISSED_RUNS_TO_CLOSE):
        read = run(conn, ats, row(ats, 0, *without), row(ats, 2), row(ats, 3))
    assert (read["complete"], read["note"]) == (1, None)
    assert missed(conn) == {"j0": 0, "j1": 3, "j2": 0, "j3": 0}
    closed = [r[0] for r in conn.execute("SELECT external_id FROM jobs WHERE listing_closed_at IS NOT NULL")]
    assert closed == ["j1"]
    assert conn.execute("SELECT url FROM jobs WHERE external_id = 'j0'").fetchone()[0] == "https://example.com/0"
    assert "skipped a posting without a link" in caplog.text


@pytest.mark.parametrize("bad", ["not a posting", {}])
def test_one_that_says_nothing_could_be_any_job(conn, ats, bad):
    run(conn, ats, *(row(ats, n) for n in range(3)))
    assert run(conn, ats, bad, row(ats, 2))["complete"] == 1
    assert missed(conn) == {"j0": 0, "j1": 0, "j2": 0}


def test_one_with_no_id_and_a_new_title_could_be_any_job(conn, ats):
    run(conn, ats, *(row(ats, n) for n in range(3)))
    retitled = {**row(ats, 0, "id", "link"), TITLE[ats]: "Platform Engineer"}
    assert run(conn, ats, retitled, row(ats, 2))["complete"] == 1
    assert missed(conn) == {"j0": 0, "j1": 0, "j2": 0}


def test_two_are_let_pass_and_three_make_the_read_partial(conn, ats):
    run(conn, ats, *(row(ats, n) for n in range(3)))
    two = run(conn, ats, row(ats, 2), *(row(ats, 90 + n, "link") for n in range(2)))
    assert two["complete"] == 1 and missed(conn) == {"j0": 1, "j1": 1, "j2": 0}
    three = run(conn, ats, row(ats, 2), *(row(ats, 90 + n, "link") for n in range(3)))
    assert (three["complete"], three["note"]) == (0, "3 postings had no link, id or title")
    assert missed(conn) == {"j0": 1, "j1": 1, "j2": 0}


def test_a_posting_listed_twice_needs_only_one_link(conn, ats):
    read = run(conn, ats, row(ats, 0), row(ats, 0, "link"))
    assert read["complete"] == 1 and read["jobs_found"] == 1


def test_an_unlisted_ashby_posting_isnt_a_skipped_one(tmp_path):
    from job_tracker.collectors import ashby

    jobs = ashby.collect("acme", FakeFetcher({"jobs": [{**row("ashby", n, "title"), "isListed": False} for n in range(5)]}))
    assert (list(jobs), jobs.note, jobs.skipped) == ([], None, ())
