"""run_feed orchestration and the run_feed.py CLI, with fake collectors and fetchers (no network)."""

import json

import pytest

import run_feed as cli
from job_tracker import db
from job_tracker.feed import run_feed
from job_tracker.fetch import BoardNotFound, RobotsDisallowed
from job_tracker.models import CollectorError, NormalizedJob

from .conftest import FakeFetcher, every_company, load_fixture


def njob(ats, slug, n):
    return NormalizedJob(source=ats, ats=ats, external_id=f"{slug}-{n}", company=slug, title=f"Job {n}")


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "feed.db")
    db.sync_seed_companies(
        c,
        [
            {"name": "Good", "ats": "greenhouse", "slug": "good"},
            {"name": "Gone", "ats": "lever", "slug": "gone"},
            {"name": "Odd", "ats": "ashby", "slug": "odd"},
            {"name": "Blocked", "ats": "workable", "slug": "blocked"},
        ],
    )
    yield c
    c.close()


def fake_collect(ats, slug, fetcher, name):
    if slug == "good":
        return [njob(ats, slug, 1), njob(ats, slug, 2)]
    if slug == "gone":
        raise BoardNotFound("404", url="u", status=404)
    if slug == "odd":
        raise CollectorError("ashby: expected a list")
    if slug == "blocked":
        raise RobotsDisallowed("no", url="u")
    raise AssertionError(slug)


def test_one_bad_board_does_not_stop_the_run(conn):
    summary = run_feed(conn, FakeFetcher(), collect_fn=fake_collect)
    assert summary.status == "partial"
    assert (summary.companies_checked, summary.jobs_found, summary.jobs_new) == (4, 2, 2)
    assert len(summary.errors) == 3

    run = conn.execute("SELECT * FROM runs").fetchone()
    assert (run["status"], run["companies_checked"], run["jobs_found"], run["jobs_new"], run["errors"]) == (
        "partial",
        4,
        2,
        2,
        3,
    )
    assert run["finished_at"] is not None

    rows = {
        r["slug"]: r
        for r in conn.execute(
            "SELECT c.slug, s.ok, s.jobs_found, s.http_status, s.error FROM run_sources s JOIN companies c ON c.id = s.company_id"
        )
    }
    assert rows["good"]["ok"] == 1 and rows["good"]["jobs_found"] == 2
    assert rows["gone"]["http_status"] == 404 and "board not found" in rows["gone"]["error"]
    assert "unexpected response" in rows["odd"]["error"]
    assert "robots.txt" in rows["blocked"]["error"]

    companies = {r["slug"]: r for r in conn.execute("SELECT * FROM companies")}
    assert companies["good"]["last_job_count"] == 2 and companies["good"]["last_error"] is None
    assert companies["gone"]["last_error"] and companies["gone"]["last_checked_at"]


def test_second_run_finds_nothing_new(conn):
    run_feed(conn, FakeFetcher(), collect_fn=fake_collect)
    summary = run_feed(conn, FakeFetcher(), collect_fn=fake_collect, pick=every_company)
    assert (summary.jobs_found, summary.jobs_new) == (2, 0)
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 2


def test_all_boards_failing_is_a_failed_run(conn):
    def broken(*a):
        raise BoardNotFound("404", url="u", status=404)

    assert run_feed(conn, FakeFetcher(), collect_fn=broken).status == "failed"


def test_unexpected_crash_in_a_collector_is_logged_not_raised(conn):
    def crash(ats, slug, fetcher, name):
        if slug == "good":
            raise KeyError("boom")
        return []

    summary = run_feed(conn, FakeFetcher(), collect_fn=crash)
    assert summary.status == "partial"
    assert "KeyError" in summary.errors[0]


def test_interrupt_still_closes_the_run(conn):
    def interrupt(*a):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run_feed(conn, FakeFetcher(), collect_fn=interrupt)
    run = conn.execute("SELECT * FROM runs").fetchone()
    assert (run["status"], run["error"]) == ("failed", "interrupted")
    assert run["finished_at"] is not None


# ---------------- CLI ----------------


@pytest.fixture
def companies_file(tmp_path):
    path = tmp_path / "companies.yaml"
    path.write_text(
        "companies:\n"
        "  - { name: Airtable, ats: greenhouse, slug: airtable, tags: [remote-friendly] }\n"
        "  - { name: Hugging Face, ats: workable, slug: huggingface }\n"
        "  - { name: Missing, ats: lever, slug: missing }\n"
    )
    return path


def fixture_fetcher():
    return FakeFetcher(
        by_url={
            "https://boards-api.greenhouse.io/v1/boards/airtable/jobs?content=true&pay_transparency=true": load_fixture(
                "greenhouse_airtable.json"
            ),
            "https://apply.workable.com/api/v1/widget/accounts/huggingface?details=true": load_fixture(
                "workable_huggingface.json"
            ),
            "https://api.lever.co/v0/postings/missing?mode=json": BoardNotFound("404", url="u", status=404),
        }
    )


def test_cli_stores_jobs_from_saved_samples(tmp_path, companies_file):
    path = tmp_path / "cli.db"
    code = cli.main(["--db", str(path), "--companies", str(companies_file)], fetcher_factory=fixture_fetcher, indeed_fn=None)
    assert code == 0  # partial is not a failure
    conn = db.connect(path)
    jobs = conn.execute("SELECT source, company, title, status, locations FROM jobs ORDER BY id").fetchall()
    assert [(j["source"], j["company"]) for j in jobs] == [
        ("greenhouse", "Airtable"),
        ("greenhouse", "Airtable"),
        ("workable", "Hugging Face"),
        ("workable", "Hugging Face"),
    ]
    assert {j["status"] for j in jobs} == {"new"}
    assert json.loads(jobs[0]["locations"]) == ["Remote - US"]
    run = conn.execute("SELECT status, jobs_found, jobs_new, errors FROM runs").fetchone()
    assert tuple(run) == ("partial", 4, 4, 1)
    conn.close()


def test_cli_dry_run_writes_nothing(tmp_path, companies_file):
    path = tmp_path / "dry.db"
    code = cli.main(["--db", str(path), "--companies", str(companies_file), "--dry-run"], fetcher_factory=fixture_fetcher, indeed_fn=None)
    assert code == 0
    assert not path.exists()


def test_cli_bad_companies_file(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("companies:\n  - { name: X, ats: workday, slug: x }\n")
    assert cli.main(["--db", str(tmp_path / "x.db"), "--companies", str(bad)], fetcher_factory=FakeFetcher, indeed_fn=None) == 2
    assert not (tmp_path / "x.db").exists()


def test_db_error_on_one_board_does_not_stop_the_run(conn, monkeypatch):
    import sqlite3

    real = db.record_board_result
    calls = {"n": 0}

    def flaky(c, run_id, **kw):
        calls["n"] += 1
        if calls["n"] == 1:  # first board's save fails (e.g. "database is locked")
            raise sqlite3.OperationalError("database is locked")
        return real(c, run_id, **kw)

    monkeypatch.setattr(db, "record_board_result", flaky)
    summary = run_feed(conn, FakeFetcher(), collect_fn=fake_collect)
    assert summary.companies_checked == 4
    assert summary.jobs_found == 0  # "good" was the one that failed to save
    assert any("could not save jobs" in e for e in summary.errors)
    sources = conn.execute("SELECT ok, error FROM run_sources ORDER BY id").fetchall()
    assert len(sources) == 4  # the failure itself was recorded on the retry
    assert "database is locked" in sources[0]["error"]


def test_system_exit_closes_the_run_as_interrupted(conn):
    def term(*a):
        raise SystemExit(143)

    with pytest.raises(SystemExit):
        run_feed(conn, FakeFetcher(), collect_fn=term)
    run = conn.execute("SELECT status, error FROM runs").fetchone()
    assert tuple(run) == ("failed", "interrupted")


@pytest.mark.parametrize("make_bad", ["file_as_dir", "not_sqlite", "directory"])
def test_cli_unusable_db_path_is_a_clean_error(tmp_path, companies_file, make_bad):
    if make_bad == "file_as_dir":
        (tmp_path / "f").write_text("x")
        path = tmp_path / "f" / "x.db"
    elif make_bad == "not_sqlite":
        path = tmp_path / "junk.db"
        path.write_text("this is not sqlite " * 100)
    else:
        path = tmp_path / "adir"
        path.mkdir()
    assert cli.main(["--db", str(path), "--companies", str(companies_file)], fetcher_factory=fixture_fetcher, indeed_fn=None) == 2


def test_cli_sigterm_handler_is_restored(tmp_path, companies_file):
    import signal

    before = signal.getsignal(signal.SIGTERM)
    cli.main(["--db", str(tmp_path / "s.db"), "--companies", str(companies_file)], fetcher_factory=fixture_fetcher, indeed_fn=None)
    assert signal.getsignal(signal.SIGTERM) is before


def test_run_reports_progress_and_run_id(conn):
    seen: list[tuple] = []
    ids: list[int] = []
    summary = run_feed(conn, FakeFetcher({"jobs": []}), progress=lambda *a: seen.append(a), on_run_id=ids.append)
    assert ids == [summary.run_id]
    boards = [s for s in seen if s[0] == "boards"]
    assert boards and boards[0][1] == 0 and all(s[2] == len(boards) for s in boards)
    assert seen[-1] == ("processing", None, None)


def test_cli_run_leaves_a_finished_progress_file(tmp_path, companies_file):
    from job_tracker import runlock

    dbfile = tmp_path / "p.db"
    code = cli.main(["--db", str(dbfile), "--companies", str(companies_file), "--resume", str(tmp_path / "none.md")],
                    fetcher_factory=fixture_fetcher, indeed_fn=None)
    state = runlock.read_progress(runlock.progress_path(dbfile))
    assert state["state"] == "finished"
    assert state["exit_code"] == code
    assert state["run_id"] == 1
    assert state["kind"] == "collect"


@pytest.mark.parametrize("flags, quieted", [([], True), (["--verbose"], False)])
def test_model_logs_show_only_with_verbose(tmp_path, companies_file, monkeypatch, flags, quieted):
    calls = []
    monkeypatch.setattr(cli.score, "quiet_model_logs", lambda: calls.append(1))
    cli.main(["--db", str(tmp_path / "v.db"), "--companies", str(companies_file), "--dry-run", *flags], fetcher_factory=fixture_fetcher, indeed_fn=None)
    assert bool(calls) is quieted
