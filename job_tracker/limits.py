"""Every limit on how much a run reads, and how carefully, in one place. Change a number here and nothing else
(the two the dashboard names are repeated in web/lib/limits.ts; tests/test_limits.py checks they match).

What each one is for: SPEC.md, Sources, and docs/MASTER_LIST_PLAN.md, phase 2.
"""

from __future__ import annotations

# ---------------- The whole run ----------------

READ_FOR_S = 12 * 60
"""Reading stops here. What's left goes first in the next run. Sorting and scoring come after."""
FINISH_S = 45
"""How long after that a request already under way may take. A line that still hasn't answered is left behind."""
ONE_REQUEST_S = 120
"""The longest one answer may take to arrive, however slowly the site sends it."""
LARGEST_ANSWER = 200 * 10**6
"""Bytes of one answer, unpacked. The largest boards send a few tens of MB."""
ONE_COMPANY_S = 4 * 60
"""The longest one company may take, so a slow site can't use up its job system's whole time."""

# ---------------- How often a company is read ----------------

LESS_OFTEN_DAYS = {"greenhouse": 3, "lever": 3, "ashby": 3, "workable": 3, "workday": 7}
"""A company that isn't likely to have a job for Kumal is read once in this many days (due.py)."""
LIKELY_FOR_DAYS = 60
"""A company with a job that passed the filters, first seen this recently, is read every day."""

# ---------------- Workday ----------------

WORKDAY_GAP_S = 1.0
"""At least this long between any two Workday requests, whichever company they're for."""
WORKDAY_PAUSE_S = 10.0
"""And at least this long from one Workday company to the next, so they stay spread out."""
WORKDAY_REST_S = 10 * 60
"""After a block, its server group ("wd1", "wd5") isn't asked for this long, or for as long as its
Retry-After says if that's longer."""
WORKDAY_GROUP_BLOCKS = 2
"""This many blocks in one server group end that group for the day."""
WORKDAY_BLOCKED_COMPANIES = 3
"""This many blocked companies end Workday for the day."""
LONGEST_REST_DAYS = 30
"""A Retry-After longer than this is taken as this: a mistyped date must not end a server group for good."""

BLOCKED_RUNS_TO_PAUSE = 3
"""A company blocked this many runs in a row, at most one a day counting, is paused."""
TRY_PAUSED_AFTER_DAYS = 7
"""A paused company is tried again after this many days. One more block pauses it again."""

MAX_PAGES = 60
"""List pages per company per run (1,200 list entries)."""
MAX_DETAILS = 100
"""Postings opened per company per run."""
REOPEN_DAYS = 14
"""A stored posting is opened again once in this many days, to notice an edit that kept its title."""
CATCH_UP = 3
"""At most this many days' worth of those in one read. A company read weekly gets a week's worth."""
