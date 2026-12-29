"""Score every feed job 0-100 against the resume (SPEC.md "Score").

1. Similarity: the description is cut into chunks of CHUNK_WORDS words (the model reads about 256
   tokens at a time). Each chunk is compared with the resume, and the job's similarity is the mean of
   its two best chunks, so benefits and legal boilerplate don't water it down. Local embeddings
   (sentence-transformers, MODEL_NAME); the chunk vectors are cached in job_embeddings.
2. Skill overlap: the share of the skills the job names that the resume has. A job naming fewer
   than FULL_SKILL_COUNT skills says little, so its overlap is pulled toward SKILL_PRIOR.
3. Fit = W_SIMILARITY x similarity + W_SKILLS x skill overlap, both 0-1.
4. Within each role family: fit becomes a percentile among the family's feed jobs, blended 50/50
   with fit itself (Kumal, Dec 2026), so a weak family's best job doesn't look as good as a strong
   family's best. That blend is worth up to FIT_POINTS.
5. Boosts and penalties in points (ADJUSTMENTS below), then clamped to 0-100.

The feed pool is every job with a role family that passes the filters, isn't a duplicate and isn't
closed. Jobs outside it keep their job_scores row with score NULL. Reasons and red flags are short
plain phrases for display.
"""

from __future__ import annotations

import bisect
import hashlib
import json
import logging
import re
import sqlite3
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

import numpy as np

from . import degrees, filters, skills, targeting
from .filters import said
from .models import ROLE_FAMILIES
from .resume import Resume
from .targeting import DEFAULT as DEFAULT_TARGETING
from .targeting import Targeting

log = logging.getLogger(__name__)

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
CHUNK_WORDS = 150
MAX_CHUNKS = 8
"""About the first 1,200 words of a description. Later text is mostly benefits and legal."""
TOP_CHUNKS = 2

SIMILARITY_FLOOR, SIMILARITY_CEILING = 0.15, 0.65
"""Raw cosine similarity mapped to 0-1 between these. With this model, unrelated tech text sits
around the floor and a close match near the ceiling."""
FULL_SKILL_COUNT = 3
SKILL_PRIOR = 0.25
W_SIMILARITY, W_SKILLS = 0.6, 0.4
PERCENTILE_SHARE = 0.5
FIT_POINTS = 85

LOCATION_POINTS = 5
FRESH_POINTS = 5
FRESH_DAYS = 3
SALARY_POINTS = 3
ENTRY_LEVEL_POINTS = 2
YEARS_POINTS = ((10, -35, -18), (8, -25, -13), (5, -15, -8), (3, -5, -5))
"""(at least this many years, points if required, points if only preferred), biggest first. The
penalty scales with the years; preferred is about half (Kumal, Dec 2026). Under 3 years: nothing."""
CLEARANCE_POINTS = -10
DEGREE_POINTS = -15
"""The posting requires a degree above a bachelor's (degrees.py). Never hides the job (Kumal, Dec 28, 2026)."""
MISSING_SKILLS_MIN = 3
""""Missing skills" is flagged when the job names at least this many skills the resume lacks and
the resume covers under half of what it names."""

ENCODE_BATCH_JOBS = 128
"""Jobs embedded per batch; each batch's vectors are saved before the next, so an interrupt keeps them."""


# ---------------- Embeddings ----------------


class Embedder(Protocol):
    name: str

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        """One L2-normalised float32 row per text."""
        ...


# What loading the model prints: the Hub's request lines (huggingface_hub 2 logs them as "httpx2"),
# its "unauthenticated requests" warning, the device and "Loading …" lines and a weights progress bar.
_MODEL_LOGGERS = ("httpx2", "huggingface_hub", "sentence_transformers", "transformers")


_quiet = False


def quiet_model_logs() -> None:
    """Keep the model load out of the run's log (run_feed.py calls this unless --verbose): only its
    errors show. Applied again once the libraries are imported (_silence), because importing them
    sets their own log levels."""
    global _quiet
    _quiet = True
    _silence()


def _silence() -> None:
    if not _quiet:
        return
    for name in _MODEL_LOGGERS:
        logging.getLogger(name).setLevel(logging.ERROR)
    # Child loggers the libraries gave a level of their own (the "unauthenticated" warning's).
    for name, logger in list(logging.Logger.manager.loggerDict.items()):
        if isinstance(logger, logging.Logger) and name.startswith(tuple(f"{n}." for n in _MODEL_LOGGERS)) and logger.level:
            logger.setLevel(logging.ERROR)
    # transformers draws its "Loading weights" bar with a switch of its own, not a logger. Only once
    # it's imported (by the model load): importing it is slow, and most runs never score.
    if "transformers" in sys.modules:
        try:
            from transformers.utils import logging as tf_logging

            tf_logging.disable_progress_bar()
        except Exception:  # a transformers without the switch: the bar just shows
            pass


class SentenceTransformerEmbedder:
    """The real model. Loaded on first use, from the local cache without asking the Hub; only the
    first ever load (nothing cached yet) downloads it (about 90 MB)."""

    def __init__(self, model_name: str = MODEL_NAME):
        self.name = model_name
        self._model = None

    def _load(self):
        from sentence_transformers import SentenceTransformer  # slow import: only when scoring

        _silence()
        try:
            return SentenceTransformer(self.name, local_files_only=True)
        except OSError as cached_error:  # not in the cache yet (or the cached copy is incomplete)
            # Only a missing file falls back to the Hub; any other error (torch, memory, a bad
            # config) is raised as it is, rather than hidden behind a download.
            log.info("score: downloading the scoring model %s (first run only)", self.name)
            log.debug("score: no usable cached copy: %s", cached_error)
            try:
                return SentenceTransformer(self.name)
            except Exception as e:
                raise RuntimeError(f"couldn't load the scoring model {self.name}: not cached ({cached_error}), and the download failed ({e})") from e

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        if self._model is None:
            self._model = self._load()
        return np.asarray(
            self._model.encode(list(texts), batch_size=64, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False),
            dtype=np.float32,
        )


def default_embedder() -> Embedder:
    return SentenceTransformerEmbedder()


def chunks(text: str, *, title: str = "") -> list[str]:
    """Up to MAX_CHUNKS pieces of CHUNK_WORDS words; the title leads the first."""
    words = text.split()
    pieces = [" ".join(words[i : i + CHUNK_WORDS]) for i in range(0, len(words), CHUNK_WORDS)][:MAX_CHUNKS]
    if title:
        pieces = [f"{title}. {pieces[0]}" if pieces else title, *pieces[1:]]
    return pieces


def resume_vector(embedder: Embedder, text: str) -> np.ndarray:
    vectors = embedder.encode(chunks(text))
    mean = vectors.mean(axis=0)
    return (mean / (np.linalg.norm(mean) or 1.0)).astype(np.float32)


def similarity(chunk_vectors: np.ndarray, resume_vec: np.ndarray) -> float:
    """Mean cosine of the TOP_CHUNKS best chunks (rows are normalised, so a dot product)."""
    if chunk_vectors.size == 0:
        return 0.0
    sims = np.sort(chunk_vectors @ resume_vec)[::-1][:TOP_CHUNKS]
    return float(sims.mean())


def normalise_similarity(raw: float) -> float:
    return min(1.0, max(0.0, (raw - SIMILARITY_FLOOR) / (SIMILARITY_CEILING - SIMILARITY_FLOOR)))


# ---------------- Skills ----------------


@dataclass(frozen=True)
class SkillMatch:
    overlap: float
    matched: tuple[str, ...]
    missing: tuple[str, ...]


def skill_match(job_text: str, resume: Resume) -> SkillMatch:
    return match_from(skills.find_skills(job_text, resume.vocabulary), resume)


def skill_text(job: JobRow) -> str:
    """Title and description, with the company's own name taken out: "Swift Transportation",
    "Salesforce" or "Snowflake" in their own postings aren't skills the job asks for."""
    text = f"{job.title}\n{job.description}"
    for word in {w for w in re.split(r"[^A-Za-z0-9.+#]+", job.company) if len(w) >= 4}:
        text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(word)}(?![A-Za-z0-9])", " ", text, flags=re.IGNORECASE)
    return text


def match_from(asked: Sequence[str], resume: Resume) -> SkillMatch:
    have = set(resume.skills)
    matched = tuple(s for s in asked if s in have)
    missing = tuple(s for s in asked if s not in have)
    if not asked:
        return SkillMatch(SKILL_PRIOR, (), ())
    raw = len(matched) / len(asked)
    confidence = min(1.0, len(asked) / FULL_SKILL_COUNT)
    return SkillMatch(confidence * raw + (1 - confidence) * SKILL_PRIOR, matched, missing)


# ---------------- Within the family ----------------


def percentiles(values: Sequence[float]) -> list[float]:
    """Each value's place among the others, 0 (lowest) to 1 (highest); ties share the middle of
    their places. A lone value is 0.5."""
    n = len(values)
    if n == 1:
        return [0.5]
    order = sorted(values)
    out = []
    for v in values:
        below = bisect.bisect_left(order, v)
        equal = bisect.bisect_right(order, v) - below
        out.append((below + (equal - 1) / 2) / (n - 1))
    return out


def percentile_among(pool: Sequence[float], value: float) -> float:
    """Where `value` would sit among `pool` (sorted), 0 to 1, without joining it: below all is 0,
    above all is 1, ties share the middle. An empty pool is 0.5, like a lone value."""
    if not pool:
        return 0.5
    below = bisect.bisect_left(pool, value)
    equal = bisect.bisect_right(pool, value) - below
    return (below + equal / 2) / len(pool)


# ---------------- Boosts, penalties, flags ----------------


@dataclass(frozen=True)
class Adjustment:
    points: int
    reason: str | None = None
    """Shown as a match reason (boosts)."""
    flag: str | None = None
    """Shown as a red flag (penalties, and warnings worth 0 points)."""


_ENTRY_TITLE = re.compile(
    r"\b(junior|jr\.?|entry[- ]level|new grad(?:uate)?|early[- ]career|apprentice)\b"
    r"|^\s*associate\b(?!\s*(?:director|vice|partner|principal|manager))"
    r"|\b(?:engineer|developer|analyst|technician|specialist|administrator|scientist)\s+(?:I|1)\b(?!\s*[I0-9])",
    re.IGNORECASE,
)
_ENTRY_TEXT = re.compile(
    r"\b(entry[- ]level|new grads?|new graduates?|recent (?:college |university )?grad(?:uate)?s?|early[- ]career|"
    r"0\s*(?:-|–|to)\s*[12]\+?\s*years?|no (?:prior )?experience (?:required|necessary))\b",
    re.IGNORECASE,
)
_CLEARANCE = re.compile(
    r"\b(security clearance|ts/sci|top secret(?:/sci)?\s+(?:clearance|security)|ts clearance|secret clearance|"
    r"active clearance|clearance (?:is )?required|clearable|"
    r"(?:active|current|ability to obtain|obtain and maintain)(?: a| an)? (?:dod |doe |ts |top secret )?(?:secret|clearance)|"
    r"dod clearance|q clearance)\b",
    re.IGNORECASE,
)
_CONTRACT = re.compile(
    r"\b(contract[- ]to[- ]hire|contract to perm|c2h|corp[- ]to[- ]corp|c2c|1099 (?:contractor|position|role|basis)|"
    r"w-?2 (?:contract|hourly)|contract (?:position|role|assignment|opportunity|basis|engagement|job)|"
    r"this is a contract|\d+\+?[- ](?:month|mo)s? contract|contract (?:duration|length|term)|duration: ?\d+ months?|"
    r"temporary (?:position|role|assignment|job))\b",
    re.IGNORECASE,
)
@dataclass(frozen=True)
class JobRow:
    id: int
    title: str
    company: str
    role_family: str | None
    """None only for a job you added whose title fits no role type."""
    locations: tuple[str, ...]
    remote: bool
    employment_type: str
    salary_min: float | None
    salary_max: float | None
    posted_at: str | None
    first_seen_at: str
    description: str
    move_for: str | None = None
    """Set for a Worth moving for job: ranked against the daily pool, with no location boost."""
    added: bool = False
    """You added it yourself: scored even if the filters would hide it, without moving anyone else's score."""

    @property
    def guest(self) -> bool:
        """Ranked against the daily feed without joining it, so it never moves a daily job's score: Worth
        moving for jobs, vague titles let in by their description, and jobs you added (SPEC.md)."""
        return bool(self.move_for) or self.added or filters.is_vague(self.title)


def adjustments(job: JobRow, match: SkillMatch, now: datetime, wanted: Targeting = DEFAULT_TARGETING) -> list[Adjustment]:
    """Boosts and penalties. Local and remote count only while Settings has that place, or remote, on,
    and never for a Worth moving for job (SPEC.md: scored the same way, without the location boost)."""
    out: list[Adjustment] = []
    city = None if job.move_for else next((c for loc in job.locations if (c := filters.local_city(loc, wanted.places))), None)
    if city is not None:
        out.append(Adjustment(LOCATION_POINTS, reason=f"Local: {city}"))
    elif not job.move_for and wanted.remote and filters.remote_problem(job.locations, job.remote, job.description, title=job.title, places=wanted.places) is None:
        out.append(Adjustment(LOCATION_POINTS, reason="Remote (US)"))

    when, word = (job.posted_at, "Posted") if job.posted_at else (job.first_seen_at, "Found")
    days = _days_ago(when, now)
    if days is not None and days <= FRESH_DAYS:
        ago = "today" if days == 0 else "1 day ago" if days == 1 else f"{days} days ago"
        out.append(Adjustment(FRESH_POINTS, reason=f"{word} {ago}"))

    if job.salary_min is not None or job.salary_max is not None:
        out.append(Adjustment(SALARY_POINTS, reason="Salary listed"))

    if _ENTRY_TITLE.search(job.title) or said(_ENTRY_TEXT, job.description):
        out.append(Adjustment(ENTRY_LEVEL_POINTS, reason="Entry-level friendly"))

    if (degree := degrees.required_degree(job.description)) is not None:
        out.append(Adjustment(DEGREE_POINTS, flag=degree.flag))
    out += _years(filters.years_asks(job.description))

    if said(_CLEARANCE, job.description):
        out.append(Adjustment(CLEARANCE_POINTS, flag="Needs security clearance"))
    if job.employment_type in ("full_time", "unknown") and said(_CONTRACT, job.description):
        out.append(Adjustment(0, flag="May be contract"))
    if len(match.missing) >= MISSING_SKILLS_MIN and len(match.matched) < len(match.missing):
        out.append(Adjustment(0, flag="Missing skills: " + ", ".join(match.missing[:3])))
    return out


def _years(asks: Sequence[filters.YearsAsk]) -> list[Adjustment]:
    """One penalty for the years asked: the biggest that applies, required or preferred (YEARS_POINTS)."""
    required = max((a.years for a in asks if not a.preferred), default=0)
    preferred = max((a.years for a in asks if a.preferred), default=0)
    options = [(_years_points(required, preferred=False), f"Asks for {required}+ years")]
    options.append((_years_points(preferred, preferred=True), f"Prefers {preferred}+ years"))
    points, flag = min(options, key=lambda o: o[0])  # ties: required first (min is stable)
    return [Adjustment(points, flag=flag)] if points < 0 else []


def _years_points(years: int, *, preferred: bool) -> int:
    for at_least, required_points, preferred_points in YEARS_POINTS:
        if years >= at_least:
            return preferred_points if preferred else required_points
    return 0


def _days_ago(iso: str | None, now: datetime) -> int | None:
    if not iso:
        return None
    try:
        then = datetime.fromisoformat(iso)
    except ValueError:
        return None
    if then.tzinfo is None:
        then = then.replace(tzinfo=UTC)
    return max(0, (now - then).days)


# ---------------- One job ----------------


@dataclass(frozen=True)
class JobScore:
    job_id: int
    score: int
    fit: float
    similarity: float
    skill_overlap: float
    family_percentile: float
    matched_skills: tuple[str, ...]
    missing_skills: tuple[str, ...]
    reasons: tuple[str, ...]
    red_flags: tuple[str, ...]


def combine(
    job: JobRow,
    *,
    raw_similarity: float,
    match: SkillMatch,
    fit: float,
    percentile: float,
    now: datetime,
    wanted: Targeting = DEFAULT_TARGETING,
) -> JobScore:
    sim = normalise_similarity(raw_similarity)
    base = PERCENTILE_SHARE * percentile + (1 - PERCENTILE_SHARE) * fit
    adj = adjustments(job, match, now, wanted)
    score = round(min(100.0, max(0.0, FIT_POINTS * base + sum(a.points for a in adj))))

    # Reasons: whatever added the most points. The fit parts count by their share of the absolute half.
    candidates: list[tuple[float, str]] = []
    absolute = FIT_POINTS * (1 - PERCENTILE_SHARE)
    if match.matched:
        candidates.append((absolute * W_SKILLS * match.overlap, "Uses " + ", ".join(match.matched[:3])))
    if sim >= 0.5:
        phrase = "Close match to your experience" if sim >= 0.7 else "Similar to your experience"
        candidates.append((absolute * W_SIMILARITY * sim, phrase))
    candidates += [(a.points, a.reason) for a in adj if a.reason and a.points > 0]
    candidates.sort(key=lambda c: -c[0])  # stable: ties keep the order above
    reasons = tuple(text for _, text in candidates[:3])

    flags = sorted((a for a in adj if a.flag), key=lambda a: a.points)  # biggest penalty first
    return JobScore(
        job_id=job.id,
        score=score,
        fit=fit,
        similarity=raw_similarity,
        skill_overlap=match.overlap,
        family_percentile=percentile,
        matched_skills=match.matched,
        missing_skills=match.missing,
        reasons=reasons,
        red_flags=tuple(a.flag for a in flags if a.flag),
    )


# ---------------- The whole feed ----------------


@dataclass
class ScoreSummary:
    scored: int = 0
    embedded: int = 0
    unscored: int = 0
    seconds: float = 0.0
    per_family: dict[str, int] = field(default_factory=dict)


_POOL = """
SELECT id, title, company, role_family, locations, remote, employment_type, salary_min, salary_max,
       posted_at, first_seen_at, description, move_for, id IN (SELECT job_id FROM added_jobs) AS added
FROM jobs
WHERE listing_closed_at IS NULL AND ((role_family IS NOT NULL AND excluded_reason IS NULL AND duplicate_of IS NULL)
      OR id IN (SELECT job_id FROM added_jobs))
ORDER BY id
"""


def feed_pool(conn: sqlite3.Connection) -> list[JobRow]:
    return _rows(conn, _POOL)


def _rows(conn: sqlite3.Connection, sql: str, args: Sequence = ()) -> list[JobRow]:
    return [
        JobRow(
            id=r["id"],
            title=r["title"],
            company=r["company"],
            role_family=r["role_family"],
            locations=tuple(json.loads(r["locations"] or "[]")),
            remote=bool(r["remote"]),
            employment_type=r["employment_type"],
            salary_min=r["salary_min"],
            salary_max=r["salary_max"],
            posted_at=r["posted_at"],
            first_seen_at=r["first_seen_at"],
            description=r["description"] or "",
            move_for=r["move_for"],
            added=bool(r["added"]),
        )
        for r in conn.execute(sql, args)
    ]


CHUNKER = f"v1:{CHUNK_WORDS}:{MAX_CHUNKS}"
"""Part of the embedding cache key: change the chunking (or bump v1) and every job is embedded again."""


def _text_hash(model: str, job: JobRow) -> str:
    return hashlib.sha256(f"{model}\n{CHUNKER}\n{job.title}\n{job.description}".encode()).hexdigest()


def _fill_pool(conn: sqlite3.Connection, jobs: Sequence[JobRow]) -> None:
    """The feed's job ids in a temp table, so cache reads and the "left the feed" update can join it."""
    with conn:
        conn.execute("CREATE TEMP TABLE IF NOT EXISTS _pool (id INTEGER PRIMARY KEY)")
        conn.execute("DELETE FROM _pool")
        conn.executemany("INSERT INTO _pool (id) VALUES (?)", [(j.id,) for j in jobs])


def job_vectors(conn: sqlite3.Connection, jobs: Sequence[JobRow], embedder: Embedder) -> tuple[dict[int, np.ndarray], int]:
    """Chunk vectors per job, from the cache where the text, chunking and model are unchanged,
    otherwise embedded now and saved. Reads only the feed's rows (_pool). Returns the vectors and
    how many jobs were embedded."""
    cached = {
        r["job_id"]: r
        for r in conn.execute(
            "SELECT job_id, text_hash, model, dims, vectors FROM job_embeddings WHERE job_id IN (SELECT id FROM _pool)"
        )
    }
    out: dict[int, np.ndarray] = {}
    todo: list[tuple[JobRow, str]] = []
    for job in jobs:
        h = _text_hash(embedder.name, job)
        row = cached.get(job.id)
        if row is not None and row["text_hash"] == h and row["model"] == embedder.name:
            out[job.id] = np.frombuffer(row["vectors"], dtype=np.float16).reshape(-1, row["dims"]).astype(np.float32)
        else:
            todo.append((job, h))

    for start in range(0, len(todo), ENCODE_BATCH_JOBS):
        batch = todo[start : start + ENCODE_BATCH_JOBS]
        pieces = [chunks(job.description, title=job.title) for job, _ in batch]
        flat = embedder.encode([p for ps in pieces for p in ps])
        rows = []
        i = 0
        for (job, h), ps in zip(batch, pieces):
            vecs = flat[i : i + len(ps)].astype(np.float16)
            i += len(ps)
            out[job.id] = vecs.astype(np.float32)  # same precision as a cached read, so scores don't drift
            rows.append((job.id, h, embedder.name, vecs.shape[1], vecs.tobytes()))
        with conn:
            conn.executemany(
                "INSERT INTO job_embeddings (job_id, text_hash, model, dims, vectors) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(job_id) DO UPDATE SET text_hash = excluded.text_hash, model = excluded.model, "
                "dims = excluded.dims, vectors = excluded.vectors",
                rows,
            )
        log.info("score: embedded %d of %d new or changed descriptions", min(start + len(batch), len(todo)), len(todo))
    return out, len(todo)


def job_skills(conn: sqlite3.Connection, jobs: Sequence[JobRow], resume: Resume) -> dict[int, list[str]]:
    """The skills each job names, from the cache where the text, company and vocabulary are unchanged."""
    vocab = skills.signature(resume.vocabulary)
    cached = {
        r["job_id"]: (r["text_hash"], r["asked"])
        for r in conn.execute("SELECT job_id, text_hash, asked FROM job_skill_matches WHERE job_id IN (SELECT id FROM _pool)")
    }
    out: dict[int, list[str]] = {}
    fresh = []
    for job in jobs:
        h = hashlib.sha256(f"{vocab}\n{job.company}\n{job.title}\n{job.description}".encode()).hexdigest()
        hit = cached.get(job.id)
        if hit is not None and hit[0] == h:
            out[job.id] = json.loads(hit[1])
        else:
            out[job.id] = skills.find_skills(skill_text(job), resume.vocabulary)
            fresh.append((job.id, h, json.dumps(out[job.id])))
    with conn:
        conn.executemany(
            "INSERT INTO job_skill_matches (job_id, text_hash, asked) VALUES (?, ?, ?) "
            "ON CONFLICT(job_id) DO UPDATE SET text_hash = excluded.text_hash, asked = excluded.asked",
            fresh,
        )
    return out


def score_all(
    conn: sqlite3.Connection, resume: Resume, embedder: Embedder, *, now: datetime | None = None
) -> ScoreSummary:
    started = time.monotonic()
    now = now or datetime.now(UTC)
    jobs = feed_pool(conn)
    summary = ScoreSummary()
    wanted = targeting.load(conn)
    _fill_pool(conn, jobs)
    vectors, summary.embedded = job_vectors(conn, jobs, embedder)
    asked = job_skills(conn, jobs, resume)
    resume_vec = resume_vector(embedder, resume.text) if jobs else None

    parts: dict[int, tuple[float, SkillMatch, float]] = {}
    for job in jobs:
        raw = similarity(vectors[job.id], resume_vec)
        match = match_from(asked[job.id], resume)
        fit = W_SIMILARITY * normalise_similarity(raw) + W_SKILLS * match.overlap
        parts[job.id] = (raw, match, fit)

    by_family: dict[str | None, list[JobRow]] = {}
    for job in jobs:
        by_family.setdefault(job.role_family, []).append(job)
    results: list[JobScore] = []
    for family, members in by_family.items():
        guests = {j.id for j in members if j.guest}
        daily = [j for j in members if j.id not in guests]
        pcts = dict(zip((j.id for j in daily), percentiles([parts[j.id][2] for j in daily]) if daily else []))
        # A job you added that fits no role type is ranked against every daily job.
        pool = sorted(parts[j.id][2] for j in (daily if family else (j for j in jobs if not j.guest)))
        pcts.update((j.id, percentile_among(pool, parts[j.id][2])) for j in members if j.id in guests)
        for job in members:
            raw, match, fit = parts[job.id]
            results.append(combine(job, raw_similarity=raw, match=match, fit=fit, percentile=pcts[job.id], now=now, wanted=wanted))
        if family:
            summary.per_family[family] = len(members)

    scored_at = now.isoformat(timespec="seconds")
    with conn:
        _save(conn, results, scored_at)
        summary.unscored = conn.execute(
            "UPDATE job_scores SET score = NULL, family_percentile = NULL, scored_at = ? "
            # A job you acted on keeps its last score when its listing closes (Kumal, Dec 2026). One you
            # added keeps its too, and may have been added after this read the jobs.
            "WHERE score IS NOT NULL AND job_id NOT IN (SELECT id FROM _pool) "
            "AND job_id NOT IN (SELECT id FROM jobs WHERE status != 'new') AND job_id NOT IN (SELECT job_id FROM added_jobs)",
            (scored_at,),
        ).rowcount
        # The dashboard's "Skills we found" list: the skills every job was just scored against.
        conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES ('resume_skills', ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (json.dumps(list(resume.skills)), scored_at),
        )
    summary.scored = len(results)
    summary.seconds = time.monotonic() - started
    return summary


def _save(conn: sqlite3.Connection, results: Sequence[JobScore], scored_at: str) -> None:
    """The caller holds the transaction."""
    conn.executemany(
        "INSERT INTO job_scores (job_id, score, fit, similarity, skill_overlap, family_percentile, matched_skills, "
        "missing_skills, reasons, red_flags, scored_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(job_id) DO UPDATE SET score = excluded.score, fit = excluded.fit, "
        "similarity = excluded.similarity, skill_overlap = excluded.skill_overlap, "
        "family_percentile = excluded.family_percentile, matched_skills = excluded.matched_skills, "
        "missing_skills = excluded.missing_skills, reasons = excluded.reasons, red_flags = excluded.red_flags, "
        "scored_at = excluded.scored_at",
        [
            (
                r.job_id, r.score, r.fit, r.similarity, r.skill_overlap, r.family_percentile,
                json.dumps(list(r.matched_skills)), json.dumps(list(r.missing_skills)),
                json.dumps(list(r.reasons)), json.dumps(list(r.red_flags)), scored_at,
            )
            for r in results
        ],
    )  # fmt: skip


def score_added(conn: sqlite3.Connection, job_id: int, resume: Resume, embedder: Embedder, *, now: datetime | None = None) -> JobScore | None:
    """Score one job you just added, the way the next run will: ranked against the fits the daily jobs of its
    role type already have. None if there's no such job to score. Holds the write lock only to save."""
    now = now or datetime.now(UTC)
    job = next((j for j in _rows(conn, f"SELECT * FROM ({_POOL}) WHERE id = ?", (job_id,)) if j.added), None)
    if job is None:
        return None
    _fill_pool(conn, [job])
    vectors, _ = job_vectors(conn, [job], embedder)
    match = match_from(job_skills(conn, [job], resume)[job.id], resume)
    raw = similarity(vectors[job.id], resume_vector(embedder, resume.text))
    fit = W_SIMILARITY * normalise_similarity(raw) + W_SKILLS * match.overlap
    daily = conn.execute(
        "SELECT s.fit, j.title FROM job_scores s JOIN jobs j ON j.id = s.job_id WHERE s.score IS NOT NULL AND s.fit IS NOT NULL "
        "AND j.excluded_reason IS NULL AND j.duplicate_of IS NULL AND j.listing_closed_at IS NULL AND j.move_for IS NULL "
        "AND j.id NOT IN (SELECT job_id FROM added_jobs) AND (:family IS NULL OR j.role_family = :family)",
        {"family": job.role_family},
    )
    pool = sorted(r["fit"] for r in daily if not filters.is_vague(r["title"]))
    result = combine(job, raw_similarity=raw, match=match, fit=fit, percentile=percentile_among(pool, fit), now=now, wanted=targeting.load(conn))
    with conn:
        _save(conn, [result], now.isoformat(timespec="seconds"))
    return result


# ---------------- Report ----------------


@dataclass(frozen=True)
class Ranked:
    score: int
    family: str
    title: str
    company: str
    where: str
    reasons: tuple[str, ...]
    red_flags: tuple[str, ...]


def ranked(conn: sqlite3.Connection, *, family: str | None = None, limit: int = 10) -> list[Ranked]:
    sql = (
        "SELECT s.score, j.role_family, j.title, j.company, j.locations, j.remote, s.reasons, s.red_flags "
        "FROM job_scores s JOIN jobs j ON j.id = s.job_id WHERE s.score IS NOT NULL AND j.move_for IS NULL"
        + (" AND j.role_family = ?" if family else "")
        + " ORDER BY s.score DESC, s.fit DESC, j.id LIMIT ?"
    )
    args: tuple = (family, limit) if family else (limit,)
    out = []
    for r in conn.execute(sql, args):
        locs = json.loads(r["locations"] or "[]")
        where = locs[0] if locs else ("Remote" if r["remote"] else "")
        out.append(
            Ranked(
                r["score"], r["role_family"], r["title"], r["company"], where,
                tuple(json.loads(r["reasons"])), tuple(json.loads(r["red_flags"])),
            )
        )  # fmt: skip
    return out


def format_report(conn: sqlite3.Connection, *, per_family: int = 10, overall: int = 20) -> list[str]:
    labels = dict(ROLE_FAMILIES)
    counts = dict(
        conn.execute(
            "SELECT j.role_family, COUNT(*) FROM job_scores s JOIN jobs j ON j.id = s.job_id "
            "WHERE s.score IS NOT NULL GROUP BY j.role_family"
        ).fetchall()
    )
    lines: list[str] = []
    for code, label in ROLE_FAMILIES:
        lines += ["", f"== {label}: top {per_family} of {counts.get(code, 0)} =="]
        rows = ranked(conn, family=code, limit=per_family)
        lines += [l for r in rows for l in _lines(r)] or ["  (no scored jobs)"]
    lines += ["", f"== Top {overall} overall =="]
    top = ranked(conn, limit=overall)
    lines += [l for r in top for l in _lines(r, family=labels.get(r.family, r.family))] or ["  (no scored jobs)"]
    return lines


def _lines(r: Ranked, *, family: str | None = None) -> list[str]:
    title = r.title if len(r.title) <= 90 else r.title[:89] + "…"
    head = f"{r.score:>4}  {title} | {r.company}" + (f" | {r.where}" if r.where else "")
    if family:
        head += f"  [{family}]"
    out = [head]
    if r.reasons:
        out.append("        + " + "; ".join(r.reasons))
    if r.red_flags:
        out.append("        ! " + "; ".join(r.red_flags))
    return out


def rescore(conn: sqlite3.Connection, resume: Resume, embedder: Embedder) -> ScoreSummary:
    """Score the stored jobs and log a one-line summary."""
    summary = score_all(conn, resume, embedder)
    log.info(
        "score: %d feed jobs scored (%d embedded this run, %d no longer in the feed) in %.0fs",
        summary.scored,
        summary.embedded,
        summary.unscored,
        summary.seconds,
    )
    return summary

