"""The daily LaunchAgent. launchctl is always faked; the real ~/Library/LaunchAgents is never used."""

from __future__ import annotations

import plistlib
import subprocess
from pathlib import Path

import pytest

import run_feed as cli
from job_tracker import schedule


class FakeLaunchctl:
    def __init__(self, *, bootstrap_code: int = 0, bootstrap_codes: list[int] | None = None):
        self.calls: list[list[str]] = []
        self.loaded = False
        self.bootstrap_code = bootstrap_code
        self.bootstrap_codes = list(bootstrap_codes or [])  # used first, one per bootstrap

    def __call__(self, args):
        self.calls.append(list(args))
        code = 0
        if args[0] == "bootstrap":
            code = self.bootstrap_codes.pop(0) if self.bootstrap_codes else self.bootstrap_code
            self.loaded = code == 0
        elif args[0] == "bootout":
            code = 0 if self.loaded else 3
            self.loaded = False
        elif args[0] == "print":
            code = 0 if self.loaded else 113
        return subprocess.CompletedProcess(args, code, "", "boom" if code else "")


@pytest.fixture(autouse=True)
def agents(tmp_path, monkeypatch):
    d = tmp_path / "LaunchAgents"
    monkeypatch.setenv("JOB_TRACKER_AGENTS_DIR", str(d))
    return d


def test_plist_runs_run_feed_at_seven(tmp_path):
    project = tmp_path / "proj"
    data = plistlib.loads(schedule.build_plist(project, "/opt/homebrew/bin/uv"))
    assert data["Label"] == "local.job-tracker.daily"
    assert data["StartCalendarInterval"] == {"Hour": 7, "Minute": 0}
    assert data["ProgramArguments"][0] == "/opt/homebrew/bin/uv"
    assert data["ProgramArguments"][-4] == str(project / "run_feed.py")
    assert data["ProgramArguments"][-3:] == ["--db", str(project / "data" / "job_tracker.db"), "--daily"]
    assert data["WorkingDirectory"] == str(project)
    assert data["StandardOutPath"] == str(project / "data" / "logs" / "daily.log")
    assert data["EnvironmentVariables"]["PATH"].startswith("/opt/homebrew/bin:")
    assert data["RunAtLoad"] is False


def test_turn_on_writes_and_loads_then_off_removes(agents, tmp_path, monkeypatch):
    monkeypatch.setattr(schedule, "mac_time_zone", lambda: "America/Phoenix")
    fake = FakeLaunchctl()
    warnings = schedule.turn_on(launchctl=fake, uv="/usr/bin/true", project_dir=tmp_path / "proj")
    assert warnings == []
    path = agents / "local.job-tracker.daily.plist"
    assert path.exists()
    assert ["bootstrap", schedule._domain(), str(path)] in fake.calls
    assert (tmp_path / "proj" / "data" / "logs").is_dir()
    st = schedule.status(launchctl=fake)
    assert st.on and st.loaded

    schedule.turn_off(launchctl=fake)
    assert not path.exists()
    st = schedule.status(launchctl=fake)
    assert not st.on and not st.loaded


def test_turn_on_twice_changes_nothing_the_second_time(tmp_path, monkeypatch):
    monkeypatch.setattr(schedule, "mac_time_zone", lambda: "America/Phoenix")
    fake = FakeLaunchctl()
    schedule.turn_on(launchctl=fake, uv="/usr/bin/true", project_dir=tmp_path)
    schedule.turn_on(launchctl=fake, uv="/usr/bin/true", project_dir=tmp_path)
    assert [c[0] for c in fake.calls] == ["print", "bootstrap", "print"]


def test_a_changed_plist_is_reloaded(tmp_path):
    fake = FakeLaunchctl()
    schedule.turn_on(launchctl=fake, uv="/usr/bin/true", project_dir=tmp_path)
    schedule.turn_on(launchctl=fake, uv="/bin/echo", project_dir=tmp_path)
    assert [c[0] for c in fake.calls] == ["print", "bootstrap", "print", "bootout", "bootstrap"]


def test_bootstrap_is_retried_after_bootout(tmp_path):
    fake = FakeLaunchctl(bootstrap_codes=[5, 5])
    schedule.turn_on(launchctl=fake, uv="/usr/bin/true", project_dir=tmp_path, sleep=lambda s: None)
    assert [c[0] for c in fake.calls].count("bootstrap") == 3
    assert schedule.status(launchctl=fake).loaded


def test_a_failed_reload_keeps_the_daily_run_that_was_on(agents, tmp_path):
    fake = FakeLaunchctl()
    schedule.turn_on(launchctl=fake, uv="/usr/bin/true", project_dir=tmp_path)
    old = (agents / "local.job-tracker.daily.plist").read_bytes()
    fake.bootstrap_codes = [5] * schedule.BOOTSTRAP_TRIES  # the new one never loads; the old one reloads
    with pytest.raises(schedule.ScheduleError):
        schedule.turn_on(launchctl=fake, uv="/bin/echo", project_dir=tmp_path, sleep=lambda s: None)
    assert (agents / "local.job-tracker.daily.plist").read_bytes() == old
    assert schedule.status(launchctl=fake).on and fake.loaded


def test_uv_keeps_its_path_entry_not_the_cellar_target(tmp_path):
    cellar = tmp_path / "Cellar" / "uv" / "0.14.0" / "bin"
    cellar.mkdir(parents=True)
    (cellar / "uv").write_text("")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "uv").symlink_to(cellar / "uv")
    schedule.turn_on(launchctl=FakeLaunchctl(), uv=str(bin_dir / "uv"), project_dir=tmp_path)
    data = plistlib.loads(schedule.plist_path().read_bytes())
    assert data["ProgramArguments"][0] == str(bin_dir / "uv")
    assert data["EnvironmentVariables"]["PATH"].startswith(f"{bin_dir}:")


def test_plist_passes_the_database(tmp_path):
    data = plistlib.loads(schedule.build_plist(tmp_path, "/opt/homebrew/bin/uv", tmp_path / "other.db"))
    assert data["ProgramArguments"][-3:] == ["--db", str(tmp_path / "other.db"), "--daily"]


def test_test_mode_never_calls_the_real_launchctl(monkeypatch):
    monkeypatch.setattr(schedule.subprocess, "run", lambda *a, **k: pytest.fail("called the real launchctl"))
    assert schedule._launchctl(["bootstrap", "gui/1", "x"]).returncode == 0
    assert schedule._launchctl(["print", "gui/1/x"]).returncode == 113


def test_failed_load_leaves_no_file(agents, tmp_path):
    fake = FakeLaunchctl(bootstrap_code=5)
    with pytest.raises(schedule.ScheduleError, match="couldn't load"):
        schedule.turn_on(launchctl=fake, uv="/usr/bin/true", project_dir=tmp_path, sleep=lambda s: None)
    assert not (agents / "local.job-tracker.daily.plist").exists()


def test_warns_when_mac_is_not_on_arizona_time(tmp_path, monkeypatch):
    monkeypatch.setattr(schedule, "mac_time_zone", lambda: "America/Denver")
    warnings = schedule.turn_on(launchctl=FakeLaunchctl(), uv="/usr/bin/true", project_dir=tmp_path)
    assert warnings and "America/Denver" in warnings[0]


def test_falls_back_to_the_uv_running_it(tmp_path, monkeypatch):
    monkeypatch.setattr(schedule.shutil, "which", lambda name: None)
    monkeypatch.setenv("UV", "/opt/homebrew/bin/uv")
    schedule.turn_on(launchctl=FakeLaunchctl(), project_dir=tmp_path)
    assert plistlib.loads(schedule.plist_path().read_bytes())["ProgramArguments"][0] == "/opt/homebrew/bin/uv"


def test_no_uv_is_an_error(tmp_path, monkeypatch):
    monkeypatch.delenv("UV", raising=False)
    monkeypatch.setattr(schedule.shutil, "which", lambda name: None)
    with pytest.raises(schedule.ScheduleError, match="uv"):
        schedule.turn_on(launchctl=FakeLaunchctl(), project_dir=tmp_path)


def test_turn_off_touches_only_its_own_file(agents):
    agents.mkdir()
    other = agents / "com.example.other.plist"
    other.write_text("keep me")
    schedule.turn_off(launchctl=FakeLaunchctl())
    assert other.read_text() == "keep me"


def test_cli_status_runs_nothing_else(capsys, monkeypatch):
    monkeypatch.setattr(schedule, "_launchctl", FakeLaunchctl())
    monkeypatch.setattr(cli, "_run", lambda *a, **k: pytest.fail("--schedule must not start a run"))
    assert cli.main(["--schedule", "status"]) == 0
    assert "daily run off" in capsys.readouterr().out


def test_cli_on_reports_failure(capsys, monkeypatch):
    def broken(**kwargs):
        raise schedule.ScheduleError("nope")

    monkeypatch.setattr(schedule, "turn_on", broken)
    assert cli.main(["--schedule", "on"]) == 1
    assert "nope" in capsys.readouterr().err


def test_default_agents_dir_is_users_launch_agents(monkeypatch):
    monkeypatch.delenv("JOB_TRACKER_AGENTS_DIR")
    assert schedule.agents_dir() == Path.home() / "Library" / "LaunchAgents"
