"""Indeed collector: JobSpy rows → NormalizedJob, with a fake scrape function (no network)."""

from datetime import date, timedelta

import pandas as pd
import pytest
from jobspy.model import Country, CompensationInterval, JobType

from job_tracker.collectors import indeed
from job_tracker.collectors.indeed import Place, Search, collect_all, employment_type, parse_row


def row(**kw):
    base = {
        "id": "in-abc123",
        "site": "indeed",
        "job_url": "https://www.indeed.com/viewjob?jk=abc123",
        "job_url_direct": "https://boards.greenhouse.io/acme/jobs/4455",
        "title": "  Software   Engineer ",
        "company": "Acme",
        "location": {"city": "Phoenix", "state": "AZ", "country": Country.USA},
        "date_posted": date(2026, 12, 17),
        "job_type": [JobType.FULL_TIME],
        "interval": CompensationInterval.YEARLY,
        "min_amount": 90000.0,
        "max_amount": 120000.0,
        "currency": "USD",
        "is_remote": False,
        "description": "Build things.\n\n\n5+ years of experience.",
    }
    return {**base, **kw}


def test_parse_row_maps_every_field():
    job = parse_row(row())
    assert job.source == "indeed" and job.ats is None
    assert job.external_id == "abc123"
    assert job.title == "Software Engineer"
    assert job.company == "Acme"
    assert job.locations == ("Phoenix, AZ",)
    assert job.remote is False
    assert job.employment_type == "full_time"
    assert (job.salary_min, job.salary_max, job.salary_currency, job.salary_period) == (90000.0, 120000.0, "USD", "year")
    assert job.posted_at == "2026-12-17T00:00:00+00:00"
    assert job.url == "https://www.indeed.com/viewjob?jk=abc123"
    assert job.apply_url == "https://boards.greenhouse.io/acme/jobs/4455"
    assert job.description == "Build things.\n\n5+ years of experience."


def test_pandas_nan_and_missing_values_become_none():
    nan = float("nan")
    job = parse_row(
        row(
            job_url_direct=nan,
            company=nan,
            min_amount=nan,
            max_amount=nan,
            currency="USD",
            interval=nan,
            job_type=None,
            date_posted=pd.NaT,
            description=nan,
            location={"city": None, "state": None, "country": Country.USA},
            is_remote=True,
        )
    )
    assert job.apply_url == job.url  # no direct link: fall back to the Indeed page
    assert job.company == "Unknown company"
    assert (job.salary_min, job.salary_max, job.salary_currency, job.salary_period) == (None, None, None, None)
    assert job.employment_type == "unknown"
    assert job.posted_at is None
    assert job.description == ""
    assert job.locations == ("United States",)
    assert job.remote is True


def test_remote_without_any_location_says_remote():
    job = parse_row(row(location=None, is_remote=True))
    assert job.locations == ("Remote",) and job.remote


def test_foreign_country_is_kept_in_the_location():
    job = parse_row(row(location={"city": "Toronto", "state": "ON", "country": "canada"}))
    assert job.locations == ("Toronto, ON, Canada",)


@pytest.mark.parametrize("bad", [None, "x", {"id": None, "title": "T", "job_url": "https://x"}, {"id": "in-1", "title": " "}])
def test_rows_without_id_or_title_are_skipped(bad):
    assert parse_row(bad) is None


def test_unsafe_urls_are_dropped():
    job = parse_row(row(job_url="javascript:alert(1)", job_url_direct="ftp://x"))
    assert job.url is None and job.apply_url is None


@pytest.mark.parametrize(
    "value, expected",
    [
        ([JobType.FULL_TIME], "full_time"),
        ([JobType.FULL_TIME, JobType.CONTRACT], "contract"),  # contract-to-hire is excluded
        ([JobType.FULL_TIME, JobType.PART_TIME], "full_time"),
        ([JobType.PART_TIME], "part_time"),
        ([JobType.INTERNSHIP], "internship"),
        ([JobType.PER_DIEM], "temporary"),
        ([JobType.OTHER], "unknown"),
        (["fulltime"], "full_time"),
        (None, "unknown"),
    ],
)
def test_employment_type(value, expected):
    assert employment_type(value) == expected


class FakeScrape:
    def __init__(self, by_term):
        self.by_term = by_term
        self.calls = []

    def __call__(self, **kw):
        self.calls.append(kw)
        value = self.by_term.get(kw["search_term"], [])
        if isinstance(value, Exception):
            raise value
        return value


PHX = Place("Phoenix Metro", "Phoenix, AZ", remote=False, distance=50)
REMOTE = Place("Remote (US)", "United States", remote=True)


def test_collect_all_merges_the_same_job_across_searches_and_pauses_between():
    scrape = FakeScrape(
        {
            "software engineer": [row()],
            "python developer": [row(location={"city": "Tempe", "state": "AZ", "country": "usa"}, is_remote=True)],
        }
    )
    slept = []
    result = collect_all(
        scrape_fn=scrape,
        searches=[Search("software engineer", PHX), Search("python developer", REMOTE)],
        sleep=slept.append,
        pause=4.0,
    )
    assert result.complete and result.searches_run == 2
    assert len(result.jobs) == 1
    assert result.jobs[0].locations == ("Phoenix, AZ", "Tempe, AZ")
    assert result.jobs[0].remote is True
    assert slept == [4.0]  # between searches, not before the first


def test_search_arguments_ask_indeed_only():
    scrape = FakeScrape({})
    collect_all(scrape_fn=scrape, searches=[Search("data analyst", PHX), Search("data analyst", REMOTE)], sleep=lambda s: None)
    phx, remote = scrape.calls
    assert phx["site_name"] == ["indeed"] and remote["site_name"] == ["indeed"]
    assert (phx["location"], phx["distance"], phx["is_remote"]) == ("Phoenix, AZ", 50, False)
    assert (remote["location"], remote["is_remote"]) == ("United States", True)
    assert "distance" not in remote
    assert phx["hours_old"] == indeed.HOURS_OLD
    assert phx["country_indeed"] == "usa"


def test_the_first_failed_search_stops_indeed_and_keeps_what_it_found():
    scrape = FakeScrape({"data analyst": [row()], "software engineer": RuntimeError("blocked"), "web developer": [row(id="in-9")]})
    pauses = []
    result = collect_all(
        scrape_fn=scrape,
        searches=[Search("data analyst", PHX), Search("software engineer", PHX), Search("web developer", PHX)],
        sleep=pauses.append,
    )
    assert [c["search_term"] for c in scrape.calls] == ["data analyst", "software engineer"]  # no third search, no retry
    assert [j.external_id for j in result.jobs] == ["abc123"]
    assert result.searches_run == 2 and not result.complete
    assert len(result.errors) == 1
    assert "blocked" in result.errors[0] and "software engineer" in result.errors[0]
    assert "1 search not run" in result.errors[0]
    assert pauses == [indeed.PAUSE_SECONDS] == [4.0]


def test_jobspy_errors_in_attrs_are_errors():
    frame = pd.DataFrame([row()])
    frame.attrs = {"errors": {"indeed": "HTTP 403"}}
    result = collect_all(scrape_fn=lambda **kw: frame, searches=[Search("x", PHX)], sleep=lambda s: None)
    assert result.jobs == [] and "HTTP 403" in result.errors[0]


def test_a_real_dataframe_round_trips():
    frame = pd.DataFrame([row(), row(id="in-zzz", title="Data Analyst", min_amount=float("nan"))])
    frame.attrs = {"errors": {}, "warnings": {}}
    result = collect_all(scrape_fn=lambda **kw: frame, searches=[Search("x", PHX)], sleep=lambda s: None)
    assert {j.external_id for j in result.jobs} == {"abc123", "zzz"}
    analyst = next(j for j in result.jobs if j.external_id == "zzz")
    assert analyst.salary_min is None and analyst.salary_max == 120000.0


def test_default_searches_cover_every_family_and_both_places():
    from job_tracker.filters import role_family
    from job_tracker.models import ROLE_FAMILIES

    searches = indeed.default_searches()
    turns = [t for turn in indeed.TURNS for t in turn]
    assert set(indeed.SEARCH_TERMS) | {role_family(t) for t in turns} == {code for code, _ in ROLE_FAMILIES}
    assert {s.place.label for s in searches} == {"Phoenix Metro", "Remote (US)"}
    assert len(searches) == (29 + 10) * 2 == len({(s.term, s.place.label) for s in searches})
    # Each term, read as a job title, lands in the family it searches for.
    for family, terms in indeed.SEARCH_TERMS.items():
        for term in terms:
            assert role_family(term.title()) == family, term
    assert all(role_family(t) for t in turns)  # none searches for jobs the filters would drop
    assert len(set(turns)) == 30 and not set(turns) & set(indeed.TERMS)


def test_the_wider_terms_take_turns_by_the_calendar():
    days = [date(2026, 12, 28) + timedelta(days=n) for n in range(7)]
    assert [indeed.TURNS.index(indeed.turn_terms(d)) for d in days] == [0, 1, 2, 0, 1, 2, 0]
    assert indeed.turn_terms(date(2026, 12, 27)) == indeed.TURNS[2]  # before the first day too
    # The daily ones come first, every day, so a stop costs the wider ones first.
    for d in days:
        terms = [s.term for s in indeed.default_searches(d)][::2]
        assert terms == [*indeed.TERMS, *indeed.turn_terms(d)]
    # A day missed still leaves no gap: every group comes back within the 7 days a search covers.
    assert 2 * len(indeed.TURNS) * 24 <= indeed.HOURS_OLD


def test_the_vague_search_terms_are_narrower_but_their_jobs_still_pass():
    """Kumal, Dec 28, 2026: only what's searched changed. The filters still take the plain titles."""
    from job_tracker.filters import evaluate

    turns = [t for turn in indeed.TURNS for t in turn]
    assert {"technical business analyst", "data operations"} <= set(indeed.TURNS[0])
    assert not {"business analyst", "data entry"} & {*turns, *indeed.TERMS}
    assert [len(turn) for turn in indeed.TURNS] == [10, 10, 10]
    for title in ("Business Analyst", "Data Entry", "Data Entry Clerk", "Data Entry Specialist"):
        result = evaluate(title=title, employment_type="full_time", locations=["Phoenix, AZ"], remote=False, description="")
        assert result.excluded_reason is None, title


def test_only_the_wanted_place_is_searched_in_a_turn_too():
    day = date(2026, 12, 29)
    only = indeed.searches_for(phoenix=False, remote=True, day=day)
    assert [s.term for s in only] == [*indeed.TERMS, *indeed.turn_terms(day)]
    assert {s.place.label for s in only} == {"Remote (US)"}


def test_real_jobspy_is_never_called_in_tests():
    with pytest.raises(AssertionError, match="real JobSpy"):
        indeed._real_scrape(search_term="x")
