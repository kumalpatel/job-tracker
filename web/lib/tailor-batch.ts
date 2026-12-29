import "server-only"

/**
 * Tailoring the To apply list (tailor/batch.py works the queue): the Settings that drive it, the
 * queue itself (a save adds its job, leaving To apply takes it out), the latest run and today's
 * runs with how each job went, and how many To apply jobs still have no resume. Starting a run
 * ("Tailor my To apply list now", or the worker a save starts) is in lib/tailor.ts.
 */
import type { DatabaseSync } from "node:sqlite"

import { db, inTransaction, localDay, localTime, utcNow, VISIBLE } from "./db"
import { formatDate } from "./format"
import { resumeOutcome } from "./tailor-files"
import { BATCH_DEFAULT, clampBatchCount, type BatchOutcome, type BatchSummary, type BatchTrigger, type TailorBatchSettings, type TailorFailure, type TailorPause } from "./tailor-shared"

const OUTCOMES: BatchOutcome[] = ["ready", "needs_answers", "failed", "skipped"]
const STATES = ["running", "done", "stopped", "failed"] as const
/** Statuses that take a job out of the batch's rows and counts when you've moved it there since. */
const SINCE_DONE = ["skipped", "closed"]

function settingJson(key: string): unknown {
  try {
    const row = db().prepare("SELECT value FROM app_settings WHERE key = ?").get(key) as { value: string } | undefined
    return row ? JSON.parse(row.value) : undefined
  } catch {
    return undefined
  }
}

/** Failures that would happen again the same way: the job is never tried again (tailor/batch.py PERMANENT). */
const PERMANENT = "('fact_check', 'too_long')"

/**
 * A To apply job the queue may tailor: tailor/batch.py ELIGIBLE, word for word in effect (a change
 * to one must change the other). `j` is the jobs table.
 */
export const QUEUE_ELIGIBLE = `j.status = 'saved' AND j.listing_closed_at IS NULL
    AND NOT EXISTS (SELECT 1 FROM applications a WHERE a.job_id = j.id)
    AND NOT EXISTS (SELECT 1 FROM tailor_batch_jobs b WHERE b.job_id = j.id AND b.outcome = 'failed'
                    AND json_extract(b.error, '$.kind') IN ${PERMANENT})`

/**
 * A save to To apply: queue the job for tailoring, if the switch is on and it can be tailored.
 * Inside the save's own transaction. True when it's queued (so the caller starts the worker).
 */
export function enqueue(conn: DatabaseSync, jobId: number): boolean {
  if (!parseBatchSettings(settingJsonOn(conn)).on) return false
  conn.prepare(`INSERT OR IGNORE INTO tailor_queue (job_id, queued_at) SELECT j.id, ? FROM jobs j WHERE j.id = ? AND ${QUEUE_ELIGIBLE}`).run(utcNow(), jobId)
  return !!conn.prepare("SELECT 1 FROM tailor_queue WHERE job_id = ?").get(jobId)
}

/** The job left To apply (Skip, Close, Applied, Move back, Undo of the save): out of the queue. A run already tailoring it finishes. */
export function dequeue(conn: DatabaseSync, jobId: number): void {
  conn.prepare("DELETE FROM tailor_queue WHERE job_id = ?").run(jobId)
}

/** The switch turned off: nothing is tailored on its own, so nothing waits either. */
export function clearQueue(conn: DatabaseSync): void {
  conn.prepare("DELETE FROM tailor_queue").run()
}

function settingJsonOn(conn: DatabaseSync): unknown {
  try {
    const row = conn.prepare("SELECT value FROM app_settings WHERE key = 'tailor_batch'").get() as { value: string } | undefined
    return row ? JSON.parse(row.value) : undefined
  } catch {
    return undefined
  }
}

/** `tailor_batch`, read the way Python reads it (tailor/batch.py load_settings): on and 5 by default. */
export function parseBatchSettings(v: unknown): TailorBatchSettings {
  if (!v || typeof v !== "object" || Array.isArray(v)) return BATCH_DEFAULT
  const { on, count, draft } = v as { on?: unknown; count?: unknown; draft?: unknown }
  return {
    on: typeof on === "boolean" ? on : BATCH_DEFAULT.on,
    count: typeof count === "number" && Number.isInteger(count) ? clampBatchCount(count) : BATCH_DEFAULT.count,
    draft: typeof draft === "boolean" ? draft : BATCH_DEFAULT.draft,
  }
}

export function readBatchSettings(): TailorBatchSettings {
  return parseBatchSettings(settingJson("tailor_batch"))
}

/** The weekly limit resets within 7 days; a time further off is a misread one (tailor/pause.py LONGEST). */
const LONGEST_PAUSE_MS = 8 * 86_400_000

/** The usage-limit pause (`tailor_pause`, written by tailor/pause.py): `pause` while it's on, `over` once its time has passed. */
export function readPause(now = new Date()): { pause: TailorPause | null; over: boolean } {
  const v = settingJson("tailor_pause") as { until?: unknown; known?: unknown } | null | undefined
  const until = typeof v?.until === "string" ? Date.parse(v.until) : NaN
  if (Number.isNaN(until)) return { pause: null, over: false }
  if (until <= now.getTime()) return { pause: null, over: true }
  if (until > now.getTime() + LONGEST_PAUSE_MS) return { pause: null, over: false }
  const at = new Date(until)
  const day = localDay(at)
  const words = day === localDay(now) ? localTime(at) : `${formatDate(day)} at ${localTime(at)}`
  return { pause: { until: at.toISOString(), at: words, known: v?.known === true, resumes: readBatchSettings().on }, over: false }
}

/** Claims the start a finished pause leaves to do, by removing its record: true for one caller only. */
export function takeRestart(): boolean {
  return inTransaction((conn) => readPause().over && conn.prepare("DELETE FROM app_settings WHERE key = 'tailor_pause'").run().changes > 0)
}

/** The start didn't happen after all: leave it to do, unless a new pause has been recorded since. */
export function putBackRestart(): void {
  const now = utcNow()
  db().prepare("INSERT OR IGNORE INTO app_settings (key, value, updated_at) VALUES ('tailor_pause', ?, ?)").run(JSON.stringify({ until: now, known: false }), now)
}

/**
 * A batch job's outcome as it stands now: from the job's newest resume (tailored again by hand
 * since, say) and its questions.md, not what the batch recorded. Needs answers when the job asks something whose answer could change the resume;
 * Couldn't tailor only while there's still no resume. Skipped stays skipped. The batch's own
 * record is left as it was.
 */
function currentOutcome(recorded: BatchOutcome, newestFolder: string | null, stored: number | null): BatchOutcome {
  return recorded === "skipped" || newestFolder === null ? recorded : resumeOutcome(newestFolder, stored === 1)
}

type BatchRow = { id: number; trigger: string; started_at: string; finished_at: string | null; state: string; total: number; stop_reason: string | null }
const BATCH_COLUMNS = "id, trigger, started_at, finished_at, state, total, stop_reason"

const triggerOf = (t: string): BatchTrigger => (t === "daily" || t === "save" ? t : "manual")

/**
 * A run (the latest when `id` is left out), with its jobs. `live` says whether a tailor run is
 * going for it now: a run the database still calls running without one ended unexpectedly.
 */
export function readBatch(id: number | null, live: (batchId: number) => boolean): BatchSummary | null {
  let row: BatchRow | undefined
  try {
    row = db()
      .prepare(`SELECT ${BATCH_COLUMNS} FROM tailor_batches ${id === null ? "" : "WHERE id = ?"} ORDER BY id DESC LIMIT 1`)
      .get(...(id === null ? [] : [id])) as BatchRow | undefined
  } catch {
    return null // a database from before overnight tailoring
  }
  return row ? summarize([row], live) : null
}

/**
 * Every run that started or finished today (`today`, an ISO day in the app's time zone) as one summary, for
 * Home: each job once, as its latest run left it, in the order they were tailored. The state, stop
 * reason and times are the latest run's. Null when nothing ran today.
 */
export function readToday(today: string, live: (batchId: number) => boolean): BatchSummary | null {
  let rows: BatchRow[]
  try {
    // Newest first; a day holds a run per save at most, so 200 is far more than a day's worth.
    // Started or finished today: a run from 11:55 PM that ended after midnight counts too.
    rows = (db().prepare(`SELECT ${BATCH_COLUMNS} FROM tailor_batches ORDER BY id DESC LIMIT 200`).all() as BatchRow[]).filter(
      (r) => localDay(r.started_at) === today || (r.finished_at !== null && localDay(r.finished_at) === today),
    )
  } catch {
    return null
  }
  return rows.length ? summarize(rows.reverse(), live) : null
}

/** Runs (oldest first) as one summary: the last one's state, every job once (its latest record). */
function summarize(runs: BatchRow[], live: (batchId: number) => boolean): BatchSummary {
  const row = runs[runs.length - 1]
  const ids = runs.map((r) => r.id)
  type JobRow = { batch_id: number; job_id: number; outcome: string; title: string | null; company: string | null; status: string; visible: number; newest: string | null; needs: number | null }
  const all = (
    db()
      .prepare(
        `SELECT b.batch_id, b.job_id, b.outcome, j.title, j.company, j.status, CASE WHEN ${VISIBLE} THEN 1 ELSE 0 END AS visible,
                (SELECT a.folder FROM applications a WHERE a.job_id = b.job_id ORDER BY a.updated_at DESC, a.id DESC LIMIT 1) AS newest,
                (SELECT a.needs_answers FROM applications a WHERE a.job_id = b.job_id ORDER BY a.updated_at DESC, a.id DESC LIMIT 1) AS needs
         FROM tailor_batch_jobs b JOIN jobs j ON j.id = b.job_id LEFT JOIN job_scores s ON s.job_id = j.id
         WHERE b.batch_id IN (SELECT value FROM json_each(?)) ORDER BY b.finished_at, b.id`,
      )
      .all(JSON.stringify(ids)) as JobRow[]
  ).filter((j) => OUTCOMES.includes(j.outcome as BatchOutcome))
  const reached = all.filter((j) => j.batch_id === row.id).length
  // Each job once, where its latest record puts it.
  const latest = new Map<number, JobRow>()
  for (const j of all) {
    latest.delete(j.job_id)
    latest.set(j.job_id, j)
  }
  // A job you've since skipped or closed is done with: no row, not in the counts. One a run
  // itself skipped (before the queue: saved, skipped or tailored before its turn) stays, for the skipped line.
  const jobs = [...latest.values()]
    .filter((j) => j.outcome === "skipped" || !SINCE_DONE.includes(j.status))
    .map((j) => ({ jobId: String(j.job_id), title: j.title ?? "", company: j.company ?? "", outcome: currentOutcome(j.outcome as BatchOutcome, j.newest, j.needs), hasPage: j.visible === 1, toApply: j.status === "saved" }))
  const known = (STATES as readonly string[]).includes(row.state) ? (row.state as BatchSummary["state"]) : "failed"
  const state = known === "running" && !live(row.id) ? "crashed" : known
  const count = (o: BatchOutcome) => jobs.filter((j) => j.outcome === o).length
  return {
    id: row.id,
    trigger: triggerOf(row.trigger),
    state,
    startedOn: localDay(row.started_at),
    startedTime: localTime(row.started_at),
    finishedTime: row.finished_at ? localTime(row.finished_at) : null,
    total: row.total,
    stopReason: row.stop_reason,
    jobs,
    reached,
    waiting: readQueuedCount(),
    ready: count("ready"),
    needAnswers: count("needs_answers"),
    failed: count("failed"),
    skipped: count("skipped"),
  }
}

/** How many To apply jobs the queue could still tailor (no resume yet, no failure that would repeat), for Settings. */
export function readUntailoredCount(): number {
  try {
    return (db().prepare(`SELECT COUNT(*) AS n FROM jobs j WHERE ${QUEUE_ELIGIBLE}`).get() as { n: number }).n
  } catch {
    return 0
  }
}

/** How many of those are already queued: a catch-up tailors them all, plus up to "How many" more. */
export function readQueuedCount(): number {
  try {
    return (db().prepare(`SELECT COUNT(*) AS n FROM tailor_queue q JOIN jobs j ON j.id = q.job_id WHERE ${QUEUE_ELIGIBLE}`).get() as { n: number }).n
  } catch {
    return 0
  }
}

/**
 * Why the last run of the queue to try this job couldn't tailor it, for its job page, when that's the latest
 * news: no resume was made after it. Null otherwise.
 */
export function readBatchFailure(jobId: string): { at: string; failure: TailorFailure; retried: boolean } | null {
  let row: { error: string | null; finished_at: string; newer: number } | undefined
  try {
    row = db()
      .prepare(
        `SELECT b.error, b.finished_at,
                EXISTS (SELECT 1 FROM applications a WHERE a.job_id = b.job_id AND a.updated_at > b.finished_at) AS newer
         FROM tailor_batch_jobs b WHERE b.job_id = ? AND b.outcome = 'failed' ORDER BY b.finished_at DESC, b.id DESC LIMIT 1`,
      )
      .get(Number(jobId)) as typeof row
  } catch {
    return null
  }
  if (!row || row.newer) return null
  let e: Record<string, unknown> = {}
  try {
    const v = JSON.parse(row.error ?? "{}")
    if (v && typeof v === "object" && !Array.isArray(v)) e = v
  } catch {
    // unreadable: a plain "didn't finish"
  }
  const str = (v: unknown) => (typeof v === "string" ? v : "")
  const strings = (v: unknown) => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [])
  const kind = e.kind === "fact_check" || e.kind === "too_long" ? e.kind : "error"
  const failures = Array.isArray(e.failures)
    ? e.failures.flatMap((f) => {
        const x = f && typeof f === "object" ? (f as Record<string, unknown>) : null
        return x ? [{ claimId: str(x.claim_id), text: str(x.text), problem: str(x.problem) }] : []
      })
    : []
  const message = kind === "error" ? str(e.message).split("\n")[0] : str(e.message)
  // Only the fact check and one page would fail the same way again; anything else is tried again (the next 7:00 run).
  return { at: row.finished_at, failure: { kind, message, failures, questions: strings(e.questions), dropped: strings(e.dropped) }, retried: kind === "error" }
}
