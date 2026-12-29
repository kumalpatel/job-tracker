"""The daily run: a launchd LaunchAgent that runs `run_feed.py --daily` at 7:00 every morning.

`--daily` makes it a collect run followed by overnight tailoring (tailor/batch.py) when Settings
has that on. A file written before overnight tailoring existed has no `--daily`: `status` says so
(`outdated`), and `--schedule upgrade` (which the dashboard's Settings page runs by itself when it
sees one) rewrites it, keeping its database. launchd starts jobs with a bare PATH, so the file's PATH
also names the folders `claude` and `xelatex` were found in when it was written: the batch needs both.

Rewriting or removing the file while a check or a tailor run is going is refused: launchd stops the
loaded job (and the run it started) when it's unloaded.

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

import fcntl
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
DAILY_FLAG = "--daily"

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


TOOLS = ("claude", "xelatex")
"""What overnight tailoring runs, besides uv: their folders go on the daily run's PATH."""
SYSTEM_PATH = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")


def tool_dirs(which: Callable[[str], str | None] = shutil.which) -> list[str]:
    """The folders the tools are in now (as PATH names them, not where a symlink leads)."""
    return [str(Path(found).absolute().parent) for t in TOOLS if (found := which(t))]


def build_plist(project_dir: Path, uv: str, db_path: Path | None = None, extra_dirs: Sequence[str] = ()) -> bytes:
    log = project_dir / "data" / "logs" / "daily.log"
    db_file = Path(db_path).resolve() if db_path else project_dir / "data" / "job_tracker.db"
    return plistlib.dumps(
        {
            "Label": LABEL,
            "ProgramArguments": [
                uv, "run", "--project", str(project_dir), "python", str(project_dir / "run_feed.py"), "--db", str(db_file),
                DAILY_FLAG,
            ],
            "WorkingDirectory": str(project_dir),
            "StartCalendarInterval": {"Hour": HOUR, "Minute": MINUTE},
            "StandardOutPath": str(log),
            "StandardErrorPath": str(log),
            # launchd starts jobs with a bare PATH; uv and its Python live under Homebrew.
            "EnvironmentVariables": {"PATH": ":".join(dict.fromkeys([str(Path(uv).parent), *extra_dirs, *SYSTEM_PATH]))},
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
    outdated: bool = False
    """On, but the file is from before overnight tailoring (no --daily): it collects but never tailors."""

    def describe(self) -> str:
        if not self.on:
            return "off: no daily run"
        when = f"{HOUR}:{MINUTE:02d} every morning"
        if not self.loaded:
            return f"on, but launchd hasn't loaded it ({self.path}); run --schedule on again"
        if self.outdated:
            return f"on: {when} ({self.path}), but set up before overnight tailoring, so it never tailors; run --schedule on again"
        return f"on: {when} ({self.path})"


def is_outdated(path: Path) -> bool:
    """The file exists but its command has no --daily. An unreadable file counts as outdated."""
    try:
        args = plistlib.loads(path.read_bytes()).get("ProgramArguments") or []
    except FileNotFoundError:
        return False
    except Exception:
        return True
    return DAILY_FLAG not in args


def _db_of(path: Path) -> Path | None:
    """The database a written file runs against (its --db), or None if it can't be read."""
    try:
        args = list(plistlib.loads(path.read_bytes()).get("ProgramArguments") or [])
        return Path(args[args.index("--db") + 1])
    except Exception:
        return None


def _going(db_file: Path) -> bool:
    """A check, a tailor run or drafting by itself is going against this database."""
    from . import runlock

    if runlock.running(db_file):
        return True
    folder = Path(db_file).resolve().parent
    p = runlock.read_progress(folder / "tailor-progress.json") or {}
    if p.get("state") == "running" and runlock.pid_alive(p.get("pid")):
        return True
    # The 7:00 run ends with drafting answers (answers/auto.py), which holds this lock.
    try:
        fd = os.open(folder / "answers-queue.lock", os.O_RDWR)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(fd)


BUSY_MESSAGE = "a check, overnight tailoring or drafting answers is going, and changing the daily run now would stop it; try again once it's done"


def status(*, launchctl: Launchctl | None = None) -> Status:
    launchctl = launchctl or _launchctl
    path = plist_path()
    loaded = launchctl(["print", f"{_domain()}/{LABEL}"]).returncode == 0
    on = path.exists()
    return Status(on=on, loaded=loaded, path=path, outdated=on and is_outdated(path))


def turn_on(
    *,
    launchctl: Launchctl | None = None,
    uv: str | None = None,
    project_dir: Path = PROJECT_DIR,
    db_path: Path | None = None,
    sleep: Callable[[float], None] = time.sleep,
    extra_dirs: Sequence[str] | None = None,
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
    content = build_plist(project_dir, str(Path(uv).absolute()), db_path, tool_dirs() if extra_dirs is None else extra_dirs)
    before = status(launchctl=launchctl)
    warnings = _time_zone_warnings()
    if before.on and before.loaded and path.read_bytes() == content:
        return warnings
    if before.loaded and _going(Path(db_path) if db_path else project_dir / "data" / "job_tracker.db"):
        raise ScheduleError(BUSY_MESSAGE)
    missing = [t for t in TOOLS if not shutil.which(t)] if extra_dirs is None else []
    if missing:
        warnings.append(f"can't find {' or '.join(missing)} on the PATH, so overnight tailoring will stop at once; install it and turn this on again")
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


def upgrade(*, launchctl: Launchctl | None = None, uv: str | None = None, project_dir: Path = PROJECT_DIR) -> bool:
    """Rewrite a file from before overnight tailoring (no --daily), keeping the database it runs
    against. True if it was rewritten; False if it's off or already up to date."""
    path = plist_path()
    if not (path.exists() and is_outdated(path)):
        return False
    turn_on(launchctl=launchctl, uv=uv, project_dir=project_dir, db_path=_db_of(path))
    return True


def turn_off(*, launchctl: Launchctl | None = None) -> None:
    """Unload the LaunchAgent and remove its file. Nothing else is touched."""
    launchctl = launchctl or _launchctl
    path = plist_path()
    if path.exists() and status(launchctl=launchctl).loaded and _going(_db_of(path) or PROJECT_DIR / "data" / "job_tracker.db"):
        raise ScheduleError(BUSY_MESSAGE)
    launchctl(["bootout", f"{_domain()}/{LABEL}"])  # not loaded is fine
    plist_path().unlink(missing_ok=True)
