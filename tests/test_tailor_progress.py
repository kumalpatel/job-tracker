"""One tailor run at a time (tailor.lock), its progress file, and the CLI's exit codes."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest

from job_tracker import db
from tailor import build, cli, pipeline, progress
from tailor.claude import TailorError
from tailor.jobinput import Job

REPO = Path(__file__).resolve().parent.parent


def test_hold_writes_running_steps_then_finished(tmp_path):
    dbfile = tmp_path / "job_tracker.db"
    with progress.hold(dbfile, "42") as p:
        s = progress.read(progress.progress_path(dbfile))
        assert (s["state"], s["pid"], s["job"], s["job_id"], s["step"]) == ("running", os.getpid(), "42", 42, 0)
        p.job_found(42, "Acme", "Engineer")
        p.step(3, 1)
        s = progress.read(progress.progress_path(dbfile))
        assert (s["company"], s["title"], s["step"], s["rewrite"]) == ("Acme", "Engineer", 3, 1)
        p.step(4, None)
        assert progress.read(progress.progress_path(dbfile))["rewrite"] is None
        p.finish(0, folder="applications/x")
    s = progress.read(progress.progress_path(dbfile))
    assert (s["state"], s["exit_code"], s["folder"]) == ("finished", 0, "applications/x")
    assert s["finished_at"]


def test_a_url_job_has_no_job_id_until_its_found(tmp_path):
    dbfile = tmp_path / "job_tracker.db"
    with progress.hold(dbfile, "https://x/jobs/1") as p:
        assert progress.read(progress.progress_path(dbfile))["job_id"] is None
        p.finish(0)


def test_hold_marks_failed_when_the_block_raises(tmp_path):
    dbfile = tmp_path / "job_tracker.db"
    with pytest.raises(RuntimeError):
        with progress.hold(dbfile, "1"):
            raise RuntimeError("boom")
    s = progress.read(progress.progress_path(dbfile))
    assert (s["state"], s["exit_code"], s["error"]) == ("finished", 1, {"kind": "error", "message": "boom"})


def test_a_second_run_stops_at_once(tmp_path):
    """Another process holds the lock: this one raises TailorBusy naming the job, without waiting."""
    dbfile = tmp_path / "job_tracker.db"
    holder = textwrap.dedent(
        f"""
        import sys, time
        sys.path.insert(0, {str(REPO)!r})
        from tailor import progress
        with progress.hold({str(dbfile)!r}, "7") as p:
            p.job_found(7, "Globex", "Engineer")
            print("held", flush=True)
            time.sleep(30)
        """
    )
    proc = subprocess.Popen([sys.executable, "-c", holder], stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout.readline().strip() == "held"
        with pytest.raises(progress.TailorBusy, match="already going .for Globex."):
            with progress.hold(dbfile, "8"):
                pass
        # The running one's file is left alone.
        assert progress.read(progress.progress_path(dbfile))["job_id"] == 7
    finally:
        proc.kill()
        proc.wait()
    # Killed: the OS frees the lock, and the next run can start.
    with progress.hold(dbfile, "8") as p:
        p.finish(0)


# ---------------- the CLI ----------------


@pytest.fixture
def cli_env(tmp_path, monkeypatch):
    dbfile = tmp_path / "job_tracker.db"
    db.connect(dbfile).close()
    monkeypatch.setattr(cli.library, "load", lambda _d: object())
    monkeypatch.setattr(cli, "load_job", lambda _j, _c: Job(description="x", job_id=1, company="Acme", title="Engineer", status="new", source="job 1"))
    return dbfile


def _main(dbfile, tmp_path):
    return cli.main(["--job", "1", "--db", str(dbfile), "--applications-dir", str(tmp_path / "apps")])


def _state(dbfile):
    return progress.read(progress.progress_path(dbfile))


def test_cli_reports_each_step_and_the_folder(cli_env, tmp_path, monkeypatch):
    seen = []

    def fake_tailor(job, conn, runner, builder, lib, root, log, on_step):
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == cli.DB_WAIT_MS
        for n in range(1, 7):
            on_step(n, 1 if n == 3 else None)
            seen.append(_state(cli_env)["step"])
        return SimpleNamespace(folder=Path("unused"))

    monkeypatch.setattr(pipeline, "tailor", fake_tailor)
    monkeypatch.setattr(cli, "report", lambda _r: "report")
    monkeypatch.setattr(cli.output, "rel", lambda _f: "applications/2026-12-20-acme-engineer")
    assert _main(cli_env, tmp_path) == 0
    assert seen == [1, 2, 3, 4, 5, 6]
    s = _state(cli_env)
    assert (s["state"], s["exit_code"], s["company"], s["folder"]) == ("finished", 0, "Acme", "applications/2026-12-20-acme-engineer")
    assert "error" not in s


@pytest.mark.parametrize(
    "exc, code, error",
    [
        (
            pipeline.FactCheckFailed(
                "the fact check still rejected 1 claim(s)",
                caught=[],
                failures=[{"claim_id": "summary", "text": "Led a team", "problem": "No team lead role.", "verdict": "not_backed"}],
                questions=["Did you lead a team?"],
            ),
            3,
            {
                "kind": "fact_check",
                "message": "the fact check still rejected 1 claim(s)",
                "failures": [{"claim_id": "summary", "text": "Led a team", "problem": "No team lead role."}],
                "questions": ["Did you lead a team?"],
            },
        ),
        (
            build.StillTooLong("still past one page", ["team/dash", "ai/chat"]),
            4,
            {"kind": "too_long", "message": "still past one page", "dropped": ["team/dash", "ai/chat"]},
        ),
        (TailorError("the claude command isn't on PATH"), 1, {"kind": "error", "message": "the claude command isn't on PATH"}),
    ],
)
def test_cli_exit_codes_carry_what_went_wrong(cli_env, tmp_path, monkeypatch, exc, code, error):
    def fake_tailor(*_a, **_k):
        raise exc

    monkeypatch.setattr(pipeline, "tailor", fake_tailor)
    assert _main(cli_env, tmp_path) == code
    s = _state(cli_env)
    assert (s["state"], s["exit_code"], s["error"]) == ("finished", code, error)


def test_cli_exits_5_while_another_tailor_run_holds_the_lock(cli_env, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(pipeline, "tailor", lambda *_a, **_k: pytest.fail("must not run"))
    with progress.hold(cli_env, "9") as p:
        p.job_found(9, "Globex", "Engineer")
        assert _main(cli_env, tmp_path) == 5
        assert "a tailor run is already going (for Globex)" in capsys.readouterr().err
        assert _state(cli_env)["job_id"] == 9  # the running one's file is untouched
        p.finish(0)


def test_no_database_exits_1_without_a_progress_file(tmp_path):
    assert cli.main(["--job", "1", "--db", str(tmp_path / "missing.db")]) == 1
    assert not progress.progress_path(tmp_path / "missing.db").exists()


def test_a_batch_keeps_how_the_single_run_before_it_ended(tmp_path):
    dbf = tmp_path / "job_tracker.db"
    with progress.hold(dbf, "12") as p:
        p.job_found(12, "Globex", "Engineer")
        p.finish(3, error={"kind": "fact_check", "message": "m"})
    with progress.hold(dbf, "batch") as b:
        assert b.state["previous"]["job_id"] == 12 and b.state["previous"]["exit_code"] == 3
        assert b.state["previous"]["error"]["kind"] == "fact_check"
        b.finish(0)
    # A batch after a batch carries nothing over.
    with progress.hold(dbf, "batch") as b:
        b.batch_started(1, 0, "save")
        b.finish(0)
    with progress.hold(dbf, "batch") as b:
        assert "previous" not in b.state
        b.finish(0)
