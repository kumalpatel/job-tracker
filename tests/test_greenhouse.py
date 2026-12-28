import pytest

from job_tracker.collectors import greenhouse
from job_tracker.models import CollectorError

from .conftest import FakeFetcher, load_fixture, with_links


def collect(payload, slug="airtable", name="Airtable"):
    fetcher = FakeFetcher(with_links(payload, "absolute_url"))
    return greenhouse.collect(slug, fetcher, company_name=name), fetcher


def test_requests_board_with_content_and_pay():
    _, fetcher = collect(load_fixture("greenhouse_airtable.json"))
    assert fetcher.urls == [
        "https://boards-api.greenhouse.io/v1/boards/airtable/jobs?content=true&pay_transparency=true"
    ]


def test_normalizes_saved_sample():
    jobs, _ = collect(load_fixture("greenhouse_airtable.json"))
    assert len(jobs) == 2
    remote, onsite = jobs

    assert remote.source == remote.ats == "greenhouse"
    assert remote.external_id == "8403107002"
    assert remote.company == "Airtable"
    assert remote.title == "Account Executive, Corporate"
    assert remote.locations == ("Remote - US",)
    assert remote.remote is True
    assert remote.employment_type == "unknown"  # the board API doesn't say
    assert remote.posted_at == "2026-03-03T16:25:37+00:00"  # first_published, converted to UTC
    assert remote.url == remote.apply_url == "https://job-boards.greenhouse.io/airtable/jobs/8403107002"
    assert remote.role_family is None

    # Two tiers: SF/NYC 231.2k–282.2k and "all other work locations (including remote)" 209k–255.4k.
    # The remote tier wins; cents → dollars.
    assert (remote.salary_min, remote.salary_max) == (209000.0, 255400.0)
    assert (remote.salary_currency, remote.salary_period) == ("USD", "year")

    assert onsite.remote is False
    assert onsite.locations == ("Austin, TX",)
    assert onsite.salary_min is onsite.salary_max is onsite.salary_currency is None


def test_description_is_plain_text():
    jobs, _ = collect(load_fixture("greenhouse_airtable.json"))
    text = jobs[0].description
    assert text.startswith("Airtable helps organizations")
    assert "<" not in text and "&lt;" not in text and "&amp;" not in text
    assert "\n\n" in text  # paragraphs kept apart


def test_company_name_falls_back_to_board_then_slug():
    payload = {"jobs": [{"id": 1, "title": "Engineer", "company_name": "Acme Inc"}]}
    jobs, _ = collect(payload, name=None)
    assert jobs[0].company == "Acme Inc"
    jobs, _ = collect({"jobs": [{"id": 1, "title": "Engineer"}]}, slug="acme", name=None)
    assert jobs[0].company == "acme"


def test_multi_location_split_and_hourly_pay():
    payload = {
        "jobs": [
            {
                "id": 7,
                "title": "Support Engineer",
                "location": {"name": "Phoenix, AZ; Remote - US | Phoenix, AZ"},
                "pay_input_ranges": [{"min_cents": 2500, "max_cents": 3500, "currency_type": "USD"}],
            }
        ]
    }
    (job,), _ = collect(payload)
    assert job.locations == ("Phoenix, AZ", "Remote - US")
    assert job.remote is True
    assert (job.salary_min, job.salary_max, job.salary_period) == (25.0, 35.0, "hour")


def test_skips_jobs_without_id_title_or_a_safe_url():
    payload = {
        "jobs": [
            {"title": "No id"},
            {"id": 2},
            "not a dict",
            {"id": 3, "title": "Unsafe", "absolute_url": "javascript:alert(1)"},
            {"id": 4, "title": "Ok"},
        ]
    }
    jobs, _ = collect(payload)
    assert [j.external_id for j in jobs] == ["4"]
    assert len(jobs.skipped) == 4


def test_empty_board():
    jobs, _ = collect({"jobs": [], "meta": {"total": 0}})
    assert jobs == []


@pytest.mark.parametrize("payload", [{}, {"jobs": None}, [], "oops"])
def test_unexpected_shape_raises(payload):
    with pytest.raises(CollectorError):
        collect(payload)


def test_slug_is_url_encoded():
    _, fetcher = collect({"jobs": []}, slug="a/b?c")
    assert fetcher.urls[0].startswith("https://boards-api.greenhouse.io/v1/boards/a%2Fb%3Fc/jobs?")


def pay(ranges):
    (job,), _ = collect({"jobs": [{"id": 1, "title": "Dev", "pay_input_ranges": ranges}]})
    return job.salary_min, job.salary_max, job.salary_currency, job.salary_period


def r(lo, hi, cur="USD", title=""):
    return {"min_cents": lo * 100, "max_cents": hi * 100, "currency_type": cur, "title": title}


def test_pay_without_a_remote_tier_spans_all_tiers_of_the_first_currency():
    assert pay([r(100_000, 120_000, title="Tier 1"), r(90_000, 130_000, title="Tier 2"), r(1, 2, "CAD")]) == (
        90_000.0,
        130_000.0,
        "USD",
        "year",
    )


def test_pay_range_without_currency_is_skipped():
    assert pay([{"min_cents": 5, "max_cents": 9}, r(80_000, 90_000)]) == (80_000.0, 90_000.0, "USD", "year")


@pytest.mark.parametrize(
    "lo, hi, expected",
    [
        (1, 1, (None, None, None, None)),  # placeholder seen live (Zscaler)
        (170, 255, (170.0, 255.0, "USD", None)),  # ambiguous: probably thousands; don't guess
        (6_000, 8_000, (6_000.0, 8_000.0, "USD", None)),  # maybe monthly; don't guess
    ],
)
def test_pay_period_is_only_set_when_clear(lo, hi, expected):
    assert pay([r(lo, hi)]) == expected


def test_titles_are_whitespace_collapsed():
    (job,), _ = collect({"jobs": [{"id": 1, "title": "  Tech Lead  Manager\tML "}]})
    assert job.title == "Tech Lead Manager ML"
