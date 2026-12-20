"""Settings' filters and source switches (job_tracker/targeting.py), and how the run reads them."""

import json

import pytest

import run_feed as cli
from job_tracker import db, targeting
from job_tracker.collectors import indeed
from job_tracker.collectors.indeed import IndeedResult
from job_tracker.filters import az_place_groups, evaluate, required_years
from job_tracker.targeting import DEFAULT, Targeting, parse_filters, parse_sources

from .test_feed import companies_file, fixture_fetcher  # noqa: F401 (fixtures)


def put(conn, key, value):
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO app_settings (key, value, updated_at) VALUES (?, ?, 'x')",
            (key, value if isinstance(value, str) else json.dumps(value)),
        )


def job(locations, *, remote=False, description="", title="Software Engineer", targeting=DEFAULT):
    return evaluate(
        title=title, employment_type="full_time", locations=locations, remote=remote, description=description, targeting=targeting
    )


# ---------------- Reading the settings ----------------


def test_missing_settings_are_todays_rules():
    assert parse_filters(None) == Targeting(None, frozenset({"phoenix_metro", "tucson", "prescott"}), True)
    assert parse_sources(None) == ("greenhouse", "lever", "ashby", "workable", "indeed")


def test_partial_settings_keep_the_defaults_for_the_rest():
    t = parse_filters({"places": {"tucson": False}})
    assert t.places == frozenset({"phoenix_metro", "prescott"}) and t.remote and t.max_required_years is None
    assert parse_sources({"lever": False}) == ("greenhouse", "ashby", "workable", "indeed")


@pytest.mark.parametrize(
    "raw",
    [
        "not an object",
        ["a", "list"],
        {"max_required_years": "3"},
        {"max_required_years": True},
        {"max_required_years": -1},
        {"max_required_years": 99},
        {"remote": "no"},
        {"places": "Tucson"},
        {"places": {"tucson": 0}},
    ],
)
def test_bad_filter_values_fall_back_to_the_defaults(raw, caplog):
    assert parse_filters(raw) == DEFAULT
    assert "Settings:" in caplog.text


def test_a_whole_number_written_as_a_float_counts():
    assert parse_filters({"max_required_years": 3.0}).max_required_years == 3  # as the dashboard reads it
    assert parse_filters({"max_required_years": 2.5}) == DEFAULT


def test_every_source_off_means_every_source(caplog):
    assert parse_sources({s: False for s in targeting.SOURCE_KEYS}) == targeting.SOURCE_KEYS
    assert "every source is off" in caplog.text
    assert parse_sources({"lever": "off"}) == targeting.SOURCE_KEYS


def test_unreadable_json_in_the_database_means_the_defaults(tmp_path, caplog):
    conn = db.connect(tmp_path / "t.db")
    put(conn, "filters", "{not json")
    assert targeting.load(conn) == DEFAULT
    assert "isn't readable JSON" in caplog.text
    put(conn, "filters", {"max_required_years": 3, "remote": False})
    put(conn, "sources", {"indeed": False})
    assert targeting.load(conn) == Targeting(3, frozenset(targeting.PLACE_KEYS), False)
    assert targeting.enabled_sources(conn) == ("greenhouse", "lever", "ashby", "workable")
    conn.close()


# ---------------- The filters ----------------


@pytest.mark.parametrize(
    "location, groups",
    [
        ("Phoenix, AZ", {"phoenix_metro"}),
        ("Mesa, Arizona", {"phoenix_metro"}),
        ("Tucson", {"tucson"}),
        ("Prescott, AZ", {"prescott"}),
        ("Tempe, AZ; Tucson, AZ", {"phoenix_metro", "tucson"}),
        ("Mesa", set()),  # Mesa without AZ could be anywhere
        ("Denver, CO", set()),
        ("Remote - US", set()),
    ],
)
def test_place_groups(location, groups):
    assert az_place_groups(location) == groups


def test_a_place_turned_off_drops_jobs_only_there():
    no_tucson = Targeting(places=frozenset({"phoenix_metro", "prescott"}))
    assert job(["Tucson, AZ"], targeting=no_tucson).excluded_reason == "Tucson is off in Settings (Tucson, AZ)"
    assert job(["Tucson, AZ", "Tempe, AZ"], targeting=no_tucson).excluded_reason is None
    # Remote within the US still lets it in.
    assert job(["Tucson, AZ", "Remote - US"], targeting=no_tucson).excluded_reason is None
    assert job(["Phoenix, AZ"], targeting=no_tucson).excluded_reason is None


def test_remote_off_drops_remote_only_jobs():
    no_remote = Targeting(remote=False)
    assert job(["Remote - US"], targeting=no_remote).excluded_reason == "remote is off in Settings"
    assert job(["Phoenix, AZ", "Remote - US"], targeting=no_remote).excluded_reason is None
    # A job that failed the remote rule anyway keeps its own reason.
    assert job(["Denver, CO"], targeting=no_remote).excluded_reason.startswith("not in Phoenix metro or remote")
    assert job(["Remote - US"], targeting=DEFAULT).excluded_reason is None


@pytest.mark.parametrize(
    "description, years",
    [
        ("3+ years of experience required.", 3),
        ("Requirements:\n• 5-7 years of software experience", 5),  # a range by its low end
        ("5+ years of experience preferred.", None),  # preferred never counts
        ("2+ years of experience with SQL. 6+ years of experience preferred.", 2),
        ("Build services in Go.", None),
    ],
)
def test_required_years(description, years):
    assert required_years(description) == years


def test_a_years_limit_drops_jobs_that_require_more():
    up_to_3 = Targeting(max_required_years=3)
    assert job(["Phoenix, AZ"], description="4+ years of experience required.", targeting=up_to_3).excluded_reason == (
        "requires 4+ years (your limit in Settings is 3)"
    )
    assert job(["Phoenix, AZ"], description="3-5 years of experience", targeting=up_to_3).excluded_reason is None
    assert job(["Phoenix, AZ"], description="6+ years of experience preferred.", targeting=up_to_3).excluded_reason is None
    # No limit (the default): years only flag and lower the score, as before.
    r = job(["Phoenix, AZ"], description="8+ years of experience required.")
    assert r.excluded_reason is None and r.flags == ("8+ years of experience required",)


# ---------------- The run reads them ----------------


def _store(conn, title, locations, description=""):
    with conn:
        cur = conn.execute(
            "INSERT INTO jobs (source, external_id, company, title, locations, remote, employment_type, description, "
            "first_seen_at, last_seen_at, status, status_changed_at) VALUES ('indeed', ?, 'Acme', ?, ?, 0, 'full_time', ?, 'x', 'x', 'new', 'x')",
            (title + str(locations), title, json.dumps(locations), description),
        )
    return cur.lastrowid


def _reason(conn, job_id):
    return conn.execute("SELECT excluded_reason FROM jobs WHERE id = ?", (job_id,)).fetchone()[0]


def test_reapply_rules_follows_the_settings_and_comes_back(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    tucson = _store(conn, "Software Engineer", ["Tucson, AZ"])
    remote = _store(conn, "Data Analyst", ["Remote - US"], "4+ years of experience required.")
    db.reapply_rules(conn)
    assert (_reason(conn, tucson), _reason(conn, remote)) == (None, None)

    put(conn, "filters", {"places": {"tucson": False}, "max_required_years": 3})
    db.reapply_rules(conn)
    assert _reason(conn, tucson) == "Tucson is off in Settings (Tucson, AZ)"
    assert _reason(conn, remote) == "requires 4+ years (your limit in Settings is 3)"

    put(conn, "filters", {})  # back to the defaults: nothing was deleted, both come back
    db.reapply_rules(conn)
    assert (_reason(conn, tucson), _reason(conn, remote)) == (None, None)
    conn.close()


def _seed_settings(path, **values):
    conn = db.connect(path)
    for key, value in values.items():
        put(conn, key, value)
    conn.close()


def test_a_source_off_in_settings_is_not_checked(tmp_path, companies_file):  # noqa: F811
    path = tmp_path / "cli.db"
    _seed_settings(path, sources={"workable": False, "indeed": False})
    calls = []
    code = cli.main(
        ["--db", str(path), "--companies", str(companies_file)],
        fetcher_factory=fixture_fetcher,
        indeed_fn=lambda **kw: calls.append(kw) or IndeedResult(searches_run=1),
    )
    assert code == 0
    conn = db.connect(path)
    assert {r[0] for r in conn.execute("SELECT DISTINCT source FROM run_sources")} == {"greenhouse", "lever"}
    assert calls == []  # Indeed is off
    conn.close()


def test_the_sources_flag_still_wins_for_one_run(tmp_path, companies_file):  # noqa: F811
    path = tmp_path / "cli.db"
    _seed_settings(path, sources={"workable": False})
    code = cli.main(
        ["--db", str(path), "--companies", str(companies_file), "--sources", "workable"], fetcher_factory=fixture_fetcher, indeed_fn=None
    )
    assert code == 0
    conn = db.connect(path)
    assert {r[0] for r in conn.execute("SELECT DISTINCT source FROM run_sources")} == {"workable"}
    conn.close()


@pytest.mark.parametrize(
    "filters, places",
    [
        ({}, None),  # the defaults: Indeed runs its usual searches
        ({"remote": False}, {"Phoenix metro"}),
        ({"places": {"phoenix_metro": False}}, {"Remote US"}),
    ],
)
def test_indeed_runs_only_the_searches_settings_wants(tmp_path, companies_file, filters, places):  # noqa: F811
    path = tmp_path / "cli.db"
    _seed_settings(path, filters=filters)
    calls = []
    cli.main(
        ["--db", str(path), "--companies", str(companies_file), "--sources", "indeed"],
        fetcher_factory=fixture_fetcher,
        indeed_fn=lambda **kw: calls.append(kw) or IndeedResult(searches_run=1),
    )
    assert len(calls) == 1
    if places is None:
        assert calls[0] == {}
    else:
        assert {s.place.label for s in calls[0]["searches"]} == places
        assert len(calls[0]["searches"]) == len(indeed.TERMS)


def test_indeed_is_skipped_when_phoenix_and_remote_are_both_off(tmp_path, companies_file):  # noqa: F811
    path = tmp_path / "cli.db"
    _seed_settings(path, filters={"remote": False, "places": {"phoenix_metro": False}})
    calls = []
    cli.main(
        ["--db", str(path), "--companies", str(companies_file)],
        fetcher_factory=fixture_fetcher,
        indeed_fn=lambda **kw: calls.append(kw) or IndeedResult(searches_run=1),
    )
    assert calls == []


def test_dry_run_reads_the_settings_without_writing(tmp_path, companies_file):  # noqa: F811
    path = tmp_path / "cli.db"
    _seed_settings(path, sources={"greenhouse": False, "lever": False, "ashby": False, "indeed": False})
    before = path.stat().st_mtime_ns
    fetcher = fixture_fetcher()
    code = cli.main(["--db", str(path), "--companies", str(companies_file), "--dry-run"], fetcher_factory=lambda: fetcher, indeed_fn=None)
    assert code == 0
    assert fetcher.urls and all("workable" in u for u in fetcher.urls)  # only the source that's on
    assert path.stat().st_mtime_ns == before


def test_an_office_in_a_place_thats_off_ties_the_role():
    hybrid = "This role is hybrid, 3 days a week in our Phoenix, AZ office."
    assert job(["Remote - US"], remote=True, description=hybrid).excluded_reason is None  # Phoenix is local
    no_phoenix = Targeting(places=frozenset({"tucson", "prescott"}))
    assert job(["Remote - US"], remote=True, description=hybrid, targeting=no_phoenix).excluded_reason.startswith("tied to an office")


def test_the_local_boost_follows_the_places_that_are_on():
    from datetime import UTC, datetime

    from job_tracker import score
    from job_tracker.score import JobRow

    row = JobRow(
        id=1, title="Software Engineer", company="Acme", role_family="software", locations=("Tucson, AZ", "Remote - US"),
        remote=True, employment_type="full_time", salary_min=None, salary_max=None, posted_at=None, first_seen_at="2020-01-01T00:00:00+00:00",
        description="Build things.",
    )  # fmt: skip
    match = score.match_from([], score_resume())
    now = datetime.now(UTC)
    reasons = lambda wanted: [a.reason for a in score.adjustments(row, match, now, wanted)]  # noqa: E731
    assert "Local: Tucson" in reasons(DEFAULT)
    assert "Local: Tucson" not in reasons(Targeting(places=frozenset({"phoenix_metro"})))
    assert "Remote (US)" in reasons(Targeting(places=frozenset({"phoenix_metro"})))
    assert not any(r in ("Remote (US)", "Local: Tucson") for r in reasons(Targeting(places=frozenset(), remote=False)))


def score_resume():
    from job_tracker import resume

    return resume.parse("# Test\n\n## Skills\n\n- Languages: Python\n")


def test_reapply_rules_records_which_filters_it_used_and_holds_the_lock_briefly(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    _store(conn, "Software Engineer", ["Tucson, AZ"])
    db.reapply_rules(conn)
    assert json.loads(targeting.raw(conn, targeting.APPLIED_KEY)) == ""  # nothing saved yet
    put(conn, "filters", {"remote": False})
    db.reapply_rules(conn)
    assert json.loads(targeting.raw(conn, targeting.APPLIED_KEY)) == targeting.raw(conn, "filters")
    conn.close()
