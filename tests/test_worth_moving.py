"""Worth moving for (SPEC.md, Location): jobs that fail only on location because they're somewhere
else in the US are kept in their own list instead of being excluded."""

import json

import pytest

from job_tracker import db, score, update_db
from job_tracker.filters import evaluate, in_us
from job_tracker.targeting import Targeting, parse_filters

from .test_score import CV, NO_MATCH, NOW, _job, row
from .conftest import FakeEmbedder

OFF = Targeting(worth_moving=False)


def job(locations, *, remote=False, description="", title="Software Engineer", etype="full_time", targeting=Targeting()):
    return evaluate(
        title=title, employment_type=etype, locations=locations, remote=remote, description=description, targeting=targeting
    )


# ---------------- Where is the US ----------------


@pytest.mark.parametrize(
    "location, us",
    [
        ("Denver, CO", True),
        ("Boston, Massachusetts", True),
        ("San Francisco", True),  # a big US city with no state
        ("NYC-Privy", True),
        ("Remote - CA", True),  # California
        ("United States", True),
        ("Toronto, ON, CA", False),  # CA after a province is Canada
        ("Vancouver, BC, CA", False),
        ("Baku", False),  # a place we don't know isn't the US
        ("Malmö", False),
        ("São Paulo", False),
        ("London, UK", False),
        ("N/A", False),
        # Country codes that are also state codes, next to that country's places.
        ("Hyderabad, IN", False),
        ("Noida, Uttar Pradesh, IN", False),
        ("Berlin, DE", False),
        ("Tel Aviv, IL", False),
        ("Jakarta, ID", False),
        ("Medellín, CO", False),
        ("Bogotá - CO", False),
        ("Tirana, AL", False),
        ("Valletta, MT", False),
        ("Toronto, Ontario, CA", False),
        ("Montréal, Québec, CA", False),
        # US towns that share a name with a foreign place stay in the US.
        ("Dublin, CA", True),
        ("Vienna, VA", True),
        ("Paris, TX", True),
        ("Indianapolis, IN", True),
        ("Wilmington, DE", True),
    ],
)
def test_in_us_needs_a_us_place(location, us):
    assert in_us(location) is us


# ---------------- Who lands in the list ----------------


def test_on_site_in_another_state_is_worth_moving_for():
    r = job(["Denver, CO"])
    assert (r.excluded_reason, r.move_for, r.role_family) == (None, "Denver, CO", "software")


def test_hybrid_and_bare_us_cities_count():
    assert job(["Hybrid - San Francisco"]).move_for == "San Francisco"
    assert job(["Denver, CO - Hybrid"]).move_for == "Denver, CO"
    assert job(["Seattle (hybrid)"]).move_for == "Seattle"
    assert job(["Seattle"]).move_for == "Seattle"


def test_the_chip_place_is_clean():
    assert job(["Haddonfield, NJ, USA"]).move_for == "Haddonfield, NJ"
    assert job(["San Francisco, CA and New York City, NY"]).move_for == "San Francisco, CA"
    assert job(["Remote - OK"]).move_for == "Oklahoma"
    assert job(["Europe or US"], remote=True, description="Build services in Go.").move_for == "somewhere in the US"


def test_the_first_us_location_is_shown():
    assert job(["London, UK", "Boston, MA"]).move_for == "Boston, MA"


def test_a_remote_flag_the_posting_doesnt_back_up_is_on_site():
    r = job(["Austin, TX, USA"], remote=True, description="Build services in Go.")
    assert r.move_for == "Austin, TX"


def test_remote_only_in_another_state_counts():
    assert job(["Remote - CO"]).move_for == "Colorado"  # spelled out, so "OK" never reads as "okay"
    limited = "This is a remote role. Must reside in Ohio."
    assert job(["Remote - US"], remote=True, description=limited).move_for == "Ohio"


@pytest.mark.parametrize(
    "limit, place",
    [
        ("Must live in one of the following states: CO, UT, WA.", "Colorado, Utah or Washington"),
        ("You must reside in the state of Colorado.", "Colorado"),
        ("Must reside in MA, NH, RI, ME, VT, or CT.", "one of 6 states"),
    ],
)
def test_a_state_limit_names_the_states(limit, place):
    r = job(["Remote - US"], remote=True, description=f"This is a remote role. {limit}")
    assert r.move_for == place


def test_tied_to_an_office_elsewhere_counts_only_with_a_place():
    hybrid = "This role is hybrid, 3 days a week in our Chicago office."
    assert job(["Chicago, IL", "Remote - US"], remote=True, description=hybrid).move_for == "Chicago, IL"
    # "Remote - US" doesn't say where the office is.
    assert job(["Remote - US"], remote=True, description=hybrid).move_for is None


def test_arizona_is_never_a_move():
    """"Another US state": Phoenix-area towns missing from the city list and the rest of Arizona
    stay out, rather than showing "Move to Apache Junction, AZ"."""
    for loc in (["Flagstaff, AZ"], ["Apache Junction, AZ"], ["Litchfield Park, AZ"], ["Arizona, USA"]):
        assert job(loc).move_for is None
    assert job(["Remote - AZ"], remote=True).move_for is None
    assert job(["Flagstaff, AZ", "Denver, CO"]).move_for == "Denver, CO"


def test_the_chip_drops_notes_codes_and_regions():
    assert job(["Boise, ID (Working EST core hours are required.)"]).move_for == "Boise, ID"
    assert job(["1313 Carlton Ave. Charlottesville, VA 22902"]).move_for == "1313 Carlton Ave. Charlottesville, VA"
    assert job(["Denver, Colorado, United States, AMER"]).move_for == "Denver, Colorado"
    assert job(["San Francisco (HQ)"]).move_for == "San Francisco"
    assert job(["Hybrid (3 days) - Austin, TX"]).move_for == "Austin, TX"


@pytest.mark.parametrize(
    "locations, remote, description",
    [
        (["Toronto, ON, CA"], False, ""),
        (["Baku"], False, ""),
        (["Remote - Canada"], False, ""),
        (["N/A"], False, ""),
        ([], False, ""),
    ],
)
def test_outside_the_us_stays_excluded(locations, remote, description):
    r = job(locations, remote=remote, description=description)
    assert r.move_for is None and r.excluded_reason is not None


def test_a_place_you_turned_off_stays_out():
    no_tucson = Targeting(places=frozenset({"phoenix_metro", "prescott", "casa_grande_maricopa"}))
    r = job(["Tucson, AZ"], targeting=no_tucson)
    assert r.move_for is None and r.excluded_reason == "Tucson is off in Settings (Tucson, AZ)"
    hybrid = "This role is hybrid, 3 days a week in our Casa Grande, AZ office."
    no_casa = Targeting(places=frozenset({"phoenix_metro", "tucson", "prescott"}))
    r = job(["Remote - US"], remote=True, description=hybrid, targeting=no_casa)
    assert r.move_for is None and r.excluded_reason.startswith("tied to an office")


def test_us_remote_with_remote_off_isnt_a_move():
    r = job(["Remote - US"], targeting=Targeting(remote=False))
    assert r.move_for is None and r.excluded_reason == "Remote (US) is off in Settings"


def test_local_and_remote_jobs_stay_in_the_daily_feed():
    assert job(["Tempe, AZ"]).move_for is None
    assert job(["Remote - US"]).move_for is None


@pytest.mark.parametrize(
    "title, etype, description, reason",
    [
        ("Senior Software Engineer", "full_time", "", "level"),
        ("Software Engineer", "contract", "", "not full-time"),
        ("Account Executive", "full_time", "", "not a tech role"),
        ("Software Engineer", "full_time", "5+ years of experience required.", "requires 5+ years"),
    ],
)
def test_every_other_filter_still_applies(title, etype, description, reason):
    r = job(["Denver, CO"], title=title, etype=etype, description=description, targeting=Targeting(max_required_years=3))
    assert r.move_for is None and r.excluded_reason.startswith(reason)


def test_the_switch_off_excludes_them_and_says_why():
    r = job(["Denver, CO"], targeting=OFF)
    assert r.move_for == "Denver, CO"  # kept, so a saved one keeps its chip
    assert r.excluded_reason == (
        "not in Phoenix Metro, Tucson, Prescott or Casa Grande & Maricopa, and not remote (Denver, CO)"
        " · Worth moving for is off in Settings"
    )
    # A job that couldn't be a move keeps its reason as it was.
    assert job(["Baku"], targeting=OFF).excluded_reason.endswith("(Baku)")


# ---------------- The setting ----------------


def test_the_switch_is_on_by_default_and_read_from_settings():
    assert parse_filters(None).worth_moving is True
    assert parse_filters({}).worth_moving is True
    assert parse_filters({"worth_moving": False}).worth_moving is False
    assert parse_filters({"worth_moving": "no"}).worth_moving is True  # unreadable: the default


# ---------------- Stored and scored ----------------


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "m.db")
    run = db.start_run(c, now="2026-12-19T00:00:00+00:00")
    db.upsert_jobs(
        c,
        [
            _job(1, "Software Engineer", "Build React and Python web applications with PostgreSQL and REST APIs."),
            _job(2, "Software Engineer", "Write Golang services on Kubernetes with Terraform and Rust."),
            _job(3, "Software Engineer", "Build React and Python web applications with PostgreSQL and REST APIs.",
                 locations=("Denver, CO",), remote=False),  # fmt: skip
            _job(4, "Software Engineer", "Python React", locations=("Toronto, ON, CA",), remote=False),
        ],
        run_id=run,
        company_id=None,
        now="2026-12-19T00:00:00+00:00",
    )
    db.process_run(c, run, now="2026-12-19T00:00:00+00:00")
    yield c
    c.close()


def _state(conn):
    return {r["external_id"]: (r["excluded_reason"], r["move_for"]) for r in conn.execute("SELECT * FROM jobs")}


def test_a_run_stores_where_you_would_move(conn):
    state = _state(conn)
    assert state["3"] == (None, "Denver, CO")
    assert state["4"][1] is None and state["4"][0] is not None
    assert state["1"] == (None, None)


def test_switching_off_and_on_refilters(conn):
    with conn:
        conn.execute("INSERT INTO app_settings (key, value, updated_at) VALUES ('filters', ?, 'x')", (json.dumps({"worth_moving": False}),))
    db.reapply_rules(conn)
    reason, move = _state(conn)["3"]
    assert move == "Denver, CO" and reason.endswith("Worth moving for is off in Settings")
    with conn:
        conn.execute("UPDATE app_settings SET value = ? WHERE key = 'filters'", (json.dumps({"worth_moving": True}),))
    db.reapply_rules(conn)
    assert _state(conn)["3"] == (None, "Denver, CO")


def test_the_run_counts_leave_them_out_of_the_daily_feed(conn):
    [stage] = conn.execute("SELECT * FROM run_stage_counts").fetchall()
    assert (stage["found"], stage["after_filters"], stage["new"]) == (4, 2, 2)


def test_no_location_boost_for_a_move():
    remote = [a.reason for a in score.adjustments(row(locations=("Remote - US",)), NO_MATCH, NOW)]
    assert "Remote (US)" in remote
    moving = [a.reason for a in score.adjustments(row(locations=("Denver, CO",), remote=False, move_for="Denver, CO"), NO_MATCH, NOW)]
    assert "Remote (US)" not in moving and not any(r and r.startswith("Local") for r in moving)


def test_percentile_among_places_a_value_without_joining():
    pool = [0.2, 0.4, 0.6, 0.8]
    assert score.percentile_among(pool, 0.1) == 0.0
    assert score.percentile_among(pool, 0.9) == 1.0
    assert score.percentile_among(pool, 0.5) == 0.5
    assert score.percentile_among(pool, 0.4) == pytest.approx(0.375)  # a tie shares the middle
    assert score.percentile_among([], 0.5) == 0.5


def test_moves_are_scored_without_moving_the_daily_scores(conn):
    score.score_all(conn, CV, FakeEmbedder(), now=NOW)
    rows = {r["job_id"]: r for r in conn.execute("SELECT * FROM job_scores")}
    ids = {r["external_id"]: r["id"] for r in conn.execute("SELECT id, external_id FROM jobs")}
    daily_1, daily_2, move = rows[ids["1"]], rows[ids["2"]], rows[ids["3"]]
    assert ids["4"] not in rows  # outside the US: not scored
    # The two daily jobs keep the percentiles they'd have without the move (1.0 and 0.0).
    assert (daily_1["family_percentile"], daily_2["family_percentile"]) == (1.0, 0.0)
    # The move has job 1's text, so it ties job 1 within the daily pool: same fit, no +5 boost.
    assert move["fit"] == pytest.approx(daily_1["fit"])
    assert move["family_percentile"] == pytest.approx(0.75)
    assert "Remote (US)" in json.loads(daily_1["reasons"]) and "Remote (US)" not in json.loads(move["reasons"])


def test_a_switch_flip_keeps_saved_and_skipped_jobs_as_they_are(conn):
    """Off excludes untouched ones only: a saved or skipped one keeps its status and its place."""
    ids = {r["external_id"]: r["id"] for r in conn.execute("SELECT id, external_id FROM jobs")}
    with conn:
        conn.execute("UPDATE jobs SET status = 'saved' WHERE id = ?", (ids["3"],))
        conn.execute("INSERT INTO app_settings (key, value, updated_at) VALUES ('filters', ?, 'x')", (json.dumps({"worth_moving": False}),))
    db.reapply_rules(conn)
    row = conn.execute("SELECT status, move_for FROM jobs WHERE id = ?", (ids["3"],)).fetchone()
    assert (row["status"], row["move_for"]) == ("saved", "Denver, CO")


def test_upgrading_to_v7_leaves_a_re_score_due(tmp_path):
    """The column starts empty, so the dashboard has to re-filter once: filters_applied is made stale."""
    import sqlite3

    path = tmp_path / "v6.db"
    raw = sqlite3.connect(path)
    for target, m in enumerate(db.MIGRATIONS[:6], start=1):
        raw.executescript(f"BEGIN;\n{m.script}\nPRAGMA user_version = {target};\nCOMMIT;")
    raw.execute("INSERT INTO app_settings (key, value, updated_at) VALUES ('filters_applied', '\"\"', 'x')")
    raw.commit()
    raw.close()
    update_db.update(path)
    c = db.connect(path)
    applied = c.execute("SELECT value FROM app_settings WHERE key = 'filters_applied'").fetchone()[0]
    assert json.loads(applied) != ""  # differs from the saved filters (none): a re-score is due
    db.reapply_rules(c)
    assert json.loads(c.execute("SELECT value FROM app_settings WHERE key = 'filters_applied'").fetchone()[0]) == ""
    c.close()
