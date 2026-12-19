"""PoliteFetcher against a fake transport and a fake clock: no network, no real sleeping."""

import email.utils
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from job_tracker.fetch import USER_AGENT, BoardNotFound, FetchError, HostDown, PoliteFetcher, RobotsDisallowed

HOST = "https://api.example.com"


class Clock:
    def __init__(self):
        self.t = 1000.0
        self.sleeps: list[float] = []

    def now(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


def make(handler, *, robots="", robots_status=200, **kw):
    """Build a fetcher whose transport answers robots.txt itself and passes the rest to `handler`."""
    seen: list[httpx.Request] = []

    def route(request: httpx.Request):
        seen.append(request)
        if request.url.path == "/robots.txt":
            if isinstance(robots_status, Exception):
                raise robots_status
            return httpx.Response(robots_status, text=robots)
        return handler(request)

    clock = Clock()
    client = httpx.Client(transport=httpx.MockTransport(route))
    fetcher = PoliteFetcher(client, clock=clock.now, sleep=clock.sleep, jitter=lambda: 0.0, **kw)
    return fetcher, seen, clock


def ok(request):
    return httpx.Response(200, json={"path": request.url.path})


def api_requests(seen):
    return [r for r in seen if r.url.path != "/robots.txt"]


def test_sends_real_user_agent_and_returns_json():
    fetcher, seen, _ = make(ok)
    assert fetcher.get_json(f"{HOST}/jobs") == {"path": "/jobs"}
    assert all(r.headers["User-Agent"] == USER_AGENT for r in seen)
    assert "job-tracker" in USER_AGENT and "@" not in USER_AGENT


def test_caches_within_a_run():
    fetcher, seen, _ = make(ok)
    first = fetcher.get_json(f"{HOST}/jobs")
    second = fetcher.get_json(f"{HOST}/jobs")
    assert first is second
    assert len(api_requests(seen)) == 1


def test_robots_fetched_once_per_host():
    fetcher, seen, _ = make(ok)
    fetcher.get_json(f"{HOST}/a")
    fetcher.get_json(f"{HOST}/b")
    assert [r.url.path for r in seen].count("/robots.txt") == 1


def test_rate_limits_per_host():
    fetcher, _, clock = make(ok, min_interval=1.0)
    fetcher.get_json(f"{HOST}/a")
    fetcher.get_json(f"{HOST}/b")
    fetcher.get_json(f"{HOST}/c")
    # robots → a → b → c, one second apart each
    assert clock.sleeps == [1.0, 1.0, 1.0]


def test_hosts_are_limited_separately():
    fetcher, _, clock = make(ok, min_interval=1.0)
    fetcher.get_json("https://one.example.com/a")
    fetcher.get_json("https://two.example.com/a")
    # robots(one) → a(one) waits 1s; robots(two) → a(two) waits 1s; no wait between hosts.
    assert clock.sleeps == [1.0, 1.0]


def test_crawl_delay_raises_interval():
    fetcher, _, clock = make(ok, robots="User-agent: *\nCrawl-delay: 3\n", min_interval=1.0)
    fetcher.get_json(f"{HOST}/a")
    fetcher.get_json(f"{HOST}/b")
    assert clock.sleeps == [3.0, 3.0]


def test_robots_disallow_is_respected():
    fetcher, seen, _ = make(ok, robots="User-agent: *\nDisallow: /private/\n")
    with pytest.raises(RobotsDisallowed):
        fetcher.get_json(f"{HOST}/private/jobs")
    assert fetcher.get_json(f"{HOST}/public/jobs") == {"path": "/public/jobs"}
    assert [r.url.path for r in api_requests(seen)] == ["/public/jobs"]


def test_robots_rule_for_our_agent():
    fetcher, _, _ = make(ok, robots="User-agent: job-tracker\nDisallow: /\n\nUser-agent: *\nAllow: /\n")
    with pytest.raises(RobotsDisallowed):
        fetcher.get_json(f"{HOST}/jobs")


@pytest.mark.parametrize("status", [401, 403, 404])
def test_robots_4xx_means_no_rules(status):
    # RFC 9309: an unavailable robots.txt (4xx) allows crawling. Ashby answers 401 here.
    fetcher, _, _ = make(ok, robots="ignored", robots_status=status)
    assert fetcher.get_json(f"{HOST}/jobs") == {"path": "/jobs"}


def test_robots_5xx_disallows_host_for_the_run():
    fetcher, seen, _ = make(ok, robots_status=503, max_retries=0)
    with pytest.raises(RobotsDisallowed):
        fetcher.get_json(f"{HOST}/jobs")
    assert api_requests(seen) == []


def test_robots_unreachable_disallows_host():
    fetcher, seen, _ = make(ok, robots_status=httpx.ConnectError("down"), max_retries=0)
    with pytest.raises(RobotsDisallowed):
        fetcher.get_json(f"{HOST}/jobs")
    assert api_requests(seen) == []


def test_retries_5xx_with_exponential_backoff():
    answers = iter([503, 502, 200])

    def handler(request):
        code = next(answers)
        return httpx.Response(code, json={"ok": True}) if code == 200 else httpx.Response(code)

    fetcher, seen, clock = make(handler, min_interval=0.0, backoff_base=1.0)
    assert fetcher.get_json(f"{HOST}/jobs") == {"ok": True}
    assert len(api_requests(seen)) == 3
    assert clock.sleeps == [1.0, 2.0]


def test_honours_retry_after():
    answers = iter([(429, {"Retry-After": "7"}), (429, {"Retry-After": "0"}), (200, {})])

    def handler(request):
        code, headers = next(answers)
        return httpx.Response(code, headers=headers, json={})

    fetcher, _, clock = make(handler, min_interval=0.0)
    fetcher.get_json(f"{HOST}/jobs")
    assert clock.sleeps == [7.0, 0.0]  # "0" means retry now, not "use backoff"


def test_retry_after_as_http_date():
    when = email.utils.format_datetime(datetime.now(UTC) + timedelta(seconds=30), usegmt=True)
    answers = iter([httpx.Response(503, headers={"Retry-After": when}), httpx.Response(200, json={})])
    fetcher, _, clock = make(lambda r: next(answers), min_interval=0.0)
    fetcher.get_json(f"{HOST}/jobs")
    assert 25 <= clock.sleeps[0] <= 30


def test_retry_after_longer_than_cap_stops_instead_of_retrying_early():
    fetcher, seen, clock = make(
        lambda r: httpx.Response(429, headers={"Retry-After": "3600"}), min_interval=0.0, retry_after_cap=60.0
    )
    with pytest.raises(FetchError, match="wait 3600s") as info:
        fetcher.get_json(f"{HOST}/jobs")
    assert info.value.status == 429
    assert len(api_requests(seen)) == 1
    assert clock.sleeps == []


def test_host_that_keeps_failing_is_skipped_for_the_run():
    def handler(request):
        raise httpx.ConnectTimeout("down", request=request)

    fetcher, seen, _ = make(handler, min_interval=0.0, max_retries=1, down_after=2)
    for path in ("/a", "/b"):
        with pytest.raises(FetchError, match="network error"):
            fetcher.get_json(f"{HOST}{path}")
    with pytest.raises(HostDown):
        fetcher.get_json(f"{HOST}/c")
    assert len(api_requests(seen)) == 4  # /c never sent
    # Other hosts are unaffected.
    with pytest.raises(FetchError, match="network error"):
        fetcher.get_json("https://other.example.com/a")


def test_a_success_resets_the_failure_count():
    answers = iter([500, 200, 500, 200])
    fetcher, _, _ = make(
        lambda r: httpx.Response(next(answers), json={}), min_interval=0.0, max_retries=0, down_after=2
    )
    with pytest.raises(FetchError):
        fetcher.get_json(f"{HOST}/a")
    fetcher.get_json(f"{HOST}/b")
    with pytest.raises(FetchError):
        fetcher.get_json(f"{HOST}/c")
    assert fetcher.get_json(f"{HOST}/d") == {}


def test_robots_429_disallows_host():
    fetcher, seen, _ = make(ok, robots_status=429, max_retries=0)
    with pytest.raises(RobotsDisallowed):
        fetcher.get_json(f"{HOST}/jobs")
    assert api_requests(seen) == []


def test_redirect_to_another_host_is_checked_against_its_robots():
    def route(request):
        if request.url.path == "/robots.txt":
            body = "User-agent: *\nDisallow: /\n" if request.url.host == "blocked.example.com" else ""
            return httpx.Response(200, text=body)
        if request.url.host == "api.example.com":
            return httpx.Response(302, headers={"Location": "https://blocked.example.com/data"})
        return httpx.Response(200, json={"leaked": True})

    clock = Clock()
    fetcher = PoliteFetcher(httpx.Client(transport=httpx.MockTransport(route)), clock=clock.now, sleep=clock.sleep)
    with pytest.raises(RobotsDisallowed):
        fetcher.get_json(f"{HOST}/jobs")


def test_same_host_redirect_is_followed():
    def handler(request):
        if request.url.path == "/old":
            return httpx.Response(301, headers={"Location": "/new"})
        return ok(request)

    fetcher, _, _ = make(handler, min_interval=0.0)
    assert fetcher.get_json(f"{HOST}/old") == {"path": "/new"}


def test_redirect_loop_is_an_error():
    fetcher, _, _ = make(lambda r: httpx.Response(302, headers={"Location": "/loop"}), min_interval=0.0)
    with pytest.raises(FetchError, match="redirects"):
        fetcher.get_json(f"{HOST}/loop")


def test_gives_up_after_max_retries():
    fetcher, seen, _ = make(lambda r: httpx.Response(500), min_interval=0.0, max_retries=2)
    with pytest.raises(FetchError) as info:
        fetcher.get_json(f"{HOST}/jobs")
    assert info.value.status == 500
    assert len(api_requests(seen)) == 3  # 1 try + 2 retries


def test_retries_timeouts_then_raises():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    fetcher, seen, _ = make(handler, min_interval=0.0, max_retries=1)
    with pytest.raises(FetchError, match="network error"):
        fetcher.get_json(f"{HOST}/jobs")
    assert len(api_requests(seen)) == 2


def test_404_is_board_not_found_and_not_retried():
    fetcher, seen, _ = make(lambda r: httpx.Response(404), min_interval=0.0)
    with pytest.raises(BoardNotFound):
        fetcher.get_json(f"{HOST}/jobs")
    assert len(api_requests(seen)) == 1


def test_other_4xx_not_retried():
    fetcher, seen, _ = make(lambda r: httpx.Response(410), min_interval=0.0)
    with pytest.raises(FetchError) as info:
        fetcher.get_json(f"{HOST}/jobs")
    assert info.value.status == 410
    assert len(api_requests(seen)) == 1


def test_non_json_body_is_an_error_and_not_cached():
    calls = iter([httpx.Response(200, text="<html>"), httpx.Response(200, json=[1])])
    fetcher, _, _ = make(lambda r: next(calls), min_interval=0.0)
    with pytest.raises(FetchError, match="not JSON"):
        fetcher.get_json(f"{HOST}/jobs")
    assert fetcher.get_json(f"{HOST}/jobs") == [1]


# ---------------- redirect_target (short links) ----------------

SHORT = "https://grnh.se"


def test_redirect_target_returns_the_first_hop_without_following_it():
    def handler(request):
        if request.url.path == "/abc123us":
            return httpx.Response(301, headers={"Location": "https://job-boards.greenhouse.io/acme/jobs/1?gh_src=abc"})
        raise AssertionError(f"followed the redirect to {request.url}")

    fetcher, seen, _ = make(handler)
    assert fetcher.redirect_target(f"{SHORT}/abc123us") == (301, "https://job-boards.greenhouse.io/acme/jobs/1?gh_src=abc")
    assert [r.url.host for r in api_requests(seen)] == ["grnh.se"]


def test_redirect_target_makes_a_relative_location_absolute_and_caches():
    fetcher, seen, _ = make(lambda r: httpx.Response(302, headers={"Location": "/elsewhere"}))
    assert fetcher.redirect_target(f"{SHORT}/x") == (302, f"{SHORT}/elsewhere")
    assert fetcher.redirect_target(f"{SHORT}/x") == (302, f"{SHORT}/elsewhere")
    assert len(api_requests(seen)) == 1


def test_redirect_target_without_a_redirect_has_no_target():
    fetcher, _, _ = make(lambda r: httpx.Response(404))
    assert fetcher.redirect_target(f"{SHORT}/gone") == (404, None)


def test_redirect_target_respects_robots_and_rate_limit():
    fetcher, _, clock = make(lambda r: httpx.Response(301, headers={"Location": "https://x.example/"}), robots="User-agent: *\nDisallow: /embed/")
    with pytest.raises(RobotsDisallowed):
        fetcher.redirect_target(f"{SHORT}/embed/x")
    fetcher.redirect_target(f"{SHORT}/a")
    fetcher.redirect_target(f"{SHORT}/b")
    assert clock.sleeps and all(s == pytest.approx(1.0) for s in clock.sleeps)  # one second between requests


def test_redirect_target_5xx_after_retries_is_an_error():
    fetcher, _, _ = make(lambda r: httpx.Response(503), max_retries=1)
    with pytest.raises(FetchError):
        fetcher.redirect_target(f"{SHORT}/x")
