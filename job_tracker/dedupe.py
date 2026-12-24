"""Dedupe and "never show twice, never apply twice" (SPEC.md Pipeline). Pure functions; db.py
loads the records, calls `link_records`, and writes the links back.

Every stored posting is a record. Records that are the same job form a cluster with one canonical
record; every other record in it points at the canonical one, either as a:

- duplicate (`duplicate_of`): another copy of the same posting, usually Indeed's copy of an ATS
  posting. Hidden.
- repost (`repost_of`): a new posting of a job you already acted on (saved, applied, skipped, …):
  from the same source, or from another source first seen after the acted-on listing closed, or
  one you acted on as well. Shown with an "Already applied <date>" /
  "Dismissed <date>" label, never as new.

Same job = same company and either:
1. an exact link: an Indeed apply URL that names the ATS posting's own id, or
2. a matching title (equal after normalizing, or fuzzy ≥ TITLE_SIMILARITY with the same level
   words, so "Engineer I" and "Engineer II" stay apart) and an overlapping location.

Which record is canonical, in order: one you acted on (earliest action first) → an open listing →
one that passes the filters → the ATS copy over Indeed → the one seen first. So your status always stays on one record and the
ATS copy wins when you haven't touched either.

A new posting joins an acted-on cluster only if it was first seen within REPOST_WINDOW of that
action; after that it is a job of its own again. The window does not apply to the same posting
seen through another source (exact apply-URL link, or the acted-on copy is still open): that is
always linked. Records you acted on are never marked as duplicates (so
nothing you applied to can vanish from your lists); at most they get `repost_of`.

Clusters are compared against their canonical record only, so matches can't chain.
Recomputed from scratch on every run, so links follow the data (e.g. an Indeed job becomes a
duplicate the day its ATS copy turns up).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from rapidfuzz import fuzz

from .discovery import board_key, parse_board_url
from .filters import az_cities, outside_us
from .models import UNKNOWN_COMPANY

TITLE_SIMILARITY = 90
REPOST_WINDOW = timedelta(days=90)

_COMPANY_SUFFIXES = {
    "inc", "incorporated", "llc", "l l c", "ltd", "limited", "corp", "corporation", "co", "company",
    "plc", "gmbh", "lp", "llp", "pbc", "holdings", "group", "the",
}  # fmt: skip
_LEVEL_WORDS = frozenset(
    {"i", "ii", "iii", "iv", "v", "1", "2", "3", "4", "5", "junior", "jr", "senior", "sr", "staff",
     "principal", "lead", "entry", "associate", "mid", "intern", "new", "grad"}
)  # fmt: skip
_TITLE_NOISE = re.compile(r"\b(remote|hybrid|on site|onsite|in office|us|usa|united states|full time)\b")
_TITLE_SYNONYMS = (
    (re.compile(r"\bfront end\b"), "frontend"),
    (re.compile(r"\bback end\b"), "backend"),
    (re.compile(r"\bfull stack\b"), "fullstack"),
    (re.compile(r"\bsr\b"), "senior"),
    (re.compile(r"\bjr\b"), "junior"),
    (re.compile(r"\bdev\b"), "developer"),
    (re.compile(r"\beng\b"), "engineer"),
)


def _plain(text: str | None) -> str:
    t = (text or "").lower().replace("&", " and ")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", t)).strip()


def company_key(name: str | None) -> str:
    words = _plain(name).split()
    while words and words[-1] in _COMPANY_SUFFIXES:
        words.pop()
    while words and words[0] == "the":
        words.pop(0)
    return " ".join(words)


def title_key(title: str | None) -> str:
    t = _plain(title)
    for pattern, repl in _TITLE_SYNONYMS:
        t = pattern.sub(repl, t)
    t = _TITLE_NOISE.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def _level_words(key: str) -> frozenset[str]:
    return frozenset(w for w in key.split() if w in _LEVEL_WORDS)


WORD_SIMILARITY = 80


def titles_match(a: str, b: str) -> bool:
    """Both arguments are title_key()s. Same words in any order, allowing small typos within a word
    ("Excecutive"). A word added, dropped or swapped for another ("Risk Data Engineering" vs "Risk
    Engineering", "L2" vs "L3", "1st Shift" vs "2nd Shift") is a different job."""
    if not a or not b:
        return False  # e.g. a title in another script, which normalizes to nothing
    if a == b:
        return True
    wa, wb = sorted(a.split()), sorted(b.split())
    if not wa or len(wa) != len(wb) or _level_words(a) != _level_words(b):
        return False
    if wa == wb:
        return True
    if any(x != y and (x.isdigit() or y.isdigit() or any(c.isdigit() for c in x + y)) for x, y in zip(wa, wb)):
        return False
    if any(fuzz.ratio(x, y) < WORD_SIMILARITY for x, y in zip(wa, wb)):
        return False
    return fuzz.token_sort_ratio(a, b) >= TITLE_SIMILARITY


_STATE_ABBR = {
    "alabama": "al", "alaska": "ak", "arizona": "az", "arkansas": "ar", "california": "ca", "colorado": "co",
    "connecticut": "ct", "delaware": "de", "florida": "fl", "georgia": "ga", "hawaii": "hi", "idaho": "id",
    "illinois": "il", "indiana": "in", "iowa": "ia", "kansas": "ks", "kentucky": "ky", "louisiana": "la",
    "maine": "me", "maryland": "md", "massachusetts": "ma", "michigan": "mi", "minnesota": "mn",
    "mississippi": "ms", "missouri": "mo", "montana": "mt", "nebraska": "ne", "nevada": "nv",
    "new hampshire": "nh", "new jersey": "nj", "new mexico": "nm", "new york": "ny", "north carolina": "nc",
    "north dakota": "nd", "ohio": "oh", "oklahoma": "ok", "oregon": "or", "pennsylvania": "pa",
    "rhode island": "ri", "south carolina": "sc", "south dakota": "sd", "tennessee": "tn", "texas": "tx",
    "utah": "ut", "vermont": "vt", "virginia": "va", "washington": "wa", "west virginia": "wv",
    "wisconsin": "wi", "wyoming": "wy",
}  # fmt: skip


def _state(part: str) -> str:
    """The state after the city ("AZ" and "Arizona" → "az"), or a foreign region ("ontario").
    Empty when the part is neither ("Onsite", "USA")."""
    part = part.strip()
    if part in _STATE_ABBR:
        return _STATE_ABBR[part]
    if part in _STATE_ABBR.values() or outside_us(part):
        return part
    return ""  # "Onsite", "HQ", "USA": not a state


def _place_overlap(a: str, b: str) -> bool:
    """"place:peoria|az" vs "place:peoria|il": no. "place:phoenix|" (no state) vs "place:phoenix|az": yes."""
    if a == b:
        return True
    if not (a.startswith("place:") and b.startswith("place:")):
        return False
    (ca, _, sa), (cb, _, sb) = a.partition("|"), b.partition("|")
    return ca == cb and (not sa or not sb)


def location_keys(locations: Iterable[str], remote: bool) -> frozenset[str]:
    """City-level keys with the state: "Phoenix, AZ" → "place:phoenix|az", "Phoenix" →
    "place:phoenix|", "United States" → "place:us". Remote is keyed by country, so "Remote - US",
    "Remote - AZ" and plain "Remote" → "remote:us", but "Remote - Canada" → "remote:canada"."""
    keys = set()
    for loc in locations:
        p = _plain(loc)
        if not p:
            continue
        if "remote" in p.split():
            if outside_us(loc):
                rest = " ".join(w for w in p.split() if w not in ("remote", "in", "only", "based"))
                keys.add(f"remote:{rest}")
            else:
                keys.add("remote:us")
            continue
        parts = [_plain(x) for x in loc.split(",")]
        city = parts[0]
        if city in ("united states", "us", "usa"):
            keys.add("place:us")
            continue
        state = _state(parts[1]) if len(parts) > 1 else ""
        keys.add(f"place:{city}|{state}")
    if remote and not any(k.startswith("remote:") for k in keys):
        # The source's remote flag, with no location saying remote: remote from wherever it's based.
        foreign = [_plain(loc) for loc in locations if loc and outside_us(loc)]
        keys.update(f"remote:{f}" for f in foreign)
        if not foreign:
            keys.add("remote:us")
    return frozenset(keys)


def locations_overlap(a: frozenset[str], b: frozenset[str]) -> bool:
    if not a or not b or a & b:
        return True
    return any(_place_overlap(x, y) for x in a for y in b)


@dataclass
class Record:
    id: int
    source: str
    ats: str | None
    external_id: str
    company: str
    title: str
    locations: tuple[str, ...]
    remote: bool
    apply_url: str | None
    status: str
    status_changed_at: str
    first_seen_at: str
    listing_open: bool = True
    listing_closed_at: str | None = None
    """When the listing closed (None while open). A copy posted or first seen before then is the
    same posting."""
    posted_at: str | None = None
    company_slug: str | None = None
    """The board slug of the company row an ATS job came from."""
    passes_filters: bool = True
    """A copy that passes the filters is preferred as canonical, so it never hides behind one that fails."""
    needs_move: bool = False
    """It passes only as Worth moving for (jobs.move_for). A copy in the daily feed is preferred over
    it, so a local or remote copy never hides behind one elsewhere in the US."""
    acted_at: str | None = None
    """When you first acted on it (first non-new status). Stays put when you later move it along
    (applied → interviewing), so the 90-day window and the order of acted records don't shift."""

    @property
    def acted(self) -> bool:
        return self.status != "new"


@dataclass(frozen=True)
class Links:
    duplicate_of: dict[int, int]
    repost_of: dict[int, int]


@dataclass
class _Prepared:
    rec: Record
    companies: frozenset[str]
    title: str
    places: frozenset[str]
    ref: tuple[str, str] | None
    """(ats, posting id) this record's apply link names, for Indeed records."""


def _prepare(r: Record) -> _Prepared:
    name = company_key(r.company) if r.company != UNKNOWN_COMPANY else ""
    companies = {f"name:{name}"} if name else set()
    ref = None
    if r.ats and r.company_slug:
        companies.add(board_key(r.ats, r.company_slug))
    if r.source == "indeed":
        board = parse_board_url(r.apply_url)
        if board:
            companies.add(board_key(board.ats, board.slug))
            if board.job_id:
                ref = (board.ats, board.job_id)
    places = location_keys(r.locations, r.remote)
    if r.ats == "workday":
        # Some places keep the site's own wording ("Phoenix Campus (Main)"): add the city it names.
        places |= {f"place:{city}|az" for loc in r.locations if "remote" not in loc.lower() for city in az_cities(loc)}
    # Titles sometimes carry their own place ("Software Engineer - Phoenix"); drop those words.
    place_words = {w for k in places if k.startswith("place:") for w in k.removeprefix("place:").partition("|")[0].split()}
    title = " ".join(w for w in title_key(r.title).split() if w not in place_words) or title_key(r.title)
    return _Prepared(r, frozenset(companies), title, places, ref)


def _exact(a: _Prepared, b: _Prepared) -> bool:
    for x, y in ((a, b), (b, a)):
        if x.ref and y.rec.ats == x.ref[0] and y.rec.external_id == x.ref[1]:
            return True
    return False


def _same_job(canon: _Prepared, other: _Prepared) -> bool:
    if _exact(canon, other):
        return True
    return locations_overlap(canon.places, other.places) and titles_match(canon.title, other.title)


def parse_timestamp(ts: str | None) -> datetime | None:
    """ISO timestamp to an aware datetime; one without a zone is taken as UTC."""
    try:
        dt = datetime.fromisoformat(ts)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _acted_at(r: Record) -> datetime | None:
    return parse_timestamp(r.acted_at or r.status_changed_at)


def _within_window(canon: Record, other: Record) -> bool:
    if not canon.acted:
        return True
    acted_at, seen_at = _acted_at(canon), parse_timestamp(other.first_seen_at)
    if acted_at is None or seen_at is None:
        return True
    return seen_at <= acted_at + REPOST_WINDOW


def _seen_while_open(canon: Record, other: Record) -> bool:
    """`other` existed while `canon`'s listing was still open (or it still is): it was posted or
    first seen by then. Its own posted date counts because we may find a copy late (a board
    harvested months after you applied through Indeed)."""
    if canon.listing_open:
        return True
    closed_at = parse_timestamp(canon.listing_closed_at)
    times = [t for t in (parse_timestamp(other.first_seen_at), parse_timestamp(other.posted_at)) if t is not None]
    return closed_at is not None and bool(times) and min(times) <= closed_at


def _rank(p: _Prepared) -> tuple:
    r = p.rec
    acted_at = _acted_at(r) if r.acted else None
    return (
        0 if r.acted else 1,
        acted_at.timestamp() if acted_at else 0.0,
        0 if r.listing_open else 1,
        0 if r.passes_filters and not r.needs_move else 1 if r.passes_filters else 2,
        0 if r.ats else 1,
        parse_timestamp(r.first_seen_at).timestamp() if parse_timestamp(r.first_seen_at) else 0.0,
        r.id,
    )


def link_records(records: Iterable[Record]) -> Links:
    prepared = sorted((_prepare(r) for r in records), key=_rank)
    by_company: dict[str, list[_Prepared]] = {}
    duplicate_of: dict[int, int] = {}
    repost_of: dict[int, int] = {}
    for p in prepared:
        canon = _find_cluster(p, by_company)
        if canon is None:
            for key in p.companies:
                by_company.setdefault(key, []).append(p)
            continue
        c, r = canon.rec, p.rec
        # A repost is a new posting of a job you acted on: same source, or found from another source
        # only after the acted copy's listing closed. A copy found while the acted listing was open is
        # the same posting, and stays hidden even after that listing closes (e.g. an Indeed copy you
        # applied through ages out while the ATS copy is still up). A copy that turns up only after
        # the close, even an exact apply-link match, is shown as a repost with its label (Kumal's
        # confirmed rule, SPEC.md Pipeline).
        if c.acted and (r.acted or r.source == c.source or not _seen_while_open(c, r)):
            repost_of[r.id] = c.id
        elif not r.acted:  # an acted record is never hidden as a duplicate
            duplicate_of[r.id] = c.id
    return Links(duplicate_of=duplicate_of, repost_of=repost_of)


def _find_cluster(p: _Prepared, by_company: dict[str, list[_Prepared]]) -> _Prepared | None:
    candidates: list[_Prepared] = []
    seen: set[int] = set()
    for key in p.companies:
        for c in by_company.get(key, ()):
            if c.rec.id not in seen:
                seen.add(c.rec.id)
                candidates.append(c)
    candidates.sort(key=_rank)
    for c in candidates:
        if not _same_job(c, p):
            continue
        # The 90-day window limits reposts (a new posting) only. The same posting seen again
        # through another source (an exact apply-URL link, or the other copy is still open) always
        # links, however long ago you acted on it.
        same_posting = _exact(c, p) or (c.rec.source != p.rec.source and _seen_while_open(c.rec, p.rec))
        if same_posting or _within_window(c.rec, p.rec):
            return c
    return None
