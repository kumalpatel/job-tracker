"""robots.txt read the standard way (RFC 9309). The files in fixtures/robots are the real ones, saved Dec 26, 2026."""

from pathlib import Path

import httpx
import pytest

from job_tracker.fetch import ROBOTS_AGENT, FetchError, PoliteFetcher, RobotsDisallowed
from job_tracker.robots import RobotsRules

FILES = Path(__file__).parent / "fixtures" / "robots"


def allows(rules: str, path: str, agent: str = ROBOTS_AGENT) -> bool:
    return RobotsRules(rules).allows(agent, f"https://x.example{path}")


def star(*rules: str) -> str:
    return "\n".join(["User-agent: *", *rules])


@pytest.mark.parametrize(
    "file, path, allowed",
    [
        # "Disallow: /" comes first, but the longer Allow lines win.
        ("qualcomm", "/careers", True),
        ("qualcomm", "/careers/job/446720884658", True),
        ("qualcomm", "/api/pcsx/search?domain=qualcomm.com&start=0", True),
        ("qualcomm", "/", True),  # "Allow: /$"
        ("qualcomm", "/profile", False),
        ("qualcomm", "/api/other", False),
        ("microsoft", "/careers", True),
        ("microsoft", "/admin", False),
        # Wildcards.
        ("cisco", "/global/en/job/123/Software-Engineer", True),
        ("cisco", "/global/en/apply?jobSeqNo=1", False),
        ("cisco", "/global/en/jobcart", False),
        ("azstatejobs", "/jobs/123", True),
        ("azstatejobs", "/api/jobs", False),
        ("azstatejobs", "/jobs/search?page=2&query=data", False),
        ("azstatejobs", "/jobs/search?page=2", True),
        ("hacker_news", "/v0/item/1.json", True),
        ("hacker_news", "/v0/item/1.json?print=pretty", True),
        ("hacker_news", "/v0/item/1.html", False),
        # Google keeps crawlers off the later result pages only.
        ("google", "/about/careers/applications/jobs/results/?location=Arizona", True),
        ("google", "/about/careers/applications/jobs/results/?location=Arizona&page=2", False),
        ("google", "/about/careers/applications/jobs/results?page=2", False),
        # Plain ones.
        ("nvidia_workday", "/NVIDIAExternalCareerSite/job/x", True),
        ("nvidia_workday", "/NVIDIARecruitAds/", False),
        ("nvidia_workday", "/wday/cxs/nvidia/NVIDIAExternalCareerSite/jobs", True),
        ("asu_workday", "/ASUStaffCareers/", False),
        ("walmart", "/us/en/results?q=x", False),
        ("walmart", "/us/en/jobs/1", True),
        # Only LinkedIn's bot is let in.
        ("smartrecruiters_api", "/v1/companies/acme/postings", False),
        # Names many other bots, each with "Disallow: /".
        ("lever", "/acme", True),
    ],
)
def test_real_files(file, path, allowed):
    assert allows((FILES / f"{file}.txt").read_text(), path) is allowed


def test_the_same_file_answers_other_agents_by_their_own_rules():
    text = (FILES / "smartrecruiters_api.txt").read_text()
    assert allows(text, "/v1/companies/acme/postings", agent="LinkedInBot")
    assert not allows((FILES / "lever.txt").read_text(), "/acme", agent="GPTBot")


@pytest.mark.parametrize(
    "rules, path, allowed",
    [
        # The longest rule wins, whichever comes first; allow wins a tie.
        (["Disallow: /", "Allow: /jobs"], "/jobs/1", True),
        (["Allow: /jobs", "Disallow: /jobs/private"], "/jobs/private/1", False),
        (["Allow: /", "Disallow: /jobs"], "/jobs", False),
        (["Disallow: /jobs", "Allow: /jobs"], "/jobs", True),
        (["Allow: /jobs", "Disallow: /jobs"], "/jobs", True),
        (["Allow: /p", "Disallow: /*.html"], "/page.html", False),
        # * and $
        (["Disallow: /*/apply"], "/en/us/apply/1", False),
        (["Disallow: /*/apply"], "/apply", True),
        (["Disallow: /*.pdf$"], "/a.pdf", False),
        (["Disallow: /*.pdf$"], "/a.pdf?x=1", True),
        (["Disallow: /*.pdf$"], "/a.pdf.pdf", False),
        (["Disallow: /jobs$"], "/jobs", False),
        (["Disallow: /jobs$"], "/jobs/1", True),
        (["Disallow: /a*b*c"], "/a-b-c", False),
        (["Disallow: /a*b*c"], "/a-c-b", True),
        (["Disallow: /ab*b$"], "/ab", True),  # the two b's can't be the same one
        (["Disallow: *"], "/anything", False),
        (["Disallow: /a$b"], "/a$b", False),  # a $ in the middle is only a $
        # Nothing to match.
        ([], "/jobs", True),
        (["Disallow:"], "/jobs", True),
        (["Disallow: /JOBS"], "/jobs", True),  # paths mind their case
        (["disallow : /jobs # not these"], "/jobs", False),
        (["Disallow: /"], "/robots.txt", True),
        # One spelling per address.
        (["Disallow: /%7Ejoe"], "/~joe", False),
        (["Disallow: /~joe"], "/%7ejoe", False),
        (["Disallow: /café"], "/caf%c3%a9", False),
        (["Disallow: /a%2Fb"], "/a/b", True),
        (["Disallow: /a%2A"], "/a*", False),
        (["Disallow: /a%2A"], "/ab", True),
        (["Disallow: /search?q="], "/search?q=x", False),
    ],
)
def test_rules(rules, path, allowed):
    assert allows(star(*rules), path) is allowed


def test_our_own_rules_replace_the_ones_for_everyone():
    text = "User-agent: *\nDisallow: /\n\nUser-agent: Job-Tracker/1.0\nDisallow: /private\n"
    assert allows(text, "/jobs") and not allows(text, "/private")


def test_groups_for_one_agent_add_up_and_share_rules():
    text = "User-agent: a\nUser-agent: *\nDisallow: /one\nSitemap: https://x.example/s.xml\nDisallow: /two\n\nUser-agent: *\nDisallow: /three\n"
    assert [allows(text, p) for p in ("/one", "/two", "/three", "/four")] == [False, False, False, True]


def test_another_agents_name_inside_ours_is_not_ours():
    assert allows("User-agent: job\nDisallow: /\n", "/jobs")
    assert allows("Disallow: /\n", "/jobs")  # a rule before any agent is nobody's


def test_a_byte_order_mark_hides_nothing():
    assert not allows("\ufeffUser-agent: *\r\nDisallow: /\r\n", "/jobs")


@pytest.mark.parametrize("value, delay", [("3", 3.0), ("2.5", 2.5), ("soon", None), ("-1", None), ("nan", None), ("inf", None)])
def test_crawl_delay(value, delay):
    assert RobotsRules(star(f"Crawl-delay: {value}")).crawl_delay(ROBOTS_AGENT) == delay


def test_many_wildcards_stay_quick():
    assert allows(star("Disallow: /" + "a*" * 2000 + "b"), "/" + "a" * 5000)


def test_the_fetcher_follows_them():
    text = (FILES / "qualcomm.txt").read_text()
    seen = []

    def answer(request):
        seen.append(request.url.path)
        return httpx.Response(200, text=text) if request.url.path == "/robots.txt" else httpx.Response(200, json={})

    fetcher = PoliteFetcher(httpx.Client(transport=httpx.MockTransport(answer)), sleep=lambda s: None)
    assert fetcher.get_json("https://careers.qualcomm.com/api/pcsx/search?domain=qualcomm.com") == {}
    with pytest.raises(RobotsDisallowed):
        fetcher.get_json("https://careers.qualcomm.com/profile")
    assert seen == ["/robots.txt", "/api/pcsx/search"]


@pytest.mark.parametrize("char", '{}"<>`|^\\[]')
def test_characters_that_get_escaped_on_the_way_out_still_match(char):
    escaped = f"%{ord(char):02X}"
    for rule in (char, escaped):
        for sent in (char, escaped):
            assert not allows(star(f"Disallow: /a{rule}b"), f"/a{sent}b")
            assert not allows(star(f"Disallow: /a?q={rule}b"), f"/a?q={sent}b")


def test_a_crawl_delay_does_not_end_a_run_of_agents():
    text = "User-agent: *\nCrawl-delay: 5\nUser-agent: other\nDisallow: /private\n"
    assert not allows(text, "/private")
    assert RobotsRules(text).crawl_delay(ROBOTS_AGENT) == 5


def test_thousands_of_agents_share_their_rules():
    rules = RobotsRules("".join(f"User-agent: a{'b' * (i % 90)}{'_' * (i // 90)}\n" for i in range(8000)) + "User-agent: *\n" * 2 + "Disallow: /x\n" * 8000)
    assert len({id(b) for g in rules._groups.values() for b in g.blocks}) == 1
    assert not rules.allows(ROBOTS_AGENT, "https://jobs.example/x")


@pytest.mark.parametrize("delay, asked", [("60", 1), ("61", 0), ("1e300", 0)])
def test_a_site_asking_for_more_than_a_minute_between_requests_is_skipped(delay, asked):
    seen, slept = [], []

    def answer(request):
        seen.append(request.url.path)
        return httpx.Response(200, text=star(f"Crawl-delay: {delay}")) if request.url.path == "/robots.txt" else httpx.Response(200, json={})

    fetcher = PoliteFetcher(httpx.Client(transport=httpx.MockTransport(answer)), sleep=slept.append)
    if asked:
        fetcher.get_json("https://jobs.example/api")
    else:
        with pytest.raises(FetchError, match="between requests"):
            fetcher.get_json("https://jobs.example/api")
        assert slept == []
    assert seen.count("/api") == asked
