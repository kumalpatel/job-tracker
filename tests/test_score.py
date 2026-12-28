"""Scoring: the pure parts first, then score_all over a real database with a fake embedder."""

import json
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

import run_feed as cli
from job_tracker import db, filters, resume, score, update_db
from job_tracker.models import NormalizedJob

from .conftest import FIXTURES, FakeEmbedder, job_state, loosen_one_job

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
CV = resume.load(FIXTURES / "resume.md")


def row(**kw) -> score.JobRow:
    base = dict(
        id=1, title="Software Engineer", company="Acme", role_family="software", locations=("Remote",), remote=True,
        employment_type="full_time", salary_min=None, salary_max=None, posted_at=None,
        first_seen_at=(NOW - timedelta(days=30)).isoformat(), description="",
    )  # fmt: skip
    base.update(kw)
    return score.JobRow(**base)


NO_MATCH = score.SkillMatch(0.25, (), ())


def flags(job, match=NO_MATCH):
    return [a.flag for a in score.adjustments(job, match, NOW) if a.flag]


def reasons(job, match=NO_MATCH):
    return [a.reason for a in score.adjustments(job, match, NOW) if a.reason]


# ---------------- years ----------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Requires 5+ years of experience with Python.", 5),
        ("3-5 years of experience building APIs", 3),
        ("two years of experience", 2),
        ("Founded 20 years ago, we build software.", None),
        ("Our employees average 20+ years of versatile expertise.", None),
        ("For over 25 years, Acme has placed experienced workers.", None),
        ("For nearly 15 years we have built software.", None),
        ("Hours/Week: 40 Minimum Age: 55 For over 25 years, Acme has placed workers.", None),
        ("With over 5 years of experience in Java.", 5),  # "with over" is still an ask
        ("You've built software for over 5 years in a product team.", 5),  # mid-sentence "for over" is still an ask
        ("eight (8) to ten (10) years of experience", 8),  # a range counts by its low end
        ("three (3) to five (5) years of experience", 3),
        ("Thirteen years of experience in Java.", 13),
        ("", None),
    ],
)
def test_years_asked(text, expected):
    got = filters.years_asked(text)
    assert (got[0] if got else None) == expected


def test_years_flag_still_only_flags_five_plus():
    assert filters.years_flag("3+ years of experience") is None
    assert filters.years_flag("6+ years of experience required") == "6+ years of experience required"


# ---------------- boosts, penalties, flags ----------------


def years_penalty(text):
    return [(a.points, a.flag) for a in score.adjustments(row(description=text), NO_MATCH, NOW) if a.flag]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("3+ years of experience with React.", [(-5, "Asks for 3+ years")]),
        ("4 years of experience with React.", [(-5, "Asks for 4+ years")]),
        ("You have 5+ years of experience in Java.", [(-15, "Asks for 5+ years")]),
        ("7+ years of experience in Java.", [(-15, "Asks for 7+ years")]),
        ("8+ years of experience in Java.", [(-25, "Asks for 8+ years")]),
        ("9+ years of experience in Java.", [(-25, "Asks for 9+ years")]),
        ("10+ years of experience in Java.", [(-35, "Asks for 10+ years")]),
        ("15+ years of experience in Java.", [(-35, "Asks for 15+ years")]),
        ("5-10 years of experience in Java.", [(-15, "Asks for 5+ years")]),  # a range counts by its low end
        ("3+ years of experience is a plus.", [(-5, "Prefers 3+ years")]),
        ("5+ years of experience preferred.", [(-8, "Prefers 5+ years")]),
        ("8+ years of experience preferred.", [(-13, "Prefers 8+ years")]),
        ("10+ years of experience preferred.", [(-18, "Prefers 10+ years")]),
    ],
)
def test_years_penalty_scales_with_the_years(text, expected):
    assert years_penalty(text) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        # "Preferred" from nearby words doesn't make a required ask preferred (Dec 2026).
        ("What You'll Need: Bachelor's Degree preferred with 5-8 years of relevant experience", [(-15, "Asks for 5+ years")]),
        ("Skills in Java 5+ years of software development experience Nice to have Experience with REST APIs",
         [(-15, "Asks for 5+ years")]),
        ("· Nice to have: Familiar with Redhat Openshift Minimum Experience 8 Years Functional Responsibility",
         [(-25, "Asks for 8+ years")]),
        ("Bachelor's Degree and minimum 5 years professional experience (Computer Science fields preferred but not required)",
         [(-15, "Asks for 5+ years")]),
        # Still preferred when it is.
        ("Experience: JSON: 3 years (Preferred)", [(-5, "Prefers 3+ years")]),
        ("Ideally 5+ years of experience with Go.", [(-8, "Prefers 5+ years")]),
        ("Preferred: 8+ years of experience.", [(-13, "Prefers 8+ years")]),
        ("10+ years of experience preferred.", [(-18, "Prefers 10+ years")]),
        ("Preferred Qualifications:\n- 5+ years of experience with Kafka", [(-8, "Prefers 5+ years")]),
        # Review fixes, round 2: a "required" word near a genuine preferred ask doesn't win.
        ("Preferred: minimum 5 years of experience.", [(-8, "Prefers 5+ years")]),
        ("Preferred Qualifications: Minimum of 5 years of QA experience.", [(-8, "Prefers 5+ years")]),
        ("Nice to have: at minimum 5 years in fintech.", [(-8, "Prefers 5+ years")]),
        ("Required: Python, Preferred: 5+ years of experience in QA.", [(-8, "Prefers 5+ years")]),
        ("Ideally you have 5+ years of experience.", [(-8, "Prefers 5+ years")]),
        ("Requirements: Python, ideally 5+ years of QA", [(-8, "Prefers 5+ years")]),
        ("Preferred Qualifications\n- Minimum 5 years of experience with Selenium", [(-8, "Prefers 5+ years")]),
        ("6+ years of experience, preferred", [(-8, "Prefers 6+ years")]),
        ("Minimum 5 years of experience with Java.", [(-15, "Asks for 5+ years")]),
        ("6+ years of experience, preferred skills include Go", [(-15, "Asks for 6+ years")]),
        ("Required Qualifications: Minimum of 5 years of experience in data analytics, preferably within the HR domain",
         [(-15, "Asks for 5+ years")]),
        ("Preferred skills: Salesforce, Kubernetes; prior SaaS experience Bachelor's Degree and minimum 5 years professional experience",
         [(-15, "Asks for 5+ years")]),
    ],
)
def test_preferred_only_when_it_is_about_the_ask(text, expected):
    assert years_penalty(text) == expected


def test_years_table_matches_the_spec():
    assert score.YEARS_POINTS == ((10, -35, -18), (8, -25, -13), (5, -15, -8), (3, -5, -5))


def test_the_biggest_years_penalty_wins_required_or_preferred():
    assert years_penalty("5+ years of experience required. 10+ years preferred.") == [(-18, "Prefers 10+ years")]
    assert years_penalty("8+ years of experience required. 10+ years preferred.") == [(-25, "Asks for 8+ years")]


def test_preferred_heading_counts_as_preferred():
    text = "Requirements:\n- 2+ years of Python\nPreferred qualifications:\n- 6+ years of Go"
    assert flags(row(description=text)) == ["Prefers 6+ years"]


def test_required_five_plus_wins_over_preferred():
    text = "5+ years of experience required. 8+ years preferred."
    assert flags(row(description=text)) == ["Asks for 5+ years"]


def test_preferred_five_plus_beats_required_three():
    text = "3+ years of experience required. 5+ years preferred."
    assert flags(row(description=text)) == ["Prefers 5+ years"]


def test_three_years_required_and_preferred_shows_required():
    assert years_penalty("3+ years of experience required. 3+ years is a plus.") == [(-5, "Asks for 3+ years")]


def test_two_years_is_fine():
    assert flags(row(description="2+ years of experience with React.")) == []


@pytest.mark.parametrize(
    "text",
    ["Must hold an active Secret clearance.", "TS/SCI required.", "Must hold an active TS clearance.", "Must be clearable to Secret."],
)
def test_clearance(text):
    assert flags(row(description=text)) == ["Needs security clearance"]


@pytest.mark.parametrize(
    "text",
    [
        "No security clearance required.",
        "This role does not require a security clearance.",
        "Security clearance: None",
        "An active clearance is a plus.",
        "Top secret sauce: our culture.",
    ],
)
def test_no_clearance_needed(text):
    assert flags(row(description=text)) == []


def test_temporary_position_may_be_contract():
    assert "May be contract" in flags(row(description="Temporary position, about 3 months."))


@pytest.mark.parametrize(
    "text", ["This is a 6-month contract role.", "Contract-to-hire opportunity", "W2 hourly, C2C welcome", "1099 position"]
)
def test_may_be_contract(text):
    assert "May be contract" in flags(row(description=text))


@pytest.mark.parametrize(
    "text",
    [
        "You will negotiate vendor contracts.",
        "Smart contract auditing",
        "",
        "This is not a contract position.",
        "A full-time role, not a contract role.",
        "Prepare Form 1099 and W-2 filings",
        "No C2C.",
    ],
)
def test_contract_words_that_are_not_contracts(text):
    assert "May be contract" not in flags(row(description=text))


def test_unknown_job_type_is_not_flagged():
    assert flags(row(employment_type="unknown")) == []


def test_missing_skills_needs_three_missing_and_poor_coverage():
    poor = score.SkillMatch(0.2, ("Python",), ("Go", "Kubernetes", "Terraform"))
    assert flags(row(), poor) == ["Missing skills: Go, Kubernetes, Terraform"]
    covered = score.SkillMatch(0.6, ("Python", "React", "SQL", "Docker"), ("Go", "Kubernetes", "Terraform"))
    assert flags(row(), covered) == []


def test_local_beats_remote_label():
    assert reasons(row(locations=("Tempe, AZ",), remote=False)) == ["Local: Tempe"]
    assert reasons(row(locations=("Tempe, AZ", "Remote"), remote=True)) == ["Local: Tempe"]


def test_tucson_and_prescott_get_the_local_boost():
    assert reasons(row(locations=("Tucson, AZ",), remote=False)) == ["Local: Tucson"]
    assert reasons(row(locations=("Prescott, AZ",), remote=False)) == ["Local: Prescott"]
    assert reasons(row(locations=("Remote - US",), remote=True)) == ["Remote (US)"]


def test_remote_boost_uses_the_strict_rule():
    # The source's flag alone, an office tie or a region isn't US remote.
    assert reasons(row(locations=("New York, NY",), remote=True, description="Go services.")) == []
    assert reasons(row(locations=("New York, NY",), remote=True, description="Fully remote.")) == ["Remote (US)"]
    office = "This role is based in our SF or NYC office."
    assert reasons(row(locations=("San Francisco", "US - Remote"), remote=False, description=office)) == []
    assert reasons(row(locations=("EMEA", "Americas (EST only)", "APAC"), remote=True, description="Fully remote.")) == []
    assert reasons(row(locations=("Remote - Global",), remote=False, description="")) == ["Remote (US)"]


@pytest.mark.parametrize(
    "days, posted, expected",
    [(0, True, "Posted today"), (1, True, "Posted 1 day ago"), (3, True, "Posted 3 days ago"), (2, False, "Found 2 days ago")],
)
def test_fresh(days, posted, expected):
    when = (NOW - timedelta(days=days)).isoformat()
    job = row(posted_at=when) if posted else row(first_seen_at=when)
    assert expected in reasons(job)


def test_not_fresh_after_three_days():
    assert not any(r.startswith("Posted") for r in reasons(row(posted_at=(NOW - timedelta(days=4)).isoformat())))


def test_bad_or_future_dates_do_not_crash():
    assert "Posted today" in reasons(row(posted_at=(NOW + timedelta(days=2)).isoformat()))
    assert not any(r.startswith(("Posted", "Found")) for r in reasons(row(posted_at="not a date")))


def test_salary_and_entry_level():
    assert "Salary listed" in reasons(row(salary_min=80000))
    assert "Entry-level friendly" in reasons(row(title="Junior Developer"))
    assert "Entry-level friendly" in reasons(row(title="Software Engineer I"))
    assert "Entry-level friendly" in reasons(row(description="Great for new grads."))
    assert "Entry-level friendly" not in reasons(row(title="Software Engineer II"))
    assert "Entry-level friendly" not in reasons(row(description="You will mentor junior engineers."))
    assert "Entry-level friendly" not in reasons(row(description="This is not an entry-level role."))
    assert "Entry-level friendly" in reasons(row(title="Associate Software Engineer"))
    assert "Entry-level friendly" not in reasons(row(title="Associate Director, Engineering"))


# ---------------- skills, similarity, percentiles ----------------


def test_skill_overlap():
    m = score.skill_match("Python, React, Go and Kubernetes", CV)
    assert m.matched == ("Python", "React") and m.missing == ("Go", "Kubernetes")
    assert m.overlap == pytest.approx(0.5)


def test_few_skills_pull_toward_the_prior():
    one = score.skill_match("Python", CV)
    assert one.overlap == pytest.approx(1 / 3 * 1.0 + 2 / 3 * score.SKILL_PRIOR)
    assert score.skill_match("No tech words here", CV).overlap == score.SKILL_PRIOR


def test_similarity_takes_the_best_two_chunks():
    resume_vec = np.array([1.0, 0.0], dtype=np.float32)
    chunks = np.array([[1, 0], [0.6, 0.8], [0, 1]], dtype=np.float32)
    assert score.similarity(chunks, resume_vec) == pytest.approx(0.8)
    assert score.similarity(np.zeros((0, 2), dtype=np.float32), resume_vec) == 0.0


def test_chunks_cap_and_title():
    text = " ".join(f"w{i}" for i in range(score.CHUNK_WORDS * (score.MAX_CHUNKS + 3)))
    pieces = score.chunks(text, title="Dev")
    assert len(pieces) == score.MAX_CHUNKS
    assert pieces[0].startswith("Dev. w0")
    assert score.chunks("", title="Dev") == ["Dev"]


def test_percentiles():
    assert score.percentiles([0.1, 0.5, 0.9]) == [0.0, 0.5, 1.0]
    assert score.percentiles([0.3]) == [0.5]
    assert score.percentiles([0.2, 0.2, 0.8]) == [0.25, 0.25, 1.0]


def test_a_required_higher_degree_costs_15_and_is_flagged_with_the_postings_words():
    required, preferred = "Requirements:\n- Master's degree in Statistics", "Preferred:\n- Master's degree in Statistics"
    assert flags(row(description=required)) == ["Requires a master's degree: “Master's degree in Statistics”"]
    assert flags(row(description=preferred)) == []
    kw = dict(raw_similarity=0.4, match=NO_MATCH, fit=0.4, percentile=0.4, now=NOW)
    with_it, without = (score.combine(row(description=d), **kw) for d in (required, preferred))
    assert without.score - with_it.score == 15 == -score.DEGREE_POINTS


def test_score_is_clamped():
    big = row(posted_at=NOW.isoformat(), salary_min=1, title="Junior Engineer")
    s = score.combine(big, raw_similarity=1.0, match=score.SkillMatch(1.0, ("Python",), ()), fit=1.0, percentile=1.0, now=NOW)
    assert s.score == 100
    bad = row(description="10+ years of experience. Active TS/SCI clearance.")
    s = score.combine(bad, raw_similarity=0.0, match=NO_MATCH, fit=0.0, percentile=0.0, now=NOW)
    assert s.score == 0
    assert s.red_flags == ("Asks for 10+ years", "Needs security clearance")


def test_at_most_three_reasons_biggest_first():
    job = row(posted_at=NOW.isoformat(), salary_min=1, title="Junior Engineer", locations=("Phoenix, AZ",), remote=False)
    s = score.combine(job, raw_similarity=0.0, match=score.SkillMatch(0.9, ("Python", "React", "SQL", "Git"), ()), fit=0.5, percentile=0.5, now=NOW)
    assert s.reasons == ("Uses Python, React, SQL", "Local: Phoenix", "Posted today")


# ---------------- end to end ----------------


def _job(n, title, description, **kw):
    return NormalizedJob(
        source="greenhouse", ats="greenhouse", external_id=str(n), company=kw.pop("company", f"Co{n}"),
        title=title, locations=kw.pop("locations", ("Remote - US",)), remote=kw.pop("remote", True),
        employment_type=kw.pop("employment_type", "full_time"), description=description, **kw,
    )  # fmt: skip


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "s.db")
    run = db.start_run(c, now="2026-12-19T00:00:00+00:00")
    db.upsert_jobs(
        c,
        [
            _job(1, "Software Engineer", "Build React and Python web applications with PostgreSQL and REST APIs."),
            _job(2, "Software Engineer", "Write Golang services on Kubernetes with Terraform and Rust."),
            _job(3, "Data Analyst", "SQL and Tableau dashboards for the finance team."),
            _job(4, "Senior Software Engineer", "Python React"),  # excluded by level
        ],
        run_id=run,
        company_id=None,
        now="2026-12-19T00:00:00+00:00",
    )
    db.process_run(c, run, now="2026-12-19T00:00:00+00:00")
    yield c
    c.close()


def _scores(conn):
    return {
        r["title"] + str(r["job_id"]): r
        for r in conn.execute("SELECT s.*, j.title FROM job_scores s JOIN jobs j ON j.id = s.job_id")
    }


def test_score_all_ranks_within_family_and_skips_excluded(conn):
    summary = score.score_all(conn, CV, FakeEmbedder(), now=NOW)
    assert summary.scored == 3
    assert summary.per_family == {"software": 2, "data": 1}
    rows = {r["job_id"]: r for r in conn.execute("SELECT * FROM job_scores")}
    assert set(rows) == {1, 2, 3}
    assert rows[1]["score"] > rows[2]["score"]
    assert rows[1]["family_percentile"] == 1.0 and rows[2]["family_percentile"] == 0.0
    assert rows[3]["family_percentile"] == 0.5  # alone in its family
    assert "Uses React, Python, PostgreSQL" in json.loads(rows[1]["reasons"])
    assert json.loads(rows[2]["red_flags"]) == ["Missing skills: Go, Kubernetes, Terraform"]
    assert all(0 <= r["score"] <= 100 for r in rows.values())


def test_embeddings_are_cached_and_refreshed_on_change(conn):
    emb = FakeEmbedder()
    score.score_all(conn, CV, emb, now=NOW)
    assert score.score_all(conn, CV, emb, now=NOW).embedded == 0
    conn.execute("UPDATE jobs SET description = 'Now about Java and Spring Boot' WHERE id = 2")
    assert score.score_all(conn, CV, emb, now=NOW).embedded == 1
    other = FakeEmbedder()
    other.name = "another-model"
    assert score.score_all(conn, CV, other, now=NOW).embedded == 3


def test_job_leaving_the_feed_keeps_its_row_with_no_score(conn):
    score.score_all(conn, CV, FakeEmbedder(), now=NOW)
    conn.execute("UPDATE jobs SET listing_closed_at = '2026-12-19' WHERE id = 1")
    summary = score.score_all(conn, CV, FakeEmbedder(), now=NOW)
    assert summary.unscored == 1
    r = conn.execute("SELECT score, reasons FROM job_scores WHERE job_id = 1").fetchone()
    assert r["score"] is None
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 4


def test_job_you_acted_on_keeps_its_last_score_when_its_listing_closes(conn):
    score.score_all(conn, CV, FakeEmbedder(), now=NOW)
    before = conn.execute("SELECT score FROM job_scores WHERE job_id = 1").fetchone()["score"]
    conn.execute("UPDATE jobs SET status = 'applied', listing_closed_at = '2026-12-19' WHERE id = 1")
    summary = score.score_all(conn, CV, FakeEmbedder(), now=NOW)
    assert summary.unscored == 0
    assert conn.execute("SELECT score FROM job_scores WHERE job_id = 1").fetchone()["score"] == before


def test_scoring_records_the_resume_skills_for_the_dashboard(conn):
    score.score_all(conn, CV, FakeEmbedder(), now=NOW)
    row = conn.execute("SELECT value FROM app_settings WHERE key = 'resume_skills'").fetchone()
    assert json.loads(row["value"]) == list(CV.skills)


def test_empty_feed_scores_nothing(tmp_path):
    c = db.connect(tmp_path / "e.db")
    assert score.score_all(c, CV, FakeEmbedder(), now=NOW).scored == 0
    assert "(no scored jobs)" in "\n".join(score.format_report(c))


def test_report_lists_every_family_and_the_overall_top(conn):
    score.score_all(conn, CV, FakeEmbedder(), now=NOW)
    text = "\n".join(score.format_report(conn))
    assert "== Software: top 10 of 2 ==" in text
    assert "== Data: top 10 of 1 ==" in text
    assert "== Top 20 overall ==" in text
    assert "[Data]" in text
    assert "Senior Software Engineer" not in text


# ---------------- CLI ----------------


def test_cli_score_only_with_report(conn, tmp_path, capsys):
    path = conn.execute("PRAGMA database_list").fetchone()["file"]
    conn.close()
    assert cli.main(["--db", path, "--score-only", "--report"]) == 0
    out = capsys.readouterr().out
    assert "== Top 20 overall ==" in out


def test_cli_score_only_reapplies_the_filters_first(conn):
    """A job stored under an older, looser rule leaves the feed on --score-only (Kumal, Dec 2026)."""
    path = conn.execute("PRAGMA database_list").fetchone()["file"]
    job_id = loosen_one_job(conn)
    conn.close()
    assert cli.main(["--db", path, "--score-only"]) == 0
    reason, score_ = job_state(path, job_id)
    assert reason.startswith("remote flag only")
    assert score_ is None


def test_cli_missing_resume_is_an_error_but_collection_is_untouched(conn, tmp_path):
    path = conn.execute("PRAGMA database_list").fetchone()["file"]
    conn.close()
    assert cli.main(["--db", path, "--score-only", "--resume", str(tmp_path / "none.md")]) == 1


def test_cli_missing_resume_rewrites_no_filters(conn, tmp_path):
    """--score-only loads the resume before re-applying the filters, so a failed run changes nothing."""
    path = conn.execute("PRAGMA database_list").fetchone()["file"]
    job_id = loosen_one_job(conn)
    conn.close()
    assert cli.main(["--db", path, "--score-only", "--resume", str(tmp_path / "none.md")]) == 1
    assert job_state(path, job_id)[0] is None


def test_cli_dry_run_cannot_score():
    assert cli.main(["--dry-run", "--score-only"]) == 2


def test_cli_scoring_failure_returns_1(conn):
    path = conn.execute("PRAGMA database_list").fetchone()["file"]
    conn.close()

    class Broken(FakeEmbedder):
        def encode(self, texts):
            raise RuntimeError("model broke")

    assert cli.main(["--db", path, "--score-only"], embedder_factory=Broken) == 1


def test_migration_v4_adds_score_tables(tmp_path):
    c = db.connect(tmp_path / "m.db")
    names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"job_scores", "job_embeddings"} <= names


def test_company_name_is_not_a_skill():
    job = row(company="Knight-Swift Transportation", description="Knight-Swift uses Python and Swift daily.")
    assert skills_of(job) == ["Python"]
    sf = row(company="Salesforce", description="Join Salesforce. You know Java and SQL.")
    assert skills_of(sf) == ["Java", "SQL"]


def skills_of(job):
    from job_tracker import skills

    return skills.find_skills(score.skill_text(job), CV.vocabulary)


def test_skill_matches_are_cached(conn, monkeypatch):
    from job_tracker import skills

    score.score_all(conn, CV, FakeEmbedder(), now=NOW)
    calls = []
    real = skills.find_skills
    monkeypatch.setattr(skills, "find_skills", lambda *a, **k: calls.append(1) or real(*a, **k))
    score.score_all(conn, CV, FakeEmbedder(), now=NOW)
    assert calls == []
    conn.execute("UPDATE jobs SET description = 'Java now' WHERE id = 1")
    score.score_all(conn, CV, FakeEmbedder(), now=NOW)
    assert calls == [1]


def test_changing_the_chunking_re_embeds(conn, monkeypatch):
    emb = FakeEmbedder()
    score.score_all(conn, CV, emb, now=NOW)
    monkeypatch.setattr(score, "CHUNKER", "v2:test")
    assert score.score_all(conn, CV, emb, now=NOW).embedded == 3


def test_scores_are_the_same_on_a_cached_run(conn):
    score.score_all(conn, CV, FakeEmbedder(), now=NOW)
    first = conn.execute("SELECT job_id, score, fit FROM job_scores ORDER BY job_id").fetchall()
    score.score_all(conn, CV, FakeEmbedder(), now=NOW)
    assert conn.execute("SELECT job_id, score, fit FROM job_scores ORDER BY job_id").fetchall() == first


def _companies(tmp_path):
    f = tmp_path / "companies.yaml"
    f.write_text("companies:\n  - { name: Acme, ats: greenhouse, slug: acme }\n", encoding="utf-8")
    return f


def _acme_fetcher():
    from .conftest import FakeFetcher

    return FakeFetcher(
        {"jobs": [{"id": 1, "title": "Software Engineer", "absolute_url": "https://x/1",
                   "location": {"name": "Remote - US"}, "content": "Python and React web apps.",
                   "updated_at": "2026-12-18T00:00:00Z"}]}
    )  # fmt: skip


def test_cli_full_run_then_scores(tmp_path):
    path = tmp_path / "full.db"
    code = cli.main(["--db", str(path), "--companies", str(_companies(tmp_path))], fetcher_factory=_acme_fetcher, indeed_fn=None)
    c = db.connect(path)
    assert c.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1
    assert code == 0
    assert c.execute("SELECT COUNT(*) FROM job_scores WHERE score IS NOT NULL").fetchone()[0] == 1
    c.close()


def test_cli_scoring_failure_after_good_collection_returns_1_and_keeps_jobs(tmp_path):
    class Broken(FakeEmbedder):
        def encode(self, texts):
            raise RuntimeError("model broke")

    path = tmp_path / "full.db"
    code = cli.main(
        ["--db", str(path), "--companies", str(_companies(tmp_path))],
        fetcher_factory=_acme_fetcher, indeed_fn=None, embedder_factory=Broken,
    )  # fmt: skip
    assert code == 1
    c = db.connect(path)
    assert c.execute("SELECT status FROM runs").fetchone()[0] == "ok"
    assert c.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1
    c.close()


def test_v3_database_migrates_to_latest_keeping_rows(tmp_path):
    import sqlite3

    path = tmp_path / "v3.db"
    raw = sqlite3.connect(path)
    for target, m in enumerate(db.MIGRATIONS[:3], start=1):
        raw.executescript(f"BEGIN;\n{m.script}\nPRAGMA user_version = {target};\nCOMMIT;")
    raw.executescript(
        """
        INSERT INTO statuses VALUES ('new', 'New', 1);
        INSERT INTO jobs (id, source, external_id, company, title, first_seen_at, last_seen_at, status, status_changed_at)
        VALUES (1, 'indeed', 'k1', 'Acme', 'Data Analyst', 't', 't', 'new', 't');
        INSERT INTO status_history (job_id, status, changed_at) VALUES (1, 'new', 't');
        """
    )
    raw.close()
    update_db.update(path)
    c = db.connect(path)
    assert c.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
    assert c.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1
    assert c.execute("SELECT COUNT(*) FROM status_history").fetchone()[0] == 1
    c.close()
