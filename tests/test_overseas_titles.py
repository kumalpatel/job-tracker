"""A posting whose location says how you'd work ("Distributed", "Remote") but not where: a place outside
the US in the title counts (filters.remote_problem)."""

import pytest

from job_tracker.filters import evaluate, location_problem, move_location, outside_us


def problem(title, locations=("Distributed",), description="", remote=False):
    return location_problem(list(locations), remote, description, title=title)


@pytest.mark.parametrize(
    "title",
    [
        "Partner Engineer, Spain",
        "Presales Customer Engineer (based in Brisbane)",
        "Presales Customer Engineer (based in New Zealand)",
        "Support Engineer - EMEA",
        "Solutions Engineer, Germany",
        "QA Analyst | Philippines based, Remote",
        "Software Engineer (São Paulo, Brazil)",
        "Data Analyst, London",
        "Support Engineer, Bogotá",
        "Support Engineer (Hanoi)",
    ],
)
@pytest.mark.parametrize("location", ["Distributed", "Remote", "International Remote", "Remote - Global"])
def test_a_place_abroad_in_the_title_isnt_us_remote(title, location):
    assert problem(title, [location]).startswith("remote outside the US (the title says ")
    assert move_location([location], False, "", title=title) is None  # nor somewhere to move to in the US


def test_the_remote_flag_alone_reads_the_title_too():
    assert problem("Partner Engineer, Spain", [], "This is a remote role.", remote=True).startswith("remote outside the US")


@pytest.mark.parametrize(
    ("title", "locations"),
    [
        ("Software Engineer", ["Distributed"]),
        ("Partner Engineer, Spain", ["Remote - US"]),  # the posting says US itself
        ("Partner Engineer, Spain", ["Remote", "United States"]),
        ("Support Engineer, US or Canada", ["Remote"]),
        ("Data Analyst - New Mexico", ["Remote"]),
        ("Software Engineer, New England", ["Remote"]),
        ("Integrations Consultant - Americas", ["Remote"]),  # includes the US
        ("Forward Deployed Engineer, GTM, AMER", ["Remote"]),
        ("Solutions Engineer (Spanish speaking)", ["Remote"]),  # a language
        ("Support Engineer, EMEA", ["Phoenix, AZ"]),
        ("Solutions Engineer, Account coverage: Japan", ["Remote"]),
        ("Software Engineer, India Payments", ["Remote"]),
        ("Data Analyst, LATAM Market", ["Remote"]),
        ("China Lake IT Specialist", ["Remote"]),
        ("Solutions Engineer, North America / EMEA", ["Remote"]),
        ("Software Engineer - Global/EMEA", ["Remote"]),
        ("Software Engineer, San Francisco or London", ["Remote"]),
        ("Solutions Engineer (Chicago / Toronto)", ["Remote"]),
        ("Software Engineer, Phoenix or London", ["Remote"]),
    ],
)
def test_a_us_job_stays(title, locations):
    assert problem(title, locations) is None


@pytest.mark.parametrize(
    "text", ["Open to candidates in the United States.", "This is a US-based role on our India team.", "You must be located in the US.", "You can work from anywhere in the US.", "Location: Remote, United States", "This is a US remote position."]
)
def test_the_description_can_say_the_job_is_in_the_us(text):
    assert problem("Data Engineer, India Growth", ["Remote"], text) is None


@pytest.mark.parametrize("text", ["Acme is a company with customers in the United States.", ""])
def test_a_company_in_the_us_isnt_enough(text):
    assert problem("Data Engineer, India", ["Remote"], text) is not None


def test_latin_america_doesnt_include_the_us():
    assert problem("Support Engineer, Latin America", ["Remote"]) is not None


def test_the_description_can_still_offer_us_remote():
    text = "Work from our Madrid office or remotely within the United States."
    assert problem("Partner Engineer, Spain", description=text) is None


def test_a_us_office_with_a_place_abroad_in_the_title_is_still_a_move():
    r = evaluate(title="Solutions Engineer - Japan", employment_type="full_time", locations=["Washington, DC"], remote=False, description="")
    assert (r.excluded_reason, r.move_for) == (None, "Washington, DC")


@pytest.mark.parametrize("location", ["Remote - CAN", "United Arab Emirates Remote", "Remote - European Union", "Remote, Edinburgh"])
def test_more_places_abroad_in_the_location(location):
    assert outside_us(location)


@pytest.mark.parametrize("location", ["American Canyon, CA", "Remote - US", "Remote", "CAN DO, Remote"])
def test_not_abroad(location):
    assert not outside_us(location)
