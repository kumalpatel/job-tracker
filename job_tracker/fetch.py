"""Polite HTTP for collectors: one place that rate-limits, retries, checks robots.txt and caches.

One `PoliteFetcher` lives for one run, so its cache, robots rules and host health are per run.

robots.txt status handling follows RFC 9309 (not Python's `urllib.robotparser`):
- 2xx: the rules apply.
- 4xx (including 401/403): no rules, everything allowed. Ashby's API host answers 401 here.
- 429, 5xx or unreachable: assume everything is disallowed for this run.
The rules themselves are read by robots.py: the most specific matching rule wins, `*` and `$` count.

Redirects are followed by hand (at most 5), so every hop gets its own host's robots check and
rate limit.

The feed's fetcher (`feed_fetcher`) only talks to the job boards' own addresses (`is_board_address`),
redirects and robots.txt included: anything else raises AddressRefused before a request is made, and
counts as a failed read, never as an empty board. A plain PoliteFetcher (the tailor's, which reads a
job page you name) has no such list.

Strict hosts (Workday's career sites, `strict=True`): these sites sometimes answer with a bot check,
and we never try to get past one. So, for them:
- A "Security Check" page, a 403 or a 429 raises Blocked at once, with no retry, and the host isn't
  asked again for the rest of the run.
- robots.txt has to be readable. Only a real 404 means "no rules"; anything else that isn't a
  robots.txt (406, a 5xx, an HTML page, no answer) raises RobotsUnreadable, and the host is skipped
  for the rest of the run.
"""

from __future__ import annotations

import email.utils
import logging
import math
import json
import random
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import urljoin, urlsplit

import httpx

from . import limits
from .robots import RobotsRules

log = logging.getLogger(__name__)


def sites_only(text: str) -> str:
    """The text with every link in it cut down to its site's name."""
    return re.sub(r"https?://[^\s\"<>]+", lambda m: site_name(m[0]), text, flags=re.IGNORECASE)


def site_name(url: str) -> str:
    try:
        return urlsplit(url).hostname or "an odd address"
    except ValueError:
        return "an odd address"


class _SitesOnly(logging.Filter):
    """httpx names the whole link of every request. A job Kumal added is his business: a log says which site was
    asked, never which job, --verbose or not."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg, record.args = sites_only(record.getMessage()), ()
        return True


logging.getLogger("httpx").addFilter(_SitesOnly())
logging.getLogger("httpcore").setLevel(logging.INFO)  # its debug lines hold every header, a redirect's address too

USER_AGENT = "job-tracker/0.1 (personal job search; non-commercial)"
ROBOTS_AGENT = "job-tracker"
"""The token matched against robots.txt `User-agent:` lines."""

MAX_REDIRECTS = 5


MAX_CRAWL_DELAY = 60.0
"""Seconds. A site that asks for longer between requests is skipped: waiting would hold up the run,
and going faster would ignore what it asked."""


class FetchError(Exception):
    def __init__(self, message: str, *, url: str, status: int | None = None, retry_after: float | None = None):
        super().__init__(message)
        self.url = url
        self.status = status
        self.retry_after = retry_after
        """Seconds the site asked us to stay away for, when that's why we stopped."""


class BoardNotFound(FetchError):
    """404: the company slug doesn't exist on this ATS (or the board was removed)."""


class RobotsDisallowed(FetchError):
    """robots.txt says we may not fetch this URL."""


class RobotsUnavailable(RobotsDisallowed):
    """robots.txt gave no usable answer (a 5xx, a 429, no connection), so the host is off limits this run."""


class AddressRefused(FetchError):
    """Not one of the job boards' own addresses (a redirect somewhere else, say): never asked."""


class RobotsUnreadable(FetchError):
    """A strict host's robots.txt couldn't be read, so we don't know what it allows: skip it this run."""


class Blocked(FetchError):
    """A strict host refused us (a security check page, 403 or 429). Never retried or worked around."""


class HostDown(FetchError):
    """The host failed repeatedly earlier in this run, so it is skipped for the rest of it."""


class OutOfTime(FetchError):
    """There's no time left for this request: it wasn't sent, or its answer took too long."""


class Stop(Protocol):
    """When to stop asking (reading.LineStop)."""

    def over(self, late: float = 0.0) -> bool:
        """No new request may start. With `late`: nor may one under way go on, that long after."""
        ...

    def wait(self, seconds: float) -> None:
        """Sleep, but wake up when it's over."""
        ...


class Fetcher(Protocol):
    def get_json(self, url: str) -> Any: ...


class StrictFetcher(Protocol):
    """What the Workday collector needs: a public search is a POST there, and its hosts are strict."""

    def get_json(self, url: str, *, strict: bool = False) -> Any: ...
    def post_json(self, url: str, body: dict, *, strict: bool = False) -> Any: ...
    def require_allowed(self, url: str, *, strict: bool = False) -> None: ...


class RedirectResolver(Protocol):
    def redirect_target(self, url: str) -> tuple[int, str | None]: ...


@dataclass
class _HostState:
    robots: RobotsRules | None = None
    allow_all: bool = False
    disallow_all: bool = False
    min_interval: float = 1.0
    last_request: float | None = None
    failures: int = 0
    """Requests in a row that ended in a network error or a 5xx after all retries."""
    down: bool = False
    strict: bool = False
    refused: FetchError | None = None
    """Why it isn't asked again this run: Blocked or RobotsUnreadable (strict hosts), or a long Retry-After."""


RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
BLOCK_STATUSES = frozenset({403, 429})
SECURITY_CHECK_WORDS, REFUSED_WORDS = "the site showed a security check", "the site refused us"
BLOCK_WORDS = (SECURITY_CHECK_WORDS, REFUSED_WORDS)
"""How a block's reason starts. The run history keeps the reason, so this is also how a block is found there."""
_SECURITY_CHECK = re.compile(r"security check|enable javascript and cookies", re.IGNORECASE)


_BOARD_DOMAINS = ("greenhouse.io", "lever.co", "ashbyhq.com", "workable.com", "myworkdayjobs.com", "grnh.se")
"""The job boards' own domains. Whole domains, not single hosts, so a board that moves its API to
another of its own hosts keeps working."""
_DOMAIN_OF = dict(zip(("greenhouse", "lever", "ashby", "workable", "workday", "indeed"), _BOARD_DOMAINS, strict=True))
"""Which of them each line of a run asks (Indeed's own searches don't come through here; its short links do)."""


_SHARED_GAP = ".myworkdayjobs.com"
"""The sites under this address share one gap between requests, whichever company they're for."""


def is_board_address(url: str) -> bool:
    """https on the usual port, on a job board's own domain. grnh.se (Greenhouse's short links) may be
    plain http, as some of its links are."""
    try:
        parts = urlsplit(url)
        host, port = (parts.hostname or "").lower(), parts.port
    except ValueError:
        return False
    if parts.username is not None or parts.password is not None:
        return False
    if not any(host == d or host.endswith(f".{d}") for d in _BOARD_DOMAINS):
        return False
    if parts.scheme == "http":
        return port in (None, 80) and host in ("grnh.se", "www.grnh.se")
    return parts.scheme == "https" and port in (None, 443)


def _is_html(response: httpx.Response) -> bool:
    return "html" in response.headers.get("Content-Type", "").lower() or response.text.lstrip()[:1] == "<"


_ROBOTS_LINE = re.compile(r"^\ufeff?\s*(?:user-agent|allow|disallow|sitemap|crawl-delay|host)\s*:", re.IGNORECASE | re.MULTILINE)


def _looks_like_robots(text: str) -> bool:
    """Empty and comment-only files are real ones, with no rules. "Service unavailable" isn't."""
    lines = [line for line in text.removeprefix("\ufeff").splitlines() if line.strip() and not line.lstrip().startswith("#")]
    return not lines or bool(_ROBOTS_LINE.search(text))


def _block_reason(response: httpx.Response) -> str | None:
    """Why this answer means the site doesn't want us, or None if it doesn't."""
    if _is_html(response) and _SECURITY_CHECK.search(response.text):
        return f"{SECURITY_CHECK_WORDS} (HTTP {response.status_code})"
    if response.status_code in BLOCK_STATUSES:
        return f"{REFUSED_WORDS} (HTTP {response.status_code})"
    return None


class PoliteFetcher:
    """GET JSON politely.

    - At most one request per `min_interval` seconds per host (raised to robots.txt Crawl-delay), and
      across all of Workday's sites together (_SHARED_GAP): many companies' sites are on the same servers.
    - Retries 429 / 5xx / timeouts / connection errors up to `max_retries` times with exponential
      backoff and jitter, and honours Retry-After. If the server asks to wait longer than
      `retry_after_cap`, we stop and report it instead of retrying early.
    - After `down_after` failed requests in a row, a host is skipped for the rest of the run, so a
      dead API costs a couple of minutes, not one timeout cycle per board.
    - Successful responses are cached by URL for the life of this fetcher.
    - With `may_ask`, an address it says no to is never asked, not even for robots.txt.
    - With a `stop` (a run's line sets it), no request starts once it's over, and waiting ends then too.
    - One answer may take `longest` seconds in all, so a site that sends it drop by drop can't hold us.
    - `transport` is how the default client connects (public_net.PublicTransport: never to the home network).
    - `block_reason` says why a strict host's answer is a refusal (None: it isn't one).
    """

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        min_interval: float = 1.0,
        shared_interval: float | None = None,
        longest: float = limits.ONE_REQUEST_S,
        max_retries: int = 3,
        backoff_base: float = 1.0,
        backoff_cap: float = 30.0,
        retry_after_cap: float = 60.0,
        down_after: int = 2,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
        may_ask: Callable[[str], bool] | None = None,
        block_reason: Callable[[httpx.Response], str | None] = _block_reason,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[], float] = lambda: random.uniform(0, 0.5),
    ):
        self._owns_client = client is None
        self._client = client or httpx.Client(
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            timeout=timeout,
            transport=transport,
        )
        self._client.headers["User-Agent"] = USER_AGENT
        self._client.follow_redirects = False  # followed by hand in _get, hop by hop
        self.min_interval = min_interval
        self.shared_interval = limits.WORKDAY_GAP_S if shared_interval is None else shared_interval
        self.longest = longest
        self.stop: Stop | None = None
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.backoff_cap = backoff_cap
        self.retry_after_cap = retry_after_cap
        self.down_after = down_after
        self._may_ask = may_ask
        self._block_reason = block_reason
        self._clock = clock
        self._sleep = sleep
        self._jitter = jitter
        self._hosts: dict[str, _HostState] = {}
        self._cache: dict[str, Any] = {}
        self._last_shared: float | None = None
        self.requests_made = 0

    # ---------- public ----------

    def keep_to(self, system: str) -> None:
        """Ask only this job system's own addresses from now on. A run reads the systems side by side, so a
        redirect from one to another could otherwise mean two requests at once there."""
        domain, may_ask = _DOMAIN_OF[system], self._may_ask

        def ours(url: str) -> bool:
            host = (urlsplit(url).hostname or "").lower()
            return (may_ask is None or may_ask(url)) and (host == domain or host.endswith(f".{domain}"))

        self._may_ask = ours

    def get_json(self, url: str, *, strict: bool = False) -> Any:
        if url in self._cache:
            log.debug("cache hit on %s", site_name(url))
            return self._cache[url]
        return self._json(url, url, self._get(url, strict=strict))

    def get_page(self, url: str) -> httpx.Response:
        """A public web page, strictly (see Strict hosts above). The answer's `url` is where redirects ended."""
        return self._get(url, strict=True)

    def post_json(self, url: str, body: dict, *, strict: bool = False) -> Any:
        """A read-only search some public pages do as a POST. Same politeness as get_json, and cached
        by URL and body. A redirect is an error: nothing is ever posted to another address."""
        key = f"post:{url} {json.dumps(body, sort_keys=True)}"
        if key in self._cache:
            log.debug("cache hit on %s", site_name(url))
            return self._cache[key]
        state = self._ready(url, strict)
        response = self._request(url, state=state, body=body)
        if response.status_code in REDIRECT_STATUSES:
            raise FetchError(f"redirected instead of answering (HTTP {response.status_code})", url=url, status=response.status_code)
        return self._json(url, key, response)

    def require_allowed(self, url: str, *, strict: bool = False) -> None:
        """Raise RobotsDisallowed (or why the host is off limits) unless robots.txt allows this URL.
        Fetches robots.txt if needed, never the URL itself."""
        self._ready(url, strict)

    def _json(self, url: str, key: str, response: httpx.Response) -> Any:
        if response.status_code == 404:
            raise BoardNotFound("board not found (404)", url=url, status=404)
        if response.status_code >= 400:
            raise FetchError(f"HTTP {response.status_code}", url=url, status=response.status_code)
        try:
            data = response.json()
        except ValueError as exc:
            raise FetchError(f"response was not JSON: {exc}", url=url, status=response.status_code) from exc
        self._cache[key] = data
        return data

    def redirect_target(self, url: str) -> tuple[int, str | None]:
        """One request, without following redirects: (status, absolute Location or None). For short
        links (grnh.se), where all we need is where they point. Same politeness as get_json (robots,
        rate limit, retries, host health), and cached. Raises FetchError like get_json."""
        key = f"redirect:{url}"
        if key in self._cache:
            return self._cache[key]
        state = self._ready(url)
        response = self._request(url, state=state)
        if response.status_code in RETRY_STATUSES:
            raise FetchError(f"HTTP {response.status_code}", url=url, status=response.status_code)
        location = response.headers.get("Location")
        target = _redirected(url, location, response.status_code) if response.status_code in REDIRECT_STATUSES and location else None
        result = (response.status_code, target)
        self._cache[key] = result
        return result

    def allowed(self, url: str) -> bool:
        state = self._host(url)
        if state.disallow_all:
            return False
        if state.allow_all or state.robots is None:
            return True
        return state.robots.allows(ROBOTS_AGENT, url)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> PoliteFetcher:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ---------- internals ----------

    @staticmethod
    def _origin(url: str) -> str:
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc}"

    def _host(self, url: str, strict: bool = False) -> _HostState:
        origin = self._origin(url)
        state = self._hosts.get(origin)
        if state is None or (strict and not state.strict):
            # Asked for strictly after an ordinary request: its rules are read again, strictly.
            last = state.last_request if state else None
            state = _HostState(min_interval=self.min_interval, strict=strict, last_request=last)
            self._hosts[origin] = state
            try:
                if strict:
                    self._load_strict_robots(origin, state)
                else:
                    self._load_robots(origin, state)
            except Exception:
                state.disallow_all = True  # rules never read: the host is off limits, not open to all
                raise
        return state

    def _ready(self, url: str, strict: bool = False) -> _HostState:
        """The host's state, if this URL may be asked for now. Raises why not otherwise."""
        self._check_address(url)
        state = self._host(url, strict)
        if state.refused is not None:
            raise state.refused
        if state.down:
            raise HostDown(f"{self._origin(url)} kept failing; skipped for the rest of this run", url=url)
        if state.disallow_all:
            raise RobotsUnavailable(f"robots.txt for {self._origin(url)} couldn't be read", url=url)
        if not self.allowed(url):
            raise RobotsDisallowed(f"robots.txt disallows this page on {site_name(url)}", url=url)
        return state

    def _check_address(self, url: str) -> None:
        if self._may_ask is not None and not self._may_ask(url):
            try:
                host = urlsplit(url).hostname
            except ValueError:
                host = None
            raise AddressRefused(f"sent to {host or 'an odd address'}, which isn't one of the job boards' own addresses", url=url)

    def _get(self, url: str, *, strict: bool = False) -> httpx.Response:
        """GET with retries, following redirects by hand so each hop is checked and rate-limited."""
        for _ in range(MAX_REDIRECTS + 1):
            state = self._ready(url, strict)
            response = self._request(url, state=state)
            location = response.headers.get("Location")
            if response.status_code in REDIRECT_STATUSES and location:
                url = _redirected(url, location, response.status_code)
                continue
            return response
        raise FetchError(f"more than {MAX_REDIRECTS} redirects", url=url)

    def _load_robots(self, origin: str, state: _HostState) -> None:
        robots_url = f"{origin}/robots.txt"
        try:
            # Robots redirects are followed too (RFC 9309), without a robots check of their own.
            response = self._get_robots(robots_url, state)
        except OutOfTime:
            raise
        except FetchError as exc:
            log.warning("robots.txt unreachable for %s (%s); treating host as disallowed this run", origin, exc)
            state.disallow_all = True
            return
        code = response.status_code
        if 200 <= code < 300:
            self._read_rules(response, state)
        elif 400 <= code < 500 and code != 429:
            state.allow_all = True
        else:
            log.warning("robots.txt for %s answered HTTP %s; treating host as disallowed this run", origin, code)
            state.disallow_all = True

    def _load_strict_robots(self, origin: str, state: _HostState) -> None:
        """Rules, or a 404, or the host is off limits this run (state.refused)."""
        url = f"{origin}/robots.txt"

        def unreadable(why: str, status: int | None = None, retry_after: float | None = None) -> RobotsUnreadable:
            return RobotsUnreadable(f"robots.txt couldn't be read ({why}), so it was skipped", url=url, status=status, retry_after=retry_after)

        try:
            response = self._get_robots(url, state)
        except Blocked as exc:
            state.refused = exc
            return
        except OutOfTime:
            raise
        except FetchError as exc:
            state.refused = unreadable("no answer", exc.status, exc.retry_after)
            return
        code = response.status_code
        if code == 404:
            state.allow_all = True
        elif not 200 <= code < 300:
            state.refused = unreadable(f"HTTP {code}", code)
        elif _is_html(response):
            state.refused = unreadable("it's a web page", code)
        elif not _looks_like_robots(response.text):
            state.refused = unreadable("it isn't a robots.txt", code)
        else:
            self._read_rules(response, state)

    def _get_robots(self, url: str, state: _HostState) -> httpx.Response:
        for _ in range(MAX_REDIRECTS + 1):
            # Workday answers 406 to a robots.txt request that only accepts JSON.
            response = self._request(url, state=state, accept="text/plain, */*;q=0.5" if state.strict else None)
            location = response.headers.get("Location")
            if response.status_code in REDIRECT_STATUSES and location:
                url = _redirected(url, location, response.status_code)
                continue
            return response
        raise FetchError(f"more than {MAX_REDIRECTS} redirects", url=url)

    @staticmethod
    def _read_rules(response: httpx.Response, state: _HostState) -> None:
        state.robots = RobotsRules(response.text)
        delay = state.robots.crawl_delay(ROBOTS_AGENT)
        if delay is not None:
            state.min_interval = max(state.min_interval, delay)

    def _wait_turn(self, state: _HostState, url: str) -> None:
        if state.min_interval > MAX_CRAWL_DELAY:
            raise FetchError(f"robots.txt asks for {state.min_interval:.0f} seconds between requests, so it was skipped", url=url)
        shared = (urlsplit(url).hostname or "").endswith(_SHARED_GAP)
        now = self._clock()
        wait = 0.0 if state.last_request is None else state.min_interval - (now - state.last_request)
        if shared and self._last_shared is not None:
            wait = max(wait, self.shared_interval - (now - self._last_shared))
        if wait > 0:
            self._nap(wait)
        self._check_time(url)
        state.last_request = self._clock()
        if shared:
            self._last_shared = state.last_request

    def _nap(self, seconds: float) -> None:
        if self.stop is None or self._sleep is not time.sleep:  # a test's own sleep
            self._sleep(seconds)
        else:
            self.stop.wait(seconds)

    def _check_time(self, url: str, late: float = 0.0) -> None:
        if self.stop is not None and self.stop.over(late):
            raise OutOfTime("there was no time left to read it", url=url)

    def _ask(self, url: str, body: dict | None, headers: dict | None, state: _HostState) -> httpx.Response:
        """One request, its answer read in full, but never for longer than `longest`."""
        if type(self._client) is not httpx.Client:  # one with rules of its own for reading a page (research/pages.py)
            return self._client.get(url, headers=headers) if body is None else self._client.post(url, json=body, headers=headers)
        began = self._clock()
        with self._client.stream("GET" if body is None else "POST", url, json=body, headers=headers) as response:
            if state.strict and response.status_code in BLOCK_STATUSES:
                response._content = b""  # a block, whatever its page says or however slowly it comes
                return response
            parts, size = [], 0
            for part in response.iter_bytes():
                parts.append(part)
                size += len(part)
                if size > limits.LARGEST_ANSWER:
                    raise FetchError(f"its answer was over {limits.LARGEST_ANSWER // 10**6} MB", url=url, status=response.status_code)
                self._check_time(url, late=limits.FINISH_S / 2)
                if self._clock() - began > self.longest:
                    self._failed(state)
                    raise OutOfTime(f"its answer took longer than {self.longest:.0f} seconds", url=url, status=response.status_code)
            response._content = b"".join(parts)  # what response.read() does, which has no such limit
        return response

    def _failed(self, state: _HostState) -> None:
        state.failures += 1
        if state.failures >= self.down_after:
            state.down = True

    def _request(
        self, url: str, *, state: _HostState, body: dict | None = None, accept: str | None = None
    ) -> httpx.Response:
        self._check_address(url)  # here too: robots.txt redirects come straight here
        attempt = 0
        while True:
            self._wait_turn(state, url)
            self.requests_made += 1
            try:
                response = self._ask(url, body, {"Accept": accept} if accept else None, state)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                # httpx's words for a broken redirect go on to quote it.
                why = str(exc).partition(":")[0] if isinstance(exc, httpx.RemoteProtocolError) else sites_only(str(exc))
                if attempt >= self.max_retries:
                    self._failed(state)
                    raise FetchError(f"network error after {attempt + 1} tries: {why}", url=url) from exc
                delay = self._backoff(attempt)
                log.info("network error on %s (%s); retrying in %.1fs", site_name(url), why, delay)
            else:
                if state.strict and (why := self._block_reason(response)):
                    asked = self._retry_after(response)
                    state.refused = Blocked(why, url=url, status=response.status_code, retry_after=asked)
                    log.warning(
                        "blocked at %s by %s: %s; Retry-After: %s",
                        datetime.now().strftime("%H:%M:%S"), site_name(url), why, "none" if asked is None else f"{min(asked, 9_999_999):.0f} s",
                    )  # fmt: skip
                    raise state.refused
                if response.status_code not in RETRY_STATUSES:
                    state.failures = 0
                    return response
                asked = self._retry_after(response)
                if asked is not None and asked > self.retry_after_cap:
                    state.refused = FetchError(
                        f"rate limited (HTTP {response.status_code}); server asked us to wait {asked:.0f}s",
                        url=url,
                        status=response.status_code,
                        retry_after=asked,
                    )
                    raise state.refused
                if attempt >= self.max_retries:
                    if response.status_code >= 500:
                        self._failed(state)
                    return response
                delay = asked if asked is not None else self._backoff(attempt)
                log.info("HTTP %s on %s; retrying in %.1fs", response.status_code, site_name(url), delay)
            self._nap(delay)
            attempt += 1

    def _backoff(self, attempt: int) -> float:
        return min(self.backoff_cap, self.backoff_base * (2**attempt)) + self._jitter()

    def _retry_after(self, response: httpx.Response) -> float | None:
        """Seconds the server asked us to wait (not capped), or None if it didn't say."""
        value = response.headers.get("Retry-After")
        if not value:
            return None
        try:
            seconds = float(value)
        except ValueError:
            try:
                parsed = email.utils.parsedate_to_datetime(value)
            except (TypeError, ValueError, OverflowError):
                return None
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            seconds = (parsed - datetime.now(UTC)).total_seconds()
        return max(0.0, seconds) if math.isfinite(seconds) else None


def _redirected(url: str, location: str, status: int) -> str:
    """The address a redirect points at. Raises FetchError when it isn't one ("https://[bad")."""
    try:
        target = urljoin(url, location)
        httpx.URL(target)
        _ = urlsplit(target).port
    except (ValueError, httpx.InvalidURL) as exc:
        raise FetchError("redirected to something that isn't an address", url=url, status=status) from exc
    return target


def feed_fetcher(**options: Any) -> PoliteFetcher:
    """The fetcher for reading job boards: the daily run's and the link checker's (add_company.py),
    so the two follow the same rules."""
    return PoliteFetcher(may_ask=is_board_address, **options)
