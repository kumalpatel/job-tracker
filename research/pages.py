"""Reading a company's site: up to 8 of its public pages, the ones that say what it does and who it wants.

robots.txt is followed strictly (one that can't be read means the site is left alone), nothing is retried
past a refusal, and the first one ends the reading. No cookies are kept and no page that asks for a password is used.
"""

from __future__ import annotations

import re
import signal
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urldefrag, urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup, CData, NavigableString, Tag

from job_tracker.fetch import USER_AGENT, Blocked, FetchError, PoliteFetcher, RobotsDisallowed, RobotsUnreadable
from job_tracker.models import tidy_text
from job_tracker.public_net import PublicTransport

from .site import may_ask, on_site

MAX_PAGES = 8
MAX_REQUESTS = 30
"""Of any kind: robots.txt, redirects and second tries too."""
MAX_BYTES = 1_000_000
PAGE_CHARS = 6000
"""Of a page's text, kept. Enough for any "About us"."""
USUAL = ("/about", "/company", "/careers")
LONGEST_S = 60.0
"""No new page is asked for after this."""
GIVE_UP_S = 90.0
"""And whatever is still being read is dropped after this: the tailor queue waits for drafting to finish."""
_SKIPPED = frozenset({"script", "style", "noscript", "template", "svg", "nav", "footer", "title", "select"})
_BLOCK_TAGS = frozenset({"p", "div", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "td", "section", "article", "header", "main", "blockquote", "figure", "button"})

State = Literal["read", "little", "blocked", "disallowed", "failed"]


@dataclass
class Page:
    url: str
    text: str


@dataclass
class Reading:
    state: State
    pages: list[Page] = field(default_factory=list)


class TooLong(Exception):
    pass


@contextmanager
def at_most(seconds: float) -> Iterator[None]:
    """Stops what's inside after so long, however slowly a server answers. Only in a program's main thread,
    where drafting, the daily run and Add a job read pages."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def stop(*_):
        raise TooLong

    before = signal.signal(signal.SIGALRM, stop)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


_CHARSET = re.compile(r"charset=[\"']?(utf-?8|utf-16|us-ascii|iso-8859-\d{1,2}|windows-125\d|shift_jis|euc-jp|euc-kr|gb18030|gbk|big5)\b", re.IGNORECASE)


class _Client(httpx.Client):
    """Reads at most MAX_BYTES of an answer, as text whatever charset it claims, and forgets cookies."""

    def get(self, url, *, headers=None):  # type: ignore[override]
        self.cookies.clear()
        with self.stream("GET", url, headers=headers) as r:
            if r.status_code in _REFUSED:  # its page says nothing more, and may never end
                return httpx.Response(r.status_code, headers=[(k, v) for k, v in r.headers.multi_items() if k.lower() == "retry-after"], request=r.request)
            body = bytearray()
            for chunk in r.iter_bytes(65_536):
                body += chunk
                if len(body) >= MAX_BYTES:
                    break
            kept = [(k, v) for k, v in r.headers.multi_items() if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")]
            kind = r.headers.get("Content-Type", "")
            named = _CHARSET.search(kind)
            try:
                text = bytes(body[:MAX_BYTES]).decode(named[1] if named else "utf-8", "replace")
            except LookupError:
                text = bytes(body[:MAX_BYTES]).decode("utf-8", "replace")
            kept = [(k, v) for k, v in kept if k.lower() != "content-type"] + [("Content-Type", f"{kind.partition(';')[0]}; charset=utf-8")]
            return httpx.Response(r.status_code, headers=kept, content=text.encode("utf-8", "replace"), request=r.request)


_REFUSED = frozenset({401, 403, 407, 429, 451})
_CHECK = re.compile(r"security check|just a moment|attention required|access denied|are you (?:a )?(?:human|robot)|verify(?:ing)? (?:that )?you(?:'re| are)|captcha|pardon our interruption|enable javascript and cookies", re.IGNORECASE)


def refusal(response: httpx.Response) -> str | None:
    """Why an answer means the site doesn't want to be read. A page that only talks about security checks
    isn't one: the words must be its title, or most of what it says."""
    if response.status_code in _REFUSED or response.headers.get("cf-mitigated"):
        return f"HTTP {response.status_code}"
    if "html" not in response.headers.get("Content-Type", "").lower():
        return None
    soup = BeautifulSoup(response.text, "html.parser")
    title = soup.title.get_text() if soup.title else ""
    text = soup.get_text(" ", strip=True)
    return "a security check" if _CHECK.search(title) or (len(text) < 800 and _CHECK.search(text)) else None


def page_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """For reading public web pages: a capped size, no cookies, 15 seconds at most, and never an address on
    this computer or the home network."""
    return _Client(headers={"User-Agent": USER_AGENT, "Accept": "text/html"}, timeout=15, transport=transport or PublicTransport())


def fetcher_for(site: str, transport: httpx.BaseTransport | None = None, **options) -> PoliteFetcher:
    client = page_client(transport)
    public = options.pop("public", None)
    ask = may_ask(site, public) if public else may_ask(site)
    return PoliteFetcher(client, max_retries=1, may_ask=ask, block_reason=refusal, **options)


_WANTED = (
    (re.compile(r"\b(?:about|mission|values|who we are|our story|what we do)\b"), 10),
    (re.compile(r"\b(?:products?|culture|principles|life at)\b"), 9),
    (re.compile(r"\b(?:company|platform|careers|how it works|features)\b"), 7),
    (re.compile(r"\b(?:solutions?|apps?|team|join us|why)\b"), 5),
    (re.compile(r"\bjobs\b"), 3),
)
_UNWANTED = re.compile(
    r"\b(?:log ?in|sign ?(?:in|up|on)|register|account|my|cart|checkout|subscribe|unsubscribe|privacy|terms|legal|cookies?|gdpr|licenses?|blog|news\w*|press|events?|"
    r"webinars?|podcast|support|help|docs|documentation|status|search|tags?|category|feed|demo|contact|download|investors?|sitemap|apply|share|print|leadership|management|board|locations?|resources?|partners?|customer stories|case stud(?:y|ies))\b"
)
_FILE = re.compile(r"\.(?!html?$|php$|aspx?$)[a-z0-9]{2,5}$", re.IGNORECASE)
_LOCALE = re.compile(r"^(?!en|us)[a-z]{2}(?:[-_][a-z]{2})?$", re.IGNORECASE)


def score_link(url: str, label: str, hints: Iterable[str]) -> int:
    """How likely a page is to say what the company does, makes, believes or wants. 0: don't read it."""
    path = urlsplit(url).path
    parts = [p for p in path.split("/") if p]
    if urlsplit(url).query or _FILE.search(path) or (parts and _LOCALE.match(parts[0])):
        return 0
    host = (urlsplit(url).hostname or "").split(".")[:-2]
    where = re.sub(r"[^a-z0-9]+", " ", f"{' '.join(host)} {path}".lower().removeprefix("www ")).strip()  # careers.acme.com is about careers
    if _UNWANTED.search(where) or (len(parts) > 1 and parts[0].lower() in ("careers", "jobs")):  # another job's posting
        return 0
    says = " ".join(re.findall(r"[a-z0-9]+", label.lower()))
    points = max((n for pattern, n in _WANTED if pattern.search(where)), default=0)
    if len(says.split()) <= 4:  # a menu's words, not a teaser's
        points = max(points, *(n - 1 for pattern, n in _WANTED if pattern.search(says)), 0)
    if any(h in f"{where} {says}".split() for h in hints):
        points += 6
    points -= 2 * max(0, len(parts) - 1)
    return points if points >= 3 else 0


def _parse(response: httpx.Response) -> tuple[BeautifulSoup, bool]:
    soup = BeautifulSoup(response.text, "html.parser")
    return soup, soup.find("input", attrs={"type": "password"}) is not None


def page_text(soup: BeautifulSoup) -> str:
    """What a reader sees, without menus and footers."""
    out: list[str] = []
    # One pass, and no recursion: a page can hold a hundred thousand tags, or nest them that deep.
    todo: list[Tag | NavigableString | str] = [soup]
    while todo:
        at = todo.pop()
        if isinstance(at, Tag):
            if at.name in _SKIPPED or at.has_attr("hidden") or at.get("aria-hidden") == "true":
                continue
            if at.name == "br":
                out.append("\n")
                continue
            block = at.name in _BLOCK_TAGS
            if block:
                out.append("\n")
                todo.append("\n")
            todo.extend(reversed(at.contents))
        elif type(at) in (NavigableString, CData, str):  # not a comment or a doctype
            out.append(at)
    return tidy_text("".join(out))[:PAGE_CHARS]


def read_site(starts: list[str], site: str, fetcher: PoliteFetcher, hints: Iterable[str] = (), clock: Callable[[], float] = time.monotonic) -> Reading:
    """The pages worth reading, best first. `starts`: where to begin (tried in turn until one answers)."""
    pages: list[Page] = []
    try:
        with at_most(GIVE_UP_S):
            return _read(starts, site, fetcher, {h.lower() for h in hints}, clock, pages)
    except TooLong:
        return Reading("read" if pages else "failed", pages)


def _read(starts: list[str], site: str, fetcher: PoliteFetcher, hints: set[str], clock: Callable[[], float], pages: list[Page]) -> Reading:
    waiting: dict[str, int] = {}
    seen: set[str] = set()
    read_parts: Counter[str] = Counter()
    usual: list[str] = []
    asked = 0
    state: State = "failed"
    began = clock()
    todo = list(starts)
    while asked < MAX_PAGES and fetcher.requests_made < MAX_REQUESTS and clock() - began < LONGEST_S:
        if not pages and todo:
            url = todo.pop(0)
        elif waiting:
            # A site with fifty product pages still leaves room for "About us".
            url = max(waiting, key=lambda u: waiting[u] - 3 * read_parts[_first_part(u)])
            del waiting[url]
        else:
            break
        if _same(url) in seen:
            continue
        seen.add(_same(url))
        before = fetcher.requests_made
        try:
            response = fetcher.get_page(url)
            asked += 1
        except Blocked:
            return Reading("blocked", pages)
        except RobotsUnreadable:  # down, or this address of it is: the one with www. may not be
            asked += 1
            seen.discard(_same(url))
            continue
        except RobotsDisallowed:
            # Another page may be allowed, but not when the way in isn't. One that redirects here was asked for.
            asked += fetcher.requests_made > before
            if not pages:
                state = "disallowed"
                break
            continue
        except (FetchError, httpx.HTTPError, httpx.InvalidURL, ValueError):
            asked += 1
            seen.discard(_same(url))
            continue
        final = str(response.url)
        if _same(final) != _same(url) and _same(final) in seen:  # a redirect to a page already read
            continue
        seen.add(_same(final))
        if response.status_code >= 400 or "html" not in response.headers.get("Content-Type", "").lower():
            continue
        soup, private = _parse(response)
        if private:
            continue
        for a in soup.find_all("a", href=True):
            try:
                link = urldefrag(urljoin(final, a["href"])).url
            except ValueError:
                continue
            if on_site(link, site) and _same(link) not in seen and (n := score_link(link, a.get_text(" ", strip=True)[:80], hints)):
                waiting[link] = max(n, waiting.get(link, 0))
        if not pages:
            waiting.update({u: 8 for u in todo[:1] if _same(u) not in seen})  # the home page, after a link to another one
            usual = [urljoin(final, p) for p in USUAL]
        if len(pages) < 2 and not any(n >= 7 for n in waiting.values()):
            # A menu that only shows up in a browser: try where these pages usually are.
            waiting.update({u: 4 for u in usual if on_site(u, site) and _same(u) not in seen})
        read_parts[_first_part(final)] += 1
        pages.append(Page(final, page_text(soup)))
    return Reading("read" if pages else state, pages)


def _same(url: str) -> str:
    parts = urlsplit(url)
    return f"{(parts.hostname or '').removeprefix('www.')}{parts.path.rstrip('/')}?{parts.query}"


def _first_part(url: str) -> str:
    return next((p for p in urlsplit(url).path.split("/") if p), urlsplit(url).hostname or "")
