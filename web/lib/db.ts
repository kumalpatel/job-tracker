import "server-only"

/**
 * The one connection to the SQLite file the Python pipeline writes (data/job_tracker.db). Only
 * lib/data.ts and lib/actions.ts use it. The schema belongs to Python (job_tracker/db.py); this
 * side never creates or migrates tables, it only checks the version is new enough.
 *
 * Set JOB_TRACKER_DB to use another file (the tests do). Uses Node's built-in node:sqlite.
 */
import { existsSync } from "node:fs"
import path from "node:path"
import { DatabaseSync } from "node:sqlite"

import { isJobId } from "./lifecycle"

/** The schema version (PRAGMA user_version) this app needs: v6 added the dashboard's tables, v7 jobs.move_for, v8 applications (tailored resumes), v9 overnight tailoring's batches, v10 the email watcher, v11 networking (contacts, drafts, interviews, follow-ups), v12 the tailor queue, v14 Workday (paused companies, boards read in part), v15 application answers, v16 jobs you added yourself (added_jobs). */
export const SCHEMA_VERSION = 17

/** How long a save waits while a run or an email check is writing. */
export const BUSY_WAIT_MS = 5000

export const dbPath = () => process.env.JOB_TRACKER_DB ?? path.resolve(process.cwd(), "..", "data", "job_tracker.db")

/** Kept on globalThis so dev reloads reuse one connection instead of opening a new one each time. */
const holder = globalThis as unknown as { __jobTrackerDb?: { file: string; db: DatabaseSync } }

export function db(): DatabaseSync {
  const file = dbPath()
  if (holder.__jobTrackerDb?.file === file && holder.__jobTrackerDb.db.isOpen) return holder.__jobTrackerDb.db
  // Opening a missing file would silently create an empty database.
  // The database lives outside the app and is never bundled.
  if (!existsSync(/*turbopackIgnore: true*/ file)) throw new Error(`No database at ${file}. Run \`uv run run_feed.py\` from the project folder first.`)
  // Waits for another program's write lock: a run's can last a second or two. node:sqlite is
  // synchronous, so every other request waits too; past this the write fails and the toast says the
  // database is busy.
  const conn = new DatabaseSync(file, { timeout: BUSY_WAIT_MS, enableForeignKeyConstraints: true })
  const { user_version: version } = conn.prepare("PRAGMA user_version").get() as { user_version: number }
  if (version < SCHEMA_VERSION) {
    conn.close()
    throw new Error(
      `The database is schema v${version}; the app needs v${SCHEMA_VERSION}. Run \`uv run python -m job_tracker.update_db\` from the project folder to update it.`,
    )
  }
  holder.__jobTrackerDb = { file, db: conn }
  return conn
}

/** Close the shared connection (tests switch files between suites). */
export function closeDb() {
  holder.__jobTrackerDb?.db.close()
  holder.__jobTrackerDb = undefined
}

/** Runs `fn` in one write transaction: everything in it lands, or nothing does. */
export function inTransaction<T>(fn: (conn: DatabaseSync) => T): T {
  const conn = db()
  conn.exec("BEGIN IMMEDIATE")
  try {
    const out = fn(conn)
    conn.exec("COMMIT")
    return out
  } catch (e) {
    if (conn.isTransaction) conn.exec("ROLLBACK")
    throw e
  }
}

/** UTC timestamp in the same shape Python writes ("2026-12-19T10:15:21+00:00"). */
export const utcNow = (d = new Date()) => d.toISOString().replace(/\.\d{3}Z$/, "+00:00")

/** The time zone "today" and every shown date are in. Phoenix has no daylight saving. */
export const timeZone = () => process.env.JOB_TRACKER_TZ ?? "America/Phoenix"

/** The local calendar day ("2026-12-19") of a moment, in the app's time zone. */
export function localDay(at: Date | string, tz = timeZone()): string {
  const d = typeof at === "string" ? new Date(at) : at
  // en-CA formats as YYYY-MM-DD.
  return new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).format(d)
}

/** "7:00 AM" in the app's time zone. */
export function localTime(at: Date | string, tz = timeZone()): string {
  const d = typeof at === "string" ? new Date(at) : at
  return new Intl.DateTimeFormat("en-US", { timeZone: tz, hour: "numeric", minute: "2-digit" }).format(d)
}

/** Bumped by every dashboard write, so cached reads keyed on dataVersion() see the change. */
export function bumpWriteCounter(conn: DatabaseSync) {
  conn
    .prepare(
      "INSERT INTO app_settings (key, value, updated_at) VALUES ('write_counter', '1', ?) " +
        "ON CONFLICT(key) DO UPDATE SET value = CAST(CAST(value AS INTEGER) + 1 AS TEXT), updated_at = excluded.updated_at",
    )
    .run(utcNow())
}

/**
 * A cheap fingerprint of everything the app reads: the latest run, the latest scoring, how many
 * jobs there are and when one was last seen (so jobs a run stored show up even mid-run or if the
 * run was killed), and the dashboard's own write counter. Cached reads take it as an argument, so a finished Python run or
 * a re-score shows up on the next request without restarting the app.
 */
export function dataVersion(): string {
  const row = db()
    .prepare(
      `SELECT (SELECT id || ':' || status || ':' || coalesce(finished_at, '') FROM runs ORDER BY id DESC LIMIT 1) AS run,
              (SELECT max(scored_at) FROM job_scores) AS scored,
              (SELECT COUNT(*) || ':' || coalesce(max(last_seen_at), '') FROM jobs) AS jobs,
              (SELECT value FROM app_settings WHERE key = 'write_counter') AS writes`,
    )
    .get() as { run: string | null; scored: string | null; jobs: string; writes: string | null }
  return `${row.run ?? "-"}|${row.scored ?? "-"}|${row.jobs}|${row.writes ?? "0"}`
}

/**
 * Which jobs the app shows. Every job you acted on, whatever happened to its listing (closing never
 * changes your status). An untouched one only while it's a real, open, scored feed job: not a
 * duplicate, not filtered out, listing not closed. Reposts are open feed jobs too, shown with a label.
 * One you added yourself always shows. (job_tracker/add_job.py has the same rule; a test compares them.)
 */
export const VISIBLE = `(j.status != 'new' OR j.id IN (SELECT job_id FROM added_jobs) OR (j.duplicate_of IS NULL AND j.excluded_reason IS NULL AND j.listing_closed_at IS NULL
                AND j.role_family IS NOT NULL AND s.score IS NOT NULL))`

/** Whether a job page exists, for the 404 check in proxy.ts. Not cached: it runs before rendering. */
export function jobExists(id: string): boolean {
  if (!isJobId(id)) return false
  return !!db().prepare(`SELECT 1 FROM jobs j LEFT JOIN job_scores s ON s.job_id = j.id WHERE j.id = ? AND ${VISIBLE}`).get(Number(id))
}
