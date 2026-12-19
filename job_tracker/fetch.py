"""Polite HTTP for collectors: one place that rate-limits, retries, checks robots.txt and caches.

One `PoliteFetcher` lives for one run, so its cache, robots rules and host health are per run.

robots.txt status handling follows RFC 9309 (not Python's `urllib.robotparser.read()`):
- 2xx: the rules apply.
- 4xx (including 401/403): no rules, everything allowed. Ashby's API host answers 401 here.
- 429, 5xx or unreachable: assume everything is disallowed for this run.
Rule matching uses `RobotFileParser.can_fetch`: first matching rule wins, plain path prefixes only
(no `*` / `$` wildcards). Fine for the four ATS hosts today; revisit when discovery adds new hosts.

Redirects are followed by hand (at most 5), so every hop gets its own host's robots check and
rate limit.
"""

from __future__ import annotations

import email.utils
import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

log = logging.getLogger(__name__)

USER_AGENT = "job-tracker/0.1 (personal job search; non-commercial)"
ROBOTS_AGENT = "job-tracker"
"""The token matched against robots.txt `User-agent:` lines."""

MAX_REDIRECTS = 5


class FetchError(Exception):
    def __init__(self, message: str, *, url: str, status: int | None = None):
        super().__init__(message)
        self.url = url
        self.status = status


class BoardNotFound(FetchError):
    """404: the company slug doesn't exist on this ATS (or the board was removed)."""


class RobotsDisallowed(FetchError):
    """robots.txt says we may not fetch this URL."""


class HostDown(FetchError):
    """The host failed repeatedly earlier in this run, so it is skipped for the rest of it."""


class Fetcher(Protocol):
    def get_json(self, url: str) -> Any: ...


class RedirectResolver(Protocol):
    def redirect_target(self, url: str) -> tuple[int, str | None]: ...


@dataclass
class _HostState:
    robots: RobotFileParser | None = None
    allow_all: bool = False
    disallow_all: bool = False
    min_interval: float = 1.0
    last_request: float | None = None
    failures: int = 0
    """Requests in a row that ended in a network error or a 5xx after all retries."""
    down: bool = False


RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})


class PoliteFetcher:
    """GET JSON politely.

    - At most one request per `min_interval` seconds per host (raised to robots.txt Crawl-delay).
    - Retries 429 / 5xx / timeouts / connection errors up to `max_retries` times with exponential
      backoff and jitter, and honours Retry-After. If the server asks to wait longer than
      `retry_after_cap`, we stop and report it instead of retrying early.
    - After `down_after` failed requests in a row, a host is skipped for the rest of the run, so a
      dead API costs a couple of minutes, not one timeout cycle per board.
    - Successful responses are cached by URL for the life of this fetcher.
    """

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        min_interval: float = 1.0,
        max_retries: int = 3,
        backoff_base: float = 1.0,
        backoff_cap: float = 30.0,
        retry_after_cap: float = 60.0,
        down_after: int = 2,
        timeout: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[], float] = lambda: random.uniform(0, 0.5),
    ):
        self._owns_client = client is None
        self._client = client or httpx.Client(
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            timeout=timeout,
        )
        self._client.headers["User-Agent"] = USER_AGENT
        self._client.follow_redirects = False  # followed by hand in _get, hop by hop
        self.min_interval = min_interval
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.backoff_cap = backoff_cap
        self.retry_after_cap = retry_after_cap
        self.down_after = down_after
        self._clock = clock
        self._sleep = sleep
        self._jitter = jitter
        self._hosts: dict[str, _HostState] = {}
        self._cache: dict[str, Any] = {}
        self.requests_made = 0

    # ---------- public ----------

    def get_json(self, url: str) -> Any:
        if url in self._cache:
            log.debug("cache hit %s", url)
            return self._cache[url]
        response = self._get(url)
        if response.status_code == 404:
            raise BoardNotFound("board not found (404)", url=url, status=404)
        if response.status_code >= 400:
            raise FetchError(f"HTTP {response.status_code}", url=url, status=response.status_code)
        try:
            data = response.json()
        except ValueError as exc:
            raise FetchError(f"response was not JSON: {exc}", url=url, status=response.status_code) from exc
        self._cache[url] = data
        return data

    def redirect_target(self, url: str) -> tuple[int, str | None]:
        """One request, without following redirects: (status, absolute Location or None). For short
        links (grnh.se), where all we need is where they point. Same politeness as get_json (robots,
        rate limit, retries, host health), and cached. Raises FetchError like get_json."""
        key = f"redirect:{url}"
        if key in self._cache:
            return self._cache[key]
        state = self._host(url)
        if state.down:
            raise HostDown(f"{self._origin(url)} kept failing; skipped for the rest of this run", url=url)
        if not self.allowed(url):
            raise RobotsDisallowed(f"robots.txt disallows {url}", url=url)
        response = self._request(url, state=state)
        if response.status_code in RETRY_STATUSES:
            raise FetchError(f"HTTP {response.status_code}", url=url, status=response.status_code)
        location = response.headers.get("Location")
        target = urljoin(url, location) if response.status_code in REDIRECT_STATUSES and location else None
        result = (response.status_code, target)
        self._cache[key] = result
        return result

    def allowed(self, url: str) -> bool:
        state = self._host(url)
        if state.disallow_all:
            return False
        if state.allow_all or state.robots is None:
            return True
        return state.robots.can_fetch(ROBOTS_AGENT, url)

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

    def _host(self, url: str) -> _HostState:
        origin = self._origin(url)
        state = self._hosts.get(origin)
        if state is None:
            state = _HostState(min_interval=self.min_interval)
            self._hosts[origin] = state
            self._load_robots(origin, state)
        return state

    def _get(self, url: str) -> httpx.Response:
        """GET with retries, following redirects by hand so each hop is checked and rate-limited."""
        for _ in range(MAX_REDIRECTS + 1):
            state = self._host(url)
            if state.down:
                raise HostDown(f"{self._origin(url)} kept failing; skipped for the rest of this run", url=url)
            if not self.allowed(url):
                raise RobotsDisallowed(f"robots.txt disallows {url}", url=url)
            response = self._request(url, state=state)
            location = response.headers.get("Location")
            if response.status_code in REDIRECT_STATUSES and location:
                url = urljoin(url, location)
                continue
            return response
        raise FetchError(f"more than {MAX_REDIRECTS} redirects", url=url)

    def _load_robots(self, origin: str, state: _HostState) -> None:
        robots_url = f"{origin}/robots.txt"
        try:
            # Robots redirects are followed too (RFC 9309), without a robots check of their own.
            response = self._get_robots(robots_url, state)
        except FetchError as exc:
            log.warning("robots.txt unreachable for %s (%s); treating host as disallowed this run", origin, exc)
            state.disallow_all = True
            return
        code = response.status_code
        if 200 <= code < 300:
            parser = RobotFileParser(robots_url)
            parser.parse(response.text.splitlines())
            state.robots = parser
            delay = parser.crawl_delay(ROBOTS_AGENT)
            if delay is not None:
                try:
                    state.min_interval = max(state.min_interval, float(delay))
                except (TypeError, ValueError):
                    pass
        elif 400 <= code < 500 and code != 429:
            state.allow_all = True
        else:
            log.warning("robots.txt for %s answered HTTP %s; treating host as disallowed this run", origin, code)
            state.disallow_all = True

    def _get_robots(self, url: str, state: _HostState) -> httpx.Response:
        for _ in range(MAX_REDIRECTS + 1):
            response = self._request(url, state=state)
            location = response.headers.get("Location")
            if response.status_code in REDIRECT_STATUSES and location:
                url = urljoin(url, location)
                continue
            return response
        raise FetchError(f"more than {MAX_REDIRECTS} redirects", url=url)

    def _wait_turn(self, state: _HostState) -> None:
        if state.last_request is not None:
            wait = state.min_interval - (self._clock() - state.last_request)
            if wait > 0:
                self._sleep(wait)
        state.last_request = self._clock()

    def _failed(self, state: _HostState) -> None:
        state.failures += 1
        if state.failures >= self.down_after:
            state.down = True

    def _request(self, url: str, *, state: _HostState) -> httpx.Response:
        attempt = 0
        while True:
            self._wait_turn(state)
            self.requests_made += 1
            try:
                response = self._client.get(url)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt >= self.max_retries:
                    self._failed(state)
                    raise FetchError(f"network error after {attempt + 1} tries: {exc}", url=url) from exc
                delay = self._backoff(attempt)
                log.info("network error on %s (%s); retrying in %.1fs", url, exc, delay)
            else:
                if response.status_code not in RETRY_STATUSES:
                    state.failures = 0
                    return response
                asked = self._retry_after(response)
                if asked is not None and asked > self.retry_after_cap:
                    raise FetchError(
                        f"rate limited (HTTP {response.status_code}); server asked us to wait {asked:.0f}s",
                        url=url,
                        status=response.status_code,
                    )
                if attempt >= self.max_retries:
                    if response.status_code >= 500:
                        self._failed(state)
                    return response
                delay = asked if asked is not None else self._backoff(attempt)
                log.info("HTTP %s on %s; retrying in %.1fs", response.status_code, url, delay)
            self._sleep(delay)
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
            except (TypeError, ValueError):
                return None
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            seconds = (parsed - datetime.now(UTC)).total_seconds()
        return max(0.0, seconds)
