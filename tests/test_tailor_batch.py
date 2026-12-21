"""Overnight tailoring (tailor/batch.py): which jobs it picks, going on past a job's failure,
stopping when Claude fails, its records, the progress file, Settings, and the daily run's hook.

The tailor step itself is faked: these tests are about the batch, not the resume."""

from __future__ import annotations

import fcntl
import json
import logging
import os
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

import run_feed
from job_tracker import db, runlock, schedule
from tailor import batch, build, cli, pipeline, progress
from tailor.claude import ClaudeUnavailable, TailorError, plain_reason

TODAY = date(2026, 12, 20)
NOW = "2026-12-20T14:00:00+00:00"  # 7:00 AM in Phoenix
DAYS_AGO = {0: NOW, 1: "2026-12-19T14:00:00+00:00", 2: "2026-12-18T14:00:00+00:00", 3: "2026-12-17T14:00:00+00:00"}


@pytest.fixture
def dbfile(tmp_path) -> Path:
    return tmp_path / "job_tracker.db"


@pytest.fixture
def conn(dbfile):
    c = db.connect(dbfile)
    yield c
    c.close()


def add_job(conn, job_id: int, score: int | None, *, status="new", age=0, family="software", **cols) -> int:
    fields = {
        "id": job_id, "source": "greenhouse", "external_id": f"x{job_id}", "company": f"Co {job_id}",
        "title": f"Engineer {job_id}", "first_seen_at": DAYS_AGO[age], "last_seen_at": NOW,
        "status": status, "status_changed_at": NOW, "role_family": family, "description": "Python " * 60,
        **cols,
    }  # fmt: skip
    names = ", ".join(fields)
    conn.execute(f"INSERT INTO jobs ({names}) VALUES ({', '.join('?' for _ in fields)})", list(fields.values()))
    conn.execute("INSERT INTO status_history (job_id, status, changed_at) VALUES (?, ?, ?)", (job_id, "new", DAYS_AGO[age]))
    if status != "new":
        conn.execute("INSERT INTO status_history (job_id, status, changed_at) VALUES (?, ?, ?)", (job_id, status, NOW))
    if score is not None:
        conn.execute("INSERT INTO job_scores (job_id, score, scored_at) VALUES (?, ?, ?)", (job_id, score, NOW))
    conn.commit()
    return job_id


def set_setting(conn, key: str, value) -> None:
    conn.execute(
        "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, json.dumps(value), NOW),
    )
    conn.commit()


def ids(conn, count=15):
    return [c.job_id for c in batch.candidates(conn, count, today=TODAY)]


# ---------------- which jobs ----------------


def test_picks_new_matches_best_first_then_newest_id(conn):
    add_job(conn, 1, 70)
    add_job(conn, 2, 90)
    add_job(conn, 3, 70)
    add_job(conn, 4, 80)
    assert ids(conn) == [2, 4, 3, 1]
    assert ids(conn, 2) == [2, 4]
    assert ids(conn, 0) == []


def test_only_whats_in_new_matches(conn):
    add_job(conn, 1, 90)  # in
    add_job(conn, 2, 90, status="saved")
    add_job(conn, 3, 90, status="skipped")
    add_job(conn, 4, 59)  # below the default cutoff of 60
    add_job(conn, 5, 90, age=3)  # Older (the default "older after" is 3 days)
    add_job(conn, 6, 90, excluded_reason="not remote")
    add_job(conn, 7, 90, duplicate_of=1)
    add_job(conn, 8, 90, listing_closed_at=NOW)
    add_job(conn, 9, 90, move_for="Boston, MA")  # Worth moving for, not New matches
    add_job(conn, 10, None)  # not scored
    add_job(conn, 11, 90, age=2)  # in: found 2 days ago
    add_job(conn, 12, 60)  # in: at the cutoff
    assert ids(conn) == [11, 1, 12]


def test_cutoff_and_aging_follow_settings(conn):
    add_job(conn, 1, 75, age=2)
    add_job(conn, 2, 65)
    set_setting(conn, "cutoff", 70)
    assert ids(conn) == [1]
    set_setting(conn, "aging", {"olderAfterDays": 2, "hideAfterDays": 14})
    assert ids(conn) == []
    set_setting(conn, "cutoff", "oops")  # unreadable: the default 60
    assert ids(conn) == [2]


def test_never_tailored_and_never_failed_in_a_batch(conn):
    add_job(conn, 1, 90)
    add_job(conn, 2, 80)
    add_job(conn, 3, 70)
    conn.execute("INSERT INTO applications (job_id, folder, created_at, updated_at) VALUES (1, 'applications/a', ?, ?)", (NOW, NOW))
    conn.execute("INSERT INTO tailor_batches (id, trigger, started_at, state, total) VALUES (1, 'daily', ?, 'done', 2)", (NOW,))
    add_job(conn, 4, 60)
    fail = "INSERT INTO tailor_batch_jobs (batch_id, job_id, position, outcome, error, finished_at) VALUES (1, ?, ?, ?, ?, ?)"
    conn.execute(fail, (2, 1, "failed", json.dumps({"kind": "fact_check", "message": "m"}), NOW))
    conn.execute(fail, (3, 2, "skipped", None, NOW))
    conn.execute(fail, (4, 3, "failed", json.dumps({"kind": "error", "message": "the resume build didn't run"}), NOW))
    conn.commit()
    # Skipped (you acted first) and plain errors (maybe not the job's fault) aren't held against a job.
    assert ids(conn) == [3, 4]


def test_reposts_only_when_the_earlier_one_was_dismissed(conn):
    add_job(conn, 1, 50, status="applied")
    add_job(conn, 2, 50, status="saved")
    add_job(conn, 3, 50, status="skipped")
    add_job(conn, 4, 50)  # moved back to New: the dashboard hides its repost
    add_job(conn, 11, 90, repost_of=1)
    add_job(conn, 12, 90, repost_of=2)
    add_job(conn, 13, 90, repost_of=3)
    add_job(conn, 14, 90, repost_of=4)
    assert ids(conn) == [13]


def test_the_day_is_phoenix_not_utc(conn, monkeypatch):
    # 11:30 PM on Dec 17 in Phoenix is Dec 18 in UTC: 3 days before Dec 20 in Phoenix, so Older.
    add_job(conn, 1, 90, first_seen_at="2026-12-18T06:30:00+00:00")
    assert ids(conn) == []
    monkeypatch.setenv("JOB_TRACKER_TZ", "UTC")
    assert ids(conn) == [1]


def test_settings_default_on_and_5_and_are_clamped(conn):
    assert batch.load_settings(conn) == batch.Settings(on=True, count=5)
    set_setting(conn, "tailor_batch", {"on": False, "count": 40})
    assert batch.load_settings(conn) == batch.Settings(on=False, count=15)
    set_setting(conn, "tailor_batch", {"on": "yes", "count": -2})
    assert batch.load_settings(conn) == batch.Settings(on=True, count=0)
    set_setting(conn, "tailor_batch", [1, 2])
    assert batch.load_settings(conn) == batch.Settings()


# ---------------- running a batch ----------------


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
        questions = {"Questions the job asks": ["Can you start in January?"]} if what == "questions" else {}
        return SimpleNamespace(folder=folder, questions=questions)


def run_batch(dbfile, conn, tmp_path, fake, *, count=15, trigger="daily", lines=None):
    return batch.run(
        dbfile, conn, trigger=trigger, count=count, runner=None, builder=None, load_library=lambda: None,
        applications_root=tmp_path / "applications", say=(lines.append if lines is not None else lambda _m: None),
        tailor=fake, today=TODAY, check_tools=lambda: None,
    )  # fmt: skip


def outcomes(conn):
    return [tuple(r) for r in conn.execute("SELECT job_id, position, outcome FROM tailor_batch_jobs ORDER BY position")]


def test_a_failing_job_is_recorded_and_the_batch_goes_on(dbfile, conn, tmp_path):
    for i, s in enumerate([95, 90, 85, 80], start=1):
        add_job(conn, i, s)
    fake = FakeTailor(tmp_path, {
        2: pipeline.FactCheckFailed("still not backed", [], failures=[{"claim_id": "summary", "text": "Led 12", "problem": "No"}], questions=["Did you lead?"]),
        3: build.StillTooLong("over one page", ["job/bullet"]),
        4: "questions",
    })  # fmt: skip
    scores_before = conn.execute("SELECT job_id, score FROM job_scores ORDER BY job_id").fetchall()
    assert run_batch(dbfile, conn, tmp_path, fake) == 0
    assert fake.calls == [1, 2, 3, 4]
    assert outcomes(conn) == [(1, 1, "ready"), (2, 2, "failed"), (3, 3, "failed"), (4, 4, "needs_answers")]
    errors = [json.loads(r[0]) for r in conn.execute("SELECT error FROM tailor_batch_jobs WHERE outcome = 'failed' ORDER BY position")]
    assert errors[0]["kind"] == "fact_check" and errors[0]["failures"][0]["text"] == "Led 12" and errors[0]["questions"] == ["Did you lead?"]
    assert errors[1] == {"kind": "too_long", "message": "over one page", "dropped": ["job/bullet"]}
    b = conn.execute("SELECT trigger, state, total, stop_reason, finished_at FROM tailor_batches").fetchone()
    assert (b["trigger"], b["state"], b["total"], b["stop_reason"]) == ("daily", "done", 4, None) and b["finished_at"]
    # It never changes a score or a status.
    assert conn.execute("SELECT job_id, score FROM job_scores ORDER BY job_id").fetchall() == scores_before
    assert {r[0] for r in conn.execute("SELECT status FROM jobs")} == {"new"}


def test_an_unexpected_error_is_one_jobs_failure_too(dbfile, conn, tmp_path):
    add_job(conn, 1, 90)
    add_job(conn, 2, 80)
    fake = FakeTailor(tmp_path, {1: KeyError("boom")})
    assert run_batch(dbfile, conn, tmp_path, fake) == 0
    assert outcomes(conn) == [(1, 1, "failed"), (2, 2, "ready")]


def test_claude_failing_stops_the_batch_and_says_why(dbfile, conn, tmp_path):
    for i, s in enumerate([95, 90, 85], start=1):
        add_job(conn, i, s)
    fake = FakeTailor(tmp_path, {2: ClaudeUnavailable("resume: claude exited 1: Claude AI usage limit reached|1766300000")})
    lines: list[str] = []
    assert run_batch(dbfile, conn, tmp_path, fake, lines=lines) == batch.STOPPED
    assert fake.calls == [1, 2]
    assert outcomes(conn) == [(1, 1, "ready")]  # job 2 isn't held against it
    b = conn.execute("SELECT state, stop_reason FROM tailor_batches").fetchone()
    assert tuple(b) == ("stopped", "Claude's usage limit was reached")
    assert any("stopped" in l for l in lines)
    assert ids(conn) == [2, 3]  # the next batch picks them up again


def test_a_job_you_act_on_meanwhile_is_skipped(dbfile, conn, tmp_path):
    add_job(conn, 1, 95)
    add_job(conn, 2, 90)

    def skip_job_2(job_id):
        if job_id == 1:
            conn.execute("UPDATE jobs SET status = 'skipped' WHERE id = 2")
            conn.commit()

    fake = FakeTailor(tmp_path, {}, on_call=skip_job_2)
    assert run_batch(dbfile, conn, tmp_path, fake) == 0
    assert fake.calls == [1]
    assert outcomes(conn) == [(1, 1, "ready"), (2, 2, "skipped")]


def test_nothing_to_tailor_is_a_done_batch_of_0(dbfile, conn, tmp_path):
    assert run_batch(dbfile, conn, tmp_path, FakeTailor(tmp_path, {})) == 0
    assert tuple(conn.execute("SELECT state, total FROM tailor_batches").fetchone()) == ("done", 0)


def test_a_library_that_wont_load_fails_the_batch(dbfile, conn, tmp_path):
    add_job(conn, 1, 90)

    def bad():
        raise TailorError("missing library file: /x/experience.yaml")

    code = batch.run(dbfile, conn, trigger="manual", count=5, runner=None, builder=None, load_library=bad,
                     applications_root=tmp_path, say=lambda _m: None, tailor=FakeTailor(tmp_path, {}), today=TODAY,
                     check_tools=lambda: None)
    assert code == 1
    assert tuple(conn.execute("SELECT state, stop_reason FROM tailor_batches").fetchone()) == (
        "failed", "the library couldn't be read: missing library file: /x/experience.yaml")


def test_any_library_error_still_closes_the_batch(dbfile, conn, tmp_path):
    add_job(conn, 1, 90)

    def broken():
        raise KeyError("experience")

    code = batch.run(dbfile, conn, trigger="manual", count=5, runner=None, builder=None, load_library=broken,
                     applications_root=tmp_path, say=lambda _m: None, tailor=FakeTailor(tmp_path, {}), today=TODAY,
                     check_tools=lambda: None)
    assert code == 1
    assert conn.execute("SELECT state FROM tailor_batches").fetchone()[0] == "failed"


def test_missing_tools_stop_before_the_first_job(dbfile, conn, tmp_path):
    add_job(conn, 1, 90)
    fake = FakeTailor(tmp_path, {})
    code = batch.run(dbfile, conn, trigger="daily", count=5, runner=None, builder=None, load_library=lambda: None,
                     applications_root=tmp_path, say=lambda _m: None, tailor=fake, today=TODAY,
                     check_tools=lambda: "xelatex isn't installed (or isn't on the daily check's PATH), so no resume can be built")
    assert code == batch.STOPPED and fake.calls == []
    assert tuple(conn.execute("SELECT state, stop_reason FROM tailor_batches").fetchone())[0] == "stopped"
    assert outcomes(conn) == []


def test_two_plain_errors_in_a_row_stop_the_batch_but_job_failures_dont(dbfile, conn, tmp_path):
    for i, s in enumerate([95, 90, 85, 80, 75], start=1):
        add_job(conn, i, s)
    fake = FakeTailor(tmp_path, {
        1: TailorError("couldn't build: uv didn't run"),
        2: build.StillTooLong("over one page", []),  # the job's own: resets the count
        3: TailorError("couldn't build: uv didn't run"),
        4: TailorError("couldn't build: uv didn't run"),
    })  # fmt: skip
    assert run_batch(dbfile, conn, tmp_path, fake) == batch.STOPPED
    assert fake.calls == [1, 2, 3, 4]
    reason = conn.execute("SELECT stop_reason FROM tailor_batches").fetchone()[0]
    assert reason.startswith("2 jobs in a row couldn't be tailored") and "uv didn't run" in reason
    assert ids(conn) == [1, 3, 4, 5]  # only the one-page failure is left out of later batches


def test_a_stop_mid_job_leaves_no_job_in_the_progress_file(dbfile, conn, tmp_path):
    add_job(conn, 1, 90)
    with pytest.raises(SystemExit):
        run_batch(dbfile, conn, tmp_path, FakeTailor(tmp_path, {1: SystemExit(143)}))
    end = progress.read(progress.progress_path(dbfile))
    assert (end["state"], end["exit_code"], end["job_id"]) == ("finished", 143, None)
    assert tuple(conn.execute("SELECT state, stop_reason FROM tailor_batches").fetchone()) == ("failed", "it was stopped before it finished")


def test_progress_file_follows_the_batch_and_ends_without_a_job(dbfile, conn, tmp_path):
    add_job(conn, 1, 95)
    add_job(conn, 2, 90)
    seen = []

    def look(job_id):
        seen.append(progress.read(progress.progress_path(dbfile)))

    assert run_batch(dbfile, conn, tmp_path, FakeTailor(tmp_path, {}, on_call=look), count=2) == 0
    assert [(s["state"], s["job_id"], s["batch"]["index"], s["batch"]["total"]) for s in seen] == [("running", 1, 1, 2), ("running", 2, 2, 2)]
    end = progress.read(progress.progress_path(dbfile))
    assert (end["state"], end["exit_code"], end["job_id"], end["company"]) == ("finished", 0, None, None)
    assert end["batch"]["id"] == 1 and end["batch"]["trigger"] == "daily"


def test_another_tailor_run_means_no_batch(dbfile, conn, tmp_path):
    add_job(conn, 1, 90)
    fd = os.open(progress.lock_path(dbfile), os.O_RDWR | os.O_CREAT)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        assert run_batch(dbfile, conn, tmp_path, FakeTailor(tmp_path, {})) == 5
    finally:
        os.close(fd)
    assert conn.execute("SELECT COUNT(*) FROM tailor_batches").fetchone()[0] == 0


def test_tailor_now_waits_for_a_check_but_the_daily_one_doesnt_ask(dbfile, conn, tmp_path):
    add_job(conn, 1, 90)
    assert runlock.running(dbfile) is False
    with runlock.hold(dbfile, "collect") as p:
        assert runlock.running(dbfile) is True
        assert run_batch(dbfile, conn, tmp_path, FakeTailor(tmp_path, {}), trigger="manual") == batch.SCORING
        p.finish(0)
    assert conn.execute("SELECT COUNT(*) FROM tailor_batches").fetchone()[0] == 0
    assert runlock.running(dbfile) is False


def test_a_job_rescored_below_the_cutoff_mid_batch_is_skipped(dbfile, conn, tmp_path):
    add_job(conn, 1, 95)
    add_job(conn, 2, 90)

    def rescore(job_id):
        if job_id == 1:
            conn.execute("UPDATE job_scores SET score = 40 WHERE job_id = 2")
            conn.commit()

    fake = FakeTailor(tmp_path, {}, on_call=rescore)
    assert run_batch(dbfile, conn, tmp_path, fake) == 0
    assert outcomes(conn) == [(1, 1, "ready"), (2, 2, "skipped")]


def test_whitespace_only_move_for_counts_as_none(conn):
    add_job(conn, 1, 90, move_for="\n\t ")
    assert ids(conn) == [1]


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


def test_cli_batch_obeys_settings_for_the_daily_trigger(dbfile, conn, capsys):
    set_setting(conn, "tailor_batch", {"on": False, "count": 5})
    assert cli.main(["--batch", "--trigger", "daily", "--db", str(dbfile)]) == 0
    assert "off in Settings" in capsys.readouterr().err
    set_setting(conn, "tailor_batch", {"on": True, "count": 0})
    assert cli.main(["--batch", "--db", str(dbfile)]) == 0
    assert "is 0 in Settings" in capsys.readouterr().err
    assert conn.execute("SELECT COUNT(*) FROM tailor_batches").fetchone()[0] == 0


def test_cli_job_and_batch_dont_mix(dbfile, conn, capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["--batch", "--job", "1", "--db", str(dbfile)])
    assert e.value.code == 2
    assert cli.main(["--job", "1", "--count", "3", "--db", str(dbfile)]) == 2


# ---------------- the daily run's hook ----------------


@pytest.fixture
def hooked(monkeypatch):
    """run_feed.main with the run itself faked (it returns `code`), recording tailor batch starts."""
    started: list[str] = []
    state = {"code": 0}
    monkeypatch.setattr(run_feed, "_locked", lambda args, log, kind, body: state["code"])

    def main(*flags, code=0):
        state["code"] = code
        return run_feed.main([*flags], tailor_fn=lambda db_path: started.append(db_path) or 0)

    return SimpleNamespace(main=main, started=started)


def test_only_the_daily_run_tailors(hooked, dbfile, conn):
    assert hooked.main("--db", str(dbfile)) == 0
    assert hooked.main("--db", str(dbfile), "--score-only") == 0
    assert hooked.started == []
    assert hooked.main("--db", str(dbfile), "--daily") == 0
    assert hooked.started == [str(dbfile)]


def test_the_daily_run_tailors_only_after_a_run_that_worked(hooked, dbfile, conn, caplog):
    caplog.set_level(logging.INFO)
    assert hooked.main("--db", str(dbfile), "--daily", code=1) == 1
    assert hooked.main("--db", str(dbfile), "--daily", code=run_feed.BUSY) == run_feed.BUSY
    assert hooked.started == []
    assert "another run was going at 7:00" in caplog.text and "the run didn't finish" in caplog.text


def test_the_daily_run_follows_the_switch_and_count(hooked, dbfile, conn):
    set_setting(conn, "tailor_batch", {"on": False, "count": 5})
    hooked.main("--db", str(dbfile), "--daily")
    set_setting(conn, "tailor_batch", {"on": True, "count": 0})
    hooked.main("--db", str(dbfile), "--daily")
    assert hooked.started == []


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
