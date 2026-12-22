import "server-only"

/**
 * Overnight tailoring, read from the database (tailor/batch.py writes it): the Settings that drive
 * it, the latest batch and how each of its jobs went, and which jobs a batch would pass over.
 * Starting one ("Tailor top matches now") is in lib/tailor.ts, with the other tailor runs.
 */
import { db, localDay, localTime, VISIBLE } from "./db"
import { BATCH_DEFAULT, clampBatchCount, type BatchOutcome, type BatchSummary, type BatchTrigger, type TailorBatchSettings, type TailorFailure } from "./tailor-shared"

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

/** `tailor_batch`, read the way Python reads it (tailor/batch.py load_settings): on and 5 by default. */
export function parseBatchSettings(v: unknown): TailorBatchSettings {
  if (!v || typeof v !== "object" || Array.isArray(v)) return BATCH_DEFAULT
  const { on, count } = v as { on?: unknown; count?: unknown }
  return {
    on: typeof on === "boolean" ? on : BATCH_DEFAULT.on,
    count: typeof count === "number" && Number.isInteger(count) ? clampBatchCount(count) : BATCH_DEFAULT.count,
  }
}

export function readBatchSettings(): TailorBatchSettings {
  return parseBatchSettings(settingJson("tailor_batch"))
}

/**
 * A batch job's outcome as it stands now: from the job's newest resume (tailored again by hand
 * since, say), not what the batch recorded. Ready with no questions, Needs answers with some;
 * Couldn't tailor only while there's still no resume. Skipped stays skipped. The batch's own
 * record is left as it was.
 */
function currentOutcome(recorded: BatchOutcome, newestNeedsAnswers: number | null): BatchOutcome {
  if (recorded === "skipped" || newestNeedsAnswers === null) return recorded
  return newestNeedsAnswers === 1 ? "needs_answers" : "ready"
}

type BatchRow = { id: number; trigger: string; started_at: string; finished_at: string | null; state: string; total: number; stop_reason: string | null }

/**
 * A batch (the latest when `id` is left out), with its jobs. `live` says whether a tailor run is
 * going for it now: a batch the database still calls running without one ended unexpectedly.
 */
export function readBatch(id: number | null, live: (batchId: number) => boolean): BatchSummary | null {
  let row: BatchRow | undefined
  try {
    row = db()
      .prepare(`SELECT id, trigger, started_at, finished_at, state, total, stop_reason FROM tailor_batches ${id === null ? "" : "WHERE id = ?"} ORDER BY id DESC LIMIT 1`)
      .get(...(id === null ? [] : [id])) as BatchRow | undefined
  } catch {
    return null // a database from before overnight tailoring
  }
  if (!row) return null
  const recorded = (
    db()
      .prepare(
        `SELECT b.job_id, b.outcome, j.title, j.company, j.status, CASE WHEN ${VISIBLE} THEN 1 ELSE 0 END AS visible,
                (SELECT a.needs_answers FROM applications a WHERE a.job_id = b.job_id ORDER BY a.updated_at DESC, a.id DESC LIMIT 1) AS newest
         FROM tailor_batch_jobs b JOIN jobs j ON j.id = b.job_id LEFT JOIN job_scores s ON s.job_id = j.id
         WHERE b.batch_id = ? ORDER BY b.position`,
      )
      .all(row.id) as { job_id: number; outcome: string; title: string | null; company: string | null; status: string; visible: number; newest: number | null }[]
  ).filter((j) => OUTCOMES.includes(j.outcome as BatchOutcome))
  const reached = recorded.length
  // A job you've since skipped or closed is done with: no row, not in the counts. One the batch
  // itself skipped (saved, skipped or tailored before its turn) stays, for the skipped line.
  const jobs = recorded
    .filter((j) => j.outcome === "skipped" || !SINCE_DONE.includes(j.status))
    .map((j) => ({ jobId: String(j.job_id), title: j.title ?? "", company: j.company ?? "", outcome: currentOutcome(j.outcome as BatchOutcome, j.newest), hasPage: j.visible === 1 }))
  const known = (STATES as readonly string[]).includes(row.state) ? (row.state as BatchSummary["state"]) : "failed"
  const state = known === "running" && !live(row.id) ? "crashed" : known
  const count = (o: BatchOutcome) => jobs.filter((j) => j.outcome === o).length
  return {
    id: row.id,
    trigger: (row.trigger === "daily" ? "daily" : "manual") as BatchTrigger,
    state,
    startedOn: localDay(row.started_at),
    startedTime: localTime(row.started_at),
    finishedTime: row.finished_at ? localTime(row.finished_at) : null,
    total: row.total,
    stopReason: row.stop_reason,
    jobs,
    reached,
    ready: count("ready"),
    needsLook: count("needs_answers") + count("failed"),
    skipped: count("skipped"),
  }
}

/**
 * Jobs a batch passes over: tailored already, or a batch found they can't be tailored (the fact
 * check, or too long for one page; any other error is tried again, tailor/batch.py PERMANENT). With
 * the locked-repost rule (lib/lifecycle isLockedRepost), what's left of New matches is what the next
 * batch picks from (tailor/batch.py candidates).
 */
export function readTailoredOrTried(): string[] {
  try {
    return (
      db()
        .prepare(
          `SELECT job_id FROM applications UNION
           SELECT job_id FROM tailor_batch_jobs WHERE outcome = 'failed' AND json_extract(error, '$.kind') IN ('fact_check', 'too_long')`,
        )
        .all() as { job_id: number }[]
    ).map((r) => String(r.job_id))
  } catch {
    return []
  }
}

/**
 * Why the last batch to try this job couldn't tailor it, for its job page, when that's the latest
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
  // Only the fact check and one page would fail the same way again; anything else is tried again.
  return { at: row.finished_at, failure: { kind, message, failures, questions: strings(e.questions), dropped: strings(e.dropped) }, retried: kind === "error" }
}
