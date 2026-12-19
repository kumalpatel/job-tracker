import pytest

from job_tracker import filters
from job_tracker.filters import evaluate, location_problem, role_family, too_senior, years_flag


@pytest.mark.parametrize(
    "title, family",
    [
        ("Software Engineer", "software"),
        ("Software Development Engineer II", "software"),
        ("Full-Stack Developer", "software"),
        ("Fullstack Engineer", "software"),
        ("Front End Engineer", "software"),
        ("Frontend Developer (React)", "software"),
        ("Back-end Engineer, Payments", "software"),
        ("Web Developer", "software"),
        ("Python Developer", "software"),
        ("Application Developer", "software"),
        ("iOS Engineer", "software"),
        ("Android Developer", "software"),
        ("Mobile Software Engineer", "software"),
        ("React Native Developer", "software"),
        ("Software Engineer, Data Platform", "software"),
        ("Data Analyst", "data"),
        ("Data Engineer", "data"),
        ("Analytics Engineer", "data"),
        ("Data Analytics Engineer", "data"),
        ("Business Intelligence Developer", "data"),
        ("Power BI Developer", "data"),
        ("BI Analyst", "data"),
        # Not in either family
        ("Data Scientist", None),
        ("Machine Learning Engineer", None),
        ("DevOps Engineer", None),
        ("Site Reliability Engineer", None),
        ("QA Engineer", None),
        ("Software Development Engineer in Test", None),
        ("SDET", None),
        ("Account Executive", None),
        ("Mechanical Engineer", None),
        ("Salesforce Developer", None),
        ("Java Developer", "software"),
        (".NET Developer", "software"),
        ("React Developer", "software"),
        ("Golang Developer", "software"),
        ("Ruby on Rails Developer", "software"),
        ("Node.js Engineer", "software"),
        ("UI Engineer", "software"),
        ("SDE I", "software"),
        ("Swift Developer", "software"),
        ("Kotlin Developer", "software"),
        ("Programmer Analyst", "software"),
        ("Applications Engineer", None),  # often a hardware / field role
        ("SQL Developer", "data"),
        ("ETL Developer", "data"),
        ("Tableau Developer", "data"),
        ("Data Platform Engineer", "data"),
        ("", None),
    ],
)
def test_role_family(title, family):
    assert role_family(title) == family


@pytest.mark.parametrize(
    "title, senior",
    [
        ("Senior Software Engineer", True),
        ("Sr. Software Engineer", True),
        ("Sr Data Analyst", True),
        ("Staff Engineer", True),
        ("Principal Data Engineer", True),
        ("Tech Lead, Frontend", True),
        ("Engineering Manager", True),
        ("Director of Data", True),
        ("Head of Analytics", True),
        ("VP Engineering", True),
        ("Software Architect", True),
        ("Software Engineer III", True),
        ("Data Analyst 4", True),
        ("Software Engineer II", False),
        ("Software Engineer I", False),
        ("Junior Developer", False),
        ("Software Engineer", False),
        ("Leading-edge Web Developer", False),
        ("Web3 Developer", False),
        ("Software Engineer, Ads Manager", False),  # a product name, after the comma
        ("Data Analyst - Lead Generation", False),
        ("Engineering Manager, Payments", True),
        ("Lead Software Engineer", True),
        ("SWE III", True),
        ("Software Engineer Level 3", True),
    ],
)
def test_level(title, senior):
    assert (too_senior(title) is not None) is senior


@pytest.mark.parametrize(
    "etype, title, excluded",
    [
        ("full_time", "Software Engineer", False),
        ("unknown", "Software Engineer", False),
        ("contract", "Software Engineer", True),
        ("part_time", "Software Engineer", True),
        ("internship", "Software Engineer", True),
        ("temporary", "Software Engineer", True),
        ("unknown", "Software Engineer Intern", True),
        ("unknown", "Data Analyst (Contract)", True),
        ("unknown", "Web Developer - Contract-to-Hire", True),
        ("unknown", "Part-Time Data Analyst", True),
        ("unknown", "Software Engineer Co-op", True),
        ("unknown", "Internal Tools Engineer", False),
        ("unknown", "International Payments Engineer", False),
    ],
)
def test_full_time_only(etype, title, excluded):
    assert (filters.not_full_time(etype, title) is not None) is excluded


@pytest.mark.parametrize(
    "locations, remote, ok",
    [
        (["Phoenix, AZ"], False, True),
        (["Tempe, Arizona, United States"], False, True),
        (["Scottsdale, AZ", "San Francisco, CA"], False, True),
        (["Tucson, AZ"], False, True),
        (["Prescott, AZ"], False, True),
        (["Glendale, CA"], False, False),  # same name, wrong state
        (["Peoria, IL"], False, False),
        (["San Francisco, CA"], False, False),
        (["Flagstaff, AZ"], False, False),
        (["Remote - US"], False, True),
        (["US-Remote, Chicago, Seattle"], False, True),
        (["Remote"], False, True),
        (["Remote - AZ"], False, True),
        (["Remote, Canada", "Remote, United States"], False, True),
        (["Remote - Canada"], False, False),
        (["Remote - Estonia"], False, False),
        (["Remote, United Kingdom"], False, False),
        (["Remote - EMEA"], False, False),
        (["Remote - US or Canada"], False, True),
        (["Remote - Latin America"], False, False),
        (["Remote-North & South America"], False, False),
        (["Remote - CA"], False, False),  # remote, but only in another state
        (["Remote - Must reside in Texas"], False, False),
        (["Remote - New York, USA"], False, True),
        (["Remote - AZ", "Remote - CA"], False, True),
        (["Chandler"], False, True),  # bare metro names unique to Arizona
        (["Scottsdale, Onsite"], False, True),
        (["Glendale"], False, False),  # also in CA: needs the state
        (["Chandler, TX"], False, False),
        (["New York, NY"], True, True),  # the source's remote flag, US-based
        (["Toronto, ON, Canada"], True, False),
        ([], True, True),
        ([], False, False),
    ],
)
def test_location(locations, remote, ok):
    assert (location_problem(locations, remote) is None) is ok


@pytest.mark.parametrize(
    "text, flagged",
    [
        ("Requirements:\n• 5+ years of professional experience with Python.", True),
        ("You have 7 years of experience building APIs.", True),
        ("At least five (5) years of relevant experience.", True),
        ("5-7 years of software experience", True),
        ("3-5 years of experience", False),  # range counts by its low end
        ("2+ years of experience with SQL", False),
        ("1+ years of experience", False),
        ("We have been in business for 20 years.", False),
        ("5 or more years of experience", True),
        ("Requires five (5) or more years of related experience.", True),
        ("Minimum 5 yrs experience", True),
        ("5+ years in software development", True),
        ("Approximately 1.5–2 years of relevant experience", False),
        ("2.5 years of experience", False),
        ("Over the past 5 years our company has grown and we value experience", False),
        ("Founded 10 years ago, we bring experience", False),
        ("Founded 10 years ago, we now serve 5 million users.", False),
        ("", False),
    ],
)
def test_years_flag(text, flagged):
    assert (years_flag(text) is not None) is flagged


def test_years_flag_quotes_the_sentence():
    text = "About us. We build tools.\n• 5+ years of professional software engineering experience\n• Python"
    assert years_flag(text) == "5+ years of professional software engineering experience"


def test_years_flag_picks_the_highest_ask():
    text = "2+ years of experience with SQL. 6+ years of experience with data pipelines."
    assert years_flag(text) == "6+ years of experience with data pipelines"


def test_evaluate_flags_but_does_not_exclude_five_plus_years():
    r = evaluate(
        title="Software Engineer",
        employment_type="full_time",
        locations=["Phoenix, AZ"],
        remote=False,
        description="5+ years of experience required.",
    )
    assert r.excluded_reason is None
    assert r.role_family == "software"
    assert r.flags == ("5+ years of experience required",)


@pytest.mark.parametrize(
    "title, etype, locations, reason_starts",
    [
        ("Product Manager", "full_time", ["Phoenix, AZ"], "not a software or data role"),
        ("Senior Data Engineer", "full_time", ["Phoenix, AZ"], "level"),
        ("Data Engineer", "contract", ["Phoenix, AZ"], "not full-time"),
        ("Data Engineer", "full_time", ["Denver, CO"], "not in Phoenix metro"),
    ],
)
def test_evaluate_reasons(title, etype, locations, reason_starts):
    r = evaluate(title=title, employment_type=etype, locations=locations, remote=False, description="")
    assert r.excluded_reason.startswith(reason_starts)
