import pytest

from job_tracker.collectors import ashby
from job_tracker.models import CollectorError

from .conftest import FakeFetcher, load_fixture, with_links


def collect(payload, slug="mixed", name="Mixed Co"):
    fetcher = FakeFetcher(with_links(payload, "jobUrl"))
    return ashby.collect(slug, fetcher, company_name=name), fetcher


def test_requests_board_with_compensation():
    _, fetcher = collect({"jobs": []})
    assert fetcher.urls == ["https://api.ashbyhq.com/posting-api/job-board/mixed?includeCompensation=true"]


def test_normalizes_saved_sample():
    jobs, _ = collect(load_fixture("ashby_mixed.json"))
    assert len(jobs) == 2
    paid, remote = jobs

    assert paid.source == paid.ats == "ashby"
    assert paid.external_id == "a6f959cb-1076-40d5-bfd1-7293cc77826b"
    assert paid.title == "Paid Growth Lead, International"
    assert paid.locations == ("London, UK",)
    assert paid.remote is False
    assert paid.employment_type == "full_time"
    assert (paid.salary_min, paid.salary_max, paid.salary_currency, paid.salary_period) == (
        92000.0,
        126000.0,
        "GBP",
        "year",
    )
    assert paid.posted_at == "2026-12-19T06:47:34+00:00"
    assert paid.url == "https://jobs.ashbyhq.com/ramp/a6f959cb-1076-40d5-bfd1-7293cc77826b"
    assert paid.apply_url == paid.url + "/application"
    assert paid.description.startswith("ABOUT RAMP")

    assert remote.remote is True
    assert remote.salary_min is None and remote.salary_currency is None


def test_secondary_locations_unlisted_and_types():
    payload = {
        "jobs": [
            {
                "id": "a",
                "title": "Data Engineer",
                "location": "Phoenix, AZ",
                "secondaryLocations": [{"location": "Remote (US)"}, {"location": "Phoenix, AZ"}],
                "employmentType": "Contract",
                "descriptionHtml": "<p>Hello <b>there</b></p><ul><li>SQL</li><li>Python</li></ul>",
                "compensation": {
                    "summaryComponents": [
                        {"compensationType": "EquityCashValue", "minValue": None, "maxValue": None},
                        {"compensationType": "Salary", "interval": "1 HOUR", "currencyCode": "USD", "minValue": 40, "maxValue": 55},
                    ]
                },
            },
            {"id": "b", "title": "Hidden", "isListed": False},
        ]
    }
    (job,), _ = collect(payload)
    assert job.locations == ("Phoenix, AZ", "Remote (US)")
    assert job.remote is True  # "Remote" in a location
    assert job.employment_type == "contract"
    assert (job.salary_min, job.salary_max, job.salary_period) == (40.0, 55.0, "hour")
    assert job.description == "Hello there\n\n• SQL\n\n• Python"


@pytest.mark.parametrize("payload", [{}, [], {"jobs": "x"}])
def test_unexpected_shape_raises(payload):
    with pytest.raises(CollectorError):
        collect(payload)


@pytest.mark.parametrize(
    "workplace, is_remote, locations, expected",
    [
        ("Hybrid", True, "San Francisco", False),  # Ashby sets isRemote on Hybrid jobs; seen live
        ("OnSite", False, "London, UK", False),
        ("Remote", True, "United States", True),
        (None, True, "Anywhere", True),  # no workplaceType: fall back to isRemote
        (None, None, "Remote - US", True),  # ...or the location text
        (None, None, "Austin, TX", False),
    ],
)
def test_remote_follows_workplace_type(workplace, is_remote, locations, expected):
    raw = {"id": "a", "title": "Dev", "location": locations, "isRemote": is_remote, "workplaceType": workplace}
    (job,), _ = collect({"jobs": [raw]})
    assert job.remote is expected


def test_saved_sample_hybrid_jobs_are_not_remote():
    jobs, _ = collect(load_fixture("ashby_mixed.json"))
    assert {j.external_id: j.remote for j in jobs}["a6f959cb-1076-40d5-bfd1-7293cc77826b"] is False
