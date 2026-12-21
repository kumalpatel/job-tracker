"""The email watcher: reads likely hiring mail from Gmail (read-only), sorts it with Claude, and
matches it to jobs in the tracker. See SPEC.md, Email watcher.

    uv run python -m inbox --connect          # sign in to Gmail once (opens the browser)
    uv run python -m inbox --check            # check now (what "Check email now" runs)
    uv run python -m inbox --schedule on|off|status   # the hourly check (a launchd LaunchAgent)
"""
