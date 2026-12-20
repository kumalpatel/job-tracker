"""One run at a time (run.lock) and the progress file the dashboard reads."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap

import pytest

import run_feed as cli
from job_tracker import runlock


def test_hold_writes_running_then_finished(tmp_path):
    dbfile = tmp_path / "job_tracker.db"
    with runlock.hold(dbfile, "collect") as progress:
        state = runlock.read_progress(runlock.progress_path(dbfile))
        assert state["state"] == "running"
        assert state["pid"] == os.getpid()
        assert state["kind"] == "collect"
        progress.stage("boards", 3, 10)
        state = runlock.read_progress(runlock.progress_path(dbfile))
        assert (state["stage"], state["done"], state["total"]) == ("boards", 3, 10)
        progress.run_id(7)
        progress.finish(0)
    state = runlock.read_progress(runlock.progress_path(dbfile))
    assert state["state"] == "finished"
    assert state["exit_code"] == 0
    assert state["run_id"] == 7
    assert state["finished_at"]


def test_hold_marks_failed_when_the_block_raises(tmp_path):
    dbfile = tmp_path / "job_tracker.db"
    with pytest.raises(RuntimeError):
        with runlock.hold(dbfile, "score-only"):
            raise RuntimeError("boom")
    state = runlock.read_progress(runlock.progress_path(dbfile))
    assert (state["state"], state["exit_code"]) == ("finished", 1)


def test_lock_is_released_after_the_block(tmp_path):
    dbfile = tmp_path / "job_tracker.db"
    with runlock.hold(dbfile, "collect"):
        pass
    with runlock.hold(dbfile, "collect"):  # would raise RunBusy if still held
        pass


def _hold_in_child(dbfile, ready):
    """Another process that holds the lock until its stdin closes."""
    code = textwrap.dedent(
        f"""
        import sys
        from job_tracker import runlock
        with runlock.hold({str(dbfile)!r}, "collect") as p:
            open({str(ready)!r}, "w").close()
            sys.stdin.read()
            p.finish(0)
        """
    )
    return subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, cwd=os.getcwd())


def _wait_for(path, timeout=10.0):
    import time

    end = time.monotonic() + timeout
    while not path.exists():
        if time.monotonic() > end:
            raise AssertionError("child never took the lock")
        time.sleep(0.05)


def test_second_run_is_refused_while_one_is_going(tmp_path):
    dbfile = tmp_path / "job_tracker.db"
    ready = tmp_path / "ready"
    child = _hold_in_child(dbfile, ready)
    try:
        _wait_for(ready)
        with pytest.raises(runlock.RunBusy) as busy:
            with runlock.hold(dbfile, "collect"):
                pass
        assert busy.value.kind == "collect"
        assert "already going (started" in str(busy.value)
        # The refused one must not overwrite the running one's progress.
        assert runlock.read_progress(runlock.progress_path(dbfile))["pid"] == child.pid
    finally:
        child.communicate(b"")
    with runlock.hold(dbfile, "collect"):  # free again once the child is gone
        pass


def test_cli_exits_3_when_busy(tmp_path):
    dbfile = tmp_path / "job_tracker.db"
    ready = tmp_path / "ready"
    child = _hold_in_child(dbfile, ready)
    try:
        _wait_for(ready)
        code = cli.main(["--db", str(dbfile), "--score-only"])
    finally:
        child.communicate(b"")
    assert code == cli.BUSY == 3


def test_dry_run_needs_no_lock(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(runlock, "hold", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(cli, "_run", lambda *a, **k: 0)
    assert cli.main(["--db", str(tmp_path / "x.db"), "--dry-run"]) == 0
    assert calls == []


def test_progress_write_failure_does_not_raise(tmp_path):
    p = runlock.Progress(tmp_path / "missing-dir" / "run-progress.json", "collect", "2026-12-19T14:00:00+00:00")
    p.stage("boards", 1, 2)  # no exception
    p.finish(0)


def test_unreadable_progress_reads_as_none(tmp_path):
    f = tmp_path / "run-progress.json"
    f.write_text("{not json")
    assert runlock.read_progress(f) is None
    f.write_text(json.dumps([1, 2]))
    assert runlock.read_progress(f) is None


def test_sigterm_exit_code_is_recorded(tmp_path):
    dbfile = tmp_path / "job_tracker.db"
    with pytest.raises(SystemExit):
        with runlock.hold(dbfile, "score-only"):
            raise SystemExit(143)
    assert runlock.read_progress(runlock.progress_path(dbfile))["exit_code"] == 143


def test_sync_resume_prompt_does_not_hold_the_lock(tmp_path, monkeypatch):
    """While the y/N question waits, another run can take the lock."""
    dbfile = tmp_path / "job_tracker.db"
    held_during_prompt = []

    def confirm(question):
        try:
            with runlock.hold(dbfile, "collect"):
                held_during_prompt.append(False)
        except runlock.RunBusy:
            held_during_prompt.append(True)
        return False

    monkeypatch.setattr(cli.resume_sync, "build", lambda src: "# new resume\n")
    monkeypatch.setattr(cli.resume_sync, "read_source", lambda src: None)
    monkeypatch.setattr(cli.resume, "parse", lambda text: None)
    resume_file = tmp_path / "resume.md"
    resume_file.write_text("# old\n")
    code = cli.main(["--db", str(dbfile), "--sync-resume", "--resume", str(resume_file)], confirm=confirm)
    assert code == 1  # not confirmed
    assert held_during_prompt == [False]
