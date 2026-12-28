"""Sales roles are hidden by title (filters.is_sales_role, SPEC.md "Sales roles")."""

import json
import re
import sqlite3
from pathlib import Path

import pytest

from job_tracker import db, update_db
from job_tracker.filters import SALES_REASON, evaluate, is_sales_role
from job_tracker.targeting import Targeting

HIDDEN = [
    "Account Executive",
    "Account Executive, Mid-Market",
    "Account Manager",
    "Technical Account Manager",
    "Business Development Representative",
    "Business Development Associate",
    "BDR",
    "BDR - Outbound",
    "SDR",
    "SDR, Inbound",
    "Sales Representative",
    "Software Sales Representative",
    "Inside Sales Rep",
    "Sales Development Representative (SDR)",
    "Sales Executive",
    "Sales Consultant",
    "Account Manager / Sales Engineer",  # also the account manager: selling
    "Sales Engineer / Account Executive",
]

STAYS = [
    # Technical client-facing roles (Kumal, Dec 2026; hidden before)
    "Sales Engineer",
    "Sales Engineer - Commercial - East",
    "Sales Engineer, SMB Ads Sales",
    "Enterprise Sales Engineer- Northeast",
    "Sales Engineer 2 (Customer Success) - Denver",
    "Channel Sales Engineer II",
    "AI Sales Engineer",
    "Sales Engineer, DevOps",
    "Pre-Sales Engineer",
    "Presales Systems Engineer",
    "Pre-Sales Systems Engineer, Commercial - Columbus",
    "Systems Engineer (Pre-Sales)",
    "Presales Consultant",
    "Presales Solutions Engineer, Business Development",
    "Sales Systems Engineer, Business Development",
    "Solutions Consultant",
    "Solutions Engineer",
    "Partner Solutions Engineer, Ecosystem",
    "Pre-Sales Solutions Engineer-Northeast",
    "Solutions Engineer / Sales Engineer",
    "Sales Engineer (Solutions Engineer)",
    "Forward Deployed Engineer",
    "Forward Deployed Engineer, GTM, AMER",
    "Support Engineer",
    "Sales Support Engineer",
    "Customer Engineer",
    "Customer Success Engineer",
    "Software Engineer",
    "Software Engineer, SDR Tools",
    "Software Engineer, Account Manager Tools",
    "Software Engineer - Business Development Platform",
    "Full Stack Software Engineer, Sales Platform",
    "Backend Engineer, Sales Development",
    "SDR Engineer",  # software-defined radio
    "FPGA/SDR Developer",
    "SWE, SDR Tools",
    "SRE, Sales Engineering",
    "Site Reliability, Sales Engineering",
    "DevOps, Business Development",
    "Full Stack, Sales Representative Experience",
    "QA, Sales Engineer Tools",
    "IT Support, Sales Associates",
    "Help Desk, Account Manager Systems",
    "Point of Sales Engineer",
    "Salesforce Developer",
    "Data Scientist (Sales)",
    "Sales Data Analyst (Remote)",
    "Revenue Data Scientist",
    "Business Development Analyst",
    "IT Support Specialist, Business Development",
    "Software Engineer, Backend, Accounting",
    "Systems Engineer",
    "Full Stack Engineer, Growth",
    "",
]


@pytest.mark.parametrize("title", HIDDEN)
def test_sales_titles_are_hidden(title):
    assert is_sales_role(title)


@pytest.mark.parametrize("title", STAYS)
def test_other_titles_stay(title):
    assert not is_sales_role(title)


def _evaluate(title, locations=("Phoenix, AZ",), description="", **kw):
    return evaluate(title=title, employment_type="full_time", locations=list(locations), remote=False, description=description, **kw)


def test_only_the_title_counts():
    r = _evaluate("Software Engineer", description="Work with every Account Executive and Sales Engineer.")
    assert r.excluded_reason is None


SELLING = "Sales Engineer / Account Executive"
"""A selling job whose title a role family takes, so only the sales rule keeps it out."""


def test_a_technical_sales_job_near_or_away_shows():
    near, away = _evaluate("Sales Engineer"), _evaluate("Sales Engineer", ["Denver, CO"])
    assert (near.role_family, near.excluded_reason, near.move_for) == ("solutions_support", None, None)
    assert (away.excluded_reason, away.move_for) == (None, "Denver, CO")
    assert _evaluate("Presales Systems Engineer").role_family == "solutions_support"
    assert _evaluate("Technical Account Manager").excluded_reason is not None


def test_a_sales_job_near_or_away_is_hidden():
    assert _evaluate(SELLING).excluded_reason == SALES_REASON
    away = _evaluate(SELLING, ["Denver, CO"])
    assert (away.excluded_reason, away.move_for) == (SALES_REASON, "Denver, CO")


def test_another_reason_wins_so_the_count_is_only_what_this_rule_hides():
    assert _evaluate("Account Executive").excluded_reason == "not a tech role we track"
    assert _evaluate("Senior Sales Engineer").excluded_reason.startswith("level")
    off = _evaluate(SELLING, ["Denver, CO"], targeting=Targeting(worth_moving=False))
    assert off.excluded_reason.endswith("Worth moving for is off in Settings")


def test_the_dashboard_looks_for_the_same_reason():
    text = (Path(__file__).parents[1] / "web/lib/data.ts").read_text()
    assert re.search(r'SALES_REASON = "([^"]+)"', text).group(1) == SALES_REASON


def test_upgrading_hides_stored_new_ones_and_keeps_the_ones_you_acted_on(tmp_path):
    path = tmp_path / "v12.db"
    raw = sqlite3.connect(path)
    for target, m in enumerate(db.MIGRATIONS[:12], start=1):
        raw.executescript(f"BEGIN;\n{m.script}\nPRAGMA user_version = {target};\nCOMMIT;")
    raw.execute("UPDATE app_settings SET value = '\"\"' WHERE key = 'filters_applied'")
    raw.execute("INSERT INTO app_settings (key, value, updated_at) VALUES ('write_counter', '7', 'x')")
    for code, label, order in db.STATUSES:
        raw.execute("INSERT INTO statuses (code, label, sort_order) VALUES (?, ?, ?)", (code, label, order))
    acted = [s[0] for s in db.STATUSES if s[0] != "new"]
    for i, status in enumerate(["new", *acted], start=1):
        raw.execute(
            "INSERT INTO jobs (id, source, external_id, company, title, locations, employment_type, first_seen_at, "
            "last_seen_at, status, status_changed_at) VALUES (?, 'greenhouse', ?, ?, 'Sales Engineer / Account Executive', ?, 'full_time', 't', 't', ?, 't')",
            (i, str(i), f"Company {i}", '["Phoenix, AZ"]', status),
        )
    raw.commit()
    raw.close()

    update_db.update(path)
    conn = db.connect(path)
    applied = "SELECT value FROM app_settings WHERE key = 'filters_applied'"
    assert json.loads(conn.execute(applied).fetchone()[0]) != ""  # a re-score is due
    # An open dashboard caches its settings until this moves.
    assert conn.execute("SELECT value FROM app_settings WHERE key = 'write_counter'").fetchone()[0] == "8"
    db.reapply_rules(conn)
    assert json.loads(conn.execute(applied).fetchone()[0]) == ""
    states = [tuple(r) for r in conn.execute("SELECT j.status, f.feed_state FROM jobs j JOIN job_feed_state f USING (id) ORDER BY id")]
    assert states == [("new", "excluded"), *((s, "acted") for s in acted)]
    conn.close()
