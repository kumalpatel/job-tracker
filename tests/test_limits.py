"""The limits are in one place, and the dashboard's copy of two of them matches."""

import re
from pathlib import Path

from job_tracker import db, limits
from job_tracker.collectors import workday
from job_tracker.fetch import PoliteFetcher
from job_tracker.models import ATS_NAMES

ROOT = Path(__file__).resolve().parents[1]


def test_the_dashboards_two_match():
    text = (ROOT / "web/lib/limits.ts").read_text()
    found = {name: int(n) for name, n in re.findall(r"export const (\w+) = (\d+)", text)}
    assert found == {name: getattr(limits, name) for name in ("BLOCKED_RUNS_TO_PAUSE", "TRY_PAUSED_AFTER_DAYS")}


def test_what_kumal_decided():
    assert (limits.WORKDAY_GAP_S, limits.WORKDAY_REST_S, limits.WORKDAY_GROUP_BLOCKS, limits.WORKDAY_BLOCKED_COMPANIES) == (1.0, 600, 2, 3)
    assert (limits.BLOCKED_RUNS_TO_PAUSE, limits.TRY_PAUSED_AFTER_DAYS, limits.REOPEN_DAYS, limits.READ_FOR_S) == (3, 7, 14, 720)
    assert limits.LESS_OFTEN_DAYS == {"greenhouse": 3, "lever": 3, "ashby": 3, "workable": 3, "workday": 7}
    assert set(limits.LESS_OFTEN_DAYS) == set(ATS_NAMES)


def test_nobody_keeps_a_number_of_their_own(monkeypatch):
    assert db.BLOCKED_RUNS_TO_PAUSE is limits.BLOCKED_RUNS_TO_PAUSE and workday.MAX_DETAILS is limits.MAX_DETAILS
    monkeypatch.setattr(limits, "WORKDAY_GAP_S", 2.0)
    assert PoliteFetcher().shared_interval == 2.0
