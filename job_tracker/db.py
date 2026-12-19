"""SQLite storage: schema, migrations, and the writes one run needs.

One record per job for its whole life. Status values match `web/lib/types.ts`:
new → saved ("To apply") → applied → interviewing → offer, or closed / skipped.

Timestamps are ISO-8601 UTC strings. Lists (locations, tags, flags) are stored as JSON arrays.

After collection, `process_run` recomputes dedupe links, filter results and staleness over every
stored job, and stores per-source stage counts. None of that deletes or hides data for good:
`duplicate_of`, `repost_of`, `excluded_reason` and `listing_closed_at` are just columns, and the
next run recomputes them.
Schema version lives in `PRAGMA user_version`; add a new entry to MIGRATIONS for each change.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TypedDict

from . import dedupe, filters
from .models import ATS_NAMES, EMPLOYMENT_TYPES, SALARY_PERIODS, NormalizedJob

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "job_tracker.db"

STATUSES: tuple[tuple[str, str, int], ...] = (
    ("new", "New", 1),
    ("saved", "To apply", 2),
    ("applied", "Applied", 3),
    ("interviewing", "Interviewing", 4),
    ("offer", "Offer", 5),
    ("closed", "Closed", 6),
    ("skipped", "Skipped", 7),
)


def _in(values: Iterable[str]) -> str:
    return ", ".join(f"'{v}'" for v in values)


_SCHEMA_V1 = f"""
CREATE TABLE statuses (
    code        TEXT PRIMARY KEY,
    label       TEXT NOT NULL,
    sort_order  INTEGER NOT NULL UNIQUE
);

CREATE TABLE companies (
    id              INTEGER PRIMARY KEY,
    name            TEXT NOT NULL,
    ats             TEXT NOT NULL CHECK (ats IN ({_in(ATS_NAMES)})),
    slug            TEXT NOT NULL,
    tags            TEXT NOT NULL DEFAULT '[]',
    added_via       TEXT NOT NULL CHECK (added_via IN ('seed', 'harvest', 'search', 'manual')),
    active          INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at      TEXT NOT NULL,
    last_checked_at TEXT,
    last_job_count  INTEGER,
    last_error      TEXT,
    UNIQUE (ats, slug)
);

CREATE TABLE runs (
    id                INTEGER PRIMARY KEY,
    started_at        TEXT NOT NULL,
    finished_at       TEXT,
    status            TEXT NOT NULL CHECK (status IN ('running', 'ok', 'partial', 'failed')),
    companies_checked INTEGER NOT NULL DEFAULT 0,
    jobs_found        INTEGER NOT NULL DEFAULT 0,
    jobs_new          INTEGER NOT NULL DEFAULT 0,
    errors            INTEGER NOT NULL DEFAULT 0,
    error             TEXT
);

CREATE TABLE run_sources (
    id           INTEGER PRIMARY KEY,
    run_id       INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    company_id   INTEGER REFERENCES companies(id) ON DELETE SET NULL,
    source       TEXT NOT NULL,
    started_at   TEXT NOT NULL,
    duration_ms  INTEGER NOT NULL,
    ok           INTEGER NOT NULL CHECK (ok IN (0, 1)),
    jobs_found   INTEGER NOT NULL DEFAULT 0,
    jobs_new     INTEGER NOT NULL DEFAULT 0,
    http_status  INTEGER,
    error        TEXT
);
CREATE INDEX run_sources_run ON run_sources(run_id);
CREATE INDEX run_sources_company ON run_sources(company_id);

CREATE TABLE jobs (
    id                INTEGER PRIMARY KEY,
    source            TEXT NOT NULL,
    ats               TEXT CHECK (ats IS NULL OR ats IN ({_in(ATS_NAMES)})),
    external_id       TEXT NOT NULL,
    company_id        INTEGER REFERENCES companies(id) ON DELETE SET NULL,
    company           TEXT NOT NULL,
    title             TEXT NOT NULL,
    role_family       TEXT CHECK (role_family IS NULL OR role_family IN ('software', 'data')),
    locations         TEXT NOT NULL DEFAULT '[]',
    remote            INTEGER NOT NULL DEFAULT 0 CHECK (remote IN (0, 1)),
    employment_type   TEXT NOT NULL DEFAULT 'unknown' CHECK (employment_type IN ({_in(EMPLOYMENT_TYPES)})),
    salary_min        REAL,
    salary_max        REAL,
    salary_currency   TEXT,
    salary_period     TEXT CHECK (salary_period IS NULL OR salary_period IN ({_in(SALARY_PERIODS)})),
    posted_at         TEXT,
    first_seen_at     TEXT NOT NULL,
    last_seen_at      TEXT NOT NULL,
    first_seen_run_id INTEGER REFERENCES runs(id) ON DELETE SET NULL,
    last_seen_run_id  INTEGER REFERENCES runs(id) ON DELETE SET NULL,
    url               TEXT,
    apply_url         TEXT,
    description       TEXT NOT NULL DEFAULT '',
    status            TEXT NOT NULL DEFAULT 'new' REFERENCES statuses(code),
    status_changed_at TEXT NOT NULL,
    UNIQUE (source, external_id)
);
CREATE INDEX jobs_status ON jobs(status);
CREATE INDEX jobs_company ON jobs(company_id);
CREATE INDEX jobs_last_seen_run ON jobs(last_seen_run_id);

CREATE TABLE status_history (
    id          INTEGER PRIMARY KEY,
    job_id      INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    status      TEXT NOT NULL REFERENCES statuses(code),
    changed_at  TEXT NOT NULL,
    note        TEXT
);
CREATE INDEX status_history_job ON status_history(job_id, changed_at);
"""

_SCHEMA_V2 = """
ALTER TABLE jobs ADD COLUMN duplicate_of INTEGER REFERENCES jobs(id) ON DELETE SET NULL;
ALTER TABLE jobs ADD COLUMN repost_of INTEGER REFERENCES jobs(id) ON DELETE SET NULL;
ALTER TABLE jobs ADD COLUMN flags TEXT NOT NULL DEFAULT '[]';
ALTER TABLE jobs ADD COLUMN excluded_reason TEXT;
ALTER TABLE jobs ADD COLUMN missed_runs INTEGER NOT NULL DEFAULT 0;
ALTER TABLE jobs ADD COLUMN listing_closed_at TEXT;
CREATE INDEX jobs_duplicate_of ON jobs(duplicate_of);
CREATE INDEX jobs_repost_of ON jobs(repost_of);

-- The one definition of where a job stands in the feed, for the dashboard and the run summary.
-- Order matters: a job you acted on stays in your lists even if a filter or a closed listing would
-- otherwise hide it (duplicate_of is never set on acted jobs).
CREATE VIEW job_feed_state AS
SELECT id,
       CASE
         WHEN duplicate_of IS NOT NULL      THEN 'duplicate'
         WHEN status != 'new'               THEN 'acted'
         WHEN excluded_reason IS NOT NULL   THEN 'excluded'
         WHEN listing_closed_at IS NOT NULL THEN 'closed'
         WHEN repost_of IS NOT NULL         THEN 'repost'
         ELSE 'new'
       END AS feed_state
FROM jobs;

CREATE TABLE run_stage_counts (
    run_id        INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    source        TEXT NOT NULL,
    found         INTEGER NOT NULL,
    after_dedupe  INTEGER NOT NULL,
    after_filters INTEGER NOT NULL,
    new           INTEGER NOT NULL,
    PRIMARY KEY (run_id, source)
);
"""

MIGRATIONS: tuple[str, ...] = (_SCHEMA_V1, _SCHEMA_V2)


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def connect(path: str | Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Open (creating if needed) and migrate the database."""
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if str(path) != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    migrate(conn)
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > len(MIGRATIONS):
        raise RuntimeError(f"database schema v{version} is newer than this code (v{len(MIGRATIONS)})")
    for target, script in enumerate(MIGRATIONS[version:], start=version + 1):
        # executescript commits first; wrap each migration in its own transaction.
        try:
            conn.executescript(f"BEGIN;\n{script}\nPRAGMA user_version = {target};\nCOMMIT;")
        except sqlite3.Error:
            if conn.in_transaction:
                conn.rollback()
            raise
    with conn:
        conn.executemany(
            "INSERT INTO statuses (code, label, sort_order) VALUES (?, ?, ?) "
            "ON CONFLICT(code) DO UPDATE SET label = excluded.label, sort_order = excluded.sort_order",
            STATUSES,
        )


# ---------------- Companies ----------------


@dataclass(frozen=True)
class Company:
    id: int
    name: str
    ats: str
    slug: str
    tags: tuple[str, ...]


class SeedCompany(TypedDict):
    name: str
    ats: str
    slug: str
    tags: list[str]


def sync_seed_companies(conn: sqlite3.Connection, seeds: Iterable[SeedCompany], *, now: str | None = None) -> int:
    """Add seed companies missing from the DB, and keep name/tags of rows that came from the seed
    list in step with it. Rows added another way (harvest, search, manual) are never touched, and
    nothing is deactivated or deleted. Returns rows added."""
    now = now or utc_now()
    added = 0
    with conn:
        for s in seeds:
            tags = json.dumps(list(s.get("tags", ())))
            exists = conn.execute(
                "SELECT 1 FROM companies WHERE ats = ? AND slug = ?", (s["ats"], s["slug"])
            ).fetchone()
            if exists:
                conn.execute(
                    "UPDATE companies SET name = ?, tags = ? WHERE ats = ? AND slug = ? AND added_via = 'seed'",
                    (s["name"], tags, s["ats"], s["slug"]),
                )
            else:
                conn.execute(
                    "INSERT INTO companies (name, ats, slug, tags, added_via, created_at) VALUES (?, ?, ?, ?, 'seed', ?)",
                    (s["name"], s["ats"], s["slug"], tags, now),
                )
                added += 1
    return added


def seed_rows_not_in(conn: sqlite3.Connection, seeds: Iterable[SeedCompany]) -> list[tuple[str, str]]:
    """Active seed companies that are no longer in the seed list (removed or slug fixed in the YAML).
    They keep running until deactivated; the caller warns about them."""
    listed = {(s["ats"], s["slug"]) for s in seeds}
    rows = conn.execute("SELECT ats, slug FROM companies WHERE added_via = 'seed' AND active = 1 ORDER BY id")
    return [(r["ats"], r["slug"]) for r in rows if (r["ats"], r["slug"]) not in listed]


def find_company(conn: sqlite3.Connection, ats: str, slug: str) -> sqlite3.Row | None:
    """The company row for this board, matching the slug case-insensitively."""
    return conn.execute(
        "SELECT id, name, ats, slug, active FROM companies WHERE ats = ? AND lower(slug) = lower(?)", (ats, slug)
    ).fetchone()


def add_harvested_company(conn: sqlite3.Connection, *, name: str, ats: str, slug: str, now: str | None = None) -> Company:
    """Add a board found through an apply link (added_via 'harvest', active)."""
    with conn:
        cur = conn.execute(
            "INSERT INTO companies (name, ats, slug, tags, added_via, created_at) VALUES (?, ?, ?, '[]', 'harvest', ?)",
            (name, ats, slug, now or utc_now()),
        )
    return Company(int(cur.lastrowid), name, ats, slug, ())


def active_companies(conn: sqlite3.Connection) -> list[Company]:
    rows = conn.execute("SELECT id, name, ats, slug, tags FROM companies WHERE active = 1 ORDER BY id").fetchall()
    return [Company(r["id"], r["name"], r["ats"], r["slug"], tuple(json.loads(r["tags"]))) for r in rows]


def _mark_company_checked(
    conn: sqlite3.Connection, company_id: int, *, job_count: int | None, error: str | None, now: str
) -> None:
    conn.execute(
        "UPDATE companies SET last_checked_at = ?, last_job_count = COALESCE(?, last_job_count), last_error = ? "
        "WHERE id = ?",
        (now, job_count, error, company_id),
    )


# ---------------- Runs ----------------


ABANDONED_AFTER = timedelta(hours=2)
"""A run still 'running' this long after it started was killed (SIGKILL, crash, sleep) and is
closed as failed by the next run. Real runs take a few minutes."""


def start_run(conn: sqlite3.Connection, *, now: str | None = None) -> int:
    now = now or utc_now()
    with conn:
        try:
            cutoff = (datetime.fromisoformat(now) - ABANDONED_AFTER).isoformat(timespec="seconds")
        except ValueError:
            cutoff = None
        if cutoff:
            conn.execute(
                "UPDATE runs SET status = 'failed', finished_at = ?, error = 'abandoned' "
                "WHERE status = 'running' AND started_at < ?",
                (now, cutoff),
            )
        cur = conn.execute("INSERT INTO runs (started_at, status) VALUES (?, 'running')", (now,))
    return int(cur.lastrowid)


def _log_run_source(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    company_id: int | None,
    source: str,
    started_at: str,
    duration_ms: int,
    ok: bool,
    jobs_found: int = 0,
    jobs_new: int = 0,
    http_status: int | None = None,
    error: str | None = None,
) -> None:
    conn.execute(
        "INSERT INTO run_sources (run_id, company_id, source, started_at, duration_ms, ok, jobs_found, jobs_new, "
        "http_status, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (run_id, company_id, source, started_at, duration_ms, int(ok), jobs_found, jobs_new, http_status, error),
    )


def record_board_result(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    company_id: int | None,
    source: str,
    started_at: str,
    duration_ms: int,
    jobs: list[NormalizedJob] | None,
    http_status: int | None = None,
    error: str | None = None,
    keep_jobs_on_error: bool = False,
) -> int:
    """Store one source's outcome in ONE transaction: its jobs (if it succeeded), its run_sources
    row and the company's last-checked stamp. Either all of it lands or none of it does. Returns how
    many jobs were new.

    A board (company_id set) is all or nothing: on error its jobs are not stored. Indeed
    (company_id None) passes `keep_jobs_on_error`: if some of its searches failed, the jobs from the
    others are still stored, but its run_sources row is not ok, so nothing counts as missed."""
    ok = error is None
    new = 0
    with conn:
        if (ok or keep_jobs_on_error) and jobs:
            _, new = _upsert_jobs(conn, jobs, run_id=run_id, company_id=company_id, now=started_at)
        _log_run_source(
            conn,
            run_id,
            company_id=company_id,
            source=source,
            started_at=started_at,
            duration_ms=duration_ms,
            ok=ok,
            jobs_found=len(jobs or []) if (ok or keep_jobs_on_error) else 0,
            jobs_new=new,
            http_status=http_status,
            error=error,
        )
        if company_id is not None:
            _mark_company_checked(
                conn, company_id, job_count=len(jobs or []) if ok else None, error=error, now=started_at
            )
    return new


def finish_run(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    status: str,
    companies_checked: int,
    jobs_found: int,
    jobs_new: int,
    errors: int,
    error: str | None = None,
    now: str | None = None,
) -> None:
    with conn:
        conn.execute(
            "UPDATE runs SET finished_at = ?, status = ?, companies_checked = ?, jobs_found = ?, jobs_new = ?, "
            "errors = ?, error = ? WHERE id = ?",
            (now or utc_now(), status, companies_checked, jobs_found, jobs_new, errors, error, run_id),
        )


# ---------------- Jobs ----------------


def upsert_jobs(
    conn: sqlite3.Connection,
    jobs: Iterable[NormalizedJob],
    *,
    run_id: int,
    company_id: int | None,
    now: str | None = None,
) -> tuple[int, int]:
    """Insert new jobs (status 'new', with a first history row) and refresh ones already known.

    A known job keeps its status and history; only its posting fields and last-seen stamps change.
    Returns (seen, new). All writes for one call happen in one transaction.
    """
    with conn:
        return _upsert_jobs(conn, jobs, run_id=run_id, company_id=company_id, now=now or utc_now())


def _upsert_jobs(
    conn: sqlite3.Connection, jobs: Iterable[NormalizedJob], *, run_id: int, company_id: int | None, now: str
) -> tuple[int, int]:
    """upsert_jobs without its own transaction (the caller owns it)."""
    seen = new = 0
    for job in jobs:
        fields = _job_fields(job)
        row = conn.execute(
            "SELECT id FROM jobs WHERE source = ? AND external_id = ?", (job.source, job.external_id)
        ).fetchone()
        if row is None:
            cols = ", ".join(fields)
            marks = ", ".join("?" for _ in fields)
            cur = conn.execute(
                f"INSERT INTO jobs ({cols}, company_id, first_seen_at, last_seen_at, first_seen_run_id, "
                f"last_seen_run_id, status, status_changed_at) VALUES ({marks}, ?, ?, ?, ?, ?, 'new', ?)",
                (*fields.values(), company_id, now, now, run_id, run_id, now),
            )
            conn.execute(
                "INSERT INTO status_history (job_id, status, changed_at, note) VALUES (?, 'new', ?, ?)",
                (cur.lastrowid, now, f"found by run {run_id}"),
            )
            new += 1
        else:
            # role_family is owned by the filter phase once set, so a refresh never clears it.
            keep = ("source", "external_id", "role_family")
            sets = ", ".join(f"{k} = ?" for k in fields if k not in keep)
            values = [v for k, v in fields.items() if k not in keep]
            conn.execute(
                f"UPDATE jobs SET {sets}, company_id = COALESCE(?, company_id), last_seen_at = ?, "
                "last_seen_run_id = ?, missed_runs = 0, listing_closed_at = NULL WHERE id = ?",
                (*values, company_id, now, run_id, row["id"]),
            )
        seen += 1
    return seen, new


def _job_fields(job: NormalizedJob) -> dict[str, object]:
    return {
        "source": job.source,
        "ats": job.ats,
        "external_id": job.external_id,
        "company": job.company,
        "title": job.title,
        "role_family": job.role_family,
        "locations": json.dumps(list(job.locations)),
        "remote": int(job.remote),
        "employment_type": job.employment_type,
        "salary_min": job.salary_min,
        "salary_max": job.salary_max,
        "salary_currency": job.salary_currency,
        "salary_period": job.salary_period,
        "posted_at": job.posted_at,
        "url": job.url,
        "apply_url": job.apply_url,
        "description": job.description,
    }


# ---------------- After collection: dedupe, filter, staleness, counts ----------------

MISSED_RUNS_TO_CLOSE = 3
MISSED_RUNS_TO_CLOSE_BY_SOURCE = {"indeed": 5}
"""Indeed results are a search (ranked, and limited to recent postings), not a full board, so an
open Indeed job can drop out of them; it gets more runs before it is marked closed."""


def missed_runs_to_close(source: str) -> int:
    return MISSED_RUNS_TO_CLOSE_BY_SOURCE.get(source, MISSED_RUNS_TO_CLOSE)


@dataclass(frozen=True)
class StageCounts:
    source: str
    found: int
    after_dedupe: int
    after_filters: int
    new: int


def process_run(
    conn: sqlite3.Connection, run_id: int, *, now: str | None = None, staleness: bool = True
) -> list[StageCounts]:
    """Everything after collection, in one transaction: staleness, filters, dedupe links (filters
    first, so dedupe can prefer a copy that passes), then the per-source counts for this run.
    An interrupted run passes `staleness=False`: what it stored still gets filtered and linked, but
    nothing counts as missed from a half-finished run. Returns the counts."""
    now = now or utc_now()
    with conn:
        if staleness:
            update_staleness(conn, run_id, now=now)
        apply_filters(conn)
        apply_dedupe(conn)
        return _store_stage_counts(conn, run_id)


def update_staleness(conn: sqlite3.Connection, run_id: int, *, now: str) -> int:
    """Count a miss for every open job that wasn't seen this run although its source was checked in
    full (an ok run_sources row: the job's company board, or Indeed). Close it at the source's limit.
    A board that errored, or wasn't checked (inactive, --sources), costs its jobs nothing. Jobs seen
    again are reset by the upsert. Returns how many jobs were closed now."""
    conn.execute(
        """
        UPDATE jobs SET missed_runs = missed_runs + 1
        WHERE listing_closed_at IS NULL
          AND (last_seen_run_id IS NULL OR last_seen_run_id != :run)
          AND (
            (source = 'indeed' AND EXISTS (
                SELECT 1 FROM run_sources s WHERE s.run_id = :run AND s.source = 'indeed' AND s.ok = 1))
            OR (source != 'indeed' AND company_id IN (
                SELECT s.company_id FROM run_sources s
                WHERE s.run_id = :run AND s.ok = 1 AND s.company_id IS NOT NULL))
          )
        """,
        {"run": run_id},
    )
    closed = 0
    for source, limit in [*MISSED_RUNS_TO_CLOSE_BY_SOURCE.items(), (None, MISSED_RUNS_TO_CLOSE)]:
        if source is None:
            others = tuple(MISSED_RUNS_TO_CLOSE_BY_SOURCE)
            marks = ", ".join("?" for _ in others)
            cur = conn.execute(
                f"UPDATE jobs SET listing_closed_at = ? WHERE listing_closed_at IS NULL AND missed_runs >= ? "
                f"AND source NOT IN ({marks})",
                (now, limit, *others),
            )
        else:
            cur = conn.execute(
                "UPDATE jobs SET listing_closed_at = ? WHERE listing_closed_at IS NULL AND missed_runs >= ? "
                "AND source = ?",
                (now, limit, source),
            )
        closed += cur.rowcount
    return closed


def _records(conn: sqlite3.Connection) -> list[dedupe.Record]:
    rows = conn.execute(
        """
        SELECT j.id, j.source, j.ats, j.external_id, j.company, j.title, j.locations, j.remote, j.apply_url,
               j.status, j.status_changed_at, j.first_seen_at, j.listing_closed_at, j.excluded_reason,
               c.slug AS company_slug,
               (SELECT MIN(h.changed_at) FROM status_history h WHERE h.job_id = j.id AND h.status != 'new') AS acted_at
        FROM jobs j LEFT JOIN companies c ON c.id = j.company_id
        """
    )
    return [
        dedupe.Record(
            id=r["id"],
            source=r["source"],
            ats=r["ats"],
            external_id=r["external_id"],
            company=r["company"],
            title=r["title"],
            locations=tuple(json.loads(r["locations"])),
            remote=bool(r["remote"]),
            apply_url=r["apply_url"],
            status=r["status"],
            status_changed_at=r["status_changed_at"],
            first_seen_at=r["first_seen_at"],
            listing_open=r["listing_closed_at"] is None,
            company_slug=r["company_slug"] if r["ats"] else None,
            passes_filters=r["excluded_reason"] is None,
            acted_at=r["acted_at"],
        )
        for r in rows
    ]


def apply_dedupe(conn: sqlite3.Connection) -> dedupe.Links:
    """Recompute duplicate_of / repost_of for every job. Writes only rows whose links changed."""
    links = dedupe.link_records(_records(conn))
    current = {
        r["id"]: (r["duplicate_of"], r["repost_of"])
        for r in conn.execute("SELECT id, duplicate_of, repost_of FROM jobs")
    }
    changes = [
        (links.duplicate_of.get(job_id), links.repost_of.get(job_id), job_id)
        for job_id, now_links in current.items()
        if now_links != (links.duplicate_of.get(job_id), links.repost_of.get(job_id))
    ]
    conn.executemany("UPDATE jobs SET duplicate_of = ?, repost_of = ? WHERE id = ?", changes)
    return links


def apply_filters(conn: sqlite3.Connection) -> None:
    """Recompute role_family, excluded_reason and flags for every job. Writes only changed rows."""
    rows = conn.execute(
        "SELECT id, title, employment_type, locations, remote, description, role_family, excluded_reason, flags "
        "FROM jobs"
    ).fetchall()
    changes = []
    for r in rows:
        result = filters.evaluate(
            title=r["title"],
            employment_type=r["employment_type"],
            locations=json.loads(r["locations"]),
            remote=bool(r["remote"]),
            description=r["description"] or "",
        )
        flags = json.dumps(list(result.flags))
        if (r["role_family"], r["excluded_reason"], r["flags"]) != (result.role_family, result.excluded_reason, flags):
            changes.append((result.role_family, result.excluded_reason, flags, r["id"]))
    conn.executemany("UPDATE jobs SET role_family = ?, excluded_reason = ?, flags = ? WHERE id = ?", changes)


def _store_stage_counts(conn: sqlite3.Connection, run_id: int) -> list[StageCounts]:
    """Per source, over the jobs seen this run:
    found         every posting collected,
    after_dedupe  minus duplicates of another record (reposts stay: they are shown, with a label),
    after_filters minus those the filters exclude,
    new           first found this run with feed_state 'new' (job_feed_state): what the feed marks New."""
    rows = conn.execute(
        """
        SELECT source,
               COUNT(*) AS found,
               SUM(duplicate_of IS NULL) AS after_dedupe,
               SUM(duplicate_of IS NULL AND excluded_reason IS NULL) AS after_filters,
               SUM(f.feed_state = 'new' AND first_seen_run_id = :run) AS new
        FROM jobs JOIN job_feed_state f USING (id) WHERE last_seen_run_id = :run
        GROUP BY source
        """,
        {"run": run_id},
    ).fetchall()
    order = {name: i for i, name in enumerate((*ATS_NAMES, "indeed"))}
    counts = sorted(
        (StageCounts(r["source"], r["found"], r["after_dedupe"] or 0, r["after_filters"] or 0, r["new"] or 0) for r in rows),
        key=lambda c: (order.get(c.source, len(order)), c.source),
    )
    conn.execute("DELETE FROM run_stage_counts WHERE run_id = ?", (run_id,))
    conn.executemany(
        "INSERT INTO run_stage_counts (run_id, source, found, after_dedupe, after_filters, new) VALUES (?, ?, ?, ?, ?, ?)",
        [(run_id, c.source, c.found, c.after_dedupe, c.after_filters, c.new) for c in counts],
    )
    return counts
