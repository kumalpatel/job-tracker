"""SQLite storage: schema, migrations, and the writes one run needs.

One record per job for its whole life. Status values match `web/lib/types.ts`:
new → saved ("To apply") → applied → interviewing → offer, or closed / skipped.

Timestamps are ISO-8601 UTC strings. Lists (locations, tags, flags) are stored as JSON arrays.

After collection, `process_run` recomputes dedupe links, filter results and staleness over every
stored job, and stores per-source stage counts. None of that deletes or hides data for good:
`duplicate_of`, `repost_of`, `excluded_reason` and `listing_closed_at` are just columns, and the
next run recomputes them.
Schema version lives in `PRAGMA user_version`; add a new entry to MIGRATIONS for each change. Opening
a database never upgrades it: only `python -m job_tracker.update_db` does (with a backup and a
comparison), so new code can't change the real one just because the hourly email check opened it.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import zlib
from collections.abc import Collection, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import NotRequired, TypedDict

from . import dedupe, filters, targeting
from .care import blocks_on_day_of
from .limits import BLOCKED_RUNS_TO_PAUSE, CATCH_UP, LESS_OFTEN_DAYS, REOPEN_DAYS, TRY_PAUSED_AFTER_DAYS
from .models import ATS_NAMES, EMPLOYMENT_TYPES, ROLE_FAMILIES, SALARY_PERIODS, NormalizedJob, Skipped, StoredPosting, same_posting

log = logging.getLogger(__name__)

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


_ATS_BEFORE_V14 = ("greenhouse", "lever", "ashby", "workable")
"""The sources v1 and v3 knew. Frozen: an old migration must keep making the tables it always made."""




_SCHEMA_V1 = f"""
CREATE TABLE statuses (
    code        TEXT PRIMARY KEY,
    label       TEXT NOT NULL,
    sort_order  INTEGER NOT NULL UNIQUE
);

CREATE TABLE companies (
    id              INTEGER PRIMARY KEY,
    name            TEXT NOT NULL,
    ats             TEXT NOT NULL CHECK (ats IN ({_in(_ATS_BEFORE_V14)})),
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
    ats               TEXT CHECK (ats IS NULL OR ats IN ({_in(_ATS_BEFORE_V14)})),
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

_JOB_COLUMNS = (
    "id, source, ats, external_id, company_id, company, title, role_family, locations, remote, employment_type, "
    "salary_min, salary_max, salary_currency, salary_period, posted_at, first_seen_at, last_seen_at, "
    "first_seen_run_id, last_seen_run_id, url, apply_url, description, status, status_changed_at, "
    "duplicate_of, repost_of, flags, excluded_reason, missed_runs, listing_closed_at"
)

# v3: eleven role families. SQLite can't change a CHECK in place, so `jobs` is rebuilt (the
# documented 12-step way: new table, copy, drop, rename), with role_family now a reference to the
# role_families table (a new family is then a row, not another rebuild). Also adds closed_reason
# and the short_links cache. Runs with foreign keys off (see migrate), so the drop can't cascade
# into status_history; a foreign_key_check before commit makes sure nothing was left dangling.
_SCHEMA_V3 = f"""
CREATE TABLE role_families (
    code        TEXT PRIMARY KEY,
    label       TEXT NOT NULL,
    sort_order  INTEGER NOT NULL UNIQUE
);
-- Frozen as of v3; migrate() syncs labels and order with models.ROLE_FAMILIES afterwards.
INSERT INTO role_families (code, label, sort_order) VALUES
    ('software', 'Software', 1), ('web', 'Web', 2), ('mobile', 'Mobile', 3), ('ai_ml', 'AI & ML', 4),
    ('data', 'Data', 5), ('devops_cloud', 'DevOps & cloud', 6), ('qa', 'QA & testing', 7),
    ('security', 'Security', 8), ('it_systems', 'IT & systems', 9),
    ('solutions_support', 'Solutions & support', 10), ('product_platform', 'Product & platform', 11);

DROP VIEW IF EXISTS job_feed_state;

CREATE TABLE jobs_v3 (
    id                INTEGER PRIMARY KEY,
    source            TEXT NOT NULL,
    ats               TEXT CHECK (ats IS NULL OR ats IN ({_in(_ATS_BEFORE_V14)})),
    external_id       TEXT NOT NULL,
    company_id        INTEGER REFERENCES companies(id) ON DELETE SET NULL,
    company           TEXT NOT NULL,
    title             TEXT NOT NULL,
    role_family       TEXT REFERENCES role_families(code),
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
    duplicate_of      INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    repost_of         INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    flags             TEXT NOT NULL DEFAULT '[]',
    excluded_reason   TEXT,
    missed_runs       INTEGER NOT NULL DEFAULT 0,
    listing_closed_at TEXT,
    closed_reason     TEXT CHECK (closed_reason IS NULL OR closed_reason IN ('missed_runs', 'too_old', 'ats_closed')),
    UNIQUE (source, external_id)
);
INSERT INTO jobs_v3 ({_JOB_COLUMNS}) SELECT {_JOB_COLUMNS} FROM jobs;
DROP TABLE jobs;
ALTER TABLE jobs_v3 RENAME TO jobs;
CREATE INDEX jobs_status ON jobs(status);
CREATE INDEX jobs_company ON jobs(company_id);
CREATE INDEX jobs_last_seen_run ON jobs(last_seen_run_id);
CREATE INDEX jobs_duplicate_of ON jobs(duplicate_of);
CREATE INDEX jobs_repost_of ON jobs(repost_of);

-- Closures so far all came from missed runs. Indeed no longer closes that way: reopen its jobs and
-- let this run's rules (age, linked ATS copy) decide again.
UPDATE jobs SET closed_reason = 'missed_runs' WHERE listing_closed_at IS NOT NULL;
UPDATE jobs SET listing_closed_at = NULL, closed_reason = NULL, missed_runs = 0 WHERE source = 'indeed';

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

-- Where each short apply link (grnh.se) redirects. target is NULL when the link answered without
-- a redirect; network failures are not stored, so they are tried again next run.
CREATE TABLE short_links (
    url          TEXT PRIMARY KEY,
    target       TEXT,
    resolved_at  TEXT NOT NULL,
    http_status  INTEGER
);
"""


# v4: scores against the resume (score.py). Derived data, recomputed every run; a job outside the
# feed keeps its row with score NULL (a job you acted on keeps its last score). job_embeddings caches the description's chunk vectors so a run
# only embeds new or changed descriptions.
_SCHEMA_V4 = """
CREATE TABLE job_scores (
    job_id            INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
    score             INTEGER CHECK (score IS NULL OR score BETWEEN 0 AND 100),
    fit               REAL,
    similarity        REAL,
    skill_overlap     REAL,
    family_percentile REAL,
    matched_skills    TEXT NOT NULL DEFAULT '[]',
    missing_skills    TEXT NOT NULL DEFAULT '[]',
    reasons           TEXT NOT NULL DEFAULT '[]',
    red_flags         TEXT NOT NULL DEFAULT '[]',
    scored_at         TEXT NOT NULL
);
CREATE INDEX job_scores_score ON job_scores(score);

CREATE TABLE job_embeddings (
    job_id    INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
    text_hash TEXT NOT NULL,
    model     TEXT NOT NULL,
    dims      INTEGER NOT NULL CHECK (dims > 0),
    vectors   BLOB NOT NULL
);
"""


# v5: cached skill matches per job (finding ~130 skills in 10k descriptions takes minutes). Keyed on
# a hash of the text, the company and the skill vocabulary, so any change to those re-reads the job.
_SCHEMA_V5 = """
CREATE TABLE job_skill_matches (
    job_id    INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
    text_hash TEXT NOT NULL,
    asked     TEXT NOT NULL DEFAULT '[]'
);
"""


# v6: what the dashboard writes. app_settings holds one JSON value per key: the aging rule and score
# cutoff (written by the dashboard) and resume_skills (written by scoring, shown in Settings). posting_opens remembers "Open posting" clicks and the "Did you apply?" answer.
# status_history.action_id ties the rows one dashboard action wrote together, so Undo can remove them.
_SCHEMA_V6 = """
CREATE TABLE app_settings (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE posting_opens (
    job_id     INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
    opened_on  TEXT NOT NULL,
    answer     TEXT CHECK (answer IS NULL OR answer = 'not_yet'),
    updated_at TEXT NOT NULL
);

ALTER TABLE status_history ADD COLUMN action_id TEXT;
CREATE INDEX status_history_action ON status_history(action_id);
"""

_SCHEMA_V7 = """
-- Set when a job passes only as "Worth moving for" (filters.move_location): where you'd move to.
-- NULL for every other job. excluded_reason stays NULL for these: they pass.
ALTER TABLE jobs ADD COLUMN move_for TEXT;
-- Every stored filter result is from before the list existed: mark them stale, so the dashboard
-- re-filters and re-scores once (filters_applied no longer matches filters), and a run that
-- comes first fixes it anyway.
INSERT INTO app_settings (key, value, updated_at)
VALUES ('filters_applied', '"(before Worth moving for)"', strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at;
"""


_SCHEMA_V8 = """
-- One row per tailored resume (TAILORING_SPEC.md §4): the job's output folder under applications/,
-- so the job page can open it. sent_at is set when the job was already applied (or further) the
-- next time it's tailored: that folder is "what I sent" and is never written again; tailoring
-- after that makes a new folder. Only jobs in the database get a row (a pasted file doesn't).
CREATE TABLE applications (
    id                     INTEGER PRIMARY KEY,
    job_id                 INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    folder                 TEXT NOT NULL UNIQUE,
    created_at             TEXT NOT NULL,
    updated_at             TEXT NOT NULL,
    needs_answers          INTEGER NOT NULL DEFAULT 0 CHECK (needs_answers IN (0, 1)),
    keyword_match_base     INTEGER CHECK (keyword_match_base IS NULL OR keyword_match_base BETWEEN 0 AND 100),
    keyword_match_tailored INTEGER CHECK (keyword_match_tailored IS NULL OR keyword_match_tailored BETWEEN 0 AND 100),
    sent_at                TEXT
);
CREATE INDEX applications_job ON applications(job_id);
"""


_SCHEMA_V9 = """
-- Overnight tailoring (tailor/batch.py): one row per batch of top new matches tailored one at a
-- time, after the daily run ('daily') or from Settings' "Tailor top matches now" ('manual').
-- state: running, done (every job was tried), stopped (Claude itself failed: stop_reason says
-- why), failed (something else stopped it). total is how many jobs it picked.
CREATE TABLE tailor_batches (
    id           INTEGER PRIMARY KEY,
    trigger      TEXT NOT NULL CHECK (trigger IN ('daily', 'manual')),
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    state        TEXT NOT NULL CHECK (state IN ('running', 'done', 'stopped', 'failed')),
    total        INTEGER NOT NULL DEFAULT 0,
    stop_reason  TEXT
);
-- One row per job a batch tried, in order. outcome: ready (a resume with nothing to answer),
-- needs_answers (a question could change it), failed (no resume: error holds the tailor error as JSON,
-- the same shape as tailor-progress.json's), skipped (you saved or skipped it, or it was tailored,
-- before its turn). A job a batch couldn't tailor is never picked by a later batch.
CREATE TABLE tailor_batch_jobs (
    id           INTEGER PRIMARY KEY,
    batch_id     INTEGER NOT NULL REFERENCES tailor_batches(id) ON DELETE CASCADE,
    job_id       INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    position     INTEGER NOT NULL,
    outcome      TEXT NOT NULL CHECK (outcome IN ('ready', 'needs_answers', 'failed', 'skipped')),
    folder       TEXT,
    error        TEXT,
    finished_at  TEXT NOT NULL,
    UNIQUE (batch_id, job_id)
);
CREATE INDEX tailor_batch_jobs_job ON tailor_batch_jobs(job_id);
"""


_SCHEMA_V10 = """
-- The email watcher (inbox/): one row per check of Gmail (hourly, after the daily run, or "Check
-- email now"). state: running (pid is the check's process), ok, failed (failed_part and error say
-- why, in words for Settings). resume_from is where the next check's search starts (less an
-- hour): the oldest email this one couldn't finish, else the newest it read when it hit its cap,
-- else its own start. A check that never got that far leaves it NULL, so the one before decides.
CREATE TABLE email_checks (
    id           INTEGER PRIMARY KEY,
    trigger      TEXT NOT NULL CHECK (trigger IN ('hourly', 'daily', 'manual')),
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    state        TEXT NOT NULL CHECK (state IN ('running', 'ok', 'failed')),
    pid          INTEGER,
    since        TEXT,
    found        INTEGER NOT NULL DEFAULT 0,
    sorted       INTEGER NOT NULL DEFAULT 0,
    failed_part  TEXT CHECK (failed_part IS NULL OR failed_part IN ('gmail', 'claude', 'other')),
    error        TEXT,
    resume_from  TEXT
);
-- An email Claude's answer for was unusable, by Gmail id: tried again by each check, and after 3
-- tries stored as 'other' so it can't hold every later check back.
CREATE TABLE email_unsorted (
    gmail_id     TEXT PRIMARY KEY,
    attempts     INTEGER NOT NULL,
    last_error   TEXT,
    updated_at   TEXT NOT NULL
);
-- One row per email the watcher has sorted, so it's never read again. Only what the dashboard shows
-- is kept (never the body); an 'other' email keeps only its ids and date.
-- outcome: none (nothing to do), unmatched (pick the job), not_tracked (you said it isn't one of
-- yours), applied (it marked the job Applied: action_id is that status_history row's), suggested
-- (a one-click move is waiting), accepted, dismissed, undone (you undid its Applied).
-- An interview email is flagged at the top of Home until seen_at is set (you moved the job, said
-- "Got it", or dismissed it); notified_at is when the Mac notification went out. opened keeps the
-- job's "Did you apply?" record (posting_opens, as JSON) an Applied removed, so Undo restores it.
CREATE TABLE email_messages (
    id           INTEGER PRIMARY KEY,
    gmail_id     TEXT NOT NULL UNIQUE,
    thread_id    TEXT,
    received_at  TEXT NOT NULL,
    sender       TEXT,
    subject      TEXT,
    kind         TEXT NOT NULL CHECK (kind IN ('confirmation', 'interview', 'rejection', 'offer', 'other')),
    company      TEXT,
    role         TEXT,
    summary      TEXT,
    job_id       INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    matched_by   TEXT CHECK (matched_by IS NULL OR matched_by IN ('auto', 'you')),
    outcome      TEXT NOT NULL CHECK (outcome IN ('none', 'unmatched', 'not_tracked', 'applied', 'suggested', 'accepted', 'dismissed', 'undone')),
    action_id    TEXT,
    check_id     INTEGER REFERENCES email_checks(id) ON DELETE SET NULL,
    notified_at  TEXT,
    seen_at      TEXT,
    opened       TEXT,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);
CREATE INDEX email_messages_job ON email_messages(job_id);
CREATE INDEX email_messages_outcome ON email_messages(outcome);
"""


_SCHEMA_V11 = """
-- Networking (SPEC.md, Networking): people you reach out to about a job, the messages written for
-- it, and the follow-ups you've dealt with. Nothing here is ever sent by the app: you copy the
-- text and send it yourself. LinkedIn is never called; linkedin_url is only a link you pasted.
--
-- status: to_message, asked (you sent the connection note: asked_at), replied, referred, no_reply.
-- A nudge is due 4 days after asked_at; nudged_at is when you sent the one nudge. 4 days after that
-- with no reply the dashboard shows "No reply" (the row keeps 'asked' until you change it).
-- from_post: the recruiter or hiring manager the job post names, added with one click.
-- AUTOINCREMENT: a removed person's id is never given to someone new, so Undo can't land on them.
CREATE TABLE contacts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id       INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    name         TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    role         TEXT CHECK (role IS NULL OR length(role) <= 120),
    linkedin_url TEXT CHECK (linkedin_url IS NULL OR linkedin_url LIKE 'https://www.linkedin.com/in/%'),
    status       TEXT NOT NULL DEFAULT 'to_message'
                 CHECK (status IN ('to_message', 'asked', 'replied', 'referred', 'no_reply')),
    asked_at     TEXT,
    nudged_at    TEXT,
    from_post    INTEGER NOT NULL DEFAULT 0 CHECK (from_post IN (0, 1)),
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);
CREATE INDEX contacts_job ON contacts(job_id);

-- One "Write drafts" run (python -m outreach): state running (pid), done, failed (error is JSON:
-- {"kind": "fact_check" | "error" | "claude", "message", "failures": [...]}). A done run records
-- the person the job post names (named_name, named_role 'recruiter' | 'hiring_manager'), checked
-- to appear word for word in the post.
CREATE TABLE outreach_runs (
    id           INTEGER PRIMARY KEY,
    job_id       INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    state        TEXT NOT NULL CHECK (state IN ('running', 'done', 'failed')),
    pid          INTEGER,
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    error        TEXT,
    named_name   TEXT,
    named_role   TEXT CHECK (named_role IS NULL OR named_role IN ('recruiter', 'hiring_manager'))
);
CREATE INDEX outreach_runs_job ON outreach_runs(job_id);

-- The five drafts for a job, one row per kind, replaced by each "Write drafts". text is what you
-- see (your edits included); original is as written, so edited = text != original. Placeholders
-- {first_name} and {job_link} are filled in by the dashboard when you copy.
CREATE TABLE outreach_drafts (
    job_id       INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    kind         TEXT NOT NULL CHECK (kind IN ('connection', 'yes_reply', 'nudge', 'check_in', 'thank_you')),
    text         TEXT NOT NULL,
    original     TEXT NOT NULL,
    evidence     TEXT NOT NULL DEFAULT '[]',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    PRIMARY KEY (job_id, kind)
);

-- "Mark interviewed" on the job page: one row per interview you've had. A thank-you note is due
-- the day you mark it.
CREATE TABLE interviews (
    id           INTEGER PRIMARY KEY,
    job_id       INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    day          TEXT NOT NULL,
    created_at   TEXT NOT NULL
);
CREATE INDEX interviews_job ON interviews(job_id);

-- Check-ins and thank-yous you've sent (done) or passed on (skipped), so Home stops listing them.
-- kind 'check_in' refers to the job (ref_id = job id), 'thank_you' to an interview row. Nudges
-- live on the contact (nudged_at, or status no_reply when skipped).
CREATE TABLE followups (
    kind         TEXT NOT NULL CHECK (kind IN ('check_in', 'thank_you')),
    ref_id       INTEGER NOT NULL,
    job_id       INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    how          TEXT NOT NULL CHECK (how IN ('done', 'skipped')),
    at           TEXT NOT NULL,
    PRIMARY KEY (kind, ref_id)
);
"""


_SCHEMA_V12 = """
-- Tailoring the To apply list (TAILORING_SPEC.md §5, Kumal, Dec 2026): saving a job to To apply
-- queues it, and `python -m tailor --queue` works through the queue one job at a time, oldest
-- first. The 7:00 run and "Tailor my To apply list now" add To apply jobs that still have no resume.
-- A row leaves the queue when its job is tailored, fails, or leaves To apply (Skip, Close, Undo,
-- Applied). The job being tailored stays queued until it ends, so a crash leaves it waiting.
CREATE TABLE tailor_queue (
    job_id     INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
    queued_at  TEXT NOT NULL
);

-- tailor_batches.trigger gains 'save': a run of the queue a save started. SQLite can't change a
-- CHECK in place, so the table is rebuilt (foreign keys off, so tailor_batch_jobs keeps its rows).
CREATE TABLE tailor_batches_v12 (
    id           INTEGER PRIMARY KEY,
    trigger      TEXT NOT NULL CHECK (trigger IN ('daily', 'manual', 'save')),
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    state        TEXT NOT NULL CHECK (state IN ('running', 'done', 'stopped', 'failed')),
    total        INTEGER NOT NULL DEFAULT 0,
    stop_reason  TEXT
);
INSERT INTO tailor_batches_v12 (id, trigger, started_at, finished_at, state, total, stop_reason)
    SELECT id, trigger, started_at, finished_at, state, total, stop_reason FROM tailor_batches;
DROP TABLE tailor_batches;
ALTER TABLE tailor_batches_v12 RENAME TO tailor_batches;
"""

_SCHEMA_V13 = """
-- Sales roles are hidden now (filters.is_sales_role). No table changes: every stored filter result is
-- from before the rule, so mark them stale, as v7 did, and the dashboard re-filters and re-scores once.
-- The write counter goes up too: an open dashboard caches its settings until the data version changes.
INSERT INTO app_settings (key, value, updated_at)
VALUES ('filters_applied', '"(before hiding sales roles)"', strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at;
INSERT INTO app_settings (key, value, updated_at)
VALUES ('write_counter', '1', strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))
ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1, updated_at = excluded.updated_at;
"""


_JOB_COLUMNS_V14 = f"{_JOB_COLUMNS}, closed_reason, move_for"
_COMPANY_COLUMNS_V14 = "id, name, ats, slug, tags, added_via, active, created_at, last_checked_at, last_job_count, last_error"

# v14: Workday. The CHECK on `ats` is in two tables and SQLite can't change one in place, so both
# are rebuilt the way v3 did it (foreign keys off, row counts and references checked before commit).
# The literal list is frozen: another source needs another migration.
_SCHEMA_V14 = f"""
DROP VIEW IF EXISTS job_feed_state;

CREATE TABLE companies_v14 (
    id              INTEGER PRIMARY KEY,
    name            TEXT NOT NULL,
    ats             TEXT NOT NULL CHECK (ats IN ('greenhouse', 'lever', 'ashby', 'workable', 'workday')),
    slug            TEXT NOT NULL,
    tags            TEXT NOT NULL DEFAULT '[]',
    added_via       TEXT NOT NULL CHECK (added_via IN ('seed', 'harvest', 'search', 'manual')),
    active          INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at      TEXT NOT NULL,
    last_checked_at TEXT,
    last_job_count  INTEGER,
    last_error      TEXT,
    -- Workday only: read just this job category of its Arizona jobs (data/companies.yaml `category`).
    category        TEXT,
    -- Runs in a row the site blocked us (a security check, 403 or 429). At BLOCKED_RUNS_TO_PAUSE
    -- the company is paused: no run checks it until Settings turns it back on (paused_at NULL again).
    blocked_runs    INTEGER NOT NULL DEFAULT 0,
    paused_at       TEXT,
    UNIQUE (ats, slug)
);
INSERT INTO companies_v14 ({_COMPANY_COLUMNS_V14}) SELECT {_COMPANY_COLUMNS_V14} FROM companies;
DROP TABLE companies;
ALTER TABLE companies_v14 RENAME TO companies;

CREATE TABLE jobs_v14 (
    id                INTEGER PRIMARY KEY,
    source            TEXT NOT NULL,
    ats               TEXT CHECK (ats IS NULL OR ats IN ('greenhouse', 'lever', 'ashby', 'workable', 'workday')),
    external_id       TEXT NOT NULL,
    company_id        INTEGER REFERENCES companies(id) ON DELETE SET NULL,
    company           TEXT NOT NULL,
    title             TEXT NOT NULL,
    role_family       TEXT REFERENCES role_families(code),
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
    duplicate_of      INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    repost_of         INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    flags             TEXT NOT NULL DEFAULT '[]',
    excluded_reason   TEXT,
    missed_runs       INTEGER NOT NULL DEFAULT 0,
    listing_closed_at TEXT,
    closed_reason     TEXT CHECK (closed_reason IS NULL OR closed_reason IN ('missed_runs', 'too_old', 'ats_closed')),
    move_for          TEXT,
    UNIQUE (source, external_id)
);
INSERT INTO jobs_v14 ({_JOB_COLUMNS_V14}) SELECT {_JOB_COLUMNS_V14} FROM jobs;
DROP TABLE jobs;
ALTER TABLE jobs_v14 RENAME TO jobs;
CREATE INDEX jobs_status ON jobs(status);
CREATE INDEX jobs_company ON jobs(company_id);
CREATE INDEX jobs_last_seen_run ON jobs(last_seen_run_id);
CREATE INDEX jobs_duplicate_of ON jobs(duplicate_of);
CREATE INDEX jobs_repost_of ON jobs(repost_of);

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

-- complete = 0: the board answered (ok = 1) but wasn't read to the end (a cap, say), so a job it
-- didn't show may still be open and isn't counted as missed. note says why, for Settings.
ALTER TABLE run_sources ADD COLUMN complete INTEGER NOT NULL DEFAULT 1 CHECK (complete IN (0, 1));
ALTER TABLE run_sources ADD COLUMN note TEXT;
"""


_SCHEMA_V15 = """
-- Application answers (docs/ANSWERS_PLAN.md, step 3). Seven new tables; nothing that existed changes.
-- What's in them is personal: it stays in this file, and is never logged or sent to Claude, except
-- that the drafting steps will send the written questions (never answer_facts or answer_edits).
--
-- answer_facts: "About you" in Settings, one row per fact you've set (web/lib/answers-shared.ts FACTS
-- has the keys and what each value means). set_at is the day shown beside it.
CREATE TABLE answer_facts (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL CHECK (length(value) BETWEEN 1 AND 200),
    set_at      TEXT NOT NULL
);

-- A question on a job's application. posting: read from its questions.md, stored once you answer it (or
-- mark it), so your answer outlives tailoring again; pasted: you pasted it from the form; form: read from the
-- job system's public form (step 9), with its choices in options (JSON: answers/form.py). key is the wording without
-- case or end punctuation. required: the form won't go without it (only then is a salary filled in). removed_at: you removed it; its answer is kept for Undo.
CREATE TABLE application_questions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id      INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    key         TEXT NOT NULL,
    text        TEXT NOT NULL CHECK (length(text) BETWEEN 1 AND 1000),
    source      TEXT NOT NULL CHECK (source IN ('posting', 'pasted', 'form')),
    required    INTEGER NOT NULL DEFAULT 0 CHECK (required IN (0, 1)),
    options     TEXT,
    created_at  TEXT NOT NULL,
    removed_at  TEXT,
    UNIQUE (job_id, key)
);

-- Your answers. Only the dashboard writes here, when you save one: the drafting code never does.
-- version changes with every save, so a tab showing an older answer can't save over a newer one.
CREATE TABLE answer_edits (
    question_id INTEGER PRIMARY KEY REFERENCES application_questions(id) ON DELETE CASCADE,
    text        TEXT NOT NULL CHECK (length(text) BETWEEN 1 AND 5000),
    version     TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

-- One drafting run for a job (steps 7 and 8). queued: waiting its turn or for the usage limit; stopped: the
-- job left To apply, or the limit came. error is a kind of error, never the question or answer.
CREATE TABLE answer_runs (
    id          INTEGER PRIMARY KEY,
    job_id      INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    state       TEXT NOT NULL CHECK (state IN ('queued', 'running', 'done', 'stopped', 'failed')),
    pid         INTEGER,
    queued_at   TEXT NOT NULL,
    started_at  TEXT,
    finished_at TEXT,
    error       TEXT
);
CREATE INDEX answer_runs_job ON answer_runs(job_id);

-- What a run wrote for a question: a draft that passed the fact check, or none and why. sources is a
-- JSON list (library ids, company_facts ids).
CREATE TABLE answer_drafts (
    question_id INTEGER PRIMARY KEY REFERENCES application_questions(id) ON DELETE CASCADE,
    run_id      INTEGER REFERENCES answer_runs(id) ON DELETE SET NULL,
    text        TEXT,
    reason      TEXT,
    sources     TEXT NOT NULL DEFAULT '[]',
    created_at  TEXT NOT NULL,
    CHECK (text IS NOT NULL OR reason IS NOT NULL)
);

-- Company research (step 6): the company's own site, who named it (its posting, or a link you gave), and how
-- reading it went, so a site that blocks isn't asked again for every job.
CREATE TABLE company_sites (
    company     TEXT PRIMARY KEY,
    url         TEXT NOT NULL,
    given_by    TEXT NOT NULL CHECK (given_by IN ('posting', 'you')),
    state       TEXT CHECK (state IS NULL OR state IN ('read', 'little', 'blocked', 'disallowed', 'failed')),
    checked_at  TEXT
);

-- A fact from it, with the page it's on and that page's exact sentence.
CREATE TABLE company_facts (
    id          INTEGER PRIMARY KEY,
    company     TEXT NOT NULL,
    url         TEXT NOT NULL,
    fact        TEXT NOT NULL,
    sentence    TEXT NOT NULL,
    checked_at  TEXT NOT NULL
);
CREATE INDEX company_facts_company ON company_facts(company);
"""

_SCHEMA_V16 = """
-- Jobs Kumal added himself, by link or by pasting the text (docs/ADD_JOB_PLAN.md). One new table; nothing
-- that existed changes. A job in it always stays visible, keeps the fields he corrected, is never counted as
-- missed by a run, and is closed only by its own check (job_tracker/added.py).
--
-- how: what it was read from. board: the company's board there (the company isn't added to the daily list).
-- edited: JSON list of the corrected fields (EDITABLE below), which no run overwrites. ends_at: the day the
-- page says the posting ends. checkable: its own posting can be asked if it's still open. gone_days: on how
-- many different days it wasn't found (gone_on: the last one), since it was last seen.
CREATE TABLE added_jobs (
    job_id      INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
    added_at    TEXT NOT NULL,
    link        TEXT,
    how         TEXT NOT NULL CHECK (how IN ('greenhouse', 'lever', 'ashby', 'workable', 'workday', 'page', 'text')),
    board       TEXT,
    edited      TEXT NOT NULL DEFAULT '[]',
    ends_at     TEXT,
    checkable   INTEGER NOT NULL DEFAULT 0 CHECK (checkable IN (0, 1)),
    checked_at  TEXT,
    answer      TEXT CHECK (answer IS NULL OR answer IN ('open', 'gone', 'ended', 'unknown')),
    gone_days   INTEGER NOT NULL DEFAULT 0,
    gone_on     TEXT
);
"""

_SCHEMA_V17 = """
-- Faster runs and Workday care (docs/MASTER_LIST_PLAN.md, phase 2). Four new columns; no table is rebuilt and
-- no existing value changes.
--
-- last_read_at: when the company's jobs were last really read (last_checked_at also moves when it failed), so
-- the ones read less often take turns (due.py). Filled in from the run history.
ALTER TABLE companies ADD COLUMN last_read_at TEXT;
UPDATE companies SET last_read_at = (SELECT MAX(started_at) FROM run_sources WHERE company_id = companies.id AND ok = 1
    AND note IS NOT 'the check ran out of time, so it goes first next time'); -- after an undo: feed.py CUT_OFF
-- left_over_at: since when it waits because a run had no time for it, or wasn't allowed to ask it (Workday
-- care). It goes first in the next run, which clears this.
ALTER TABLE companies ADD COLUMN left_over_at TEXT;
-- ask_after: Workday only. Its site said (Retry-After) not to ask before this; its whole server group waits.
ALTER TABLE companies ADD COLUMN ask_after TEXT;
-- left_over: how many companies the run left for the next one.
ALTER TABLE runs ADD COLUMN left_over INTEGER NOT NULL DEFAULT 0;
"""
_UNDO_V17 = """
ALTER TABLE runs DROP COLUMN left_over;
ALTER TABLE companies DROP COLUMN ask_after;
ALTER TABLE companies DROP COLUMN left_over_at;
ALTER TABLE companies DROP COLUMN last_read_at;
"""


@dataclass(frozen=True)
class Migration:
    script: str
    foreign_keys_off: bool = False
    """For a table rebuild: DROP TABLE would otherwise cascade (ON DELETE CASCADE) into other tables."""
    changes: frozenset[str] = frozenset()
    """Tables whose existing rows this migration means to change. update_db compares the rows of every
    other table before and after, and stops if any differ; these only may not lose rows."""
    undo: str | None = None
    """Takes it back, for `update_db --undo`: only what the script added goes. None: it can't be undone."""


MIGRATIONS: tuple[Migration, ...] = (
    Migration(_SCHEMA_V1),
    Migration(_SCHEMA_V2),
    Migration(_SCHEMA_V3, foreign_keys_off=True, changes=frozenset({"jobs"})),
    Migration(_SCHEMA_V4),
    Migration(_SCHEMA_V5),
    Migration(_SCHEMA_V6),
    Migration(_SCHEMA_V7, changes=frozenset({"app_settings"})),
    Migration(_SCHEMA_V8),
    Migration(_SCHEMA_V9),
    Migration(_SCHEMA_V10),
    Migration(_SCHEMA_V11),
    Migration(_SCHEMA_V12, foreign_keys_off=True),
    Migration(_SCHEMA_V13, changes=frozenset({"app_settings"})),
    Migration(_SCHEMA_V14, foreign_keys_off=True),
    Migration(_SCHEMA_V15),
    Migration(_SCHEMA_V16),
    Migration(_SCHEMA_V17, undo=_UNDO_V17),
)


def bump_write_counter(conn: sqlite3.Connection) -> None:
    """Tells the dashboard's cached reads that something changed (web/lib/db.ts). The caller holds the transaction."""
    conn.execute(
        "INSERT INTO app_settings (key, value, updated_at) VALUES ('write_counter', '1', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = CAST(CAST(value AS INTEGER) + 1 AS TEXT), updated_at = excluded.updated_at",
        (utc_now(),),
    )


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class SchemaMismatch(RuntimeError):
    """This code can't use the database as it is. Nothing was changed."""


class SchemaOutdated(SchemaMismatch):
    """The database is older than this code."""

    def __init__(self, version: int):
        super().__init__(
            f"the database is schema v{version} and this code needs v{len(MIGRATIONS)}; nothing was changed. "
            "Update it with: uv run python -m job_tracker.update_db"
        )


DEFAULT_WAIT_MS = 5000
RUN_WAIT_MS = 120_000
"""How long a run waits for its turn to write. The dashboard, the email check and tailoring write
too, and giving up would lose a board's jobs for the day."""


def connect(path: str | Path = DEFAULT_DB_PATH, *, wait_ms: int = DEFAULT_WAIT_MS) -> sqlite3.Connection:
    """Open the database, building it if it's new. One from an older version is refused, never upgraded
    (SchemaOutdated); one from a newer version is refused too."""
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute(f"PRAGMA busy_timeout = {wait_ms}")
        conn.execute("PRAGMA foreign_keys = ON")
        check_version(conn)
        if str(path) != ":memory:":
            conn.execute("PRAGMA journal_mode = WAL")
        migrate(conn)  # builds a new one; for a current one, only keeps the labels in step
        if str(path) != ":memory:":
            make_private(Path(path))
    except BaseException:
        conn.close()
        raise
    return conn


def make_private(path: Path) -> None:
    """Only your Mac account can read the database: it holds your answers and what's "About you". SQLite
    gives the -wal and -shm files it makes the database's own permissions; ones already there are done too."""
    for file in (path, path.with_name(f"{path.name}-wal"), path.with_name(f"{path.name}-shm")):
        try:
            if file.stat().st_mode & 0o077:
                file.chmod(0o600)
        except FileNotFoundError:
            pass
        except OSError as exc:
            log.warning("%s could not be limited to your account: %s", file.name, type(exc).__name__)


def check_version(conn: sqlite3.Connection) -> None:
    """Refuse a database this code can't use as it is. A new, empty one is fine."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > len(MIGRATIONS):
        raise SchemaMismatch(f"database schema v{version} is newer than this code (v{len(MIGRATIONS)})")
    if version < len(MIGRATIONS) and not (version == 0 and _is_empty(conn)):
        raise SchemaOutdated(version)


def _is_empty(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone() is None


def migrate(conn: sqlite3.Connection) -> None:
    """Bring a database to this code's version, one migration at a time. connect() calls it for a new
    one only; an existing one is updated by update_db, which also backs up and compares."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > len(MIGRATIONS):
        raise RuntimeError(f"database schema v{version} is newer than this code (v{len(MIGRATIONS)})")
    for target, migration in enumerate(MIGRATIONS[version:], start=version + 1):
        _apply(conn, migration, target)
    sync_labels(conn)


def sync_labels(conn: sqlite3.Connection) -> None:
    """Keep the names and order of statuses and role families in step with the code. Writes only when
    they differ, so opening the database doesn't need the write lock."""
    families = [(code, label, i) for i, (code, label) in enumerate(ROLE_FAMILIES, start=1)]
    stored_statuses = {tuple(r) for r in conn.execute("SELECT code, label, sort_order FROM statuses")}
    stored_families = {tuple(r) for r in conn.execute("SELECT code, label, sort_order FROM role_families")}
    if stored_statuses >= set(STATUSES) and stored_families >= set(families):
        return
    with conn:
        conn.executemany(
            "INSERT INTO statuses (code, label, sort_order) VALUES (?, ?, ?) "
            "ON CONFLICT(code) DO UPDATE SET label = excluded.label, sort_order = excluded.sort_order",
            STATUSES,
        )
        # Labels and order follow models.ROLE_FAMILIES; a family is never removed (jobs may use it).
        # Park every row out of the way first (sort_order is UNIQUE), then number the current
        # families 1..n; a family no longer listed goes after them, in a fixed place.
        conn.execute("UPDATE role_families SET sort_order = -1000000 - rowid")
        conn.executemany(
            "INSERT INTO role_families (code, label, sort_order) VALUES (?, ?, ?) "
            "ON CONFLICT(code) DO UPDATE SET label = excluded.label, sort_order = excluded.sort_order",
            families,
        )
        conn.execute(
            "UPDATE role_families SET sort_order = ? + rowid WHERE sort_order < 0", (len(ROLE_FAMILIES) + 1000,)
        )


def _row_counts(conn: sqlite3.Connection) -> dict[str, int]:
    """Rows in every table (not SQLite's own)."""
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    return {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def _apply(conn: sqlite3.Connection, migration: Migration, target: int) -> None:
    # PRAGMA foreign_keys is ignored inside a transaction, so it is switched before BEGIN.
    fk_was_on = conn.execute("PRAGMA foreign_keys").fetchone()[0]
    if migration.foreign_keys_off:
        conn.execute("PRAGMA foreign_keys = OFF")
        if conn.execute("PRAGMA foreign_keys").fetchone()[0]:
            # Still on (a transaction was open): DROP TABLE would cascade and wipe status_history.
            raise RuntimeError(f"migration to v{target} needs foreign keys off, but they could not be turned off")
        before = _row_counts(conn)
    try:
        # executescript commits any open transaction first; the BEGIN keeps this migration in one.
        conn.executescript(f"BEGIN;\n{migration.script}\nPRAGMA user_version = {target};")
        if migration.foreign_keys_off:
            counts = _row_counts(conn)
            after = {t: counts.get(t) for t in before}  # a table the migration adds has nothing to compare
            if after != before:
                raise sqlite3.IntegrityError(
                    f"migration to v{target} changed row counts {before} -> {after}; "
                    f"this migration was rolled back and the database stays at v{target - 1}"
                )
            broken = conn.execute("PRAGMA foreign_key_check").fetchall()
            if broken:
                raise sqlite3.IntegrityError(
                    f"migration to v{target} would leave {len(broken)} broken references "
                    f"(first: table {broken[0][0]}, row {broken[0][1]} -> {broken[0][2]}); "
                    f"this migration was rolled back and the database stays at v{target - 1}"
                )
        conn.commit()
    except sqlite3.Error:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        if migration.foreign_keys_off and fk_was_on:
            conn.execute("PRAGMA foreign_keys = ON")
    if migration.foreign_keys_off:
        # A rebuild leaves the old table's pages free (the file doubles); give them back once.
        # The migration is already committed, so a failure here (e.g. disk full) is only logged.
        try:
            conn.execute("VACUUM")
        except sqlite3.Error as exc:
            log.warning("migration to v%d done, but VACUUM failed (%s); the file stays larger than needed", target, exc)


# ---------------- Companies ----------------


@dataclass(frozen=True)
class Company:
    id: int
    name: str
    ats: str
    slug: str
    tags: tuple[str, ...]
    category: str | None = None
    """Workday only: read just this job category of its Arizona jobs."""


class SeedCompany(TypedDict):
    name: str
    ats: str
    slug: str
    tags: list[str]
    category: NotRequired[str | None]


def sync_seed_companies(conn: sqlite3.Connection, seeds: Iterable[SeedCompany], *, now: str | None = None) -> int:
    """Add seed companies missing from the DB, and keep name/tags/category of rows that came from the seed
    list in step with it. Rows added another way (harvest, search, manual) are never touched, and
    nothing is turned on or off or deleted. Returns rows added."""
    now = now or utc_now()
    added = 0
    with conn:
        for s in seeds:
            tags = json.dumps(list(s.get("tags", ())))
            # Without case, like find_company: "Acme" found through Indeed and "acme" here are one board.
            exists = find_company(conn, s["ats"], s["slug"])
            if exists:
                conn.execute(
                    "UPDATE companies SET name = ?, slug = ?, tags = ?, category = ? WHERE id = ? AND added_via = 'seed'",
                    (s["name"], s["slug"], tags, s.get("category"), exists["id"]),
                )
            else:
                conn.execute(
                    "INSERT INTO companies (name, ats, slug, tags, category, added_via, created_at) "
                    "VALUES (?, ?, ?, ?, ?, 'seed', ?)",
                    (s["name"], s["ats"], s["slug"], tags, s.get("category"), now),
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
    """The company row for this board, matching the slug case-insensitively. The schema allows two rows
    that differ only by case; then it's the one spelled exactly so, else one that's on."""
    return conn.execute(
        "SELECT id, name, ats, slug, active FROM companies WHERE ats = ? AND lower(slug) = lower(?) "
        "ORDER BY slug = ? DESC, active DESC, id",
        (ats, slug, slug),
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
    """The active companies that aren't paused (see _count_block). due.pick says which of them a run reads."""
    rows = conn.execute(
        "SELECT id, name, ats, slug, tags, category FROM companies WHERE active = 1 AND paused_at IS NULL ORDER BY id"
    ).fetchall()
    return [Company(r["id"], r["name"], r["ats"], r["slug"], tuple(json.loads(r["tags"])), r["category"]) for r in rows]


def paused_companies(conn: sqlite3.Connection) -> list[tuple[str, str, str]]:
    """(name, ats, slug) of the companies runs skip because their site kept blocking us."""
    rows = conn.execute("SELECT name, ats, slug FROM companies WHERE active = 1 AND paused_at IS NOT NULL ORDER BY id")
    return [(r["name"], r["ats"], r["slug"]) for r in rows]


def _count_block(conn: sqlite3.Connection, run_id: int, company_id: int, *, blocked: bool, ok: bool, now: str) -> bool:
    """Keep the count of runs in a row a site blocked us, at most one a day. An answer resets it, and ends the
    pause of a company that was tried again. Any other failure (a timeout, a 500) leaves both as they were: it
    doesn't show the block is over. True if this paused it (again)."""
    if blocked:
        today = blocks_on_day_of(conn, datetime.fromisoformat(now))
        if any(b.company_id == company_id and b.run_id != run_id for b in today):
            return False  # an earlier run's block today already counted
        conn.execute("UPDATE companies SET blocked_runs = blocked_runs + 1 WHERE id = ?", (company_id,))
        return conn.execute(
            "UPDATE companies SET paused_at = ? WHERE id = ? AND blocked_runs >= ?", (now, company_id, BLOCKED_RUNS_TO_PAUSE)
        ).rowcount > 0
    if ok:
        conn.execute("UPDATE companies SET blocked_runs = 0, paused_at = NULL WHERE id = ?", (company_id,))
    return False


def leave_over(conn: sqlite3.Connection, run_id: int, company_ids: Collection[int], *, now: str) -> None:
    """The companies this run didn't get to. They go first in the next one, the longest waiting before the
    others, so one that was already waiting keeps its date."""
    with conn:
        conn.executemany("UPDATE companies SET left_over_at = COALESCE(left_over_at, ?) WHERE id = ?", [(now, i) for i in company_ids])
        conn.execute("UPDATE runs SET left_over = ? WHERE id = ?", (len(company_ids), run_id))


def _mark_company_checked(
    conn: sqlite3.Connection, company_id: int, *, job_count: int | None, error: str | None, now: str, read_at: str, cut_off: bool, ask_after: str | None
) -> None:
    """`read_at`: the run's own time, so one that goes past midnight counts for the day it began. `cut_off`: there was no time to finish, so it isn't read yet (leave_over puts it first next time)."""
    read = error is None and not cut_off
    conn.execute(
        "UPDATE companies SET last_checked_at = ?, last_job_count = COALESCE(?, last_job_count), last_error = ?, "
        "last_read_at = CASE WHEN ? THEN ? ELSE last_read_at END, left_over_at = CASE WHEN ? THEN left_over_at END, "
        "ask_after = COALESCE(?, ask_after) WHERE id = ?",
        (now, None if cut_off else job_count, error, read, read_at, cut_off, ask_after, company_id),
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
    note: str | None = None,
) -> None:
    conn.execute(
        "INSERT INTO run_sources (run_id, company_id, source, started_at, duration_ms, ok, jobs_found, jobs_new, "
        "http_status, error, complete, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (run_id, company_id, source, started_at, duration_ms, int(ok), jobs_found, jobs_new, http_status, error,
         int(ok and note is None), note),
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
    note: str | None = None,
    blocked: bool = False,
    seen_at: str | None = None,
    cut_off: bool = False,
    ask_after: str | None = None,
) -> int:
    """Store one source's outcome in ONE transaction: its jobs (if it succeeded), its run_sources
    row and the company's last-checked stamp. Either all of it lands or none of it does. Returns how
    many jobs were new.

    A board (company_id set) is all or nothing: on error its jobs are not stored. Indeed
    (company_id None) passes `keep_jobs_on_error`: if some of its searches failed, the jobs from the
    others are still stored, but its run_sources row is not ok, so nothing counts as missed. So does
    a Workday company that stopped partway.

    `note` says why a board that answered wasn't read to the end: its jobs are stored, and the ones it
    didn't show aren't counted as missed. `blocked`: the site refused us (_count_block).

    `seen_at`: when its jobs count as seen (started_at if not given). A run gives every source the same moment:
    which copy of a job is kept goes by who was first, and that mustn't depend on which system answered first.
    `cut_off`: the run ran out of time halfway. `ask_after`: its site said not to ask before then."""
    ok = error is None
    new = 0
    storing = _title_only(jobs) if jobs and (ok or keep_jobs_on_error) else []
    with conn:
        conn.execute("BEGIN IMMEDIATE")  # before reading: a job may be added by hand at the same moment
        if storing:
            _, new = _upsert_jobs(conn, storing, run_id=run_id, company_id=company_id, now=seen_at or started_at)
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
            note=note,
        )
        if company_id is not None:
            if _count_block(conn, run_id, company_id, blocked=blocked, ok=ok, now=started_at):
                log.warning("company %d keeps blocking us: paused. It's tried again in %d days, or when Settings turns it back on", company_id, TRY_PAUSED_AFTER_DAYS)
            _mark_company_checked(
                conn, company_id, job_count=len(jobs or []) if ok else None, error=error, now=started_at, read_at=seen_at or started_at, cut_off=cut_off, ask_after=ask_after
            )
    return new


def could_be_skipped(conn: sqlite3.Connection, run_id: int, company_id: int, skipped: Iterable[Skipped]) -> set[int]:
    """The company's open jobs this run didn't see that could be one of the postings its board listed
    without a link, id or title. Matched by the posting's id if it had one, else by its title. One that
    said neither could be any of them, and so could one whose title fits none of them (it may have been
    retitled). Call it once the board's jobs are stored."""
    unseen = conn.execute(
        "SELECT id, external_id, title FROM jobs WHERE company_id = ? AND source != 'indeed' "
        "AND last_seen_run_id IS NOT ? AND listing_closed_at IS NULL",
        (company_id, run_id),
    ).fetchall()
    kept: set[int] = set()
    for s in skipped:
        if s.external_id:
            kept |= {j["id"] for j in unseen if same_posting(j["external_id"], s.external_id)}
            continue
        title = dedupe.title_key(s.title)
        kept |= {j["id"] for j in unseen if dedupe.titles_match(dedupe.title_key(j["title"]), title)} or {j["id"] for j in unseen}
    return kept


def stored_postings(conn: sqlite3.Connection, company_id: int, *, today: date) -> dict[str, StoredPosting]:
    """The company's postings whose description is stored, by the board's own id: a run opens them again
    only when their title changed or they're due. Left out, so always opened as before: the jobs you
    added yourself, and one that closed because it was gone (if it's back, it may say something else)."""
    tries = conn.execute("SELECT run_id, started_at, complete, ok FROM run_sources WHERE company_id = ? ORDER BY id", (company_id,)).fetchall()
    reads, before = [], None
    for t in tries:
        if t["ok"]:
            reads.append((t["started_at"], t["complete"], _read_seldom(before, t["run_id"], _local_date(t["started_at"]))))
        before = t
    this_run = conn.execute("SELECT MAX(id) FROM runs").fetchone()[0] or 0
    due = reopen_turns(reads, today, seldom=_read_seldom(before, this_run, today))
    rows = conn.execute(
        "SELECT external_id, title FROM jobs WHERE company_id = ? AND source = 'workday' AND trim(description) != '' "
        "AND closed_reason IS NOT 'missed_runs' AND id NOT IN (SELECT job_id FROM added_jobs)",
        (company_id,),
    )
    return {r["external_id"]: StoredPosting(r["title"], reopen_turn(r["external_id"]) in due) for r in rows}


def _local_date(stamp: str) -> date:
    return datetime.fromisoformat(stamp).astimezone().date()


def _read_seldom(before: sqlite3.Row | None, run_id: int, day: date) -> bool:
    """A company that wasn't due for a week while runs went on without it, unlike one that was blocked or a
    Mac that was off: its turns of that week came all at once."""
    week = LESS_OFTEN_DAYS["workday"]
    return before is not None and (day - _local_date(before["started_at"])).days >= week and run_id - before["run_id"] >= week


def reopen_turn(external_id: str) -> int:
    """Which of the REOPEN_DAYS days is this posting's. From its id, so it never moves and they spread out."""
    return zlib.crc32(external_id.encode()) % REOPEN_DAYS


def reopen_turns(reads: Iterable[tuple[str, int] | tuple[str, int, bool]], today: date, *, seldom: bool = False) -> set[int]:
    """Whose turn it is in this read, given the company's earlier reads that weren't blocked, in order:
    (when, was it read to the end, had it not been due for a week). `seldom`: that last one, for this read. A turn on a day without one isn't lost: the next reads catch up, the
    ones waiting longest first, CATCH_UP at a time (a week's worth for one read weekly). After an incomplete read (a broken page, half a list)
    its turns come once more, but only once: one page that's always broken mustn't hold up the rest.
    Nothing is stored for this: which turns each earlier read took follows from these."""
    last: dict[int, int] = {}
    """The day each turn was last taken."""
    tried: set[int] = set()
    """Taken in an incomplete read, so due once more."""

    def take(day: int, seldom: bool) -> list[int]:
        def came(turn: int) -> int:
            return day - (day - turn) % REOPEN_DAYS  # the last day that was its day

        waiting = [t for t in range(REOPEN_DAYS) if came(t) > last.get(t, 0)]
        return sorted(waiting, key=lambda t: (last.get(t, 0), came(t)))[: LESS_OFTEN_DAYS["workday"] if seldom else CATCH_UP]

    for stamp, complete, *more in reads:
        day = datetime.fromisoformat(stamp).astimezone().date().toordinal()
        # The first read opened everything.
        taken = set(take(day, bool(more and more[0]))) if last else set(range(REOPEN_DAYS))
        again = taken - tried if last and not complete else set()
        last.update(dict.fromkeys(taken - again, day))
        tried = (tried - taken) | again
    return set(take(today.toordinal(), seldom))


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


# ---------------- Short links ----------------


def short_link_targets(conn: sqlite3.Connection, urls: Iterable[str]) -> dict[str, str | None]:
    """{url: target} for the short links already looked up (target None: it didn't redirect)."""
    urls = list(dict.fromkeys(urls))
    found: dict[str, str | None] = {}
    for i in range(0, len(urls), 500):
        chunk = urls[i : i + 500]
        marks = ", ".join("?" for _ in chunk)
        for r in conn.execute(f"SELECT url, target FROM short_links WHERE url IN ({marks})", chunk):
            found[r["url"]] = r["target"]
    return found


def save_short_link(conn: sqlite3.Connection, url: str, target: str | None, *, http_status: int, now: str | None = None) -> None:
    with conn:
        conn.execute(
            "INSERT INTO short_links (url, target, resolved_at, http_status) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(url) DO UPDATE SET target = excluded.target, resolved_at = excluded.resolved_at, "
            "http_status = excluded.http_status",
            (url, target, now or utc_now(), http_status),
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
    storing = _title_only(jobs)
    with conn:
        conn.execute("BEGIN IMMEDIATE")  # before reading: a job may be added by hand at the same moment
        return _upsert_jobs(conn, storing, run_id=run_id, company_id=company_id, now=now or utc_now())


def _title_only(jobs: Iterable[NormalizedJob]) -> list[NormalizedJob]:
    """The jobs as they're stored: one whose title fits no role family goes without
    its description (most of the text a run brings in, and nothing reads it). A vague title ("Test
    Engineer") keeps it, because the filters judge those by it. Its board gives the text again on every
    read, so if a later rule wants the title, the next read of that board fills it in (_upsert_jobs).
    Indeed's jobs keep theirs: its search covers a few days, so a posting may never come back.
    A description already stored is never removed."""
    return [
        replace(j, description="") if j.description and j.source != "indeed" and not filters.may_be_tech(j.title) else j
        for j in jobs
    ]


def _upsert_jobs(
    conn: sqlite3.Connection, jobs: Iterable[NormalizedJob], *, run_id: int, company_id: int | None, now: str
) -> tuple[int, int]:
    """upsert_jobs without its own transaction (the caller owns it)."""
    seen = new = 0
    corrected = {r["job_id"]: json.loads(r["edited"]) for r in conn.execute("SELECT job_id, edited FROM added_jobs WHERE edited != '[]'")}
    for job in jobs:
        fields = job_fields(job)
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
            if job.listing_only:
                # Only the list entry was read this time: don't blank what its own page said before.
                keep += ("locations", "remote", "employment_type", "posted_at", "description")
                keep += ("salary_min", "salary_max", "salary_currency", "salary_period")
            if job.half_read:
                keep += ("locations", "remote")
            if not job.description.strip():
                keep += ("description",)  # a stored description is never blanked
            if job.not_reopened:
                keep = tuple(k for k in fields if k != "company")  # its page wasn't read: only seen
            for name in corrected.get(row["id"], ()):
                keep += EDITABLE.get(name, ())  # what you corrected when you added it stays
            sets = "".join(f"{k} = ?, " for k in fields if k not in keep)
            values = [v for k, v in fields.items() if k not in keep]
            conn.execute(
                f"UPDATE jobs SET {sets}company_id = COALESCE(?, company_id), last_seen_at = ?, "
                "last_seen_run_id = ?, missed_runs = 0, "
                # Seen again = open again, for boards. Indeed closures follow their own rules
                # (close_indeed), so seeing an old Indeed job again doesn't reopen it.
                "listing_closed_at = CASE WHEN source = 'indeed' THEN listing_closed_at END, "
                "closed_reason = CASE WHEN source = 'indeed' THEN closed_reason END WHERE id = ?",
                (*values, company_id, now, run_id, row["id"]),
            )
        seen += 1
    return seen, new


EDITABLE: dict[str, tuple[str, ...]] = {
    "title": ("title",),
    "company": ("company",),
    "location": ("locations", "remote"),
    "pay": ("salary_min", "salary_max", "salary_currency", "salary_period"),
    "description": ("description",),
}
"""The fields you can correct when adding a job, and the columns each one is (added_jobs.edited)."""


def job_fields(job: NormalizedJob) -> dict[str, object]:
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
"""A board job missing from this many fully checked runs in a row is closed."""
INDEED_MAX_AGE = timedelta(days=30)
"""Indeed results are a search over recent postings, not a full board, so a missing Indeed job says
nothing. An Indeed job closes once it is this old or older (from its posted date, else first seen), or when
the ATS copy it is linked to closes."""


@dataclass(frozen=True)
class StageCounts:
    source: str
    found: int
    after_dedupe: int
    after_filters: int
    new: int


def process_run(
    conn: sqlite3.Connection, run_id: int, *, now: str | None = None, staleness: bool = True, not_missed: Collection[int] = ()
) -> list[StageCounts]:
    """Everything after collection: board staleness, filters, dedupe links (filters first, so dedupe
    can prefer a copy that passes), Indeed closures (they need the links), then the per-source counts
    for this run. If an Indeed job's state changed, links are worked out once more, since dedupe
    prefers open listings. All of it is worked out first and saved in one short write (_sort_jobs).
    An interrupted run passes `staleness=False`: what it stored still gets filtered and linked, but
    nothing counts as missed from a half-finished run. `not_missed`: jobs this run didn't see that may
    still be listed (could_be_skipped), so they don't count as missed either. Returns the counts."""
    _sort_jobs(conn, now=now or utc_now(), run_id=run_id, staleness=staleness, not_missed=not_missed)
    counts = _stage_counts(conn, run_id)
    with conn:
        _store_stage_counts(conn, run_id, counts)
    return counts


def reapply_rules(conn: sqlite3.Connection) -> None:
    """The filters and dedupe links again for every stored job, so a changed rule takes effect
    without collecting (`run_feed.py --score-only`). Staleness and Indeed closures belong to a run and
    aren't touched. Nothing is deleted. Saved in one short write, like process_run."""
    _sort_jobs(conn, now=utc_now())


_SORTED_COLUMNS = (
    "role_family", "excluded_reason", "flags", "move_for", "missed_runs", "listing_closed_at", "closed_reason",
    "duplicate_of", "repost_of",
)  # fmt: skip
"""What sorting decides about a job. The run is the only one that writes these; your status, its
history and your settings are never written here."""

SORT_TRIES = 5
"""How often sorting tries to save before, because you keep changing something, it works the last change
out while holding the write lock. So it always ends."""


@contextmanager
def _transaction(conn: sqlite3.Connection, kind: str) -> Iterator[None]:
    """BEGIN DEFERRED for reads that must agree with each other, IMMEDIATE to hold the write lock."""
    with conn:
        # Inside the block: a SIGTERM that came while this waited is raised as it returns, and the
        # transaction it just opened must still be ended.
        conn.execute(f"BEGIN {kind}")
        yield


def _sort_jobs(
    conn: sqlite3.Connection, *, now: str, run_id: int | None = None, staleness: bool = False, not_missed: Collection[int] = ()
) -> None:
    """Work out every stored job's place (_SORTED_COLUMNS), reading only, then save what changed in one
    short transaction, all or nothing. With a `run_id`, Indeed closures are included, and staleness if asked.

    The working out takes a while (about half a minute for 48,000 jobs), and the dashboard and the email
    check write meanwhile. Their change wins: before saving, with the write lock held, what you've
    acted on and the filters in Settings are read again. If either moved, nothing is saved, and what the
    change touches is worked out again first. Don't call it inside another transaction."""
    with _transaction(conn, "DEFERRED"):
        yours = _your_changes(conn)
        sorting = _Sorting(conn, now=now, run_id=run_id, staleness=staleness, not_missed=not_missed)
    sorting.work_out(yours)
    for _ in range(SORT_TRIES):
        with _transaction(conn, "IMMEDIATE"):
            latest = _your_changes(conn)
            if latest == yours:
                sorting.write()
                return
        log.info("something was changed while sorting; working that part out again")
        sorting.work_out(yours := latest)
    with _transaction(conn, "IMMEDIATE"):
        sorting.work_out(_your_changes(conn))
        sorting.write()


@dataclass(frozen=True)
class _YourChanges:
    """What sorting reads that something other than the run can change while it works."""

    acted: tuple[tuple, ...]
    """(job id, status, since when, first acted on) for every job that isn't New."""
    added: frozenset[int]
    """The jobs you added yourself."""
    filters: str | None
    """The stored `filters` text."""


def _your_changes(conn: sqlite3.Connection) -> _YourChanges:
    # Named statuses, not "!= 'new'": that uses the index on status, so it takes milliseconds.
    acted = [code for code, _, _ in STATUSES if code != "new"]
    rows = conn.execute(
        "SELECT j.id, j.status, j.status_changed_at, "
        "(SELECT MIN(h.changed_at) FROM status_history h WHERE h.job_id = j.id AND h.status != 'new') "
        f"FROM jobs j WHERE j.status IN ({', '.join('?' for _ in acted)}) ORDER BY j.id",
        acted,
    )
    added = frozenset(r[0] for r in conn.execute("SELECT job_id FROM added_jobs"))
    return _YourChanges(tuple(tuple(r) for r in rows), added, targeting.raw(conn, targeting.FILTERS_KEY))


@dataclass
class _Sorted:
    """One job's _SORTED_COLUMNS, plus what staleness and Indeed closures need to work them out."""

    source: str
    posted_at: str | None
    first_seen_at: str
    missable: bool
    """Its board was read to the end this run, and it wasn't there."""
    added: bool
    """You added it yourself: only its own check closes it (added.py)."""
    role_family: str | None
    excluded_reason: str | None
    flags: str
    move_for: str | None
    missed_runs: int
    listing_closed_at: str | None
    closed_reason: str | None
    duplicate_of: int | None
    repost_of: int | None

    def values(self) -> tuple:
        return tuple(getattr(self, c) for c in _SORTED_COLUMNS)


def _sorted_now(conn: sqlite3.Connection, run_id: int | None = None) -> dict[int, _Sorted]:
    """What's stored now, by job id."""
    rows = conn.execute(
        f"SELECT id, source, posted_at, first_seen_at, {', '.join(_SORTED_COLUMNS)}, "
        "(:run IS NOT NULL AND source != 'indeed' AND last_seen_run_id IS NOT :run AND company_id IN "
        "(SELECT company_id FROM run_sources WHERE run_id = :run AND ok = 1 AND complete = 1)) AS missable, "
        "id IN (SELECT job_id FROM added_jobs) AS added FROM jobs",
        {"run": run_id},
    )
    return {
        r["id"]: _Sorted(r["source"], r["posted_at"], r["first_seen_at"], bool(r["missable"]), bool(r["added"]), *(r[c] for c in _SORTED_COLUMNS))
        for r in rows
    }


class _Sorting:
    """Every job's new place. Only the run changes what this reads, except for _YourChanges, so the
    jobs are read once and work_out can be called again with a newer _YourChanges."""

    def __init__(
        self, conn: sqlite3.Connection, *, now: str, run_id: int | None, staleness: bool, not_missed: Collection[int] = ()
    ) -> None:
        self._conn, self._now, self._run_id = conn, now, run_id
        self._before = _sorted_now(conn, run_id)
        self._added = frozenset(job_id for job_id, j in self._before.items() if j.added)
        self._unlinked = {job_id: replace(j) for job_id, j in self._before.items()}
        """Each job's place before links and Indeed closures, which are worked out from it."""
        if staleness:
            for job_id in not_missed:
                if job_id in self._unlinked:
                    self._unlinked[job_id].missable = False
            _count_misses(self._unlinked, now=now)
        self._records = {r.id: r for r in sort_records(conn)}
        self._linker = dedupe.Linker(self._records.values())
        self._after: dict[int, _Sorted] = {}
        self._yours: _YourChanges | None = None

    def work_out(self, yours: _YourChanges) -> None:
        """Everything the first time or when the filters changed; else only the jobs you acted on since,
        with the others at their companies (their links can move). Writes nothing."""
        last, self._yours = self._yours, yours
        # A job added since the jobs were read isn't here: adding it worked its place out already, and the
        # next run sorts it with the rest.
        acted = {job_id: rest for job_id, *rest in yours.acted if job_id in self._records}
        moved: set[int] | None = None
        if last is None or last.filters != yours.filters:
            for job_id, result in _evaluate(_filter_inputs(self._conn), yours.filters).items():
                if (j := self._unlinked.get(job_id)) is None:
                    continue
                j.role_family, j.excluded_reason, j.flags, j.move_for = result
        else:
            moved = {row[0] for row in set(last.acted) ^ set(yours.acted)} & self._records.keys()
        for job_id in self._records if moved is None else moved:
            r = self._records[job_id]
            r.status, r.status_changed_at, r.acted_at = acted.get(job_id, ("new", r.status_changed_at, None))
        self._link(moved)

    def _link(self, moved: set[int] | None) -> None:
        ids = self._unlinked.keys() if moved is None else self._linker.with_neighbours(moved)
        jobs = {job_id: replace(self._unlinked[job_id]) for job_id in ids}
        self._show_linker(jobs)
        self._linker.link(moved)
        if self._run_id is not None and (closed := _close_indeed(jobs, self._linker.links, now=self._now)):
            self._show_linker({job_id: jobs[job_id] for job_id in closed})
            self._linker.link(closed)
        links = self._linker.links
        for job_id, j in jobs.items():
            j.duplicate_of, j.repost_of = links.duplicate_of.get(job_id), links.repost_of.get(job_id)
        self._after.update(jobs)

    def _show_linker(self, jobs: dict[int, _Sorted]) -> None:
        for job_id, j in jobs.items():
            r = self._records[job_id]
            r.listing_open, r.listing_closed_at = j.listing_closed_at is None, j.listing_closed_at
            r.passes_filters, r.needs_move = j.excluded_reason is None, j.move_for is not None

    def write(self) -> None:
        """Save the jobs whose place changed. The caller holds the write lock."""
        assert self._yours is not None
        just_added = self._yours.added - self._added  # stored before, added while this worked: leave what adding it wrote
        changed = [
            (*new.values(), job_id)
            for job_id, new in self._after.items()
            if new.values() != self._before[job_id].values() and job_id not in just_added
        ]
        self._conn.executemany(f"UPDATE jobs SET {', '.join(f'{c} = ?' for c in _SORTED_COLUMNS)} WHERE id = ?", changed)
        # Which filters the stored results follow: the dashboard re-scores while this differs from
        # `filters` (a change it saved whose re-score never ran, e.g. the tab closed while it waited).
        self._conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (targeting.APPLIED_KEY, json.dumps(self._yours.filters or ""), utc_now()),
        )


def _count_misses(jobs: dict[int, _Sorted], *, now: str) -> None:
    """Board jobs only. Count a miss for every open board job that wasn't seen this run although
    its company's board was checked in full (an ok, complete run_sources row); close it at
    MISSED_RUNS_TO_CLOSE. A board that errored, was read only in part (a cap, a page that came
    back short), or wasn't checked (inactive, paused, its source off, --sources), costs its jobs nothing.
    Neither does a posting without a link to a job that could be it (could_be_skipped).
    Nor is a job you added yourself ever missed: its board may only be read in part (Workday), or not at all.
    Jobs seen again are reset by the upsert."""
    for j in jobs.values():
        if j.source == "indeed" or j.added or j.listing_closed_at is not None:
            continue
        if j.missable:
            j.missed_runs += 1
        if j.missed_runs >= MISSED_RUNS_TO_CLOSE:
            j.listing_closed_at, j.closed_reason = now, "missed_runs"


def _close_indeed(jobs: dict[int, _Sorted], links: dedupe.Links, *, now: str) -> list[int]:
    """Work out every Indeed job's listing state from scratch. Closed when:
    - too_old:    posted (else first seen) INDEED_MAX_AGE ago or longer; or
    - ats_closed: it is linked (dedupe cluster) to ATS copies, all of them are closed, and one closed
                  after this Indeed job was first seen. That last part keeps a genuinely new Indeed
                  posting of an old, closed job (a repost) from being closed on arrival.
    "Linked" means the same dedupe cluster (duplicates and reposts of one canonical record), so in a
    rare cluster with several ATS reposts, any of them counts. An ats_closed job reopens if an ATS
    copy in its cluster is open again. If dedupe stops linking
    it (e.g. a repost window ran out), it stays closed rather than turning up as new. `jobs` may be
    some of them, as long as linked ones come together. Returns the ids of the Indeed jobs that changed."""
    now_dt = dedupe.parse_timestamp(now) or datetime.now(UTC)
    cutoff = now_dt - INDEED_MAX_AGE
    canon_of = {
        job_id: canon for job_id in jobs if (canon := links.duplicate_of.get(job_id) or links.repost_of.get(job_id)) is not None
    }
    clusters: dict[int, list[int]] = {}
    for member, canon in canon_of.items():
        clusters.setdefault(canon, [canon]).append(member)

    changed: list[int] = []
    for job_id, j in jobs.items():
        if j.source != "indeed" or j.added:
            continue
        canon = canon_of.get(job_id, job_id)
        ats_copies = [jobs[i] for i in clusters.get(canon, ()) if i != job_id and jobs[i].source not in ("indeed", "added")]
        open_copy = any(c.listing_closed_at is None for c in ats_copies)
        first_seen = dedupe.parse_timestamp(j.first_seen_at)
        closed_since_seen = any(
            (closed := dedupe.parse_timestamp(c.listing_closed_at)) is not None and first_seen is not None and closed >= first_seen
            for c in ats_copies
        )
        posted = dedupe.parse_timestamp(j.posted_at)
        # A posted date can't be later than when we first saw the job (a bad or future date would
        # otherwise keep it open for good).
        born = min(posted, first_seen) if posted and first_seen else posted or first_seen
        closes_at = None
        if born is not None and born <= cutoff:
            reason = "too_old"
            # The day it turned INDEED_MAX_AGE old, not the run that noticed (runs may be skipped).
            closes_at = (born + INDEED_MAX_AGE).isoformat(timespec="seconds")
        elif ats_copies and not open_copy and closed_since_seen:
            reason = "ats_closed"
        elif j.closed_reason == "ats_closed" and not open_copy:
            reason = "ats_closed"  # sticky: no open copy to say otherwise
        else:
            reason = None
        if reason is None and j.listing_closed_at is not None:
            j.listing_closed_at = j.closed_reason = None
            changed.append(job_id)
        elif reason is not None and (j.listing_closed_at is None or j.closed_reason != reason):
            j.listing_closed_at, j.closed_reason = j.listing_closed_at or closes_at or now, reason
            changed.append(job_id)
    return changed


def sort_records(conn: sqlite3.Connection) -> list[dedupe.Record]:
    rows = conn.execute(
        """
        SELECT j.id, j.source, j.ats, j.external_id, j.company, j.title, j.locations, j.remote,
               COALESCE(sl.target, j.apply_url) AS apply_url,
               j.status, j.status_changed_at, j.first_seen_at, j.posted_at, j.listing_closed_at, j.excluded_reason,
               j.move_for, j.company_id,
               c.slug AS company_slug, a.job_id IS NOT NULL AS added, a.link,
               max(a.added_at, j.last_seen_at, CASE WHEN a.answer = 'open' THEN a.checked_at ELSE '' END) AS known_open_at,
               (SELECT MIN(h.changed_at) FROM status_history h WHERE h.job_id = j.id AND h.status != 'new') AS acted_at
        FROM jobs j LEFT JOIN companies c ON c.id = j.company_id
        LEFT JOIN short_links sl ON sl.url = j.apply_url
        LEFT JOIN added_jobs a ON a.job_id = j.id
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
            listing_closed_at=r["listing_closed_at"],
            posted_at=r["posted_at"],
            company_slug=r["company_slug"] if r["ats"] else None,
            passes_filters=r["excluded_reason"] is None,
            needs_move=r["move_for"] is not None,
            acted_at=r["acted_at"],
            company_id=r["company_id"],
            added=bool(r["added"]),
            link=r["link"],
            known_open_at=r["known_open_at"],
        )
        for r in rows
    ]


FilterOutcome = tuple[str | None, str | None, str, str | None]
"""(role_family, excluded_reason, flags JSON, move_for)."""


def _filter_inputs(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT id, title, employment_type, locations, remote, description FROM jobs").fetchall()


def _evaluate(rows: list[sqlite3.Row], used: str | None) -> dict[int, FilterOutcome]:
    """The filters for every job, with what Settings says to look for (the defaults until it's changed)."""
    wanted = targeting.parse_filters(targeting.decode(used, targeting.FILTERS_KEY))
    results: dict[int, FilterOutcome] = {}
    for r in rows:
        result = filters.evaluate(
            title=r["title"],
            employment_type=r["employment_type"],
            locations=json.loads(r["locations"]),
            remote=bool(r["remote"]),
            description=r["description"] or "",
            targeting=wanted,
        )
        results[r["id"]] = (result.role_family, result.excluded_reason, json.dumps(list(result.flags)), result.move_for)
    return results


def _stage_counts(conn: sqlite3.Connection, run_id: int) -> list[StageCounts]:
    """Per source, over the jobs seen this run:
    found         every posting collected,
    after_dedupe  minus duplicates of another record (reposts stay: they are shown, with a label),
    after_filters minus those the filters exclude, and those kept only as Worth moving for,
    new           first found this run with feed_state 'new' (job_feed_state), not Worth moving for:
                  what the feed marks New."""
    rows = conn.execute(
        """
        SELECT source,
               COUNT(*) AS found,
               SUM(duplicate_of IS NULL) AS after_dedupe,
               SUM(duplicate_of IS NULL AND excluded_reason IS NULL AND move_for IS NULL) AS after_filters,
               SUM(f.feed_state = 'new' AND move_for IS NULL AND first_seen_run_id = :run) AS new
        FROM jobs JOIN job_feed_state f USING (id) WHERE last_seen_run_id = :run
        GROUP BY source
        """,
        {"run": run_id},
    ).fetchall()
    order = {name: i for i, name in enumerate((*ATS_NAMES, "indeed"))}
    return sorted(
        (StageCounts(r["source"], r["found"], r["after_dedupe"] or 0, r["after_filters"] or 0, r["new"] or 0) for r in rows),
        key=lambda c: (order.get(c.source, len(order)), c.source),
    )


def _store_stage_counts(conn: sqlite3.Connection, run_id: int, counts: list[StageCounts]) -> None:
    conn.execute("DELETE FROM run_stage_counts WHERE run_id = ?", (run_id,))
    conn.executemany(
        "INSERT INTO run_stage_counts (run_id, source, found, after_dedupe, after_filters, new) VALUES (?, ?, ?, ?, ?, ?)",
        [(run_id, c.source, c.found, c.after_dedupe, c.after_filters, c.new) for c in counts],
    )
