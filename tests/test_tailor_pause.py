"""The pause after Claude's usage limit (tailor/pause.py): reading the reset time, what a save's worker
and the 7:00 catch-up do while it's on, and what a run by hand does."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from job_tracker import db
from tailor import batch, cli, pause, progress
from tailor.claude import ClaudeUnavailable, TailorError
from tests.test_tailor_batch import FakeTailor, add_job, in_queue, set_setting

PHOENIX = ZoneInfo("America/Phoenix")
NOW = datetime(2026, 12, 22, 18, 0, tzinfo=UTC)  # 11:00 AM in Phoenix
LIMIT = "resume: claude exited 1: You've hit your session limit \u00b7 resets 3pm (America/Phoenix)"
RESET = datetime(2026, 12, 22, 22, 0, tzinfo=UTC)


@pytest.fixture
def dbfile(tmp_path):
    return tmp_path / "job_tracker.db"


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """The queue stamps jobs with the time now: make it the tests' own, so they pass at any hour."""

    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz)

    monkeypatch.setattr(batch, "datetime", Fixed)


@pytest.fixture
def conn(dbfile):
    c = db.connect(dbfile)
    yield c
    c.close()


def go(dbfile, conn, tmp_path, fake, trigger, now=NOW, lines=None):
    return batch.run(
        dbfile, conn, trigger=trigger, count=5, runner=None, builder=None, load_library=lambda: None,
        applications_root=tmp_path / "applications", say=(lines.append if lines is not None else lambda _m: None),
        tailor=fake, check_tools=lambda: None, sleep=lambda s: pytest.fail("slept"), now=lambda: now,
    )  # fmt: skip


def batches(conn):
    return conn.execute("SELECT COUNT(*) FROM tailor_batches").fetchone()[0]


# ---------------- the reset time ----------------


@pytest.mark.parametrize(
    "message, utc",
    [
        (f"Claude AI usage limit reached|{int(RESET.timestamp())}", "2026-12-22T22:00"),
        (f"Claude AI usage limit reached|{int(RESET.timestamp())}000", "2026-12-22T22:00"),
        ("You've hit your session limit \u00b7 resets 3pm (America/Phoenix)", "2026-12-22T22:00"),
        ("You've hit your limit \u00b7 resets 3:45pm", "2026-12-22T22:45"),
        ("5-hour limit reached \u2219 resets at 12am", "2026-12-23T07:00"),
        ("resets 9am", "2026-12-23T16:00"),  # 9 AM has gone: tomorrow's
        ("You've hit your weekly limit \u00b7 resets Dec 24 at 3pm (America/New_York)", "2026-12-24T20:00"),
        ("resets Dec 24, 9:30am", "2026-12-24T16:30"),
        ("resets Dec 24, 2026, 3pm (America/Phoenix)", "2026-12-24T22:00"),
        ("resets Dec 24, 2027, 3pm", None),
        ("Claude AI usage limit reached", None),
        ("resets 10:59am", None),  # a minute ago: it just reset, not tomorrow
        ("resets Dec 31, 3pm", None),  # further off than a weekly limit
        ("Claude AI usage limit reached|1766300000", None),  # past
        ("resets 3pm (Mars/Olympus)", None),
        ("resets Feb 30, 3pm", None),
        ("resets 15pm", None),
    ],
)
def test_reset_time(message, utc):
    found = pause.reset_time(message, NOW, PHOENIX)
    assert (found and found.strftime("%Y-%m-%dT%H:%M")) == utc


def test_reset_time_over_new_year():
    now = datetime(2026, 12, 30, 18, 0, tzinfo=UTC)
    for text in ("resets Jan 2, 3pm", "resets Jan 2, 2027, 3pm", "resets Jan 2, 2027 at 3pm (America/Phoenix)"):
        assert pause.reset_time(text, now, PHOENIX) == datetime(2027, 1, 2, 22, 0, tzinfo=UTC)


@pytest.mark.parametrize("message, limit", [
    ("You've hit your session limit \u00b7 resets 3pm", True),
    ("You\u2019ve hit your limit \u00b7 resets 3pm", True),
    ("You've hit your org's monthly usage limit", True),
    ("5-hour limit reached", True),
    ("Claude Code isn't signed in: please run /login", False),
    ("Prompt is too long", False),
    ("Server is temporarily limiting requests (not your usage limit)", False),
    ("Context limit reached", False),
    ("429 rate_limit_error", False),
])  # fmt: skip
def test_what_counts_as_the_limit(message, limit):
    from tailor.claude import _failure

    exc = _failure(message)
    assert isinstance(exc, ClaudeUnavailable) or not limit
    assert (isinstance(exc, ClaudeUnavailable) and exc.is_limit) is limit


def test_the_envelope_wins_over_a_warning_on_stderr(monkeypatch):
    import json
    import shutil
    import subprocess

    from tailor.claude import claude_runner

    out = json.dumps({"is_error": True, "usage": {}, "result": "You've hit your session limit \u00b7 resets 3pm"})
    monkeypatch.setattr(shutil, "which", lambda name: "/bin/claude")
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, stdout=out, stderr="a warning"))
    with pytest.raises(ClaudeUnavailable, match="resets 3pm") as e:
        claude_runner()("parse", "p", {})
    assert e.value.is_limit


def test_words_in_an_answer_that_isnt_json_are_never_the_limit(monkeypatch):
    import shutil
    import subprocess

    from tailor.claude import claude_runner

    monkeypatch.setattr(shutil, "which", lambda name: "/bin/claude")
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout="Built usage limit services", stderr=""))
    with pytest.raises(TailorError) as e:
        claude_runner()("parse", "p", {})
    assert not isinstance(e.value, ClaudeUnavailable)


def test_a_server_that_is_busy_stops_the_run_but_doesnt_pause(dbfile, conn, tmp_path):
    from tailor.claude import _failure

    add_job(conn, 1, queue=1)
    busy = _failure("Server is temporarily limiting requests (not your usage limit)")
    assert go(dbfile, conn, tmp_path, FakeTailor(tmp_path, {1: busy}), "save") == batch.STOPPED
    assert conn.execute("SELECT stop_reason FROM tailor_batches").fetchone()[0] == "Claude is too busy right now"
    assert pause.read(conn) is None


def test_a_known_reset_isnt_swapped_for_a_guess(conn):
    pause.begin(conn, LIMIT, NOW)
    assert pause.begin(conn, "usage limit reached", NOW) == pause.read(conn) == pause.Pause(RESET, True)


# ---------------- the queue ----------------


def test_the_limit_pauses_saves_until_it_resets(dbfile, conn, tmp_path):
    add_job(conn, 1, queue=1)
    add_job(conn, 2, queue=2)
    assert go(dbfile, conn, tmp_path, FakeTailor(tmp_path, {1: ClaudeUnavailable(LIMIT)}), "save") == batch.STOPPED
    assert pause.read(conn) == pause.Pause(RESET, True)

    fake, lines = FakeTailor(tmp_path, {}), []
    assert go(dbfile, conn, tmp_path, fake, "save", lines=lines) == 0
    assert fake.calls == [] and in_queue(conn) == [1, 2] and batches(conn) == 1
    assert "usage limit" in lines[0] and "2 waiting" in lines[0]

    assert go(dbfile, conn, tmp_path, fake, "save", now=RESET + timedelta(seconds=1)) == 0
    assert fake.calls == [1, 2] and pause.read(conn) is None


def test_an_hour_when_the_reset_time_cant_be_read(dbfile, conn, tmp_path):
    add_job(conn, 1, queue=1)
    go(dbfile, conn, tmp_path, FakeTailor(tmp_path, {1: ClaudeUnavailable("Claude AI usage limit reached")}), "save")
    assert pause.read(conn) == pause.Pause(NOW + timedelta(hours=1), False)


def test_other_claude_failures_dont_pause(dbfile, conn, tmp_path):
    add_job(conn, 1, queue=1)
    assert go(dbfile, conn, tmp_path, FakeTailor(tmp_path, {1: ClaudeUnavailable("Not logged in")}), "save") == batch.STOPPED
    assert pause.read(conn) is None


def test_the_morning_queues_its_catch_up_and_waits(dbfile, conn, tmp_path):
    pause.begin(conn, LIMIT, NOW)
    add_job(conn, 1)
    fake = FakeTailor(tmp_path, {})
    assert go(dbfile, conn, tmp_path, fake, "daily") == 0
    assert fake.calls == [] and in_queue(conn) == [1] and batches(conn) == 0


def test_by_hand_runs_anyway_and_a_success_ends_the_pause(dbfile, conn, tmp_path):
    pause.begin(conn, LIMIT, NOW)
    add_job(conn, 1)
    fake = FakeTailor(tmp_path, {})
    assert go(dbfile, conn, tmp_path, fake, "manual") == 0
    assert fake.calls == [1] and pause.read(conn) is None


def test_by_hand_that_hits_it_again_keeps_the_pause(dbfile, conn, tmp_path):
    pause.begin(conn, "usage limit reached", NOW)
    add_job(conn, 1)
    assert go(dbfile, conn, tmp_path, FakeTailor(tmp_path, {1: ClaudeUnavailable(LIMIT)}), "manual") == batch.STOPPED
    assert pause.read(conn) == pause.Pause(RESET, True)


def test_a_worker_that_waited_for_a_run_that_hit_the_limit_starts_nothing(dbfile, conn, tmp_path, monkeypatch):
    add_job(conn, 1, queue=1)
    hold = progress.hold

    def hold_after_the_limit(*args, **kw):  # the job page's run it waited for ended on the limit
        pause.begin(conn, LIMIT, NOW)
        return hold(*args, **kw)

    monkeypatch.setattr(progress, "hold", hold_after_the_limit)
    fake = FakeTailor(tmp_path, {})
    assert go(dbfile, conn, tmp_path, fake, "save") == 0  # and it doesn't spin on the job still queued
    assert fake.calls == [] and in_queue(conn) == [1]


# ---------------- one job by hand ----------------


def test_a_single_job_starts_and_lifts_the_pause(dbfile, conn, tmp_path, monkeypatch):
    add_job(conn, 1)
    monkeypatch.setattr(cli.library, "load", lambda _d: None)
    monkeypatch.setattr(cli, "report", lambda _r: "")
    plan = {"raise": ClaudeUnavailable("Claude AI usage limit reached")}

    def tailor(job, *args, **kw):
        if exc := plan["raise"]:
            raise exc
        folder = tmp_path / "job-1"
        return type("R", (), {"folder": folder})()

    monkeypatch.setattr(cli.pipeline, "tailor", tailor)
    argv = ["--job", "1", "--db", str(dbfile)]
    assert cli.main(argv) == 1
    assert pause.active(conn, datetime.now(UTC)) and not pause.read(conn).known
    plan["raise"] = TailorError("a build that didn't run")
    assert cli.main(argv) == 1
    assert pause.active(conn, datetime.now(UTC))  # says nothing about the limit
    plan["raise"] = None
    assert cli.main(argv) == 0
    # Over, but still recorded, so the dashboard starts the queue that waits.
    assert pause.read(conn) and not pause.active(conn, datetime.now(UTC))


@pytest.mark.parametrize("value", [None, [], {"until": 5}, {"until": "soon"}, {"until": "2026-12-22T22:00:00"}, {"until": "2036-01-01T00:00:00+00:00"}])
def test_an_unreadable_pause_is_no_pause(conn, value):
    set_setting(conn, "tailor_pause", value)
    assert pause.active(conn, NOW) is None
