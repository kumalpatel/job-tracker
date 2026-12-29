"""Reading one job from a link or pasted text (job_tracker/posting.py). Fake network only."""

import json

import httpx
import pytest

from job_tracker import posting
from job_tracker.discovery import BoardRef, posting_ref
from job_tracker.fetch import PoliteFetcher, feed_fetcher
from job_tracker.posting import CantRead, parse_pay, pay_text, read_board, read_link, read_text
from research.pages import page_client, refusal
from tailor.jobinput import MIN_DESCRIPTION

from .conftest import load_fixture
from .workday_site import SECURITY_CHECK, Site, page_of
from .workday_site import posting as wd_row

LONG = "Build dashboards in Python and SQL for the operations team. " * 6
JOB_DATA = {
    "@context": "https://schema.org", "@type": "JobPosting", "title": "Data Analyst &amp; Reporting", "description": f"<p>{LONG}</p>",
    "hiringOrganization": {"@type": "Organization", "name": "Acme &amp; Sons"}, "employmentType": ["FULL_TIME"], "datePosted": "2026-12-20",
    "validThrough": "2027-02-01", "jobLocation": {"address": {"addressLocality": "Tempe", "addressRegion": "AZ", "addressCountry": "US"}},
    "baseSalary": {"currency": "USD", "value": {"minValue": "85,000", "maxValue": 105000, "unitText": "YEAR"}},
}  # fmt: skip


def page(*data, body=""):
    blocks = "".join(f'<script type="application/ld+json">{json.dumps(d)}</script>' for d in data)
    return httpx.Response(200, html=f"<html><head><title>Careers</title>{blocks}</head><body>{body}</body></html>")


class Net:
    """A pretend internet, shared by the board and page fetchers, that records what was asked."""

    def __init__(self, answers, robots="User-agent: *\nAllow: /\n", public=lambda host: True):
        self.answers, self.robots, self.asked, self.public = answers, robots, [], public

    def __call__(self, request):
        url = str(request.url)
        self.asked.append(url)
        if request.url.path == "/robots.txt":
            return self.robots if isinstance(self.robots, httpx.Response) else httpx.Response(200, text=self.robots)
        answer = self.answers.get(url) or self.answers.get(url.split("?")[0]) or httpx.Response(404, json={})
        if isinstance(answer, Exception):
            raise answer
        return answer

    def boards(self):
        return feed_fetcher(client=httpx.Client(transport=httpx.MockTransport(self)), max_retries=0, min_interval=0.0, sleep=lambda s: None)

    def pages(self, may_ask):
        client = page_client(httpx.MockTransport(self))
        return PoliteFetcher(client, max_retries=0, may_ask=may_ask, block_reason=refusal, min_interval=0.0, sleep=lambda s: None)

    def read(self, link, monkeypatch=None, **kw):
        return read_link(link, board_fetcher=self.boards, page_fetcher=self.pages, **kw)


@pytest.fixture(autouse=True)
def everyone_is_public(monkeypatch):
    monkeypatch.setattr(posting.read_page, "__kwdefaults__", {"public": lambda host: not host.startswith("192.168.")})


def why(call):
    with pytest.raises(CantRead) as caught:
        call()
    return caught.value.why


# ---------------- Job systems ----------------


def test_greenhouse_reads_only_that_job():
    raw = load_fixture("greenhouse_airtable.json")["jobs"][0]
    url = f"https://boards-api.greenhouse.io/v1/boards/airtable/jobs/{raw['id']}"
    net = Net({url: httpx.Response(200, json=raw)})
    got = net.read(f"boards.greenhouse.io/airtable/jobs/{raw['id']}?gh_src=abc")
    assert (got.how, got.board, got.job.external_id, got.job.title) == ("greenhouse", "airtable", str(raw["id"]), raw["title"].strip())
    assert [u for u in net.asked if "robots" not in u] == [f"{url}?content=true&pay_transparency=true"]


def test_lever_ashby_and_workable():
    lever = load_fixture("lever_mixed.json")[0]
    ashby = {**load_fixture("ashby_mixed.json")["jobs"][0], "isListed": False}  # sent as a link, though not on the board's page
    workable = load_fixture("workable_huggingface.json")
    code = workable["jobs"][0]["shortcode"]
    net = Net({
        f"https://api.lever.co/v0/postings/acme-labs/{lever['id']}": httpx.Response(200, json=lever),
        "https://api.ashbyhq.com/posting-api/job-board/acme": httpx.Response(200, json={"jobs": [ashby]}),
        f"https://apply.workable.com/j/{code}": httpx.Response(301, headers={"Location": f"/huggingface/j/{code}/"}),
        "https://apply.workable.com/api/v1/widget/accounts/huggingface": httpx.Response(200, json=workable),
    })  # fmt: skip
    got = net.read(f"https://jobs.lever.co/acme-labs/{lever['id']}/apply")
    assert (got.how, got.job.company, got.guessed) == ("lever", "Acme Labs", ("company",))
    assert net.read(f"https://jobs.ashbyhq.com/acme/{ashby['id'].upper()}").job.external_id == ashby["id"]
    assert net.read(f"https://apply.workable.com/j/{code}").board == "huggingface"


@pytest.mark.parametrize(
    "link, answer, expected",
    [
        ("https://jobs.lever.co/acme/1", httpx.Response(404, json={"ok": False}), "gone"),
        ("https://jobs.lever.co/acme/1", httpx.Response(403, text="no"), "refused"),
        ("https://jobs.lever.co/acme/1", httpx.Response(500, text="oops"), "no_answer"),
        ("https://jobs.lever.co/acme/1", httpx.ConnectTimeout("slow"), "no_answer"),
        ("https://jobs.lever.co/acme/1", httpx.Response(200, text="<html>"), "no_answer"),
    ],
)
def test_a_job_system_that_says_no(link, answer, expected):
    assert why(lambda: Net({"https://api.lever.co/v0/postings/acme/1": answer}).read(link)) == expected


def test_a_whole_board_isnt_a_job():
    assert why(lambda: Net({}).read("https://jobs.lever.co/acme")) == "whole_board"


def workday(site, link="https://acme.wd5.myworkdayjobs.com/en-US/External/job/Phoenix-AZ/Job-7_R-7/apply", **kw):
    def make():
        fetcher = site.fetcher()
        fetcher.max_retries = 0
        return fetcher

    return read_link(link, board_fetcher=make, **kw)


def test_workday_finds_the_job_by_its_number():
    detail = page_of({"title": "Data Analyst"}) | {"hiringOrganization": {"name": "Acme Inc."}}
    site = Site(rows=[wd_row(7)], details={"/job/Phoenix-AZ/Job-7_R-7": detail})
    got = workday(site)
    assert (got.job.external_id, got.job.company, got.checkable) == ("acme/R-7", "Acme Inc.", True)
    assert site.searches[0]["searchText"] == "R-7"


def closed_403(request):
    """What a closed Workday posting really answers (seen Dec 28, 2026): a plain 403, like a block."""
    return httpx.Response(403, json={"errorCode": "HTTP_403"}) if "/job/" in request.url.path and "/wday/" in request.url.path else None


def test_a_closed_workday_job_is_gone_not_blocked():
    assert why(lambda: workday(Site(rows=[], override=closed_403))) == "gone"


def test_a_workday_block_is_a_block():
    check = lambda r: httpx.Response(403, html=SECURITY_CHECK) if r.method == "POST" else None  # noqa: E731
    assert why(lambda: workday(Site(override=check))) == "refused"
    page_check = lambda r: httpx.Response(200, html=SECURITY_CHECK) if "/wday/" in r.url.path and r.method == "GET" else None  # noqa: E731
    assert why(lambda: workday(Site(rows=[], override=page_check))) == "refused"


def test_checking_a_closed_workday_job_never_opens_it():
    site = Site(rows=[])
    assert why(lambda: read_board(BoardRef("workday", "acme.wd5/External", "acme/R-7"), None, site.fetcher(), look_closer=False)) == "gone"
    assert not site.opened


def test_workday_follows_robots():
    site = Site(robots="User-agent: *\nDisallow: /\n")
    assert why(lambda: workday(site)) == "refused"
    assert [r.url.path for r in site.requests] == ["/robots.txt"]


# ---------------- Other sites ----------------

LINK = "https://careers.acme.com/jobs/data-analyst"


def test_a_page_with_job_data():
    net = Net({LINK: page({"@graph": [{"@type": "WebSite"}, JOB_DATA]})})
    got = net.read(f"{LINK}?utm_source=text")
    j = got.job
    assert (j.title, j.company, j.locations, j.employment_type) == ("Data Analyst & Reporting", "Acme & Sons", ("Tempe, AZ",), "full_time")
    assert (j.salary_min, j.salary_max, j.salary_period, got.ends_at[:10]) == (85000, 105000, "year", "2027-02-01")
    assert (j.source, j.external_id, got.how) == ("added", LINK, "page") and j.description.startswith("Build dashboards")


def test_remote_and_escaped_and_hourly():
    data = JOB_DATA | {"jobLocationType": "TELECOMMUTE", "jobLocation": [], "description": f"&lt;p&gt;{LONG}&lt;/p&gt;",
                       "baseSalary": {"currency": "USD", "value": {"value": 40, "unitText": "HOUR"}}}  # fmt: skip
    j = Net({LINK: page(data)}).read(LINK).job
    assert j.remote and "<" not in j.description and (j.salary_min, j.salary_period) == (40, "hour")


@pytest.mark.parametrize(
    "answer, robots, expected",
    [
        (page(body="<p>Loading…</p>"), "", "no_data"),
        (page(body="<form><input type=password></form>"), "", "no_data"),
        (page(JOB_DATA, JOB_DATA | {"title": "Another Job"}), "", "no_data"),  # a list, not a job
        (page({"@type": "JobPosting"}), "", "no_data"),
        (httpx.Response(200, html='<script type="application/ld+json">{oops</script>'), "", "no_data"),
        (httpx.Response(403, html="no"), "", "refused"),
        (httpx.Response(429, html="slow down"), "", "refused"),
        (httpx.Response(200, html="<title>Just a moment...</title>"), "", "refused"),
        (httpx.Response(404, html="gone"), "", "gone"),
        (httpx.Response(503, html="down"), "", "no_answer"),
        (httpx.ReadTimeout("slow"), "", "no_answer"),
        (page(JOB_DATA), "User-agent: *\nDisallow: /jobs/", "refused"),
        (page(JOB_DATA), httpx.Response(406, text="odd"), "refused"),
    ],
)
def test_a_page_that_cant_be_read(answer, robots, expected):
    net = Net({LINK: answer}, robots=robots)
    assert why(lambda: net.read(LINK)) == expected
    assert net.asked.count(LINK) <= 1  # never asked again


@pytest.mark.parametrize("link, expected", [
    ("https://www.linkedin.com/jobs/view/123", "linkedin"), ("https://lnkd.in/abc", "linkedin"), ("uk.linkedin.com/jobs/1", "linkedin"),
    ("https://www.indeed.com/viewjob?jk=0123456789abcdef", "indeed"), ("https://uk.indeed.com/viewjob?jk=1", "indeed"),
    ("hello there", "not_a_link"), ("", "not_a_link"), ("javascript:alert(1)", "not_a_link"), ("file:///etc/passwd", "not_a_link"),
    ("https://user:pw@acme.com/x", "not_a_link"), ("http://localhost/x", "not_a_link"),
])  # fmt: skip
def test_never_opened(link, expected):
    net = Net({})
    assert why(lambda: net.read(link)) == expected
    assert net.asked == []


@pytest.mark.parametrize("target, expected", [
    ("https://www.linkedin.com/jobs/view/1", "linkedin"), ("https://www.indeed.com/viewjob?jk=1", "indeed"),
    ("https://192.168.1.1/admin", "no_answer"), ("http://careers.acme.com/other", "no_answer"),
])  # fmt: skip
def test_a_redirect_never_leads_there(target, expected):
    net = Net({LINK: httpx.Response(302, headers={"Location": target})})
    assert why(lambda: net.read(LINK)) == expected
    assert target not in net.asked


def test_a_redirect_to_a_job_system_uses_its_data():
    raw = load_fixture("greenhouse_airtable.json")["jobs"][0]
    net = Net({
        "https://bit.ly/x": httpx.Response(301, headers={"Location": f"https://boards.greenhouse.io/airtable/jobs/{raw['id']}"}),
        f"https://boards-api.greenhouse.io/v1/boards/airtable/jobs/{raw['id']}": httpx.Response(200, json=raw),
    })  # fmt: skip
    assert net.read("https://bit.ly/x").how == "greenhouse"
    assert not any(u.startswith("https://boards.greenhouse.io") for u in net.asked)


def test_a_company_page_with_greenhouse_inside():
    raw = load_fixture("greenhouse_airtable.json")["jobs"][0]
    api = {f"https://boards-api.greenhouse.io/v1/boards/airtable/jobs/{raw['id']}": httpx.Response(200, json=raw)}
    link = f"https://airtable.com/careers?gh_jid={raw['id']}"
    known = Net(api)
    assert known.read(link, board_of_site=lambda host: "airtable").how == "greenhouse"
    assert not any("//airtable.com" in u for u in known.asked)  # the board is known, so the page isn't needed
    embed = page(body='<script src="https://boards.greenhouse.io/embed/job_board/js?for=airtable"></script>')
    assert Net(api | {link: embed}).read(link).board == "airtable"


def test_links_that_name_a_posting():
    assert posting_ref("https://acme.com/jobs?gh_jid=123") == ("greenhouse", "123")
    assert posting_ref("https://www.indeed.com/viewjob?jk=0123456789ABCDEF&from=x") == ("indeed", "0123456789abcdef")
    assert posting_ref("https://apply.workable.com/j/AB12") == ("workable", "AB12")
    assert posting_ref("https://acme.com/jobs/1") is None and posting_ref(None) is None


# ---------------- Pay and pasted text ----------------


@pytest.mark.parametrize("text, expected", [
    ("$85k–$105k", (85000, 105000, "USD", "year")), ("85-105k", (85000, 105000, "USD", "year")),
    ("$85,000 - $105,000 per year", (85000, 105000, "USD", "year")), ("$40/hour", (40, 40, "USD", "hour")),
    ("$40.50 to $52 an hour", (40.5, 52, "USD", "hour")), ("£50k", (50000, 50000, "GBP", "year")),
    ("lots", None), ("$105k-$85k", None), ("", None),
])  # fmt: skip
def test_pay(text, expected):
    assert parse_pay(text) == expected
    if expected:
        assert parse_pay(pay_text(*expected)) == expected  # what the box shows reads back the same


LINKEDIN = f"""Acme Robotics
Data Analyst
Tempe, AZ · 2 weeks ago · Over 100 applicants
$85,000/yr - $105,000/yr
Full-time

About the job
{LONG}
Acme Robotics builds warehouse robots. We match 401(k) up to $5,000."""


def test_linkedin_text():
    got = read_text(LINKEDIN, "https://www.linkedin.com/jobs/view/123?trk=x&utm_source=y")
    j = got.job
    assert (j.title, j.company, j.locations, j.employment_type) == ("Data Analyst", "Acme Robotics", ("Tempe, AZ",), "full_time")
    assert (j.salary_min, j.salary_max) == (85000, 105000)
    assert (got.how, got.checkable, j.url) == ("text", False, "https://www.linkedin.com/jobs/view/123")


def test_labels_and_indeed_text():
    j = read_text(f"Job Title: QA Engineer II\nCompany: Beta Health\nLocation: Phoenix, AZ or Remote\n{LONG}").job
    assert (j.title, j.company, j.locations, j.remote, j.url) == ("QA Engineer II", "Beta Health", ("Phoenix, AZ", "Remote"), True, None)
    j = read_text(f"Software Developer\nGamma LLC\nChandler, AZ 85224\n$40 - $52 an hour - Full-time\n{LONG}\nAbout Gamma LLC:\nWe build.").job
    assert (j.title, j.company, j.locations, j.salary_period) == ("Software Developer", "Gamma LLC", ("Chandler, AZ",), "hour")


def test_what_text_doesnt_say_stays_empty():
    j = read_text(f"Hey, thought of you for this one.\n{LONG}\nPay was $90,000 to $100,000 or $120,000 to $130,000.").job
    assert (j.title, j.company, j.locations, j.salary_min) == ("", "", (), None)


def test_short_text():
    assert why(lambda: read_text("Data Analyst at Acme")) == "too_short"
    assert posting.MIN_TEXT == MIN_DESCRIPTION


def test_a_lookalike_dot_or_letter_is_still_linkedin():
    for link in ("https://www.linkedin。com/jobs/view/1", "https://www.ｌinkedin.com/jobs/view/1", "https://www.linkedin．com/jobs/view/1"):
        assert posting.never_opened(posting.tidy_link(link)) == "linkedin"
    assert posting.tidy_link("https://bücher.example:443/j/1") == "https://xn--bcher-kva.example:443/j/1"


def test_odd_numbers_and_dates_in_a_pages_job_data():
    base = {"@type": "JobPosting", "title": "Analyst", "hiringOrganization": {"name": "Acme"}, "description": "x"}
    for pay in (float("nan"), float("inf"), "1e400", 1e400):
        got = posting._from_job_data({**base, "baseSalary": {"value": {"minValue": pay, "maxValue": pay}}}, "https://acme.com/1")
        assert (got.job.salary_min, got.job.salary_max) == (None, None)
    got = posting._from_job_data({**base, "datePosted": "0001-01-01T00:00+14:00", "validThrough": "9999-12-31T23:59-14:00"}, "https://acme.com/1")
    assert (got.job.posted_at, got.ends_at) == (None, None)


def pasted(top, more=""):
    return read_text(f"{top}\n\n{LONG}\n{more}").job


@pytest.mark.parametrize("heading", ["About Us", "About Us:", "About The Role", "About You", "About Our Team", "About Benefits", "About Compensation", "ABOUT US"])
def test_a_heading_is_not_a_company(heading):
    assert pasted(f"Data Analyst\nNorthwind\nTempe, AZ\n\n{heading}", "Join us. The Role is based here. Our Team. Benefits. Compensation. You.").company == ""


def test_a_hyphenated_word_is_not_a_label():
    j = pasted("Employer-sponsored health insurance\nCompany-paid holidays and 401(k)\nRole-based access control experience\nPosition-specific training\nLocation-based pay")
    assert (j.title, j.company, j.locations) == ("", "", ())
    j = pasted("Title - Data Analyst\nCompany – Northwind")
    assert (j.title, j.company) == ("Data Analyst", "Northwind")


@pytest.mark.parametrize(
    ("line", "places"),
    [
        ("Location: Not remote", ()), ("BS, MS preferred", ()), ("Java, JS", ()), ("Tools: Excel, BI", ()), ("Senior Director, HR", ()),
        ("Coeur d'Alene, ID", ("Coeur d'Alene, ID",)), ("Location: Tempe, AZ (not remote)", ("Tempe, AZ",)), ("St. Louis, MO", ("St. Louis, MO",)),
        ("Location: Remote", ("Remote",)), ("Austin, TX (Remote)", ("Austin, TX", "Remote")),
    ],
)  # fmt: skip
def test_places_in_text(line, places):
    j = pasted(line)
    assert (j.locations, j.remote) == (places, "Remote" in places)


def test_titles_in_text():
    assert pasted("📌 Title: Data Analyst\n**Company:** Northwind").title == "Data Analyst"
    assert pasted("**Job Title:** Data Analyst\n**Company:** Northwind").company == "Northwind"
    assert pasted("Data Analyst- job post\nNorthwind").title == "Data Analyst"
    assert pasted("Position: Full-time").title == ""
    assert pasted("Subject: Fwd: Data Analyst role\nFrom: Sam").title == ""
    two = pasted("Title: Data Analyst\nCompany: Northwind", "Title: Welder\nCompany: Contoso")
    assert (two.title, two.company) == ("", "")


def test_a_worked_out_company_is_worth_a_look():
    assert read_text(LINKEDIN).guessed == ("company",)
    assert read_text(f"Title: Data Analyst\nCompany: Northwind\n{LONG}").guessed == ()


def test_pay_written_the_european_way_is_left_out():
    assert pasted("€50.000 - €60.000 per year").salary_min is None
    assert parse_pay("€50.000") is None


def test_a_link_with_words_around_it():
    for typed in ("Check this out: https://jobs.lever.co/acme/1.", "<https://jobs.lever.co/acme/1>", "https://jobs.lever.co/acme/1 (this one)"):
        assert posting.tidy_link(typed) == "https://jobs.lever.co/acme/1"
    assert why(lambda: posting.tidy_link("https://a.example/1 https://a.example/2")) == "not_a_link"


def test_job_data_named_by_its_full_address():
    assert list(posting._walk({"@type": "http://schema.org/JobPosting", "title": "Analyst"}))
