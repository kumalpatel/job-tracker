import pytest

from job_tracker.discovery import BoardRef, boards_in, parse_board_url
from job_tracker.models import NormalizedJob


@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://boards.greenhouse.io/acme/jobs/4455?gh_src=indeed", BoardRef("greenhouse", "acme", "4455")),
        ("https://job-boards.greenhouse.io/acme/jobs/4455", BoardRef("greenhouse", "acme", "4455")),
        ("https://boards.greenhouse.io/acme", BoardRef("greenhouse", "acme", None)),
        ("https://boards.greenhouse.io/embed/job_app?for=acme&token=4455", BoardRef("greenhouse", "acme", "4455")),
        ("https://boards.greenhouse.io/embed/job_app?for=acme", BoardRef("greenhouse", "acme", None)),
        ("https://jobs.lever.co/acme/0051c5e2-3ce3/apply?lever-source=Indeed", BoardRef("lever", "acme", "0051c5e2-3ce3")),
        ("https://jobs.ashbyhq.com/Acme/00207abc-49b7/application", BoardRef("ashby", "Acme", "00207abc-49b7")),
        ("https://apply.workable.com/acme/j/02B80AADBA/", BoardRef("workable", "acme", "02B80AADBA")),
        ("https://apply.workable.com/acme/", BoardRef("workable", "acme", None)),
        ("https://jobs.ashbyhq.com/PAR%20Technology/5019?utm_source=x", BoardRef("ashby", "PAR Technology", "5019")),
    ],
)
def test_recognised_board_links(url, expected):
    assert parse_board_url(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        None,
        "",
        "not a url",
        "https://www.indeed.com/viewjob?jk=1",
        "https://careers.acme.com/jobs/1?gh_jid=4455",  # a company site embedding Greenhouse: no slug
        "https://boards.eu.greenhouse.io/acme/jobs/1",  # EU boards use another API
        "https://jobs.eu.lever.co/acme/1",
        "https://apply.workable.com/j/02B80AADBA",  # short link: no company slug
        "https://boards.greenhouse.io/embed/job_app",  # embed without for=
        "javascript:alert(1)",
        "https://jobs.lever.co/../../etc",
        "https://jobs.lever.co/%2E%2E/x",
        "https://jobs.lever.co/a%2Fb/x",
        "https://evil.example/boards.greenhouse.io/acme/jobs/1",
    ],
)
def test_other_links_are_ignored(url):
    assert parse_board_url(url) is None


def test_greenhouse_non_numeric_job_id_is_not_trusted():
    assert parse_board_url("https://boards.greenhouse.io/acme/jobs/abc") == BoardRef("greenhouse", "acme", None)


def test_boards_in_lists_each_board_once_case_insensitively():
    def j(n, url, company="Acme"):
        return NormalizedJob(source="indeed", ats=None, external_id=str(n), company=company, title="T", apply_url=url)

    jobs = [
        j(1, "https://jobs.lever.co/Acme/1"),
        j(2, "https://jobs.lever.co/acme/2", company="Acme Inc"),
        j(3, "https://boards.greenhouse.io/other/jobs/9", company="Other"),
        j(4, "https://www.indeed.com/viewjob?jk=1"),
        j(5, None),
    ]
    assert boards_in(jobs) == {("lever", "Acme"): "Acme", ("greenhouse", "other"): "Other"}


@pytest.mark.parametrize(
    "url, short",
    [
        ("https://grnh.se/z9dcyaq2teu", True),
        ("http://GRNH.SE/abc/", True),
        ("https://www.grnh.se/abc", True),
        ("https://grnh.se/", False),
        ("https://grnh.se/a/b", False),
        ("https://boards.greenhouse.io/acme/jobs/1", False),
        ("ftp://grnh.se/abc", False),
        (None, False),
        ("", False),
    ],
)
def test_is_short_link(url, short):
    from job_tracker.discovery import is_short_link

    assert is_short_link(url) is short
