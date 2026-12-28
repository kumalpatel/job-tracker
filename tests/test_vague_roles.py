"""Vague titles ("Test Engineer") are judged by their description. tests/fixtures/vague_titles.json has
real postings from Dec 2026 on both sides, cut to the part about the work; `family` is null for the
ones that must stay out."""

import json

import pytest

from job_tracker import db, filters, score
from job_tracker.collectors import workday
from job_tracker.filters import VAGUE_NO_DESCRIPTION, VAGUE_NOT_TECH, evaluate, is_vague, may_be_tech, role_family
from job_tracker.models import NormalizedJob

from .conftest import FIXTURES
from .test_worth_moving import CV, NOW, FakeEmbedder
from .workday_site import Site, page_of, posting

POSTINGS = json.loads((FIXTURES / "vague_titles.json").read_text())
IT_WORK = (
    "Responsibilities:\n- Troubleshoot Windows desktops and laptops for staff\n- Set up accounts in Active Directory and Microsoft 365\n"
    "- Configure switches, firewalls and Wi-Fi access points\n- Answer support tickets in ServiceNow\n- Install printers and conference rooms"
)
VALVES = (
    "Responsibilities:\n- Build test stands for rocket engine valves\n- Run high pressure tests on hydraulic lines\n- Read mechanical drawings\n"
    "- Write Python scripts to plot results\n- Weld fixtures"
)


def look(title, description, **kw):
    given = {"employment_type": "full_time", "locations": ["Phoenix, AZ"], "remote": False, **kw}
    return evaluate(title=title, description=description, **given)


@pytest.mark.parametrize("p", POSTINGS, ids=lambda p: f"{p['title'][:40]}-{p['family']}")
def test_real_postings_go_where_their_description_says(p):
    assert role_family(p["title"]) is None
    r = look(p["title"], p["description"])
    assert r.role_family == p["family"]
    if p["family"] is None:
        assert r.excluded_reason == VAGUE_NOT_TECH


def test_the_fixture_has_both_sides():
    assert sum(p["family"] is not None for p in POSTINGS) >= 20
    assert sum(p["family"] is None for p in POSTINGS) >= 20


@pytest.mark.parametrize("title", ["Field Engineer", "Support Specialist", "Project Engineer II", "Operations Engineer - Phoenix"])
def test_the_same_title_goes_both_ways(title):
    assert look(title, IT_WORK).role_family == "it_systems"
    assert look(title, IT_WORK).excluded_reason is None
    assert look(title, VALVES).role_family is None


@pytest.mark.parametrize(
    "mention",
    [
        "Proficient in Microsoft Office.",
        "We're a software company.",
        "We are a cloud software platform used by engineers, with APIs, SQL, Python, Kubernetes and machine learning.",
        "Experience with Python, SQL, Linux, AWS and networking is a plus.",
        "Benefits include a laptop, software discounts and IT support.",
    ],
)
def test_one_passing_mention_isnt_enough(mention):
    text = f"Responsibilities:\n- Greet customers and answer the phone\n- Keep the front desk tidy\n- {mention}\n- Order supplies"
    assert look("Support Specialist", text).excluded_reason == VAGUE_NOT_TECH


def test_skills_asked_for_arent_enough_without_the_work():
    asks = "Requirements:\n- SQL and Python\n- Kubernetes and Docker\n- Selenium and test cases\n- Active Directory\n- Firewalls and routers"
    assert look("Test Engineer", asks).excluded_reason == VAGUE_NOT_TECH


    inline = "Requirements: SQL and Python.\nExperience with Kubernetes and Docker.\nSelenium and Playwright.\nActive Directory.\nFirewalls and routers."
    assert look("Test Engineer", inline).excluded_reason == VAGUE_NOT_TECH


@pytest.mark.parametrize(
    ("title", "text"),
    [
        ("Customer Support Representative", "Take calls from shoppers.\nFollow call scripts.\nProvide prompt service.\nLog tickets for lost parcels.\nUpdate the customer database.\nReport product defects."),
        ("Security Associate", "Watch the gate.\nRead emergency scripts.\nReport defects in locks.\nCheck access points and doors.\nLog visits in the ticket database.\nTest the switches."),
        ("Field Technician", "Test electrical transformers.\nReplace relays and switches.\nRead schematics.\nFind the root cause of faults.\nCheck cabling."),
    ],
)  # fmt: skip
def test_words_other_work_uses_too_arent_enough(title, text):
    assert look(title, text).excluded_reason == VAGUE_NOT_TECH


@pytest.mark.parametrize("bullet", ["\n", "\r\n", "\u2028", " • ", " · ", " ‣ ", " - ", " * ", " o ", "<li>"])
def test_the_layout_doesnt_change_the_answer(bullet):
    for text, expected in ((IT_WORK, "it_systems"), (VALVES, None)):
        assert look("Field Engineer", text.replace("\n- ", bullet)).role_family == expected


def test_microsoft_office_doesnt_hide_the_rest_of_its_paragraph():
    assert look("Support Specialist", IT_WORK + "\n- Know Microsoft Office").role_family == "it_systems"


def test_c_plus_plus_counts():
    text = "Write C++ for the flight computer simulator.\nReview C++ pull requests.\nSpeed up C++ and Python code.\nBuild APIs for other teams."
    assert look("Engineer", text).role_family == "software"


@pytest.mark.parametrize("description", ["", " \n"])
def test_no_description_yet_stays_hidden_and_says_so(description):
    r = look("Test Engineer", description)
    assert (r.role_family, r.excluded_reason) == (None, VAGUE_NO_DESCRIPTION)


@pytest.mark.parametrize(
    "title",
    [
        "Electrical Engineer", "Electrical Engineer II", "Engineer II, Electrical (R5111)", "Project Engineer - Electrical", "Project Engineer, Civil",
        "Project Engineer - Structural", "New Graduate Engineer, Mechanical", "Operations Engineer, Facilities", "Test Engineer, Propulsion Components",
        "Analyst, Finance (FP&A)", "Compliance Analyst II, Fair Lending", "Technical Trainer, CNC Machining", "Security Guard", "Registered Nurse",
    ],
)  # fmt: skip
def test_a_title_that_names_another_trade_stays_out_whatever_it_says(title):
    assert not is_vague(title) and not may_be_tech(title)
    assert look(title, IT_WORK).role_family is None


def test_a_title_we_know_never_reads_its_description():
    for text in ("", VALVES, IT_WORK):
        assert look("Software Engineer", text).role_family == "software"
        assert look("QA Engineer", text).role_family == "qa"


def test_the_other_filters_still_apply():
    assert look("Senior Test Engineer", IT_WORK).role_family is None
    assert look("Support Specialist III", IT_WORK).excluded_reason is not None
    assert look("Field Engineer", IT_WORK, employment_type="contract").excluded_reason.startswith("not full-time")
    assert look("Field Engineer", IT_WORK, locations=["Berlin, Germany"]).excluded_reason
    assert look("Field Engineer", IT_WORK, locations=["Denver, CO"]).move_for == "Denver, CO"


# ---------------- Storing and reading ----------------


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    yield c
    c.close()


def job(n, title, description):
    return NormalizedJob(source="greenhouse", ats="greenhouse", external_id=str(n), company=f"Acme {n}", title=title, locations=("Phoenix, AZ",),
                         employment_type="full_time", url=f"https://x.test/{n}", description=description)  # fmt: skip


def store(conn, *jobs):
    db.upsert_jobs(conn, jobs, run_id=db.start_run(conn), company_id=None)
    db.reapply_rules(conn)
    return {r["external_id"]: r for r in conn.execute("SELECT * FROM jobs")}


def test_a_vague_title_keeps_its_description_and_comes_in_when_one_arrives(conn):
    row = store(conn, job(1, "Field Engineer", ""))["1"]
    assert (row["role_family"], row["excluded_reason"]) == (None, VAGUE_NO_DESCRIPTION)
    row = store(conn, job(1, "Field Engineer", IT_WORK))["1"]
    assert (row["description"], row["role_family"], row["excluded_reason"]) == (IT_WORK, "it_systems", None)


def test_a_vague_title_that_isnt_tech_keeps_its_description_too(conn):
    row = store(conn, job(1, "Test Engineer", VALVES))["1"]
    assert (row["description"], row["excluded_reason"]) == (VALVES, VAGUE_NOT_TECH)


@pytest.mark.parametrize("status", ["saved", "skipped", "applied"])
@pytest.mark.parametrize(("first", "then"), [(IT_WORK, VALVES), (VALVES, IT_WORK)])
def test_a_job_you_acted_on_keeps_its_status_whatever_its_new_text_says(conn, status, first, then):
    store(conn, job(1, "Test Engineer", first))
    with conn:
        conn.execute("UPDATE jobs SET status = ?, status_changed_at = 'then'", (status,))
    before = conn.execute("SELECT count(*) FROM status_history").fetchone()[0]
    row = store(conn, job(1, "Test Engineer", then))["1"]
    assert (row["status"], row["status_changed_at"], row["description"], row["listing_closed_at"]) == (status, "then", then, None)
    assert conn.execute("SELECT count(*) FROM status_history").fetchone()[0] == before


def workday_site(*titles):
    rows = [posting(i, t) for i, t in enumerate(titles)]
    return Site(rows=rows, details={r["externalPath"]: page_of({"title": r["title"]}) for r in rows})


def read(site):
    got = workday.collect("acme.wd1/External", site.fetcher(), "Acme")
    return got, {j.external_id: j for j in got}


def test_workday_opens_vague_titles_after_the_ones_it_knows(monkeypatch):
    titles = ("Field Engineer", "Software Engineer", "Mechanical Engineer", "Support Specialist III", "Data Engineer")
    got, jobs = read(workday_site(*titles))
    assert [bool(jobs[f"acme/R-{i}"].description) for i in range(5)] == [True, True, False, False, True]
    monkeypatch.setattr(workday, "MAX_DETAILS", 2)
    got, jobs = read(workday_site(*titles))
    assert [bool(jobs[f"acme/R-{i}"].description) for i in range(5)] == [False, True, False, False, True]
    assert jobs["acme/R-0"].listing_only and got.note is None  # still a complete read, so taken-down jobs still close


def test_every_vague_title_on_a_big_workday_site_gets_its_turn(monkeypatch):
    monkeypatch.setattr(workday, "MAX_DETAILS", 4)
    opened = set()
    for day in range(30):
        monkeypatch.setattr(workday, "_today", lambda day=day: 739000 + day)
        _, jobs = read(workday_site(*["Field Engineer"] * 11))
        assert len(jobs) == 11 and sum(bool(j.description) for j in jobs.values()) == 4
        opened |= {k for k, j in jobs.items() if j.description}
    assert len(opened) == 11


def test_vague_titles_are_ranked_without_moving_the_scores_already_there(conn):
    """Same as Worth moving for: a job let in by its description never lowers one you could see."""
    known = [job(1, "Help Desk Technician", IT_WORK), job(2, "Desktop Support Technician", IT_WORK + "\nKubernetes, Terraform, Rust, Go.")]

    def scores():
        score.score_all(conn, CV, FakeEmbedder(), now=NOW)
        return {r["external_id"]: r["family_percentile"] for r in conn.execute("SELECT external_id, family_percentile FROM jobs JOIN job_scores ON job_id = id WHERE score IS NOT NULL")}  # fmt: skip

    store(conn, *known)
    before = scores()
    store(conn, *known, job(3, "Field Engineer", IT_WORK))
    after = scores()
    assert set(after) == {"1", "2", "3"}
    assert {k: after[k] for k in before} == before
