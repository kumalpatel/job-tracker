"""The hourly email check: a second launchd LaunchAgent, local.job-tracker.email.plist, that runs
`python -m inbox --check --trigger hourly` every hour (launchd's StartInterval: a Mac that was
asleep checks once when it wakes). Its output is appended to data/logs/email.log.

"On" means the file exists. That is also what `run_feed.py --daily` reads to decide whether to
check email right after the 7:00 run, so the Settings switch turns both on or off. Turning it on
needs Gmail connected first. Only this one file is written or removed; the daily one
(job_tracker/schedule.py) is never touched. Removing it while a check is going is refused, because
launchd would stop that check. JOB_TRACKER_AGENTS_DIR works as for the daily run (test mode).
"""

from __future__ import annotations

import os
import plistlib
import shutil
import sqlite3
import time
from collections.abc import Sequence
from pathlib import Path

from job_tracker import runlock
from job_tracker import schedule as daily

from . import gmail

LABEL = "local.job-tracker.email"
INTERVAL = 3600


class ScheduleError(Exception):
    pass


def plist_path() -> Path:
    return daily.agents_dir() / f"{LABEL}.plist"


def is_on() -> bool:
    return plist_path().exists()


def build_plist(project_dir: Path, uv: str, db_file: Path, extra_dirs: Sequence[str] = ()) -> bytes:
    log = project_dir / "data" / "logs" / "email.log"
    return plistlib.dumps(
        {
            "Label": LABEL,
            "ProgramArguments": [
                uv, "run", "--project", str(project_dir), "python", "-m", "inbox", "--check", "--trigger", "hourly",
                "--db", str(db_file),
            ],
            "WorkingDirectory": str(project_dir),
            "StartInterval": INTERVAL,
            "StandardOutPath": str(log),
            "StandardErrorPath": str(log),
            # launchd's bare PATH: uv, and the folder claude is in (it sorts the mail).
            "EnvironmentVariables": {"PATH": ":".join(dict.fromkeys([str(Path(uv).parent), *extra_dirs, *daily.SYSTEM_PATH]))},
            "RunAtLoad": False,
            "ProcessType": "Background",
        }
    )  # fmt: skip


def _checking(db_file: Path) -> bool:
    try:
        conn = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True)
        try:
            # Only an hourly check is launchd's to stop; a manual or daily one isn't touched.
            rows = conn.execute("SELECT pid FROM email_checks WHERE state = 'running' AND trigger = 'hourly'").fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return False
    return any(runlock.pid_alive(r[0]) for r in rows)


def _db_of(path: Path) -> Path | None:
    try:
        args = list(plistlib.loads(path.read_bytes()).get("ProgramArguments") or [])
        return Path(args[args.index("--db") + 1])
    except Exception:
        return None


def turn_on(db_file: Path, *, launchctl: daily.Launchctl | None = None, uv: str | None = None, project_dir: Path = daily.PROJECT_DIR) -> list[str]:
    launchctl = launchctl or daily._launchctl
    db_file = Path(db_file).resolve()
    if not gmail.connected(db_file.parent):
        raise ScheduleError("Gmail isn't connected yet: run uv run python -m inbox --connect first")
    uv = uv or shutil.which("uv") or os.environ.get("UV")
    if not uv:
        raise ScheduleError("can't find uv on the PATH, so the hourly check couldn't start it")
    claude = shutil.which("claude")
    content = build_plist(project_dir, str(Path(uv).absolute()), db_file, [str(Path(claude).absolute().parent)] if claude else [])
    warnings = [] if claude else ["can't find claude on the PATH, so the checks will fail until it's installed; turn this on again then"]
    path = plist_path()
    target = f"{daily._domain()}/{LABEL}"
    loaded = launchctl(["print", target]).returncode == 0
    if path.exists() and loaded and path.read_bytes() == content:
        return warnings
    if loaded and _checking(_db_of(path) or db_file):
        raise ScheduleError("an email check is going; try again once it's done")
    path.parent.mkdir(parents=True, exist_ok=True)
    (project_dir / "data" / "logs").mkdir(parents=True, exist_ok=True)
    if loaded:
        launchctl(["bootout", target])
    path.write_bytes(content)
    for attempt in range(daily.BOOTSTRAP_TRIES):
        result = launchctl(["bootstrap", daily._domain(), str(path)])
        if result.returncode == 0:
            return warnings
        if attempt < daily.BOOTSTRAP_TRIES - 1:
            time.sleep(0.5)
    path.unlink(missing_ok=True)
    raise ScheduleError(f"launchctl couldn't load it: {(result.stderr or result.stdout).strip() or result.returncode}")


def turn_off(*, launchctl: daily.Launchctl | None = None, project_dir: Path = daily.PROJECT_DIR) -> None:
    launchctl = launchctl or daily._launchctl
    path = plist_path()
    target = f"{daily._domain()}/{LABEL}"
    if path.exists() and launchctl(["print", target]).returncode == 0 and _checking(_db_of(path) or project_dir / "data" / "job_tracker.db"):
        raise ScheduleError("an email check is going; try again once it's done")
    launchctl(["bootout", target])  # not loaded is fine
    path.unlink(missing_ok=True)
