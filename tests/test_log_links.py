"""The link of a job Kumal added is never in a log, --verbose or not: only its site's name. Fake network."""

import json
import logging

import httpx
import pytest

import run_feed
from job_tracker import add_job, added, db, fetch, posting
from job_tracker.collectors import workday
from job_tracker.fetch import FetchError, PoliteFetcher, RobotsDisallowed, feed_fetcher, sites_only
from research.pages import page_client, refusal

from .conftest import FIXTURES, FakeEmbedder, FakeFetcher
from .workday_site import Site
from .workday_site import posting as wd_row

SECRET = "SECRET-7781"
LONG = "Build dashboards in Python and SQL for the operations team. " * 6
PAGE = f"https://careers.acme.com/jobs/driver's-{SECRET}?ref=o'{SECRET}"
BOARD = f"https://jobs.lever.co/{SECRET}/{SECRET}"
JOB_DATA = {"@type": "JobPosting", "title": "Data Analyst", "description": LONG, "hiringOrganization": {"name": "Acme"}, "jobLocation": {"address": {"addressLocality": "Tempe", "addressRegion": "AZ"}}}


@pytest.fixture(autouse=True)
def as_verbose():
    """An earlier test may have run a command that turns httpx's lines off, as one without --verbose does."""
    logger = logging.getLogger("httpx")
    before = logger.level
    logger.setLevel(logging.NOTSET)
    yield
    logger.setLevel(before)


@pytest.fixture
def path(tmp_path):
    (tmp_path / "resume.md").write_text((FIXTURES / "resume.md").read_text())
    return tmp_path / "jobs.db"


@pytest.fixture
def web(monkeypatch):
    """A pretend web for both of the app's ways in; `answers[host]` answers it, robots.txt aside."""
    answers = {}

    def handle(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=answers.get("robots", "User-agent: *\nAllow: /\n"))
        answer = answers[request.url.host]
        if isinstance(answer, Exception):
            raise answer
        return answer

    fast = {"min_interval": 0.0, "sleep": lambda s: None}
    monkeypatch.setattr(added, "one_try_fetcher", lambda: feed_fetcher(client=httpx.Client(transport=httpx.MockTransport(handle)), max_retries=1, **fast))
    monkeypatch.setattr(posting, "_page_fetcher", lambda may_ask: PoliteFetcher(page_client(httpx.MockTransport(handle)), max_retries=1, may_ask=may_ask, block_reason=refusal, **fast))
    monkeypatch.setattr(posting.read_page, "__kwdefaults__", {"public": lambda host: True})
    return answers


def add(path, link, how):
    conn = db.connect(path)
    ats = "lever" if how == "lever" else None
    job = posting.NormalizedJob(source=ats or "added", ats=ats, external_id=SECRET if ats else link, company="Acme", title="Data Analyst", locations=("Tempe, AZ",), url=link, apply_url=link, description=LONG)
    seen = add_job.look(conn, link, read=lambda url, **_: posting.Posting(job, how, SECRET if ats else None))
    assert add_job.add(conn, seen["draft"], seen["fields"])["state"] == "added"
    conn.close()


def daily(path, tmp_path, *flags):
    (tmp_path / "c.yaml").write_text("companies: []\n")
    args = ["--db", str(path), "--companies", str(tmp_path / "c.yaml"), "--resume", str(path.parent / "resume.md"), *flags]
    return run_feed.main(args, fetcher_factory=FakeFetcher, indeed_fn=None, embedder_factory=FakeEmbedder)


ANSWERS = {
    "open": httpx.Response(200, html=f'<script type="application/ld+json">{json.dumps(JOB_DATA)}</script>'),
    "gone": httpx.Response(404),
    "moved": httpx.Response(302, headers={"Location": f"https://careers.acme.com/elsewhere/{SECRET}"}),
    "a broken redirect": httpx.Response(302, headers={"Location": f"https://careers.acme.com:{SECRET}/"}),
    "down": httpx.Response(503),
    "refused": httpx.Response(403),
    "no answer": httpx.ConnectError("refused"),
    "an odd error": RuntimeError(f"broke on {PAGE}"),
}


@pytest.mark.parametrize("answer", ANSWERS)
@pytest.mark.parametrize("link, how, host", [(PAGE, "page", "careers.acme.com"), (BOARD, "lever", "api.lever.co")])
def test_the_daily_check_of_an_added_job(path, tmp_path, web, caplog, link, how, host, answer):
    add(path, link, how)
    web[host] = ANSWERS[answer]
    caplog.set_level(logging.DEBUG)
    assert daily(path, tmp_path, "--verbose") == 0
    assert SECRET not in caplog.text
    assert host in caplog.text  # its site's name is
    conn = db.connect(path)
    assert conn.execute("SELECT checked_at FROM added_jobs").fetchone()[0]


def test_a_page_robots_txt_keeps_us_off(path, tmp_path, web, caplog):
    add(path, PAGE, "page")
    web["robots"] = "User-agent: *\nDisallow: /jobs/\n"
    caplog.set_level(logging.DEBUG)
    assert daily(path, tmp_path, "--verbose") == 0
    assert SECRET not in caplog.text


def test_looking_a_link_up(web, caplog):
    web["careers.acme.com"] = ANSWERS["open"]
    caplog.set_level(logging.DEBUG)
    assert posting.read_link(PAGE, board_fetcher=added.one_try_fetcher, page_fetcher=posting._page_fetcher).job.title == "Data Analyst"
    assert "careers.acme.com" in caplog.text and SECRET not in caplog.text


def test_the_same_job_read_from_its_workday_board(caplog):
    """A daily read can open a job you also added: that isn't logged either, open, broken or off limits."""
    path = f"/job/Phoenix-AZ/Software-Engineer_{SECRET}"
    row = wd_row(1, "Software Engineer", externalPath=path)
    caplog.set_level(logging.DEBUG)
    with pytest.raises(Exception) as off_limits:
        workday.collect("acme.wd5/External", Site(rows=[row], robots=f"User-agent: *\nDisallow: /wday/cxs/acme/External{path}\n").fetcher())
    assert path not in str(off_limits.value) and "acme.wd5.myworkdayjobs.com" in str(off_limits.value)
    with pytest.raises(FetchError):
        Site(override=lambda r: None if r.url.path == "/robots.txt" else httpx.Response(500)).fetcher().get_json(f"https://acme.wd5.myworkdayjobs.com{path}")
    assert "acme.wd5.myworkdayjobs.com" in caplog.text and path not in caplog.text


def test_robots_message_names_the_site_only():
    site = Site(robots="User-agent: *\nDisallow: /\n")
    with pytest.raises(RobotsDisallowed) as caught:
        site.fetcher().get_json(PAGE)
    assert str(caught.value) == "robots.txt disallows this page on careers.acme.com"


def test_the_layer_below_httpx_stays_quiet(caplog):
    """Its debug lines hold every header, a redirect's address too."""
    caplog.set_level(logging.DEBUG)
    for name in ("httpcore.connection", "httpcore.http11", "httpcore.http2", "httpcore.proxy"):
        assert not logging.getLogger(name).isEnabledFor(logging.DEBUG)


@pytest.mark.parametrize("text, want", [
    ("GET https://user:pw@acme.com:8443/a?b=c#d done", "GET acme.com done"), ('to "http://x.test/1", ok', 'to "x.test", ok'),
    ("https://[bad/1", "an odd address"), ("no link here", "no link here"), ("HTTPS://ACME.com/Job/1", "acme.com"),
])  # fmt: skip
def test_sites_only(text, want):
    assert sites_only(text) == want
    assert fetch.site_name("https://acme.com/x") == "acme.com"
