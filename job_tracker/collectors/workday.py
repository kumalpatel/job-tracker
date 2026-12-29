"""Workday public career sites ({tenant}.{wdN}.myworkdayjobs.com/{site}).

The careers page loads its jobs from two JSON addresses, and so do we, with no login:

- POST /wday/cxs/{tenant}/{site}/jobs {"appliedFacets", "limit", "offset", "searchText"}: 20 list
  entries at a time (title, short location, "Posted 30+ Days Ago") plus the page's own filters
  ("facets") with their ids.
- GET /wday/cxs/{tenant}/{site}{externalPath}: one posting (description, every location, dates).

These boards are nationwide and big (thousands of jobs), so we read only what the page's own location
filters say is in Arizona or remote. A company with a `category` (Banner Health: "Information
Technology") is narrowed further: that category of its Arizona jobs, plus its remote jobs.

- A posting's own page is opened only when its title passes the filters (role family, level, type),
  sales roles included, so Settings can list them. The rest are stored from the list entry
  (`listing_only`): the filters drop them by title. A vague title ("Test Engineer") is opened too, after
  the rest, because its description decides.
- A posting whose description is already stored isn't opened again (`stored`) unless its title changed or
  it's its turn: each one gets a day in 14 (db.stored_postings). It's returned `not_reopened`, so it
  counts as seen and what's stored about it stays.
- The slug is "{tenant}.{wdN}/{site}", as companies.py builds it from the three YAML fields.
- `startDate` is the real posted date ("Posted 13 Days Ago" on Dec 23 → 2026-12-10).
- Sites that block bots: see "Strict hosts" in fetch.py. We stop; we never try to get past it.

What came back is a `BoardJobs` list. Its `note` is set whenever we can't be sure we saw every Arizona
and remote job (a cap, fewer postings than the site's own total, no Arizona filter, an unreadable
posting, more than MAX_SKIPPED postings without a link), so jobs it didn't show aren't taken for closed.
One or two postings without a link don't make the read partial: they're `skipped`, and only a stored job
that could be one of them is left alone (_unlinked). A block or a dead site partway raises
`BoardStopped`, which carries the jobs read until then.
"""

from __future__ import annotations

import logging
import random
import re
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from urllib.parse import quote

from .. import filters
from ..fetch import BoardNotFound, Blocked, FetchError, HostDown, RobotsDisallowed, RobotsUnreadable, StrictFetcher
from ..models import (
    CollectorError,
    NormalizedJob,
    Skipped,
    StoredPosting,
    clean_title,
    html_to_text,
    normalize_employment_type,
    safe_url,
    same_posting,
    to_utc_iso,
    unique_locations,
)
from ._common import BoardJobs, BoardPreview, BoardStopped, as_str, log_skipped, merge_duplicates, require_list, too_many_skipped

log = logging.getLogger(__name__)

PAGE_SIZE = 20
"""What the careers page itself asks for. Workday refuses more."""
MAX_PAGES = 60
"""List pages per company per run (1,200 list entries)."""
MAX_DETAILS = 100
"""Postings opened per company per run."""
MAX_BAD_DETAILS = 5
"""Unreadable postings before we take the site, not the posting, for broken."""

_SLUG = re.compile(r"^(?P<tenant>[A-Za-z0-9_-]+)\.(?P<wd>wd\d+)/(?P<site>[A-Za-z0-9_-]+)$")


@dataclass(frozen=True)
class Site:
    tenant: str
    wd: str
    site: str

    @property
    def origin(self) -> str:
        return f"https://{self.tenant}.{self.wd}.myworkdayjobs.com"

    @property
    def public_url(self) -> str:
        return f"{self.origin}/{self.site}/"

    @property
    def api(self) -> str:
        return f"{self.origin}/wday/cxs/{self.tenant}/{self.site}"


def parse_slug(slug: str) -> Site:
    m = _SLUG.match(slug.strip()) if isinstance(slug, str) else None
    if m is None:
        raise ValueError(f"not a Workday slug: {slug!r} (expected tenant.wdN/site)")
    return Site(**m.groupdict())


def job_key(tenant: str, path: str) -> str | None:
    """The posting's id: its tenant and what follows the last "_" of its path ("intel/JR0290307").
    Requisition numbers repeat between companies, and a number posted twice gets "-1", "-2"."""
    tail = path.rstrip("/").rsplit("/", 1)[-1].rpartition("_")[2]
    return f"{tenant.lower()}/{tail}" if tail and re.fullmatch(r"[A-Za-z0-9.-]+", tail) else None


def collect(
    slug: str,
    fetcher: StrictFetcher,
    company_name: str | None = None,
    *,
    category: str | None = None,
    stored: Mapping[str, StoredPosting] | None = None,
) -> BoardJobs:
    stored = stored or {}
    site, first = _open(slug, fetcher)
    queries, note = _queries(first, category)

    entries: dict[str, tuple[dict, bool]] = {}
    unlinked: list[dict] = []
    skipped: list[Skipped] = []
    pages = 1
    jobs: list[NormalizedJob] = []
    listed_again: dict[str, NormalizedJob] = {}
    """The stored postings it lists, as only seen: what's returned for each whose page wasn't read."""
    pages_left: Counter[str] = Counter()
    failed: set[str] = set()

    def result() -> list[NormalizedJob]:
        """A posting can be listed twice, once per office. One cut off between its two pages isn't
        returned: it's tried again next time, and a stored one stays as it is. With one page
        broken, a stored one gets the other's text but keeps its places."""
        cut_off = {key for key, left in pages_left.items() if left}
        read = [
            replace(j, half_read=not j.listing_only and j.external_id in failed and j.external_id in listed_again)
            for j in jobs
            if j.listing_only or j.external_id not in cut_off
        ]
        opened_now = {j.external_id for j in read if not j.listing_only}
        # A second entry of a stored one with another title mustn't retitle it.
        read = [j for j in read if not (j.listing_only and j.external_id in listed_again)]
        return merge_duplicates([*(j for key, j in listed_again.items() if key not in opened_now), *read])

    name = company_name or site.tenant
    try:
        for facets, remote_query, expected in queries:
            offset, total = 0, None
            seen: set[str] = set()
            no_link: list[dict] = []
            while total is None or offset < total:
                if pages >= MAX_PAGES:
                    note = f"stopped at this app's limit of {MAX_PAGES} pages"
                    break
                page = _search(site, fetcher, facets, offset)
                pages += 1
                rows = require_list(page, "jobPostings", "workday")
                if total is None:
                    total = _total(page)  # only the first page's total is right: later ones say 0
                for row in rows:
                    path = job_path(row) if isinstance(row, dict) else None
                    if path is None:
                        row = row if isinstance(row, dict) else {}
                        # A row that says something is the same posting when it comes back: on the next
                        # page, because the list moved while we read. An empty one can't be told apart.
                        if not row or row not in no_link:
                            no_link.append(row)
                        continue
                    seen.add(path)
                    if remote_query or path not in entries:
                        entries[path] = (row, remote_query)
                if not rows:
                    break
                offset += PAGE_SIZE
            # Short, repeated or empty pages, or a job that moved up a page while we read.
            listed = len(seen) + len(no_link)
            if total is not None and listed != total:
                note = note or f"{listed} of {total} postings were listed"
            elif total == 0 and expected:
                note = note or f"the list was empty, but the site's filter counts {expected}"
            unlinked += [row for row in no_link if not row or row not in unlinked]  # it can be in two searches
            if pages >= MAX_PAGES and note:
                break

        skipped = _unlinked(site, unlinked, entries)
        opened = gone = bad = again = 0
        same_title = _still_titled(site, entries, stored)
        # Some openings are kept for the stored ones whose turn it is, or a busy site would never get to them.
        kept = min(sum(stored[key].due for key in same_title), MAX_DETAILS // 5)
        for path, (row, from_remote) in entries.items():
            title, key = clean_title(row.get("title")), job_key(site.tenant, path)
            if title and key in stored and _worth_opening(title):
                listed_as = _from_list(site, row, path, key, stored[key].title, name, from_remote)
                listed_again.setdefault(key, replace(listed_as, not_reopened=True))
            if title and key and _worth_opening(title) and (key not in same_title or stored[key].due):
                pages_left[key] += 1
        for path, (row, from_remote) in _in_turn(site, entries, same_title):
            title = clean_title(row.get("title"))
            key = job_key(site.tenant, path)
            if not title or not key:
                skipped.append(Skipped(key, title))
                continue
            if not _worth_opening(title):
                jobs.append(_from_list(site, row, path, key, title, name, from_remote))
                continue
            if key in same_title and (not stored[key].due or opened >= MAX_DETAILS):
                continue  # already stored, and in `listed_again`
            full = key not in same_title and opened >= MAX_DETAILS - kept
            if full and filters.is_vague(title) and key not in listed_again:
                # Still listed, just not judged this time: the read is as complete as without it.
                jobs.append(_from_list(site, row, path, key, title, name, from_remote))
                continue
            if full:
                note = f"stopped at this app's limit of {MAX_DETAILS} descriptions"
                continue
            opened += 1
            again += key in same_title
            try:
                detail = fetcher.get_json(site.api + quoted(path), strict=True)
                jobs.append(from_page(site, detail, row, path, key, name, from_remote))
                pages_left[key] -= 1
            except BoardNotFound:
                pages_left[key] -= 1
                failed.add(key)
                gone += 1  # taken down since the list was read
            except (Blocked, HostDown, RobotsDisallowed, RobotsUnreadable):
                raise
            except (FetchError, CollectorError) as exc:
                # One broken posting mustn't cost the rest. It isn't stored from the list entry, which
                # may only say "2 Locations": the next run tries it again.
                bad += 1
                pages_left[key] -= 1
                failed.add(key)
                log.warning("workday %s: couldn't read posting %s: %s", slug, key, exc)
                if bad >= MAX_BAD_DETAILS:
                    raise
        if bad:
            note = note or f"{bad} {'posting' if bad == 1 else 'postings'} couldn't be read"
        if gone > 1 and gone == opened:
            note = note or "none of its postings would open"
    except (FetchError, CollectorError) as exc:
        log_skipped(f"workday {slug}", skipped)
        raise BoardStopped(exc, result()) from exc
    log_skipped(f"workday {slug}", skipped)
    if opened or listed_again:
        log.info("workday %s: opened %d postings (%d already stored, on their turn); %d stored ones not opened", slug, opened, again, sum(j.not_reopened for j in result()))
    return BoardJobs(result(), note=note or too_many_skipped(len(skipped)), skipped=skipped)


def _still_titled(site: Site, entries: dict[str, tuple[dict, bool]], stored: Mapping[str, StoredPosting]) -> set[str]:
    """The stored postings listed under the title we have. One can be listed twice (once per office):
    either all of its pages are opened or none is, so a posting is never half read."""
    titles: dict[str, set[str | None]] = {}
    for path, (row, _) in entries.items():
        if (key := job_key(site.tenant, path)) in stored:
            titles.setdefault(key, set()).add(clean_title(row.get("title")))
    return {key for key, listed in titles.items() if stored[key].title in listed}


def _in_turn(
    site: Site, entries: dict[str, tuple[dict, bool]], same_title: set[str]
) -> list[tuple[str, tuple[dict, bool]]]:
    """New and retitled postings before the ones opened again, so those never use up the limit."""
    return sorted(_known_titles_first(entries), key=lambda e: job_key(site.tenant, e[0]) in same_title)


def _unlinked(site: Site, rows: list[dict], entries: dict[str, tuple[dict, bool]]) -> list[Skipped]:
    """Which postings the list entries without a link are, as far as they say. An entry's "bulletFields"
    usually hold the posting's own number (["R-00199907"]), the one its link would end in. What else they
    hold differs by site, so a number only counts where every linked entry has its own in the same spot,
    and only if it looks like theirs: an entry that lost its number too has the next field there ("Phoenix")."""

    def number(row: dict, spot: int) -> str | None:
        bullets = row.get("bulletFields")
        return as_str(bullets[spot]) if isinstance(bullets, list) and len(bullets) > spot else None

    def has_own(path: str, row: dict, spot: int) -> bool:
        key, own = job_key(site.tenant, path), number(row, spot)
        return bool(key and own and same_posting(key, job_key(site.tenant, f"_{own}") or ""))

    widest = max((len(b) for row in rows if isinstance(b := row.get("bulletFields"), list)), default=0)
    spot = next((i for i in range(widest) if entries and all(has_own(path, row, i) for path, (row, _) in entries.items())), None)
    shapes = {_shape(number(row, spot)) for row, _ in entries.values()} if spot is not None else set()

    def key_of(row: dict) -> str | None:
        own = number(row, spot) if spot is not None else None
        return job_key(site.tenant, f"_{own}") if own and _shape(own) in shapes else None

    return [Skipped(key_of(row), clean_title(row.get("title"))) for row in rows]


def _shape(number: str | None) -> str:
    """"R-00199907" → "R-0": what a site's numbers have in common."""
    return re.sub(r"\d+", "0", number or "")


def _open(slug: str, fetcher: StrictFetcher) -> tuple[Site, dict]:
    """The site and its first, unfiltered search, if its robots.txt allows reading it."""
    site = parse_slug(slug)
    # The JSON address isn't under the page's own path, so ask robots.txt about the page: a site that
    # keeps crawlers off its careers page (Arizona State University) keeps us off its data too.
    fetcher.require_allowed(site.public_url, strict=True)
    fetcher.require_allowed(f"{site.public_url}job/", strict=True)
    return site, _search(site, fetcher, {}, 0)


def preview(slug: str, fetcher: StrictFetcher, *, titles: int = 5, category: str | None = None) -> BoardPreview:
    """How many Arizona and remote jobs `collect` would list, from the first page of each of its
    searches: no later pages, and no posting is opened."""
    site, first = _open(slug, fetcher)
    queries, _ = _queries(first, category)
    found: dict[str, str] = {}
    totals: list[int] = []
    for facets, _, _ in queries:
        page = _search(site, fetcher, facets, 0)
        totals.append(_total(page))
        for row in require_list(page, "jobPostings", "workday"):
            path = job_path(row) if isinstance(row, dict) else None
            if path is not None:
                found.setdefault(path, clean_title(row.get("title")) or "")
    # A remote Arizona job is in two searches. When every search fits on its first page we saw them
    # all, so count each once; otherwise the sum is the most there can be.
    several = len(totals) > 1
    seen_all = several and all(t <= PAGE_SIZE for t in totals)
    return BoardPreview(
        jobs=len(found) if seen_all else sum(totals),
        titles=tuple(dict.fromkeys(t for t in found.values() if t))[:titles],
        total=_total(first),
        at_most=several and not seen_all,
    )


def _known_titles_first(entries: dict[str, tuple[dict, bool]]) -> list[tuple[str, tuple[dict, bool]]]:
    """Vague titles last, so opening them never uses up the limit before a title we know is tech. Their
    order changes every day, so on a site too big to open them all, every one gets its turn."""
    vague = [e for e in entries.items() if filters.is_vague(clean_title(e[1][0].get("title")) or "")]
    paths = {path for path, _ in vague}
    random.Random(_today()).shuffle(vague)
    return [e for e in entries.items() if e[0] not in paths] + vague


def _today() -> int:
    return datetime.now(UTC).toordinal()


def _worth_opening(title: str) -> bool:
    """The filters that only need a title (filters.evaluate has the rest). A vague title is opened,
    because only its description can say whether it's tech. A selling title that names a
    tech role too is opened as well: Settings lists the sales roles that would otherwise pass."""
    return (
        filters.may_be_tech(title)
        and filters.too_senior(title) is None
        and filters.not_full_time("unknown", title) is None
    )


# ---------------- The list ----------------


def _search(site: Site, fetcher: StrictFetcher, facets: dict[str, list[str]], offset: int) -> dict:
    body = {"appliedFacets": facets, "limit": PAGE_SIZE, "offset": offset, "searchText": ""}
    page = fetcher.post_json(f"{site.api}/jobs", body, strict=True)
    if not isinstance(page, dict):
        raise CollectorError(f"workday: expected an object, got {type(page).__name__}")
    return page


def _total(page: dict) -> int:
    total = page.get("total")
    if isinstance(total, bool) or not isinstance(total, int) or total < 0:
        raise CollectorError("workday: the list has no total")
    return total


def job_path(row: dict) -> str | None:
    path = as_str(row.get("externalPath"))
    return path if path and path.startswith("/") and "//" not in path and ".." not in path else None


def quoted(path: str) -> str:
    return quote(path, safe="/%")


@dataclass(frozen=True)
class _Choice:
    param: str
    id: str
    label: str
    count: int


def _choices(facets: object) -> Iterator[_Choice]:
    """Every value of the page's filters, however deep (locations sit inside a group)."""
    for facet in facets if isinstance(facets, list) else []:
        if not isinstance(facet, dict):
            continue
        param = as_str(facet.get("facetParameter"))
        for value in facet.get("values") or []:
            if not isinstance(value, dict):
                continue
            if "values" in value:
                yield from _choices([value])
            elif param and (vid := as_str(value.get("id"))) and (label := as_str(value.get("descriptor"))):
                count = value.get("count")
                yield _Choice(param, vid, label, count if isinstance(count, int) else 0)


_AZ = re.compile(r"\bAZ\b|\bArizona\b")
_REMOTE_LABEL = re.compile(r"\b(?:remote|virtual|telecommut\w*|work (?:from|at) home)\b", re.IGNORECASE)
_NOT_REMOTE = re.compile(r"\b(?:no|not|non|hybrid|unavailable|ineligible)\b", re.IGNORECASE)


_Query = tuple[dict[str, list[str]], bool, int]


def _is_remote(label: str) -> bool:
    return bool(_REMOTE_LABEL.search(label)) and not _NOT_REMOTE.search(label)


def _queries(first: dict, category: str | None) -> tuple[list[_Query], str | None]:
    """The searches that cover the company's Arizona and remote jobs, each (facets, is it the remote
    type, how many jobs the filter says it has at least), and a note if they can't be known to cover
    them all. Two filters in one search narrow it, so
    each filter gets its own; one filter's values add up."""
    choices = list(_choices(first.get("facets")))
    places = [c for c in choices if c.param.lower().startswith("location")]
    if not places:
        if _total(first) == 0:
            return [], "the site listed no jobs at all"
        raise CollectorError("workday: the page has no location filter")

    remote_type = [c for c in choices if c.param == "remoteType" and _is_remote(c.label)]
    remote = [c for c in places if _is_remote(c.label) and not filters.outside_us(c.label)]
    # A state filter covers every Arizona office, even one whose name doesn't say where it is.
    arizona = [c for c in places if c.label == "Arizona" and c.param != "locations"][:1] or [
        c for c in places if c.param == "locations" and (_AZ.search(c.label) or filters.is_az_place(c.label))
    ]

    note = None
    narrowed: dict[str, list[str]] = {}
    if category:
        wanted = [c for c in choices if c.label.casefold() == category.casefold() and not c.param.lower().startswith("location")]
        if wanted:
            narrowed = {wanted[0].param: [wanted[0].id]}
        else:
            # Renamed, or nothing open in it today: we can't tell, so nothing is taken for closed.
            note, arizona = f"no “{category}” category on the site", []

    if not (arizona or remote or remote_type):
        # It may really have none today, but a filter that changed looks the same.
        return [], note or "the site's filters show no Arizona or remote jobs"

    # A job in two offices is counted under both, so only the largest count is certain.
    count = {(c.param, c.id): c.count for c in choices}
    queries: list[_Query] = []
    if arizona and narrowed:
        queries.append(({arizona[0].param: [c.id for c in arizona], **narrowed}, False, min(arizona[0].count, wanted[0].count)))
        arizona = []
    by_param: dict[str, list[str]] = {}
    for c in (*arizona, *remote):
        ids = by_param.setdefault(c.param, [])
        if c.id not in ids:
            ids.append(c.id)
    queries.extend(({param: ids}, False, max(count[param, i] for i in ids)) for param, ids in by_param.items())
    if remote_type:
        queries.append(({"remoteType": [c.id for c in remote_type]}, True, max(c.count for c in remote_type)))
    return queries, note


# ---------------- One posting ----------------


def _from_list(
    site: Site, row: dict, path: str, key: str, title: str, company: str, remote: bool
) -> NormalizedJob:
    place = as_str(row.get("locationsText"))
    url = safe_url(f"{site.origin}/{site.site}{quoted(path)}")
    return NormalizedJob(
        source="workday",
        ats="workday",
        external_id=key,
        company=company,
        title=title,
        locations=unique_locations([clean_location(place, city=_listed_city(row))]) if place else (),
        remote=remote or bool(place and _is_remote(place)),
        employment_type=normalize_employment_type(as_str(row.get("timeType"))),
        url=url,
        apply_url=url,
        listing_only=True,
    )


def from_page(site: Site, detail: object, row: dict, path: str, key: str, company: str, remote: bool) -> NormalizedJob:
    info = detail.get("jobPostingInfo") if isinstance(detail, dict) else None
    if not isinstance(info, dict):
        raise CollectorError("workday: a posting has no 'jobPostingInfo'")
    title = clean_title(info.get("title")) or clean_title(row.get("title"))
    assert title  # the list entry had one
    first = as_str(info.get("location"))
    more = info.get("additionalLocations")
    others = [p.strip() for p in (more if isinstance(more, list) else [more]) if isinstance(p, str) and p.strip()]
    in_us = _country(info) == "US"
    places = [clean_location(first, city=None if others else _listed_city(row), in_us=in_us)] if first else []
    places += [clean_location(p) for p in others]
    remote_type = as_str(info.get("remoteType")) or as_str(row.get("remoteType")) or ""
    url = safe_url(info.get("externalUrl")) or safe_url(f"{site.origin}/{site.site}{quoted(path)}")
    return NormalizedJob(
        source="workday",
        ats="workday",
        external_id=key,
        company=company,
        title=title,
        locations=unique_locations(places),
        remote=remote or _is_remote(remote_type) or any(_is_remote(p) for p in (first or "", *others)),
        employment_type=normalize_employment_type(as_str(info.get("timeType"))),
        posted_at=to_utc_iso(info.get("startDate")),
        url=url,
        apply_url=url,
        description=html_to_text(as_str(info.get("jobDescription"))),
        extra={"requisition": as_str(info.get("jobReqId"))},
    )


def _country(info: dict) -> str | None:
    place = info.get("jobRequisitionLocation")
    country = place.get("country") if isinstance(place, dict) else None
    return as_str(country.get("alpha2Code")) if isinstance(country, dict) else None


def _listed_city(row: dict) -> str | None:
    """Banner Health's list entries name the state and city next to the building:
    ["R4464112", "Arizona", "Phoenix"] → "Phoenix, AZ". Other sites put other things there, so only
    a real Arizona city counts."""
    fields = [as_str(f) or "" for f in row.get("bulletFields") or []] if isinstance(row.get("bulletFields"), list) else []
    for state, city in zip(fields, fields[1:]):
        if state == "Arizona" and filters.is_az_place(place := f"{city}, AZ"):
            return place
    return None


_STATES = {
    "Alabama": "AL", "Alaska": "AK", "Arizona": "AZ", "Arkansas": "AR", "California": "CA", "Colorado": "CO",
    "Connecticut": "CT", "Delaware": "DE", "Florida": "FL", "Georgia": "GA", "Hawaii": "HI", "Idaho": "ID",
    "Illinois": "IL", "Indiana": "IN", "Iowa": "IA", "Kansas": "KS", "Kentucky": "KY", "Louisiana": "LA",
    "Maine": "ME", "Maryland": "MD", "Massachusetts": "MA", "Michigan": "MI", "Minnesota": "MN",
    "Mississippi": "MS", "Missouri": "MO", "Montana": "MT", "Nebraska": "NE", "Nevada": "NV",
    "New Hampshire": "NH", "New Jersey": "NJ", "New Mexico": "NM", "New York": "NY", "North Carolina": "NC",
    "North Dakota": "ND", "Ohio": "OH", "Oklahoma": "OK", "Oregon": "OR", "Pennsylvania": "PA",
    "Rhode Island": "RI", "South Carolina": "SC", "South Dakota": "SD", "Tennessee": "TN", "Texas": "TX",
    "Utah": "UT", "Vermont": "VT", "Virginia": "VA", "Washington": "WA", "West Virginia": "WV",
    "Wisconsin": "WI", "Wyoming": "WY", "District of Columbia": "DC",
}  # fmt: skip
_ABBRS = frozenset(_STATES.values())
_COUNTRY_FIRST = re.compile(r"^(?:United States of America|United States|USA|US)\s*[-,]\s*(?=\S)")
_COUNTRY_LAST = re.compile(r"\s*,\s*(?:United States of America|United States|USA|US)$")
_CITY = r"[A-Z][A-Za-z.' ]*[A-Za-z.]"


def clean_location(text: str, *, city: str | None = None, in_us: bool = False) -> str:
    """Workday sites write places their own way. "Phoenix, AZ" is what the filters and the duplicate
    check read, so a form that can only mean one place is rewritten to it:

        US, Arizona, Phoenix · United States-Arizona-Gilbert · AZ - Chandler - Cooper Rd ·
        USA - Mesa, AZ · CHANDLER, AZ · Phoenix, AZ, USA · Virtual US (→ "Remote - US")

    `city` is the city the list entry names next to a building (_listed_city), used only when the
    text itself doesn't say. `in_us`: the posting's
    page says this place is in the US, so "CA - San Jose" is California and not Canada. Anything else
    ("Phoenix Campus (Main)", "IN - Bangalore") is returned as the site wrote it."""
    text = re.sub(r"\s+", " ", text).strip()
    if re.fullmatch(r"Virtual[ -]*(?:US|USA|United States)", text):
        return "Remote - US"
    if _REMOTE_LABEL.search(text):
        return text
    rest = _COUNTRY_FIRST.sub("", text)
    named_us = rest != text
    rest = _COUNTRY_LAST.sub("", rest)
    if m := re.fullmatch(rf"({_CITY}),\s*([A-Z]{{2}})", rest):
        if m[2] in _ABBRS:
            return f"{_tidy_caps(m[1])}, {m[2]}"
        return city or text
    # State first. A full state name alone could be a country (Georgia), so it needs the "US" before it.
    if m := re.fullmatch(rf"({'|'.join(_STATES)})\s*[-,]\s*({_CITY})", rest):
        return f"{_tidy_caps(m[2])}, {_STATES[m[1]]}" if named_us or in_us else city or text
    if m := re.fullmatch(rf"([A-Z]{{2}})\s*-\s*({_CITY})(?: - .+)?", rest):
        place = f"{_tidy_caps(m[2])}, {m[1]}"
        if m[1] in _ABBRS and (named_us or in_us or (m[1] == "AZ" and filters.is_az_place(place))):
            return place
    return city or text


def _tidy_caps(city: str) -> str:
    return city.title() if city.isupper() else city
