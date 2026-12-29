"""Tailoring the To apply list (tailor/batch.py): which jobs the queue takes and in what order, the
morning catch-up, going on past a job's failure, stopping when Claude fails, one worker at a time,
its records, the progress file, Settings, and the daily run's hook.

The tailor step itself is faked: these tests are about the queue, not the resume."""

from __future__ import annotations

import fcntl
import json
import logging
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import run_feed
from job_tracker import db, runlock, schedule
from tailor import batch, build, cli, pipeline, progress
from tailor.claude import ClaudeUnavailable, TailorError, plain_reason

NOW = "2026-12-20T14:00:00+00:00"


def at(minutes: int) -> str:
    return f"2026-12-20T{12 + minutes // 60:02d}:{minutes % 60:02d}:00+00:00"


@pytest.fixture
def dbfile(tmp_path) -> Path:
    return tmp_path / "job_tracker.db"


@pytest.fixture
def conn(dbfile):
    c = db.connect(dbfile)
    yield c
    c.close()


def add_job(conn, job_id: int, *, status="saved", saved=0, queue: int | None = None, **cols) -> int:
    """A job (in To apply by default, saved `saved` minutes after noon UTC), queued at minute `queue`."""
    fields = {
        "id": job_id, "source": "greenhouse", "external_id": f"x{job_id}", "company": f"Co {job_id}",
        "title": f"Engineer {job_id}", "first_seen_at": at(0), "last_seen_at": NOW,
        "status": status, "status_changed_at": at(saved), "role_family": "software", "description": "Python " * 60,
        **cols,
    }  # fmt: skip
    names = ", ".join(fields)
    conn.execute(f"INSERT INTO jobs ({names}) VALUES ({', '.join('?' for _ in fields)})", list(fields.values()))
    conn.execute("INSERT INTO status_history (job_id, status, changed_at) VALUES (?, 'new', ?)", (job_id, at(0)))
    if status != "new":
        conn.execute("INSERT INTO status_history (job_id, status, changed_at) VALUES (?, ?, ?)", (job_id, status, at(saved)))
    conn.execute("INSERT INTO job_scores (job_id, score, scored_at) VALUES (?, 80, ?)", (job_id, NOW))
    if queue is not None:
        conn.execute("INSERT INTO tailor_queue (job_id, queued_at) VALUES (?, ?)", (job_id, at(queue)))
    conn.commit()
    return job_id


def set_setting(conn, key: str, value) -> None:
    conn.execute(
        "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, json.dumps(value), NOW),
    )
    conn.commit()


def queue_ids(conn):
    return [c.job_id for c in batch.queued(conn)]


def in_queue(conn):
    return [r[0] for r in conn.execute("SELECT job_id FROM tailor_queue ORDER BY job_id")]


def fail(conn, job_id: int, kind: str) -> None:
    conn.execute("INSERT OR IGNORE INTO tailor_batches (id, trigger, started_at, state, total) VALUES (1, 'daily', ?, 'done', 1)", (NOW,))
    conn.execute(
        "INSERT INTO tailor_batch_jobs (batch_id, job_id, position, outcome, error, finished_at) VALUES (1, ?, ?, 'failed', ?, ?)",
        (job_id, job_id, json.dumps({"kind": kind, "message": "m"}), NOW),
    )
    conn.commit()


# ---------------- which jobs ----------------


def test_the_queue_is_oldest_first_and_only_to_apply_jobs_that_can_be_tailored(conn):
    add_job(conn, 1, queue=5)
    add_job(conn, 2, queue=1)
    add_job(conn, 3, queue=3)
    add_job(conn, 4, status="new", queue=0)  # not in To apply
    add_job(conn, 5, status="skipped", queue=0)  # never tailor a skipped job
    add_job(conn, 6, status="applied", queue=0)
    add_job(conn, 7, listing_closed_at=NOW, queue=0)  # the run found the listing closed
    add_job(conn, 8, queue=0)  # tailored already
    conn.execute("INSERT INTO applications (job_id, folder, created_at, updated_at) VALUES (8, 'applications/a', ?, ?)", (NOW, NOW))
    add_job(conn, 9, queue=0)
    add_job(conn, 10, queue=0)
    add_job(conn, 11, queue=0)
    conn.commit()
    fail(conn, 9, "fact_check")  # never retried
    fail(conn, 10, "too_long")  # never retried
    fail(conn, 11, "error")  # retried
    assert queue_ids(conn) == [11, 2, 3, 1]
    batch.drop_stale(conn)
    assert in_queue(conn) == [1, 2, 3, 11]


def test_a_catch_up_queues_to_apply_jobs_with_no_resume_oldest_saved_first(conn):
    add_job(conn, 1, saved=30)
    add_job(conn, 2, saved=10)
    add_job(conn, 3, saved=20)
    add_job(conn, 4, saved=0, queue=40)  # already queued: not added again, not counted
    add_job(conn, 5, saved=5, status="skipped")
    add_job(conn, 6, saved=1)
    fail(conn, 6, "fact_check")
    assert batch.catch_up(conn, 2) == [2, 3]
    assert batch.catch_up(conn, 0) == []
    assert batch.catch_up(conn, 15) == [1]
    # Already waiting goes first; jobs a catch-up queued go oldest saved first.
    assert queue_ids(conn) == [4, 2, 3, 1]


def test_settings_default_on_and_5_and_are_clamped(conn):
    assert batch.load_settings(conn) == batch.Settings(on=True, count=5)
    set_setting(conn, "tailor_batch", {"on": False, "count": 40})
    assert batch.load_settings(conn) == batch.Settings(on=False, count=15)
    set_setting(conn, "tailor_batch", {"on": "yes", "count": -2})
    assert batch.load_settings(conn) == batch.Settings(on=True, count=0)
    set_setting(conn, "tailor_batch", [1, 2])
    assert batch.load_settings(conn) == batch.Settings()


def test_the_migration_keeps_earlier_batches_and_allows_save(conn):
    conn.execute("INSERT INTO tailor_batches (trigger, started_at, state) VALUES ('save', ?, 'done')", (NOW,))
    conn.commit()
    with pytest.raises(Exception):
        conn.execute("INSERT INTO tailor_batches (trigger, started_at, state) VALUES ('hourly', ?, 'done')", (NOW,))
    # tailor_batch_jobs still points at tailor_batches (a rebuild could have left it pointing nowhere).
    add_job(conn, 1)
    bid = conn.execute("SELECT id FROM tailor_batches").fetchone()[0]
    conn.execute("INSERT INTO tailor_batch_jobs (batch_id, job_id, position, outcome, finished_at) VALUES (?, 1, 1, 'ready', ?)", (bid, NOW))
    conn.execute("DELETE FROM tailor_batches")
    assert conn.execute("SELECT COUNT(*) FROM tailor_batch_jobs").fetchone()[0] == 0
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


# ---------------- working the queue ----------------


class FakeTailor:
    """Stands in for pipeline.tailor: `plan` maps a job id to "ready", "questions" or an exception."""

    def __init__(self, tmp_path: Path, plan: dict, on_call=None):
        self.tmp_path = tmp_path
        self.plan = plan
        self.calls: list[int] = []
        self.on_call = on_call

    def __call__(self, job, conn, runner, builder, lib, root, log, on_step):
        self.calls.append(job.job_id)
        if self.on_call:
            self.on_call(job.job_id)
        on_step(3, None)
        what = self.plan.get(job.job_id, "ready")
        if isinstance(what, BaseException):
            raise what
        folder = root / f"job-{job.job_id}"
        folder.mkdir(parents=True)
        conn.execute("INSERT INTO applications (job_id, folder, created_at, updated_at) VALUES (?, ?, ?, ?)", (job.job_id, str(folder), NOW, NOW))
        conn.commit()
        questions = {"Questions the job asks": ["Do you have experience with Go?"]} if what == "questions" else {}
        return SimpleNamespace(folder=folder, questions=questions)


def run_queue(dbfile, conn, tmp_path, fake, *, trigger="save", count=5, lines=None, load_library=lambda: None, check_tools=lambda: None, sleep=None):
    return batch.run(
        dbfile, conn, trigger=trigger, count=count, runner=None, builder=None, load_library=load_library,
        applications_root=tmp_path / "applications", say=(lines.append if lines is not None else lambda _m: None),
        tailor=fake, check_tools=check_tools, sleep=sleep or (lambda s: pytest.fail(f"slept {s}s for a job queued long ago")),
    )  # fmt: skip


def outcomes(conn):
    return [tuple(r) for r in conn.execute("SELECT job_id, position, outcome FROM tailor_batch_jobs ORDER BY batch_id, position")]


def test_a_failing_job_is_recorded_and_the_queue_goes_on(dbfile, conn, tmp_path):
    for i in range(1, 5):
        add_job(conn, i, queue=i)
    fake = FakeTailor(tmp_path, {
        2: pipeline.FactCheckFailed("still not backed", [], failures=[{"claim_id": "summary", "text": "Led 12", "problem": "No"}], questions=["Did you lead?"]),
        3: build.StillTooLong("over one page", ["job/bullet"]),
        4: "questions",
    })  # fmt: skip
    assert run_queue(dbfile, conn, tmp_path, fake) == 0
    assert fake.calls == [1, 2, 3, 4]
    assert outcomes(conn) == [(1, 1, "ready"), (2, 2, "failed"), (3, 3, "failed"), (4, 4, "needs_answers")]
    errors = [json.loads(r[0]) for r in conn.execute("SELECT error FROM tailor_batch_jobs WHERE outcome = 'failed' ORDER BY position")]
    assert errors[0]["kind"] == "fact_check" and errors[0]["failures"][0]["text"] == "Led 12" and errors[0]["questions"] == ["Did you lead?"]
    assert errors[1] == {"kind": "too_long", "message": "over one page", "dropped": ["job/bullet"]}
    b = conn.execute("SELECT trigger, state, total, stop_reason, finished_at FROM tailor_batches").fetchone()
    assert (b["trigger"], b["state"], b["total"], b["stop_reason"]) == ("save", "done", 4, None) and b["finished_at"]
    assert in_queue(conn) == []
    # It never changes a status.
    assert {r[0] for r in conn.execute("SELECT status FROM jobs")} == {"saved"}


def test_an_unexpected_error_is_one_jobs_failure_too(dbfile, conn, tmp_path):
    add_job(conn, 1, queue=1)
    add_job(conn, 2, queue=2)
    fake = FakeTailor(tmp_path, {1: KeyError("boom")})
    assert run_queue(dbfile, conn, tmp_path, fake) == 0
    assert outcomes(conn) == [(1, 1, "failed"), (2, 2, "ready")]


def test_claude_failing_stops_and_leaves_the_rest_queued(dbfile, conn, tmp_path):
    for i in range(1, 4):
        add_job(conn, i, queue=i)
    fake = FakeTailor(tmp_path, {2: ClaudeUnavailable("resume: claude exited 1: Claude AI usage limit reached|1766300000")})
    lines: list[str] = []
    assert run_queue(dbfile, conn, tmp_path, fake, lines=lines) == batch.STOPPED
    assert fake.calls == [1, 2]
    assert outcomes(conn) == [(1, 1, "ready")]  # job 2 isn't held against it
    b = conn.execute("SELECT state, stop_reason, total FROM tailor_batches").fetchone()
    assert tuple(b) == ("stopped", "Claude's usage limit was reached", 3)  # 1 done, 2 still waiting
    assert any("stopped" in l for l in lines)
    assert in_queue(conn) == [2, 3]  # the next save or morning picks them up again


def test_a_job_you_skip_or_undo_meanwhile_is_never_tailored(dbfile, conn, tmp_path):
    add_job(conn, 1, queue=1)
    add_job(conn, 2, queue=2)
    add_job(conn, 3, queue=3)

    def act(job_id):
        if job_id == 1:
            conn.execute("UPDATE jobs SET status = 'skipped' WHERE id = 2")
            conn.execute("UPDATE jobs SET status = 'new' WHERE id = 3")  # Undo of the save
            conn.commit()

    fake = FakeTailor(tmp_path, {}, on_call=act)
    assert run_queue(dbfile, conn, tmp_path, fake) == 0
    assert fake.calls == [1]
    assert outcomes(conn) == [(1, 1, "ready")]
    assert in_queue(conn) == []
    assert conn.execute("SELECT total FROM tailor_batches").fetchone()[0] == 1


def test_a_job_saved_while_it_runs_joins_the_same_run(dbfile, conn, tmp_path):
    add_job(conn, 1, queue=1)
    add_job(conn, 2, status="new")
    seen = []

    def save_2(job_id):
        seen.append(progress.read(progress.progress_path(dbfile))["batch"]["total"])
        if job_id == 1:
            conn.execute("UPDATE jobs SET status = 'saved' WHERE id = 2")
            conn.execute("INSERT INTO tailor_queue (job_id, queued_at) VALUES (2, ?)", (NOW,))
            conn.commit()

    fake = FakeTailor(tmp_path, {}, on_call=save_2)
    assert run_queue(dbfile, conn, tmp_path, fake) == 0
    assert fake.calls == [1, 2] and seen == [1, 2]
    assert outcomes(conn) == [(1, 1, "ready"), (2, 2, "ready")]
    assert conn.execute("SELECT total FROM tailor_batches").fetchone()[0] == 2


def test_a_save_with_nothing_queued_records_nothing(dbfile, conn, tmp_path):
    assert run_queue(dbfile, conn, tmp_path, FakeTailor(tmp_path, {})) == 0
    assert conn.execute("SELECT COUNT(*) FROM tailor_batches").fetchone()[0] == 0


def test_a_morning_with_nothing_to_tailor_is_a_done_batch_of_0(dbfile, conn, tmp_path):
    assert run_queue(dbfile, conn, tmp_path, FakeTailor(tmp_path, {}), trigger="daily") == 0
    assert tuple(conn.execute("SELECT trigger, state, total FROM tailor_batches").fetchone()) == ("daily", "done", 0)


def test_the_morning_catches_up_then_works_the_queue(dbfile, conn, tmp_path):
    add_job(conn, 1, saved=50, queue=0)  # still queued from yesterday's stop
    add_job(conn, 2, saved=10)
    add_job(conn, 3, saved=20)
    add_job(conn, 4, saved=30)
    fake = FakeTailor(tmp_path, {})
    assert run_queue(dbfile, conn, tmp_path, fake, trigger="daily", count=2) == 0
    assert fake.calls == [1, 2, 3]  # count limits what it adds, not what was already waiting
    assert conn.execute("SELECT trigger FROM tailor_batches").fetchone()[0] == "daily"


def test_a_library_that_wont_load_fails_the_run(dbfile, conn, tmp_path):
    add_job(conn, 1, queue=1)

    def bad():
        raise TailorError("missing library file: /x/experience.yaml")

    assert run_queue(dbfile, conn, tmp_path, FakeTailor(tmp_path, {}), load_library=bad, trigger="manual") == 1
    assert tuple(conn.execute("SELECT state, stop_reason FROM tailor_batches").fetchone()) == (
        "failed", "the library couldn't be read: missing library file: /x/experience.yaml")
    assert in_queue(conn) == [1]


def test_missing_tools_stop_before_the_first_job(dbfile, conn, tmp_path):
    add_job(conn, 1, queue=1)
    fake = FakeTailor(tmp_path, {})
    code = run_queue(dbfile, conn, tmp_path, fake, check_tools=lambda: "xelatex isn't installed (or isn't on the daily check's PATH), so no resume can be built")
    assert code == batch.STOPPED and fake.calls == []
    assert conn.execute("SELECT state FROM tailor_batches").fetchone()[0] == "stopped"
    assert outcomes(conn) == [] and in_queue(conn) == [1]


def test_two_plain_errors_in_a_row_stop_the_run_but_job_failures_dont(dbfile, conn, tmp_path):
    for i in range(1, 6):
        add_job(conn, i, queue=i)
    fake = FakeTailor(tmp_path, {
        1: TailorError("couldn't build: uv didn't run"),
        2: build.StillTooLong("over one page", []),  # the job's own: resets the count
        3: TailorError("couldn't build: uv didn't run"),
        4: TailorError("couldn't build: uv didn't run"),
    })  # fmt: skip
    assert run_queue(dbfile, conn, tmp_path, fake) == batch.STOPPED
    assert fake.calls == [1, 2, 3, 4]
    reason = conn.execute("SELECT stop_reason FROM tailor_batches").fetchone()[0]
    assert reason.startswith("2 jobs in a row couldn't be tailored") and "uv didn't run" in reason
    assert in_queue(conn) == [5]
    # The morning tries the plain errors again, never the one-page failure.
    assert sorted(batch.catch_up(conn, 15)) == [1, 3, 4]


def test_a_stop_mid_job_leaves_no_job_in_the_progress_file(dbfile, conn, tmp_path):
    add_job(conn, 1, queue=1)
    with pytest.raises(SystemExit):
        run_queue(dbfile, conn, tmp_path, FakeTailor(tmp_path, {1: SystemExit(143)}))
    end = progress.read(progress.progress_path(dbfile))
    assert (end["state"], end["exit_code"], end["job_id"]) == ("finished", 143, None)
    assert tuple(conn.execute("SELECT state, stop_reason FROM tailor_batches").fetchone()) == ("failed", "it was stopped before it finished")
    assert in_queue(conn) == [1]  # a crash leaves it waiting


def test_progress_file_follows_the_queue_and_ends_without_a_job(dbfile, conn, tmp_path):
    add_job(conn, 1, queue=1)
    add_job(conn, 2, queue=2)
    seen = []

    def look(job_id):
        seen.append(progress.read(progress.progress_path(dbfile)))

    assert run_queue(dbfile, conn, tmp_path, FakeTailor(tmp_path, {}, on_call=look)) == 0
    assert [(s["state"], s["job_id"], s["batch"]["index"], s["batch"]["total"]) for s in seen] == [("running", 1, 1, 2), ("running", 2, 2, 2)]
    end = progress.read(progress.progress_path(dbfile))
    assert (end["state"], end["exit_code"], end["job_id"], end["company"]) == ("finished", 0, None, None)
    assert end["batch"]["id"] == 1 and end["batch"]["trigger"] == "save"


def test_one_worker_at_a_time_a_second_leaves_its_jobs_to_the_first(dbfile, conn, tmp_path):
    add_job(conn, 1, saved=1)
    fd = os.open(batch.queue_lock_path(dbfile), os.O_RDWR | os.O_CREAT)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        fake = FakeTailor(tmp_path, {})
        assert run_queue(dbfile, conn, tmp_path, fake, trigger="manual") == 0
        assert fake.calls == []
    finally:
        os.close(fd)
    assert in_queue(conn) == [1]  # queued for the worker that's going
    assert conn.execute("SELECT COUNT(*) FROM tailor_batches").fetchone()[0] == 0


def test_it_waits_its_turn_behind_another_tailor_run(dbfile, conn, tmp_path):
    add_job(conn, 1, queue=1)
    fd = os.open(progress.lock_path(dbfile), os.O_RDWR | os.O_CREAT)
    fcntl.flock(fd, fcntl.LOCK_EX)
    threading.Timer(0.3, lambda: os.close(fd)).start()
    started = time.monotonic()
    fake = FakeTailor(tmp_path, {})
    assert run_queue(dbfile, conn, tmp_path, fake) == 0
    assert time.monotonic() - started >= 0.25 and fake.calls == [1]


def test_a_job_queued_as_the_worker_lets_go_isnt_left_waiting(dbfile, conn, tmp_path, monkeypatch):
    add_job(conn, 1, queue=1)
    add_job(conn, 2, status="new")
    real = batch._work
    rounds = []

    def work(*a, **kw):
        code = real(*a, **kw)
        rounds.append(code)
        if len(rounds) == 1:  # saved after the queue looked empty, before the lock was let go
            conn.execute("UPDATE jobs SET status = 'saved' WHERE id = 2")
            conn.execute("INSERT INTO tailor_queue (job_id, queued_at) VALUES (2, ?)", (NOW,))
            conn.commit()
        return code

    monkeypatch.setattr(batch, "_work", work)
    fake = FakeTailor(tmp_path, {})
    assert run_queue(dbfile, conn, tmp_path, fake) == 0
    assert fake.calls == [1, 2] and len(rounds) == 2


@pytest.mark.parametrize(
    "message, reason",
    [
        ("resume: claude exited 1: Claude AI usage limit reached|1766300000", "Claude's usage limit was reached"),
        ("parse: claude reported an error: Invalid API key · Please run /login", "Claude Code isn't signed in"),
        ("parse: claude exited 1: Not logged in", "Claude Code isn't signed in"),
        ("the claude command isn't on PATH (install Claude Code)", "the claude command isn't installed (or isn't on the daily check's PATH)"),
        ("parse: claude exited 1: connect ECONNREFUSED 1.2.3.4:443", "Claude couldn't be reached"),
        ("fact check: claude didn't answer within 600s", "Claude didn't answer in time"),
        ("match: claude exited 1: something odd\nmore", "claude exited 1: something odd"),
    ],
)
def test_plain_reasons(message, reason):
    assert plain_reason(message) == reason
    assert ClaudeUnavailable(message).reason == reason


# ---------------- the CLI ----------------


def test_cli_batch_obeys_the_switch_for_the_daily_trigger(dbfile, conn, capsys):
    set_setting(conn, "tailor_batch", {"on": False, "count": 5})
    add_job(conn, 1)
    assert cli.main(["--batch", "--trigger", "daily", "--db", str(dbfile)]) == 0
    assert "off in Settings" in capsys.readouterr().err
    assert conn.execute("SELECT COUNT(*) FROM tailor_batches").fetchone()[0] == 0
    assert in_queue(conn) == []


def test_cli_job_batch_and_queue_dont_mix(dbfile, conn, capsys):
    for flags in (["--batch", "--job", "1"], ["--queue", "--batch"]):
        with pytest.raises(SystemExit) as e:
            cli.main([*flags, "--db", str(dbfile)])
        assert e.value.code == 2
    assert cli.main(["--job", "1", "--count", "3", "--db", str(dbfile)]) == 2
    assert cli.main(["--queue", "--count", "3", "--db", str(dbfile)]) == 2


# ---------------- the daily run's hook ----------------


@pytest.fixture
def hooked(monkeypatch):
    """run_feed.main with the run itself faked (it returns `code`), recording tailor batch starts."""
    started: list[str] = []
    state = {"code": 0}
    monkeypatch.setattr(run_feed, "_locked", lambda args, log, kind, body: state["code"])

    def main(*flags, code=0):
        state["code"] = code
        return run_feed.main([*flags], tailor_fn=lambda db_path: started.append(db_path) or 0, answers_fn=lambda db_path: 0)

    return SimpleNamespace(main=main, started=started)


def test_answers_come_last_and_never_change_how_the_run_went(monkeypatch, dbfile, conn):
    monkeypatch.setattr(run_feed, "_locked", lambda args, log, kind, body: 0)
    order: list[str] = []

    def main(answers):
        return run_feed.main(["--db", str(dbfile), "--daily"], tailor_fn=lambda p: order.append("tailor") or 0, email_fn=lambda p: 0, answers_fn=answers)

    def late(p):
        raise subprocess.TimeoutExpired("answers", 1)

    assert main(lambda p: order.append("answers") or 1) == 0 and order == ["tailor", "answers"]
    assert main(late) == 0


def test_only_the_daily_run_tailors(hooked, dbfile, conn):
    assert hooked.main("--db", str(dbfile)) == 0
    assert hooked.main("--db", str(dbfile), "--score-only") == 0
    assert hooked.started == []
    assert hooked.main("--db", str(dbfile), "--daily") == 0
    assert hooked.started == [str(dbfile)]


def test_the_daily_run_tailors_whatever_the_run_did(hooked, dbfile, conn, caplog):
    # To apply doesn't depend on this morning's scores, so a run that failed or was busy still tailors.
    caplog.set_level(logging.INFO)
    assert hooked.main("--db", str(dbfile), "--daily", code=1) == 1
    assert hooked.main("--db", str(dbfile), "--daily", code=run_feed.BUSY) == run_feed.BUSY
    assert hooked.started == [str(dbfile)] * 2
    assert "another run was going at 7:00" in caplog.text and "the run didn't finish" in caplog.text


def test_the_daily_run_follows_the_switch(hooked, dbfile, conn):
    set_setting(conn, "tailor_batch", {"on": False, "count": 5})
    hooked.main("--db", str(dbfile), "--daily")
    assert hooked.started == []
    set_setting(conn, "tailor_batch", {"on": True, "count": 0})  # 0 still works what's queued
    hooked.main("--db", str(dbfile), "--daily")
    assert hooked.started == [str(dbfile)]


def test_daily_doesnt_mix_with_one_off_flags(dbfile):
    assert run_feed.main(["--db", str(dbfile), "--daily", "--score-only"]) == 2


def test_a_daily_file_from_before_overnight_tailoring_is_outdated(tmp_path, monkeypatch):
    import plistlib

    monkeypatch.setenv("JOB_TRACKER_AGENTS_DIR", str(tmp_path / "agents"))
    path = schedule.plist_path()
    path.parent.mkdir()
    assert schedule.status().outdated is False  # off
    old = plistlib.loads(schedule.build_plist(tmp_path, "/opt/homebrew/bin/uv"))
    old["ProgramArguments"].remove("--daily")
    path.write_bytes(plistlib.dumps(old))
    st = schedule.status()
    assert st.on and st.outdated and "before overnight tailoring" in schedule.Status(True, True, path, True).describe()
    schedule.turn_on(uv="/opt/homebrew/bin/uv", project_dir=tmp_path, sleep=lambda _s: None)
    assert schedule.status().outdated is False


# ---------------- Claude itself vs this job ----------------


@pytest.mark.parametrize(
    "stdout, code, stderr, unavailable",
    [
        ("", 1, "Claude AI usage limit reached|1766300000", True),
        ("", 1, "Invalid API key · Please run /login", True),
        (json.dumps({"is_error": True, "result": "Claude AI usage limit reached|1766300000"}), 0, "", True),
        ("", 1, "Prompt is too long", False),
        (json.dumps({"is_error": True, "subtype": "error_max_structured_output_retries", "result": ""}), 0, "", False),
        ("not json", 0, "", False),
    ],
)
def test_only_claude_level_failures_stop_a_batch(monkeypatch, stdout, code, stderr, unavailable):
    import shutil
    import subprocess

    from tailor.claude import claude_runner

    monkeypatch.setattr(shutil, "which", lambda name: "/bin/claude" if name == "claude" else None)
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, code, stdout=stdout, stderr=stderr))
    with pytest.raises(TailorError) as e:
        claude_runner()("parse", "p", {})
    assert isinstance(e.value, ClaudeUnavailable) is unavailable


def test_a_timeout_is_this_jobs_problem(monkeypatch):
    import shutil
    import subprocess

    from tailor.claude import claude_runner

    monkeypatch.setattr(shutil, "which", lambda name: "/bin/claude")

    def slow(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 600)

    monkeypatch.setattr(subprocess, "run", slow)
    with pytest.raises(TailorError) as e:
        claude_runner()("resume", "p", {})
    assert not isinstance(e.value, ClaudeUnavailable)


def test_missing_tools(monkeypatch):
    import shutil

    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert "claude" in batch.missing_tools()
    monkeypatch.setattr(shutil, "which", lambda name: "/x/claude" if name == "claude" else None)
    assert "xelatex" in batch.missing_tools()
    monkeypatch.setattr(shutil, "which", lambda name: f"/x/{name}")
    assert batch.missing_tools() is None


# ---------------- the daily file ----------------


def test_the_plist_path_names_where_claude_and_xelatex_are(tmp_path):
    import plistlib

    data = plistlib.loads(schedule.build_plist(tmp_path, "/opt/homebrew/bin/uv", None, ["/Users/k/.local/bin", "/Library/TeX/texbin"]))
    assert data["EnvironmentVariables"]["PATH"] == "/opt/homebrew/bin:/Users/k/.local/bin:/Library/TeX/texbin:/usr/bin:/bin:/usr/sbin:/sbin"
    assert schedule.tool_dirs(lambda t: {"claude": "/Users/k/.local/bin/claude", "xelatex": "/Library/TeX/texbin/xelatex"}[t]) == [
        "/Users/k/.local/bin", "/Library/TeX/texbin"]


def test_upgrade_keeps_the_old_files_database(tmp_path, monkeypatch):
    import plistlib

    monkeypatch.setenv("JOB_TRACKER_AGENTS_DIR", str(tmp_path / "agents"))
    path = schedule.plist_path()
    path.parent.mkdir()
    assert schedule.upgrade(uv="/opt/homebrew/bin/uv", project_dir=tmp_path) is False  # off
    old = plistlib.loads(schedule.build_plist(tmp_path, "/opt/homebrew/bin/uv", tmp_path / "custom.db"))
    old["ProgramArguments"].remove("--daily")
    path.write_bytes(plistlib.dumps(old))
    assert schedule.upgrade(uv="/opt/homebrew/bin/uv", project_dir=tmp_path) is True
    args = plistlib.loads(path.read_bytes())["ProgramArguments"]
    assert args[-3:] == ["--db", str((tmp_path / "custom.db").resolve()), "--daily"]
    assert schedule.upgrade(uv="/opt/homebrew/bin/uv", project_dir=tmp_path) is False  # already up to date


def test_the_daily_file_isnt_changed_while_a_run_is_going(tmp_path, monkeypatch):
    import plistlib
    import subprocess

    monkeypatch.setenv("JOB_TRACKER_AGENTS_DIR", str(tmp_path / "agents"))
    loaded = lambda args: subprocess.CompletedProcess(args, 0, "", "")  # noqa: E731  launchd says it's loaded
    dbf = tmp_path / "data" / "job_tracker.db"
    dbf.parent.mkdir()
    schedule.plist_path().parent.mkdir()
    old = plistlib.loads(schedule.build_plist(tmp_path, "/opt/homebrew/bin/uv", dbf))
    old["ProgramArguments"].remove("--daily")
    schedule.plist_path().write_bytes(plistlib.dumps(old))
    with runlock.hold(dbf, "collect") as p:
        with pytest.raises(schedule.ScheduleError, match="would stop it"):
            schedule.upgrade(launchctl=loaded, uv="/opt/homebrew/bin/uv", project_dir=tmp_path)
        with pytest.raises(schedule.ScheduleError, match="would stop it"):
            schedule.turn_off(launchctl=loaded)
        p.finish(0)
    assert schedule.is_outdated(schedule.plist_path())  # left as it was


# ---------------- review fixes ----------------


def just_now(seconds_ago=0):
    from datetime import UTC, datetime, timedelta

    return (datetime.now(UTC) - timedelta(seconds=seconds_ago)).isoformat(timespec="seconds")


def test_a_just_saved_job_waits_out_the_undo_and_an_undo_then_stops_it(dbfile, conn, tmp_path):
    add_job(conn, 1)
    conn.execute("INSERT INTO tailor_queue (job_id, queued_at) VALUES (1, ?)", (just_now(),))
    conn.commit()
    slept = []

    def undo_while_waiting(seconds):
        slept.append(seconds)
        conn.execute("UPDATE jobs SET status = 'new' WHERE id = 1")
        conn.execute("DELETE FROM tailor_queue WHERE job_id = 1")
        conn.commit()

    fake = FakeTailor(tmp_path, {})
    assert run_queue(dbfile, conn, tmp_path, fake, sleep=undo_while_waiting) == 0
    assert fake.calls == [] and len(slept) == 1 and 0 < slept[0] <= batch.GRACE_SECONDS
    assert conn.execute("SELECT COUNT(*) FROM tailor_batches").fetchone()[0] == 0
    assert not progress.progress_path(dbfile).exists()  # it never took over the progress file


def test_a_just_saved_job_is_tailored_once_its_grace_is_up(dbfile, conn, tmp_path):
    add_job(conn, 1)
    conn.execute("INSERT INTO tailor_queue (job_id, queued_at) VALUES (1, ?)", (just_now(batch.GRACE_SECONDS - 1),))
    conn.commit()
    slept = []
    fake = FakeTailor(tmp_path, {})
    assert run_queue(dbfile, conn, tmp_path, fake, sleep=lambda s: (slept.append(s), time.sleep(s))) == 0
    assert fake.calls == [1] and len(slept) == 1


def test_a_queue_that_empties_while_waiting_for_the_lock_leaves_the_other_runs_file_alone(dbfile, conn, tmp_path):
    add_job(conn, 1, queue=1)
    with progress.hold(dbfile, "7") as p:
        p.job_found(7, "Acme", "Analyst")
        p.finish(3, error={"kind": "fact_check", "message": "m"})
    fd = os.open(progress.lock_path(dbfile), os.O_RDWR | os.O_CREAT)
    fcntl.flock(fd, fcntl.LOCK_EX)

    def skip_then_release():
        conn2 = db.connect(dbfile)
        conn2.execute("UPDATE jobs SET status = 'skipped' WHERE id = 1")
        conn2.commit()
        conn2.close()
        os.close(fd)

    threading.Timer(0.3, skip_then_release).start()
    assert run_queue(dbfile, conn, tmp_path, FakeTailor(tmp_path, {})) == 0
    end = progress.read(progress.progress_path(dbfile))
    assert (end["job_id"], end["exit_code"]) == (7, 3)  # still the job page run's ending


def test_the_previous_run_stays_in_the_file_after_the_queue_run_ends(dbfile, conn, tmp_path):
    add_job(conn, 1, queue=1)
    with progress.hold(dbfile, "7") as p:
        p.job_found(7, "Acme", "Analyst")
        p.finish(3, error={"kind": "fact_check", "message": "m"})
    assert run_queue(dbfile, conn, tmp_path, FakeTailor(tmp_path, {})) == 0
    end = progress.read(progress.progress_path(dbfile))
    assert end["state"] == "finished" and end["previous"]["job_id"] == 7 and end["previous"]["exit_code"] == 3


def test_a_job_saved_again_after_failing_in_this_run_waits_for_the_next(dbfile, conn, tmp_path):
    add_job(conn, 1, queue=1)
    add_job(conn, 2, queue=2)

    def requeue_1(job_id):
        if job_id == 2:  # job 1 failed and left the queue; you save it again
            conn.execute("INSERT OR IGNORE INTO tailor_queue (job_id, queued_at) VALUES (1, ?)", (NOW,))
            conn.commit()

    fake = FakeTailor(tmp_path, {1: TailorError("couldn't build: uv didn't run")}, on_call=requeue_1)
    assert run_queue(dbfile, conn, tmp_path, fake) == 0
    assert fake.calls == [1, 2, 1]  # a second run, not a crash on tailor_batch_jobs' UNIQUE
    assert conn.execute("SELECT COUNT(*) FROM tailor_batches").fetchone()[0] == 2


def test_a_stop_counts_the_jobs_still_waiting(dbfile, conn, tmp_path):
    for i in range(1, 5):
        add_job(conn, i, queue=i)
    fake = FakeTailor(tmp_path, {2: ClaudeUnavailable("resume: claude exited 1: Claude AI usage limit reached|1766300000")})
    assert run_queue(dbfile, conn, tmp_path, fake) == batch.STOPPED
    assert conn.execute("SELECT total FROM tailor_batches").fetchone()[0] == 4  # "Stopped after 1 of 4"
