"""Reading one job Kumal was sent: from its link, or from text he pasted (docs/ADD_JOB_PLAN.md).

- A link to a job system the tracker reads (Greenhouse, Lever, Ashby, Workable, Workday) uses that
  system's public data, through the feed's own fetcher and its collectors' own parsing.
- Any other link: the page is opened once, strictly (research/pages.py: robots.txt has to be readable,
  the first refusal ends it, no cookies, never an address on this computer or the home network), and only
  its public job data is used (the schema.org JobPosting block many career pages carry).
- LinkedIn and Indeed are never opened, wherever a redirect goes.
- Pasted text is read by plain rules, on this Mac. What they can't tell is left empty, never guessed.

Nothing here saves anything, and nothing is sent to Claude. A page's words are data only.
"""

from __future__ import annotations

import html
import json
import math
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from typing import Any, Literal
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

import httpx
from bs4 import BeautifulSoup

from research.pages import page_client, refusal
from research.site import NEVER

from . import filters
from .collectors import ashby, greenhouse, lever, workable, workday
from .collectors._common import as_number, as_str, require_list, slug_path
from .discovery import BoardRef, is_indeed, is_short_link, parse_board_url, posting_ref
from .fetch import (
    BLOCK_STATUSES,
    AddressRefused,
    Blocked,
    BoardNotFound,
    FetchError,
    PoliteFetcher,
    RobotsDisallowed,
    RobotsUnavailable,
    RobotsUnreadable,
    feed_fetcher,
)
from .models import (
    UNKNOWN_COMPANY,
    CollectorError,
    NormalizedJob,
    SalaryPeriod,
    clean_title,
    html_to_text,
    mentions_remote,
    normalize_employment_type,
    same_posting,
    tidy_text,
    to_utc_iso,
    unique_locations,
)
from .public_net import PublicTransport, is_public

MAX_LINK = 2000
MAX_TEXT = 60_000
"""Characters of a posting's text kept. The longest real ones are far shorter."""
MIN_TEXT = 200
"""What tailoring needs (tailor/jobinput.py MIN_DESCRIPTION; a test keeps them equal)."""

Why = Literal["not_a_link", "linkedin", "indeed", "whole_board", "refused", "no_data", "gone", "no_answer", "too_short"]


class CantRead(Exception):
    """Why a link or text gave no job. The dashboard has the words for each."""

    def __init__(self, why: Why, *, blocked: bool = False, retry_after: float | None = None):
        super().__init__(why)
        self.why: Why = why
        self.blocked = blocked
        """The site refused us, and may have said for how long (seconds)."""
        self.retry_after = retry_after


@dataclass(frozen=True)
class Posting:
    job: NormalizedJob
    how: str
    """The job system's name, "page" or "text"."""
    board: str | None = None
    """The company's board there, when it's on a job system."""
    ends_at: str | None = None
    """The day the page says the posting ends."""
    checkable: bool = True
    """Whether its own posting can be asked later if it's still open."""
    guessed: tuple[str, ...] = ()
    """Fields worked out from the link, not said by the posting ("company")."""


def tidy_link(link: str) -> str:
    """The link as an address, or CantRead. Browsers hide "https://", so one without it is fine."""
    url = link.strip()
    if re.search(r"[\s<>]", url) and len(inside := re.findall(r"https?://[^\s<>\"]+", url)) == 1:
        url = inside[0].rstrip(".,;:!?)'\"")  # "Check this out: https://..."
    if not re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", url) or re.match(r"[^/:]+:\d", url):
        url = f"https://{url}"
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        _ = parts.port
    except ValueError:
        raise CantRead("not_a_link") from None
    if not host.isascii():
        # The way a browser reads it ("linkedin。com" is linkedin.com), so what's checked is what's asked.
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            raise CantRead("not_a_link") from None
        url = urlunsplit(parts._replace(netloc=host if parts.port is None else f"{host}:{parts.port}")) if "@" not in parts.netloc else url
    if len(url) > MAX_LINK or parts.scheme not in ("http", "https") or "." not in host or re.search(r"\s", url) or "@" in parts.netloc:
        raise CantRead("not_a_link")
    return url


_TRACKING = re.compile(r"^(?:utm_.+|gh_src|lever-.+|referrer|fbclid|gclid|trk|trackingId|refId)$", re.IGNORECASE)


def plain_link(url: str) -> str:
    """Without what a share adds to it (utm_source and the like), so the same link is the same text. What may be
    the job's own number stays: "?ref=100", and a "#/job/1" that is the page's address."""
    parts = urlsplit(url)
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _TRACKING.match(k)])
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), query, parts.fragment if parts.fragment.startswith(("/", "!")) else ""))


def never_opened(url: str) -> Why | None:
    """LinkedIn and Indeed. A company of that name can still have a board on a job system."""
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    if parse_board_url(url) is not None or is_short_link(url):
        return None
    if "linkedin" in host.split(".") or any(host == d or host.endswith(f".{d}") for d in NEVER):
        return "linkedin"
    return "indeed" if is_indeed(host) else None


# ---------------- From a link ----------------


def one_try_fetcher() -> PoliteFetcher:
    return feed_fetcher(max_retries=0, timeout=15.0, transport=PublicTransport())


class _Elsewhere(Exception):
    """A page led to an address someone else reads: a job system's, or one that's never opened."""

    def __init__(self, url: str):
        super().__init__("led elsewhere")  # not the address: this can end up in a log
        self.url = url


def read_link(
    link: str,
    *,
    board_fetcher: Callable[[], PoliteFetcher] = one_try_fetcher,
    page_fetcher: Callable[[Callable[[str], bool]], PoliteFetcher] | None = None,
    board_of_site: Callable[[str], str | None] = lambda host: None,
) -> Posting:
    """The job a link leads to, or CantRead. `board_of_site`: the Greenhouse board a company's own
    pages belong to, if the database knows one."""
    url = tidy_link(link)
    with board_fetcher() as boards:
        for _ in range(3):  # a short link, or a page that leads to a job system
            if why := never_opened(url):
                raise CantRead(why)
            if is_short_link(url) or _bare_workable(url):
                url = _where_to(boards, url)
                continue
            ref = parse_board_url(url)
            if ref is not None:
                return read_board(ref, url, boards)
            named = posting_ref(url)
            if named and (slug := board_of_site((urlsplit(url).hostname or "").lower())):
                try:
                    return read_board(BoardRef("greenhouse", slug, named[1]), url, boards)
                except CantRead as exc:
                    if exc.why != "gone":
                        raise
            try:
                return read_page(url, page_fetcher or _page_fetcher)
            except _Elsewhere as led:
                url = led.url
    raise CantRead("no_answer")


def _bare_workable(url: str) -> bool:
    """apply.workable.com/j/{code}: names the job but not the company."""
    parts = urlsplit(url)
    return (parts.hostname or "").lower() == "apply.workable.com" and parts.path.startswith("/j/")


def _where_to(fetcher: PoliteFetcher, url: str) -> str:
    try:
        status, target = fetcher.redirect_target(url)
    except FetchError as exc:
        raise _cant(exc) from exc
    if target is None or target == url:
        raise CantRead("gone" if status in (404, 410) else "refused" if status in BLOCK_STATUSES else "no_answer")
    return target


def _cant(exc: Exception) -> CantRead:
    status = exc.status if isinstance(exc, FetchError) else None
    if isinstance(exc, BoardNotFound) or status in (404, 410):
        return CantRead("gone")
    if isinstance(exc, RobotsUnavailable):
        return CantRead("no_answer")
    if isinstance(exc, RobotsUnreadable):
        # A robots.txt that can't be read isn't permission; one that timed out may work later.
        return CantRead("no_answer" if status is None and "no answer" in str(exc) else "refused")
    if isinstance(exc, (Blocked, RobotsDisallowed)) or status in (401, 403, 407, 429, 451):
        return CantRead("refused", blocked=isinstance(exc, Blocked), retry_after=exc.retry_after if isinstance(exc, FetchError) else None)
    return CantRead("no_data" if isinstance(exc, (CollectorError, AddressRefused)) else "no_answer")


def read_board(ref: BoardRef, url: str | None, fetcher: PoliteFetcher, *, look_closer: bool = True) -> Posting:
    """One posting from a job system's public data. `look_closer`: when a Workday site's own search doesn't
    list the job, open its page too before calling it gone (never while checking if it closed)."""
    if not ref.job_id:
        raise CantRead("whole_board")
    try:
        if ref.ats == "workday":
            return _workday(ref, url, fetcher, look_closer)
        job = {"greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby, "workable": _workable}[ref.ats](ref, fetcher)
    except (FetchError, CollectorError) as exc:
        raise _cant(exc) from exc
    if job is None:
        raise CantRead("gone")
    guessed = ("company",) if job.company == ref.slug else ()
    if guessed:
        job = replace(job, company=name_from(ref.slug))
    return Posting(_capped(job), ref.ats, ref.slug, guessed=guessed)


def name_from(slug: str) -> str:
    """"acme-robotics" → "Acme Robotics": for a job system that doesn't say the company's name."""
    words = re.sub(r"[-_.]+", " ", re.split(r"[./]", slug)[0] if "/" in slug else slug).split()
    return " ".join(w if any(c.isupper() for c in w) else w.capitalize() for w in words) or slug


def _greenhouse(ref: BoardRef, fetcher: PoliteFetcher) -> NormalizedJob | None:
    raw = fetcher.get_json(f"{greenhouse.BASE}/{slug_path(ref.slug)}/jobs/{ref.job_id}?content=true&pay_transparency=true")
    return greenhouse.parse_job(raw, ref.slug, None)


def _lever(ref: BoardRef, fetcher: PoliteFetcher) -> NormalizedJob | None:
    raw = fetcher.get_json(f"{lever.BASE}/{slug_path(ref.slug)}/{quote(ref.job_id or '', safe='')}?mode=json")
    return lever.parse_job(raw, ref.slug, None)


def _ashby(ref: BoardRef, fetcher: PoliteFetcher) -> NormalizedJob | None:
    """Ashby's public data is the whole board; the job is picked out of it. One that's kept off the board's
    own page can still be sent as a link, so it counts here."""
    for raw in require_list(fetcher.get_json(ashby.board_url(ref.slug)), "jobs", "ashby"):
        if isinstance(raw, dict) and str(raw.get("id", "")).lower() == (ref.job_id or "").lower():
            return ashby.parse_job({**raw, "isListed": True}, ref.slug, None)
    return None


def _workable(ref: BoardRef, fetcher: PoliteFetcher) -> NormalizedJob | None:
    data = fetcher.get_json(workable.board_url(ref.slug))
    name = (as_str(data.get("name")) if isinstance(data, dict) else None) or ref.slug
    for raw in require_list(data, "jobs", "workable"):
        if isinstance(raw, dict) and str(raw.get("shortcode", "")).lower() == (ref.job_id or "").lower():
            return workable.parse_job(raw, ref.slug, name)
    return None


def _workday(ref: BoardRef, url: str | None, fetcher: PoliteFetcher, look_closer: bool) -> Posting:
    """Found through the site's own public search, by its number. A closed Workday job answers 403 at its own
    address, the same as a block, so that address is only asked for a job the search lists (or, once, for
    one it doesn't: some sites' searches may not know numbers)."""
    try:
        site = workday.parse_slug(ref.slug)
    except ValueError:
        raise CantRead("no_data") from None
    for page in (site.public_url, f"{site.public_url}job/"):
        fetcher.require_allowed(page, strict=True)
    number = (ref.job_id or "").partition("/")[2]
    body = {"appliedFacets": {}, "limit": workday.PAGE_SIZE, "offset": 0, "searchText": re.sub(r"(?<=\d{4})-\d{1,2}$", "", number)}
    found = fetcher.post_json(f"{site.api}/jobs", body, strict=True)
    rows = [r for r in require_list(found, "jobPostings", "workday") if isinstance(r, dict) and workday.job_path(r)]
    key_of = lambda r: workday.job_key(site.tenant, workday.job_path(r) or "") or ""  # noqa: E731
    wanted = f"{site.tenant.lower()}/{number}"
    row = next((r for r in rows if key_of(r).lower() == wanted.lower()), None) or next(
        (r for r in rows if same_posting(key_of(r), wanted)), None
    )
    listed = row is not None
    path = workday.job_path(row) if row else _workday_path(url) if look_closer else None
    if path is None:
        raise CantRead("gone")
    try:
        detail = fetcher.get_json(site.api + workday.quoted(path), strict=True)
    except Blocked as exc:
        if not listed and exc.status == 403 and "security check" not in str(exc):
            raise CantRead("gone") from exc
        raise
    company = as_str((detail.get("hiringOrganization") or {}).get("name")) if isinstance(detail, dict) and isinstance(detail.get("hiringOrganization"), dict) else None
    key = workday.job_key(site.tenant, path) or wanted
    job = workday.from_page(site, detail, row or {"title": number}, path, key, company or name_from(site.tenant), False)
    # Workday's "company" is often a legal entity ("120 Acme Inc."), so its name is always worth a look.
    return Posting(_capped(job), "workday", ref.slug, checkable=listed, guessed=("company",))


def _workday_path(url: str | None) -> str | None:
    """The posting's path from its link: ".../External/job/Phoenix/Analyst_R1/apply" → "/job/Phoenix/Analyst_R1"."""
    segs = [unquote(s) for s in urlsplit(url or "").path.split("/") if s]
    if "job" not in segs:
        return None
    path = segs[segs.index("job") :]
    while path and "_" not in path[-1]:
        path = path[:-1]
    return "/" + "/".join(path) if len(path) > 1 and ".." not in path else None


# ---------------- Another site's page ----------------


def _page_fetcher(may_ask: Callable[[str], bool]) -> PoliteFetcher:
    return PoliteFetcher(page_client(), max_retries=0, may_ask=may_ask, block_reason=refusal)


def read_page(url: str, make_fetcher: Callable[[Callable[[str], bool]], PoliteFetcher] | None = None, *, public: Callable[[str], bool] = is_public) -> Posting:
    """The job a page's own public job data describes. Raises _Elsewhere when it leads to a job system."""
    led_to: list[str] = []

    def may_ask(address: str) -> bool:
        try:
            parts = urlsplit(address)
            host, port = (parts.hostname or "").lower(), parts.port
        except ValueError:
            return False
        if address != start and (parse_board_url(address) or never_opened(address) or is_short_link(address)):
            led_to.append(address)
            return False
        return host.isascii() and parts.scheme == "https" and port in (None, 443) and "@" not in parts.netloc and public(host)

    parts = urlsplit(url)
    if parts.port not in (None, 80, 443):
        raise CantRead("no_data")
    start = urlunsplit(("https", parts.hostname or "", parts.path or "/", parts.query, ""))
    with (make_fetcher or _page_fetcher)(may_ask) as fetcher:
        try:
            response = fetcher.get_page(start)
        except AddressRefused as exc:
            if led_to:
                raise _Elsewhere(led_to[0]) from exc
            raise CantRead("no_answer") from exc
        except (FetchError, httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
            raise _cant(exc) from exc
    if response.status_code in (404, 410):
        raise CantRead("gone")
    if response.status_code >= 400:
        raise CantRead("no_answer")
    soup = BeautifulSoup(response.text, "html.parser")
    found = _job_data(soup)
    if found is None:
        # A company page that shows a Greenhouse job inside it names its board.
        named, board = posting_ref(url), re.search(r"greenhouse\.io/embed/job_board(?:/js)?\?for=([A-Za-z0-9_-]+)", response.text)
        if named and named[0] == "greenhouse" and board:
            raise _Elsewhere(f"https://boards.greenhouse.io/{board[1]}/jobs/{named[1]}")
        raise CantRead("no_data")
    return _from_job_data(found, plain_link(url))


def _walk(value: Any, depth: int = 0) -> Iterator[dict]:
    if depth > 6:
        return
    if isinstance(value, list):
        for v in value:
            yield from _walk(v, depth + 1)
    elif isinstance(value, dict):
        kinds = value.get("@type")
        if "JobPosting" in (str(k).rsplit("/", 1)[-1] for k in (kinds if isinstance(kinds, list) else [kinds])):
            yield value
        else:
            for v in value.values():
                yield from _walk(v, depth + 1)


def _job_data(soup: BeautifulSoup) -> dict | None:
    """The page's one JobPosting. A page with several is a list, not a job."""
    found: list[dict] = []
    for tag in soup.find_all("script", type=re.compile(r"^application/ld\+json", re.IGNORECASE)):
        try:
            found += _walk(json.loads(tag.get_text(), strict=False))
        except (ValueError, RecursionError):
            continue
    found = [j for j in found if clean_title(j.get("title")) or clean_title(j.get("name"))]
    different = {(clean_title(j.get("title")) or clean_title(j.get("name")), str(j.get("identifier"))) for j in found}
    return found[0] if len(different) == 1 else None


_PERIODS: dict[str, SalaryPeriod] = {"YEAR": "year", "MONTH": "month", "WEEK": "week", "DAY": "day", "HOUR": "hour"}


def _first(value: Any) -> Any:
    return value[0] if isinstance(value, list) and value else value


def _words(value: Any) -> str | None:
    text = as_str(_first(value))
    return re.sub(r"\s+", " ", html.unescape(text)).strip()[:200] or None if text else None


def _from_job_data(raw: dict, link: str) -> Posting:
    org = _first(raw.get("hiringOrganization"))
    company = _words(org.get("name")) if isinstance(org, dict) else _words(org)
    places = []
    where = raw.get("jobLocation")
    for place in where if isinstance(where, list) else [where]:
        address = _first(place.get("address")) if isinstance(place, dict) else place
        if isinstance(address, dict):
            country = address.get("addressCountry")
            country = _words(country.get("name") if isinstance(country, dict) else country)
            city, region = _words(address.get("addressLocality")), _words(address.get("addressRegion"))
            in_us = (country or "").upper() in ("", "US", "USA", "UNITED STATES", "UNITED STATES OF AMERICA")
            places.append(", ".join(p for p in (city, region, None if in_us and (city or region) else country) if p))
        else:
            places.append(_words(address) or "")
    kinds = raw.get("jobLocationType")
    remote = any("TELECOMMUTE" in str(k).upper() for k in (kinds if isinstance(kinds, list) else [kinds]))
    locations = unique_locations(places)
    kind = raw.get("employmentType")
    description = as_str(raw.get("description")) or ""
    lo, hi, currency, period = _job_data_pay(_first(raw.get("baseSalary")))
    title = clean_title(html.unescape(as_str(raw.get("title")) or as_str(raw.get("name")) or "")) or ""
    job = NormalizedJob(
        source="added", ats=None, external_id=link, company=company or "", title=title,
        locations=locations, remote=remote or mentions_remote(*locations),
        employment_type=normalize_employment_type(" ".join(str(k) for k in kind) if isinstance(kind, list) else as_str(kind)),
        salary_min=lo, salary_max=hi, salary_currency=currency, salary_period=period,
        posted_at=to_utc_iso(as_str(raw.get("datePosted"))), url=link, apply_url=link,
        description=html_to_text(description, unescape_first="&lt;" in description),
    )  # fmt: skip
    return Posting(_capped(job), "page", ends_at=to_utc_iso(as_str(raw.get("validThrough"))))


def _job_data_pay(raw: Any) -> tuple[float | None, float | None, str | None, SalaryPeriod | None]:
    if not isinstance(raw, dict):
        return None, None, None, None
    value = _first(raw.get("value"))
    inner = value if isinstance(value, dict) else raw

    def number(v: Any) -> float | None:
        if isinstance(v, str):
            v = v.replace(",", "").replace("$", "").strip()
            v = float(v) if re.fullmatch(r"\d+(?:\.\d+)?", v) else None
        n = as_number(v)
        return n if n is not None and math.isfinite(n) and n > 0 else None

    single = number(inner.get("value")) if isinstance(value, dict) else number(value)
    lo, hi = number(inner.get("minValue")) or single, number(inner.get("maxValue")) or single
    if not lo and not hi:
        return None, None, None, None
    unit = (as_str(inner.get("unitText")) or as_str(raw.get("unitText")) or "").upper()
    period = next((p for name, p in _PERIODS.items() if unit.startswith(name)), None) or greenhouse._guess_period(hi or lo or 0)
    return lo or None, hi or None, as_str(raw.get("currency")) or as_str(inner.get("currency")) or "USD", period


def _capped(job: NormalizedJob) -> NormalizedJob:
    return replace(job, title=job.title[:300], company=job.company[:200], locations=job.locations[:30], description=job.description[:MAX_TEXT])


# ---------------- Pay, as people write it ----------------

_NUMBER = r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s?([kK])?"
_PER = r"(?:\s*(?:/|per|an?|each)?\s*(year|yr|annum|annually|yearly|hour|hourly|hr|month|monthly|mo|week|weekly|wk|day|daily)\b\.?)?"
_PAY = re.compile(rf"([$€£])\s?{_NUMBER}(?:\s?USD)?{_PER}(?:\s*(?:-|–|—|to|and)\s*[$€£]?\s?{_NUMBER}(?:\s?USD)?{_PER})?", re.IGNORECASE)
_CURRENCY = {"$": "USD", "€": "EUR", "£": "GBP"}

Pay = tuple[float, float, str, SalaryPeriod | None]


def _pay_of(m: re.Match[str]) -> Pay | None:
    sign, a, ka, pa, b, kb, pb = m.groups()
    if any(n and re.search(r"\.\d{3}$", n) for n in (a, b)):
        return None  # "€50.000": written the European way
    lo = float(a.replace(",", ""))
    hi = float(b.replace(",", "")) if b else lo
    if ka or (kb and lo < 1000):
        lo *= 1000
    if kb or (ka and b and hi < 1000):
        hi *= 1000
    if not b:
        hi = lo
    if lo <= 1 or hi < lo:
        return None
    word = (pb or pa or "").lower()
    period: SalaryPeriod | None = next(
        (p for start, p in (("y", "year"), ("an", "year"), ("h", "hour"), ("mo", "month"), ("w", "week"), ("d", "day")) if word.startswith(start)), None
    )  # type: ignore[assignment]
    return lo, hi, _CURRENCY[sign], period or greenhouse._guess_period(hi)


def parse_pay(text: str) -> Pay | None:
    """"$85k–$105k", "85,000 - 105,000", "$40/hour" typed in the Pay box, or None if it isn't one."""
    text = text.strip()
    m = _PAY.fullmatch(text if text[:1] in _CURRENCY else f"${text}")
    return _pay_of(m) if m else None


def pay_text(lo: float | None, hi: float | None, currency: str | None, period: str | None) -> str:
    """How the Pay box shows it; parse_pay reads it back the same."""
    sign = next((s for s, c in _CURRENCY.items() if c == currency), "$")
    values = sorted({v for v in (lo, hi) if v})
    if not values:
        return ""

    def say(v: float) -> str:
        return f"{sign}{v / 1000:g}k" if period in ("year", None) and v >= 1000 and v % 100 == 0 else f"{sign}{v:,.2f}".removesuffix(".00")

    return "–".join(say(v) for v in values) + (f"/{period}" if period and period != "year" else "")


# ---------------- From pasted text ----------------

# "Title: ...", "Title - ...", "📌 **Title:** ...", but not "Title-specific training".
_LABEL = r"^[^\w\n]*(?:{})(?:\s*\**\s*:|\s+[-–]\s)[\s*]*([^\s*].{{0,120}})$"
_TITLE_LABEL = re.compile(_LABEL.format("job title|title|position|role"), re.IGNORECASE | re.MULTILINE)
_COMPANY_LABEL = re.compile(_LABEL.format("company|company name|employer|organi[sz]ation"), re.IGNORECASE | re.MULTILINE)
_PLACE_LABEL = re.compile(_LABEL.format("location|job location|locations|work location"), re.IGNORECASE | re.MULTILINE)
_STATE = "A[KLRZ]|C[AOT]|D[CE]|FL|GA|HI|I[ADLN]|K[SY]|LA|M[ADEINOST]|N[CDEHJMVY]|O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[AT]|W[AIVY]"
# A city has small letters or is long, so "BS, MS preferred" isn't one.
_CITY = re.compile(rf"\b((?![A-Z]{{1,3}},)[A-Z][A-Za-z.'’-]+(?: (?:[a-z]{{1,2}}['’])?[A-Z][A-Za-z.'’-]+){{0,3}}, (?:{_STATE}|" + "|".join(workday._STATES) + r"))\b")
_ABOUT = re.compile(r"^\s*About ((?!(?i:the|this|us|you|our|your|role|job|benefits|compensation|position|team|pay)\b)[A-Z0-9][\w&.,'’ -]{0,50}?)\s*:?\s*$", re.MULTILINE)
_LOGO = re.compile(r"^\s*(?:Company logo for,?\s+(.{2,60}?)|(.{2,60}?) (?:company )?logo)\.?\s*$", re.MULTILINE)


def read_text(text: str, link: str | None = None) -> Posting:
    """What pasted text clearly says. `link` is only kept (Open posting, and to know the job again)."""
    text = tidy_text(text)[:MAX_TEXT]
    if len(text) < MIN_TEXT:
        raise CantRead("too_short")
    url = plain_link(tidy_link(link)) if link and link.strip() else None
    lines = [ln for ln in text.split("\n") if ln.strip() and not _MAIL_HEADER.match(ln)]
    top = lines[:15]
    title = _labelled(_TITLE_LABEL, text)
    if not title or re.fullmatch(r"(?:full|part)[- ]time|contract|temporary|internship|permanent", title, re.IGNORECASE):
        title = next((ln for ln in top[:8] if _is_title(ln)), "")
    stated = _labelled(_COMPANY_LABEL, text)
    company = stated or _company(text, top, title)
    title = re.sub(r"\s*-\s*job post$", "", title)
    place = _labelled(_PLACE_LABEL, text)
    if place:
        cities = _CITY.findall(place)
        locations = unique_locations([*cities, *(["Remote"] if _says_remote(place) else [])] if cities else [] if _NOT_REMOTE.search(place) else [place])
    else:
        short = [ln for ln in top if len(ln) <= 120 and ln != title]
        city = next((m[1] for ln in short if (m := _CITY.search(ln))), None)
        remote = any(_says_remote(ln) and re.search(r"(?:^|[(·•|,])\s*(?:fully )?remote\b", ln, re.IGNORECASE) for ln in short)
        locations = unique_locations([city, "Remote" if remote else None])
    kind = next((k for ln in top if len(ln) <= 60 and (k := normalize_employment_type(ln)) != "unknown" and re.search(r"time|contract|intern|temp", ln, re.IGNORECASE)), "unknown")
    pays = {p for m in _PAY.finditer(text) if m[5] and (p := _pay_of(m)) and p[3] is not None}
    lo, hi, currency, period = pays.pop() if len(pays) == 1 else (None, None, None, None)
    job = NormalizedJob(
        source="added", ats=None, external_id=url or "", company=company, title=title, locations=locations,
        remote=mentions_remote(*locations), employment_type=kind, salary_min=lo, salary_max=hi,
        salary_currency=currency, salary_period=period, url=url, apply_url=url, description=text,
    )  # fmt: skip
    return Posting(_capped(job), "text", checkable=False, guessed=("company",) if company and not stated else ())


_MAIL_HEADER = re.compile(r"\s*(?:subject|from|to|cc|date|sent|reply-to)\s*:", re.IGNORECASE)
_NOT_REMOTE = re.compile(r"\b(?:not|no|non)[ -](?:a )?remote\b", re.IGNORECASE)


def _says_remote(text: str) -> bool:
    return mentions_remote(text) and not _NOT_REMOTE.search(text)


def _labelled(pattern: re.Pattern[str], text: str) -> str:
    """What the label says. Nothing if it's there twice with different answers (two postings pasted together)."""
    said = {re.sub(r"\s+", " ", m).strip(" *") for m in pattern.findall(text)}
    return said.pop() if len(said) == 1 else ""


def _is_title(line: str) -> bool:
    """A short line that names a job the filters know, and isn't a sentence."""
    line = line.strip()
    return len(line) <= 90 and not _TITLE_LABEL.match(line) and not re.search(r"[.!?:;•]$|^•|https?:|@", line) and len(line.split()) <= 12 and (filters.role_family(line) is not None or filters.is_vague(line))


def _company(text: str, top: list[str], title: str) -> str:
    if m := _LOGO.search("\n".join(top)):
        return (m[1] or m[2]).strip()
    # The line right beside the title, if the posting uses the same name again.
    if title in top:
        at = top.index(title)
        for near in (top[at - 1] if at else "", top[at + 1] if at + 1 < len(top) else ""):
            name = re.split(r"\s[·•|]\s", near)[0].strip()
            if 2 <= len(name) <= 40 and name[:1].isupper() and not _CITY.search(name) and not _is_title(name) and len(re.findall(rf"(?<!\w){re.escape(name)}(?!\w)", text)) >= 2:
                return name
    # A heading alone could be about anything, so the text has to use the name elsewhere too.
    names = {m.strip(" .,") for m in _ABOUT.findall(text)}
    if len(names) == 1 and len(re.findall(rf"(?<!\w){re.escape(name := names.pop())}(?!\w)", text)) >= 2:
        return name
    return ""


def is_unknown(company: str) -> bool:
    return not company.strip() or company == UNKNOWN_COMPANY
