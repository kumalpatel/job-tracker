from collections import Counter

import pytest

from job_tracker.companies import DEFAULT_COMPANIES_PATH, CompaniesFileError, load_companies
from job_tracker.dedupe import company_key


def test_seed_list_is_valid():
    companies = load_companies(DEFAULT_COMPANIES_PATH)
    assert 130 <= len(companies) <= 250
    assert {c["ats"] for c in companies} == {"greenhouse", "lever", "ashby", "workable", "workday"}
    assert any("arizona" in c["tags"] for c in companies)
    assert any("remote-friendly" in c["tags"] for c in companies)


def test_no_company_is_listed_twice_not_even_on_another_job_system():
    companies = load_companies(DEFAULT_COMPANIES_PATH)
    assert [k for k, n in Counter(company_key(c["name"]) for c in companies).items() if n > 1] == []
    assert [k for k, n in Counter((c["ats"], c["slug"].lower()) for c in companies).items() if n > 1] == []


@pytest.mark.parametrize(
    "body, message",
    [
        ("companies: nope\n", "top-level 'companies:'"),
        ("[1, 2]\n", "top-level 'companies:'"),
        ("companies:\n  - { name: X, ats: taleo, slug: x }\n", "ats must be one of"),
        ("companies:\n  - { name: X, ats: lever }\n", "missing slug"),
        ("companies:\n  - { ats: lever, slug: x }\n", "missing name"),
        ("companies:\n  - { name: X, ats: lever, slug: x, tags: [phx] }\n", "unknown tags"),
        ("companies:\n  - { name: X, ats: lever, slug: x }\n  - { name: Y, ats: lever, slug: x }\n", "duplicate"),
        ("companies: [\n", "not valid YAML"),
    ],
)
def test_bad_files_are_rejected(tmp_path, body, message):
    path = tmp_path / "c.yaml"
    path.write_text(body)
    with pytest.raises(CompaniesFileError, match=message):
        load_companies(path)


def test_missing_file(tmp_path):
    with pytest.raises(CompaniesFileError, match="not found"):
        load_companies(tmp_path / "nope.yaml")
