import pytest

from job_tracker.collectors import workable
from job_tracker.models import CollectorError

from .conftest import FakeFetcher, load_fixture, with_links


def collect(payload, slug="huggingface", name=None):
    fetcher = FakeFetcher(with_links(payload, "url"))
    return workable.collect(slug, fetcher, company_name=name), fetcher


def test_requests_widget_with_details():
    _, fetcher = collect({"jobs": []})
    assert fetcher.urls == ["https://apply.workable.com/api/v1/widget/accounts/huggingface?details=true"]


def test_normalizes_saved_sample():
    jobs, _ = collect(load_fixture("workable_huggingface.json"))
    assert len(jobs) == 2
    eu, us = jobs

    assert eu.source == eu.ats == "workable"
    assert eu.external_id == "81B46579FE"
    assert eu.company == "Hugging Face"  # from the account when no name is given
    assert eu.title == "Open-Source Machine Learning Engineer - EMEA Remote"
    assert eu.locations == ("Paris, Île-de-France, France",)
    assert eu.remote is True
    assert eu.employment_type == "full_time"
    assert eu.posted_at == "2026-05-29T00:00:00+00:00"
    assert eu.url == "https://apply.workable.com/j/81B46579FE"
    assert eu.apply_url == "https://apply.workable.com/j/81B46579FE/apply"
    assert eu.salary_min is None
    assert eu.description.startswith("At Hugging Face")
    assert "<" not in eu.description

    assert us.locations == ("New York, New York, United States",)


def test_given_name_wins_over_account_name():
    jobs, _ = collect(load_fixture("workable_huggingface.json"), name="HF")
    assert {j.company for j in jobs} == {"HF"}


def test_hidden_locations_and_fallback():
    payload = {
        "name": "Acme",
        "jobs": [
            {
                "shortcode": "A1",
                "title": "Analyst",
                "employment_type": "Part-time",
                "telecommuting": False,
                "locations": [
                    {"city": "Tempe", "region": "Arizona", "country": "United States", "hidden": False},
                    {"city": "Secret", "region": "", "country": "Nowhere", "hidden": True},
                ],
            },
            {"shortcode": "B2", "title": "Dev", "city": "Tucson", "state": "Arizona", "country": "United States"},
        ],
    }
    a, b = collect(payload)[0]
    assert a.locations == ("Tempe, Arizona, United States",)
    assert a.remote is False and a.employment_type == "part_time"
    assert b.locations == ("Tucson, Arizona, United States",)
    assert b.company == "Acme"


@pytest.mark.parametrize("payload", [{}, [], {"name": "x", "jobs": None}])
def test_unexpected_shape_raises(payload):
    with pytest.raises(CollectorError):
        collect(payload)


def test_one_posting_listed_per_location_is_merged():
    # Seen live (RemoFirst): the same shortcode repeated once per country.
    payload = {
        "name": "Acme",
        "jobs": [
            {"shortcode": "S1", "title": "AP Specialist", "country": "Kenya", "telecommuting": False},
            {"shortcode": "S1", "title": "AP Specialist", "country": "Poland", "telecommuting": True},
            {"shortcode": "S2", "title": "Other", "country": "Kenya"},
        ],
    }
    jobs, _ = collect(payload)
    assert [j.external_id for j in jobs] == ["S1", "S2"]
    assert jobs[0].locations == ("Kenya", "Poland")
    assert jobs[0].remote is True
