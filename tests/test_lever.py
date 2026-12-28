import pytest

from job_tracker.collectors import lever
from job_tracker.models import CollectorError

from .conftest import FakeFetcher, load_fixture, with_links


def collect(payload, slug="mixed", name="Mixed Co"):
    fetcher = FakeFetcher(with_links(payload, "hostedUrl"))
    return lever.collect(slug, fetcher, company_name=name), fetcher


def test_requests_postings_json():
    _, fetcher = collect([])
    assert fetcher.urls == ["https://api.lever.co/v0/postings/mixed?mode=json"]


def test_normalizes_saved_sample():
    jobs, _ = collect(load_fixture("lever_mixed.json"))
    assert len(jobs) == 3
    salaried, remote, contract = jobs

    assert salaried.source == salaried.ats == "lever"
    assert salaried.external_id == "2d8805ac-9fa3-4e57-9e1f-da0f54ca95e2"
    assert salaried.company == "Mixed Co"
    assert salaried.title == "Senior Executive Assistant"
    assert salaried.locations == ("New York, NY",)
    assert salaried.remote is False
    assert salaried.employment_type == "full_time"
    assert (salaried.salary_min, salaried.salary_max) == (110000.0, 125000.0)
    assert (salaried.salary_currency, salaried.salary_period) == ("USD", "year")
    assert salaried.posted_at == "2026-11-19T21:43:07+00:00"  # createdAt epoch ms
    assert salaried.url == "https://jobs.lever.co/ro/2d8805ac-9fa3-4e57-9e1f-da0f54ca95e2"
    assert salaried.apply_url == salaried.url + "/apply"

    assert remote.remote is True  # workplaceType: remote
    assert remote.locations == ("Global Remote",)
    assert remote.salary_min is None and remote.salary_period is None

    assert contract.employment_type == "contract"
    assert (contract.salary_min, contract.salary_max) == (37.45, 52.52)
    assert (contract.salary_currency, contract.salary_period) == ("CAD", "hour")


def test_description_includes_lists_and_additional():
    jobs, _ = collect(load_fixture("lever_mixed.json"))
    text = jobs[1].description
    assert text.startswith("Metabase is the easiest way")
    assert "• " in text  # list items from `lists`
    assert "<" not in text


@pytest.mark.parametrize(
    "commitment, expected",
    [
        ("Full-time (remote)", "full_time"),
        ("Full-Time UK", "full_time"),
        ("Temp Full-time", "temporary"),
        ("Part-time", "part_time"),
        ("Intern", "internship"),
        (None, "unknown"),
    ],
)
def test_commitment_mapping(commitment, expected):
    (job,), _ = collect([{"id": "x", "text": "Dev", "categories": {"commitment": commitment}}])
    assert job.employment_type == expected


def test_minimal_posting_and_missing_fields():
    (job,), _ = collect([{"id": "x", "text": "Dev", "categories": None, "createdAt": "nope"}])
    assert job.locations == ()
    assert job.posted_at is None
    assert job.description == ""
    assert job.company == "Mixed Co"


def test_company_falls_back_to_slug():
    (job,), _ = collect([{"id": "x", "text": "Dev"}], slug="acme", name=None)
    assert job.company == "acme"


@pytest.mark.parametrize("payload", [{}, {"jobs": []}, None, "x"])
def test_unexpected_shape_raises(payload):
    with pytest.raises(CollectorError):
        collect(payload)


def test_unknown_interval_keeps_amount_but_no_period():
    # Seen live (Zoox): "bi-week-salary" on a $290k–322k range.
    raw = {"id": "x", "text": "Dev", "salaryRange": {"min": 290000, "max": 322000, "currency": "USD", "interval": "bi-week-salary"}}
    (job,), _ = collect([raw])
    assert (job.salary_min, job.salary_max, job.salary_period) == (290000.0, 322000.0, None)
