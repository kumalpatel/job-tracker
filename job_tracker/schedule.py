"""The daily run: a launchd LaunchAgent that runs `run_feed.py` at 7:00 every morning.

    uv run python run_feed.py --schedule on      # write the LaunchAgent and load it
    uv run python run_feed.py --schedule off     # unload it and remove the file
    uv run python run_feed.py --schedule status  # on or off, and whether launchd has it loaded

"On" means the file ~/Library/LaunchAgents/local.job-tracker.daily.plist exists; the dashboard's
Settings switch reads the same file. launchd uses the Mac's own clock, so 7:00 is Arizona time only
while the Mac is set to America/Phoenix (turning it on warns otherwise). If the Mac is asleep at 7,
launchd runs it when it wakes; if the Mac is off, that day is skipped. The run's output is appended
to data/logs/daily.log. If a run is already going at 7 (say a Refresh), the daily one stops at once
(exit code 3) and that's fine.

Set JOB_TRACKER_AGENTS_DIR to use another folder instead of ~/Library/LaunchAgents. That's a test
mode: the file is written there, but launchd is never told (launchctl isn't called), so nothing is
really scheduled. Only this one file is ever written or removed; other LaunchAgents are never touched.

The plist names uv by its PATH entry (/opt/homebrew/bin/uv), not the versioned Cellar path it links
to, so a Homebrew upgrade doesn't break it.
"""

from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

LABEL = "local.job-tracker.daily"
HOUR, MINUTE = 7, 0
PROJECT_DIR = Path(__file__).resolve().parent.parent
EXPECTED_TZ = "America/Phoenix"

Launchctl = Callable[[Sequence[str]], subprocess.CompletedProcess]


class ScheduleError(Exception):
    pass


def _launchctl(args: Sequence[str]) -> subprocess.CompletedProcess:
    if os.environ.get("JOB_TRACKER_AGENTS_DIR"):
        # Test mode: never load anything into the real launchd. "print" answers "not loaded".
        return subprocess.CompletedProcess(["launchctl", *args], 113 if args[0] == "print" else 0, "", "")
    return subprocess.run(["launchctl", *args], capture_output=True, text=True, check=False)


BOOTSTRAP_TRIES = 5
"""bootout finishes in the background, so a bootstrap right after it can fail (error 5) for a moment."""


def agents_dir() -> Path:
    return Path(os.environ.get("JOB_TRACKER_AGENTS_DIR") or Path.home() / "Library" / "LaunchAgents")


def plist_path() -> Path:
    return agents_dir() / f"{LABEL}.plist"


def _domain() -> str:
    return f"gui/{os.getuid()}"


def build_plist(project_dir: Path, uv: str, db_path: Path | None = None) -> bytes:
    log = project_dir / "data" / "logs" / "daily.log"
    db_file = Path(db_path).resolve() if db_path else project_dir / "data" / "job_tracker.db"
    return plistlib.dumps(
        {
            "Label": LABEL,
            "ProgramArguments": [
                uv, "run", "--project", str(project_dir), "python", str(project_dir / "run_feed.py"), "--db", str(db_file)
            ],
            "WorkingDirectory": str(project_dir),
            "StartCalendarInterval": {"Hour": HOUR, "Minute": MINUTE},
            "StandardOutPath": str(log),
            "StandardErrorPath": str(log),
            # launchd starts jobs with a bare PATH; uv and its Python live under Homebrew.
            "EnvironmentVariables": {"PATH": f"{Path(uv).parent}:/usr/bin:/bin:/usr/sbin:/sbin"},
            "RunAtLoad": False,
            "ProcessType": "Background",
        }
    )


def mac_time_zone() -> str | None:
    try:
        target = os.readlink("/etc/localtime")
    except OSError:
        return None
    marker = "zoneinfo/"
    return target.split(marker, 1)[1] if marker in target else None


@dataclass
class Status:
    on: bool
    loaded: bool
    path: Path

    def describe(self) -> str:
        if not self.on:
            return "off: no daily run"
        when = f"{HOUR}:{MINUTE:02d} every morning"
        return f"on: {when} ({self.path})" if self.loaded else f"on, but launchd hasn't loaded it ({self.path}); run --schedule on again"


def status(*, launchctl: Launchctl | None = None) -> Status:
    launchctl = launchctl or _launchctl
    path = plist_path()
    loaded = launchctl(["print", f"{_domain()}/{LABEL}"]).returncode == 0
    return Status(on=path.exists(), loaded=loaded, path=path)


def turn_on(
    *,
    launchctl: Launchctl | None = None,
    uv: str | None = None,
    project_dir: Path = PROJECT_DIR,
    db_path: Path | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> list[str]:
    """Write the LaunchAgent and (re)load it. Returns warnings to show. Already on with the same
    file: changes nothing. If loading fails, a daily run that was on before stays as it was."""
    launchctl = launchctl or _launchctl
    # The PATH entry first; else the uv running us (uv sets UV for what it runs).
    uv = uv or shutil.which("uv") or os.environ.get("UV")
    if not uv:
        raise ScheduleError("can't find uv on the PATH, so the daily run couldn't start it")
    path = plist_path()
    # The PATH entry, not its symlink target: Homebrew's Cellar path changes with every upgrade.
    content = build_plist(project_dir, str(Path(uv).absolute()), db_path)
    before = status(launchctl=launchctl)
    warnings = _time_zone_warnings()
    if before.on and before.loaded and path.read_bytes() == content:
        return warnings
    path.parent.mkdir(parents=True, exist_ok=True)
    (project_dir / "data" / "logs").mkdir(parents=True, exist_ok=True)
    old = path.read_bytes() if before.on else None
    if before.loaded:
        launchctl(["bootout", f"{_domain()}/{LABEL}"])
    path.write_bytes(content)
    for attempt in range(BOOTSTRAP_TRIES):
        result = launchctl(["bootstrap", _domain(), str(path)])
        if result.returncode == 0:
            return warnings
        if attempt < BOOTSTRAP_TRIES - 1:
            sleep(0.5)
    # Couldn't load the new one: put back what was there (and try to load it), or remove ours.
    if old is not None:
        path.write_bytes(old)
        if before.loaded:
            launchctl(["bootstrap", _domain(), str(path)])
    else:
        path.unlink(missing_ok=True)
    raise ScheduleError(f"launchctl couldn't load it: {(result.stderr or result.stdout).strip() or result.returncode}")


def _time_zone_warnings() -> list[str]:
    warnings = []
    tz = mac_time_zone()
    if tz != EXPECTED_TZ:
        warnings.append(f"this Mac's time zone is {tz or 'unknown'}, not {EXPECTED_TZ}, so the run is at 7:00 {tz or 'local time'}")
    return warnings


def turn_off(*, launchctl: Launchctl | None = None) -> None:
    """Unload the LaunchAgent and remove its file. Nothing else is touched."""
    launchctl = launchctl or _launchctl
    launchctl(["bootout", f"{_domain()}/{LABEL}"])  # not loaded is fine
    plist_path().unlink(missing_ok=True)
