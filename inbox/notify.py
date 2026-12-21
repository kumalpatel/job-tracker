"""A Mac notification for an interview email, through osascript (built into macOS).

The texts go in as arguments, never into the script, so an email's subject can't change what runs.
macOS may show it as coming from "Script Editor"; if none appear, allow notifications for Script
Editor in System Settings → Notifications. A notification that can't be shown is only logged.
"""

from __future__ import annotations

import logging
import subprocess
import sys

log = logging.getLogger(__name__)

SCRIPT = 'on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv) sound name "Glass"\nend run'


def notify(title: str, body: str) -> bool:
    if sys.platform != "darwin":
        return False
    try:
        r = subprocess.run(["osascript", "-e", SCRIPT, title[:120], body[:240]], capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.warning("couldn't show the notification: %s", exc)
        return False
    if r.returncode != 0:
        log.warning("couldn't show the notification: %s", r.stderr.strip())
    return r.returncode == 0
