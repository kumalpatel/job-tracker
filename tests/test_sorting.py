"""Sorting after collection (db._sort_jobs): worked out first, saved in one short write, and anything
you change meanwhile wins."""

import json
import os
import signal
import sqlite3
import threading
import time

import pytest

from job_tracker import db
from job_tracker.models import NormalizedJob

NOW = "2026-12-27T14:20:00+00:00"
LATER = "2026-12-27T14:21:00+00:00"


@pytest.fixture
def path(tmp_path):
    return tmp_path / "sort.db"


@pytest.fixture
def conn(path):
    c = db.connect(path)
    yield c
    c.close()


def job(source, n, **kw):
    fields = {"company": "Acme", "title": "Software Engineer", "locations": ("Phoenix, AZ",), "employment_type": "full_time", "description": "Python."}
    return NormalizedJob(source=source, ats=None if source == "indeed" else source, external_id=n, **{**fields, **kw})


def collect(conn, *jobs):
    """A run that stored `jobs`, before sorting."""
    db.sync_seed_companies(conn, [{"name": "Acme", "ats": "greenhouse", "slug": "acme"}])
    run = db.start_run(conn, now=NOW)
    for source, company_id in (("greenhouse", 1), ("indeed", None)):
        db.record_board_result(conn, run, company_id=company_id, source=source, started_at=NOW, duration_ms=1, jobs=[j for j in jobs if j.source == source])
    return run


def row(conn, external_id):
    return conn.execute("SELECT * FROM jobs WHERE external_id = ?", (external_id,)).fetchone()


def act(path, external_id, status, at=LATER):
    """What the dashboard and the email check write, from their own connection. It doesn't wait at all,
    so it also shows the database isn't locked."""
    other = sqlite3.connect(path, timeout=0, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    (job_id,) = other.execute("SELECT id FROM jobs WHERE external_id = ?", (external_id,)).fetchone()
    other.execute("UPDATE jobs SET status = ?, status_changed_at = ? WHERE id = ?", (status, at, job_id))
    if status == "new":  # Undo
        other.execute("DELETE FROM status_history WHERE job_id = ? AND status != 'new'", (job_id,))
    else:
        other.execute("INSERT INTO status_history (job_id, status, changed_at) VALUES (?, ?, ?)", (job_id, status, at))
    other.execute("COMMIT")
    other.close()


def set_filters(path, **filters):
    other = sqlite3.connect(path, timeout=0)
    with other:
        other.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES ('filters', ?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (json.dumps(filters), LATER),
        )
    other.close()


@pytest.fixture
def while_sorting(monkeypatch):
    """Run `change(n)` just after the nth working out, before its result is saved."""

    def install(change):
        real, calls = db._Sorting.work_out, []

        def work_out(self, yours):
            real(self, yours)
            calls.append(1)
            change(len(calls))

        monkeypatch.setattr(db._Sorting, "work_out", work_out)
        return calls

    return install


def once(change):
    return lambda n: change() if n == 1 else None


@pytest.mark.parametrize("status", ["saved", "skipped", "applied"])
def test_a_job_you_act_on_while_sorting_keeps_it_and_isnt_hidden_as_a_copy(conn, path, while_sorting, status):
    run = collect(conn, job("greenhouse", "board"), job("indeed", "copy"))
    calls = while_sorting(once(lambda: act(path, "copy", status)))
    db.process_run(conn, run, now=NOW)
    copy, board = row(conn, "copy"), row(conn, "board")
    # Without the change the Indeed copy is the hidden one. You acted on it, so now the other is.
    assert (copy["status"], copy["status_changed_at"], copy["duplicate_of"]) == (status, LATER, None)
    assert board["duplicate_of"] == copy["id"]
    assert conn.execute("SELECT COUNT(*) FROM status_history WHERE job_id = ? AND status = ?", (copy["id"], status)).fetchone()[0] == 1
    assert len(calls) == 2


def test_without_a_change_the_board_copy_wins_in_one_go(conn, while_sorting):
    run = collect(conn, job("greenhouse", "board"), job("indeed", "copy"))
    calls = while_sorting(lambda n: None)
    db.process_run(conn, run, now=NOW)
    assert row(conn, "copy")["duplicate_of"] == row(conn, "board")["id"]
    assert len(calls) == 1


def test_an_undo_while_sorting_wins_too(conn, path, while_sorting):
    run = collect(conn, job("greenhouse", "board"), job("indeed", "copy"))
    act(path, "copy", "saved", at=NOW)
    while_sorting(once(lambda: act(path, "copy", "new")))
    db.process_run(conn, run, now=NOW)
    assert row(conn, "copy")["status"] == "new"
    assert row(conn, "copy")["duplicate_of"] == row(conn, "board")["id"]


@pytest.mark.parametrize("sort", ["run", "score-only"])
def test_a_filter_changed_while_sorting_is_the_one_used(conn, path, while_sorting, sort):
    run = collect(conn, job("greenhouse", "here"), job("greenhouse", "remote", title="Data Engineer", locations=("Remote - US",), remote=True, description="This is a remote role."))
    calls = while_sorting(once(lambda: set_filters(path, remote=False, worth_moving=False)))
    db.process_run(conn, run, now=NOW) if sort == "run" else db.reapply_rules(conn)
    assert row(conn, "here")["excluded_reason"] is None
    assert row(conn, "remote")["excluded_reason"] is not None
    stored = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM app_settings")}
    assert json.loads(stored["filters_applied"]) == stored["filters"]  # so the dashboard doesn't re-score again
    assert len(calls) == 2


def test_another_setting_changed_while_sorting_stays_and_costs_nothing(conn, path, while_sorting):
    run = collect(conn, job("greenhouse", "1"))

    def change():
        other = sqlite3.connect(path, timeout=0)
        with other:
            other.execute("INSERT INTO app_settings (key, value, updated_at) VALUES ('cutoff', '55', ?)", (LATER,))
        other.close()

    calls = while_sorting(once(change))
    db.process_run(conn, run, now=NOW)
    assert conn.execute("SELECT value FROM app_settings WHERE key = 'cutoff'").fetchone()[0] == "55"
    assert len(calls) == 1


def test_it_ends_even_if_you_change_something_every_time(conn, path, while_sorting):
    run = collect(conn, job("greenhouse", "board"), job("indeed", "copy"))
    refused = []

    def change(n):
        try:
            act(path, "copy", "saved" if n % 2 else "skipped", at=f"2026-12-27T15:{n:02d}:00+00:00")
        except sqlite3.OperationalError as exc:  # the last try holds the lock while it works
            refused.append(str(exc))

    calls = while_sorting(change)
    db.process_run(conn, run, now=NOW)
    assert len(calls) == db.SORT_TRIES + 2
    assert refused == ["database is locked"]
    assert (row(conn, "copy")["status"], row(conn, "copy")["duplicate_of"]) == ("skipped", None)
    assert row(conn, "board")["duplicate_of"] == row(conn, "copy")["id"]


def test_a_miss_is_counted_once_however_often_it_is_worked_out(conn, path, while_sorting):
    collect(conn, job("greenhouse", "gone"), job("greenhouse", "stays", title="Data Engineer"))
    run = collect(conn, job("greenhouse", "stays", title="Data Engineer"))
    while_sorting(once(lambda: act(path, "stays", "saved")))
    db.process_run(conn, run, now=NOW)
    assert (row(conn, "gone")["missed_runs"], row(conn, "stays")["missed_runs"]) == (1, 0)


def test_a_failed_save_leaves_every_job_as_it_was(conn, monkeypatch):
    run = collect(conn, job("greenhouse", "board"), job("indeed", "copy"))
    before = [tuple(r) for r in conn.execute("SELECT * FROM jobs")]
    real = db._Sorting.write

    def stopped(self):
        real(self)
        raise SystemExit(143)  # a SIGTERM lands during the write

    monkeypatch.setattr(db._Sorting, "write", stopped)
    with pytest.raises(SystemExit):
        db.process_run(conn, run, now=NOW)
    assert [tuple(r) for r in conn.execute("SELECT * FROM jobs")] == before
    assert not conn.in_transaction


def test_a_run_waits_its_turn_to_write(path, tmp_path, monkeypatch):
    """The 7:00 run gives another program two minutes, not five seconds."""
    import run_feed as cli

    waits = []
    real = db.connect
    monkeypatch.setattr(db, "connect", lambda p, **kw: waits.append(kw) or real(p, **kw))
    companies = tmp_path / "companies.yaml"
    companies.write_text("companies: []\n")
    cli.main(["--db", str(path), "--companies", str(companies), "--sources", "greenhouse", "--resume", str(tmp_path / "none.md")])
    assert waits[0] == {"wait_ms": db.RUN_WAIT_MS}
    c = real(path, wait_ms=db.RUN_WAIT_MS)
    assert c.execute("PRAGMA busy_timeout").fetchone()[0] == 120_000
    c.close()


def test_redoing_only_the_change_gives_what_sorting_everything_gives(conn, path, while_sorting):
    """Many jobs at a few companies, acted on while sorting: the same result as sorting again from scratch."""
    names, titles = ["Acme", "Globex", "Initech"], ["Software Engineer", "Data Engineer", "QA Engineer"]
    jobs = [
        job(source, f"{source}-{c}-{t}-{n}", company=c, title=t, posted_at="2026-12-20T00:00:00+00:00" if n else "2026-11-01T00:00:00+00:00")
        for source in ("greenhouse", "indeed") for c in names for t in titles for n in range(3)
    ]  # fmt: skip
    collect(conn, *jobs)
    run = collect(conn, *(j for j in jobs if j.external_id != "greenhouse-Globex-Data Engineer-0"))

    def change():
        act(path, "indeed-Acme-Software Engineer-1", "applied")
        act(path, "indeed-Globex-Data Engineer-0", "skipped")
        act(path, "greenhouse-Initech-QA Engineer-2", "saved")

    calls = while_sorting(once(change))
    db.process_run(conn, run, now=NOW)
    columns = f"SELECT id, {', '.join(db._SORTED_COLUMNS)} FROM jobs ORDER BY id"
    first = [tuple(r) for r in conn.execute(columns)]
    db.process_run(conn, run, now=NOW, staleness=False)
    assert [tuple(r) for r in conn.execute(columns)] == first
    assert len(calls) == 3


def test_a_stop_signal_while_waiting_to_save_still_leaves_the_jobs_sorted(path, monkeypatch):
    """A real SIGTERM while another program is writing: it's raised as the wait ends, and the interrupted
    run must still be able to sort what it stored."""
    from job_tracker import feed

    conn = db.connect(path, wait_ms=10_000)
    db.sync_seed_companies(conn, [{"name": "Acme", "ats": "greenhouse", "slug": "acme"}])
    other = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    real, tries = db._Sorting.work_out, []

    def stop():
        time.sleep(0.2)
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(0.2)
        other.execute("ROLLBACK")

    def work_out(self, yours):
        real(self, yours)
        tries.append(1)
        if len(tries) == 1:
            other.execute("BEGIN IMMEDIATE")
            threading.Thread(target=stop).start()

    monkeypatch.setattr(db._Sorting, "work_out", work_out)

    def raise_exit(signum, frame):
        raise SystemExit(128 + signum)

    previous = signal.signal(signal.SIGTERM, raise_exit)
    try:
        with pytest.raises(SystemExit):
            feed.run_feed(conn, object(), collect_fn=lambda *a, **k: [job("greenhouse", "1", title="Registered Nurse")], sources=["greenhouse"])
    finally:
        signal.signal(signal.SIGTERM, previous)
    assert not conn.in_transaction
    assert row(conn, "1")["excluded_reason"] == "not a tech role we track"
    assert conn.execute("SELECT status, error FROM runs").fetchone()[:] == ("failed", "interrupted")
    other.close()
    conn.close()
