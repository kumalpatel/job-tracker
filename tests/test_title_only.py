"""New jobs that fit no role family are stored without their description; nothing stored is blanked."""

import pytest

from job_tracker import db, filters
from job_tracker.models import NormalizedJob


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    yield c
    c.close()


def job(title, source="greenhouse", **kw):
    return NormalizedJob(
        source=source, ats=None if source == "indeed" else source, external_id=kw.pop("n", "1"), company="Acme", title=title,
        **{"locations": ("Phoenix, AZ",), "salary_min": 50000.0, "url": "https://x.test/1", "posted_at": "2026-12-26T00:00:00+00:00", "description": "The whole text.", **kw},
    )  # fmt: skip


def store(conn, *jobs):
    db.upsert_jobs(conn, jobs, run_id=db.start_run(conn), company_id=None)
    return conn.execute("SELECT * FROM jobs ORDER BY id").fetchall()


@pytest.mark.parametrize("title", ["Registered Nurse", "Account Executive", "Mechanical Engineer"])
def test_a_job_outside_the_role_families_keeps_everything_but_its_description(conn, title):
    (r,) = store(conn, job(title))
    assert r["description"] == ""
    assert (r["title"], r["company"], r["locations"], r["salary_min"], r["url"], r["posted_at"]) == (
        title, "Acme", '["Phoenix, AZ"]', 50000.0, "https://x.test/1", "2026-12-26T00:00:00+00:00",
    )  # fmt: skip


@pytest.mark.parametrize("title", ["Software Engineer", "Senior Data Engineer", "Sales Engineer", "Embedded Firmware Engineer", "Help Desk Technician"])
def test_a_job_in_a_role_family_keeps_its_description_even_if_the_filters_hide_it(conn, title):
    assert store(conn, job(title))[0]["description"] == "The whole text."


def test_indeed_jobs_keep_theirs_whatever_the_title(conn):
    assert store(conn, job("Registered Nurse", source="indeed"))[0]["description"] == "The whole text."


@pytest.mark.parametrize("again", ["The whole text.", "A new text.", "", " \n"])
def test_a_description_already_stored_is_never_blanked(conn, again):
    store(conn, job("Registered Nurse"))
    with conn:
        conn.execute("UPDATE jobs SET description = 'Stored before this rule.'")
    assert store(conn, job("Registered Nurse", description=again))[0]["description"] == "Stored before this rule."


def test_a_tech_job_isnt_blanked_by_an_empty_answer_or_a_new_title(conn):
    store(conn, job("Software Engineer"))
    assert store(conn, job("Software Engineer", description=""))[0]["description"] == "The whole text."
    assert store(conn, job("Software Engineer", description=" \n"))[0]["description"] == "The whole text."
    assert store(conn, job("Office Manager"))[0]["description"] == "The whole text."
    assert store(conn, job("Software Engineer", description="Edited."))[0]["description"] == "Edited."


def test_a_new_role_rule_gets_the_description_back_on_the_next_read_and_dropping_it_keeps_it(conn, monkeypatch):
    assert store(conn, job("Registered Nurse"))[0]["description"] == ""
    real = filters.role_family
    monkeypatch.setattr(filters, "role_family", lambda t: "software" if t == "Registered Nurse" else real(t))
    assert store(conn, job("Registered Nurse"))[0]["description"] == "The whole text."
    monkeypatch.setattr(filters, "role_family", real)
    assert store(conn, job("Registered Nurse"))[0]["description"] == "The whole text."


def test_a_board_result_is_stored_the_same_way(conn):
    db.sync_seed_companies(conn, [{"name": "Acme", "ats": "greenhouse", "slug": "acme"}])
    run = db.start_run(conn)
    new = db.record_board_result(
        conn, run, company_id=1, source="greenhouse", started_at="t", duration_ms=1,
        jobs=[job("Registered Nurse"), job("Software Engineer", n="2")],
    )  # fmt: skip
    assert new == 2
    assert [r["description"] for r in conn.execute("SELECT description FROM jobs ORDER BY id")] == ["", "The whole text."]
