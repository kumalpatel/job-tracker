"use server"

/**
 * Every write the dashboard makes, as server actions. components/app/lifecycle-provider.tsx calls
 * these after it has already shown the change; a failed write comes back as { ok: false } and the
 * provider puts the job back.
 *
 * Inputs come from the browser, so each one is checked here. Every write bumps the write counter
 * (so cached reads see it) and expires JOBS_TAG, so the next render reads fresh data.
 */
import type { DatabaseSync } from "node:sqlite"

import { updateTag } from "next/cache"
import { headers } from "next/headers"

import { JOBS_TAG } from "./data"
import { bumpWriteCounter, inTransaction, jobExists, localDay, utcNow } from "./db"
import { kickDrafts, leaveLine, rejoinLine } from "./drafting-queue"
import { isSourceKey, parseSources, SOURCE_KEYS } from "./filters"
import { storeFilters, storeLists, storeTailorBatch } from "./settings-store"
import { awaitsAnswer, isJobId, isStatus } from "./lifecycle"
import { startRun } from "./run"
import { onThisComputer } from "./same-origin"
import { kickTailorQueue, restartQueue, startTailor, startTailorBatch, type StartTailorResult } from "./tailor"
import { dequeue, enqueue } from "./tailor-batch"
import { readSchedule, setSchedule } from "./schedule"
import { dismissSuggestion, EmailRefused, markSeen, notTracked, pickJob, readEmailState, revertEmail, setEmailWatch, startEmailCheck, undoApplied, type EmailWatchResult, type PutAway, type StartEmailResult } from "./email"
import type { EmailOutcome } from "./email-shared"
import { addContact, dropUndo, keepUndo, markInterviewed, OutreachRefused, removeContact, restoreContact, saveDraft, setContactStatus, settleFollowup, settleNudge, snapshotOf, startDrafts, undoInterviewed, unsettleFollowup } from "./outreach"
import { DRAFT_MAX, isContactStatus, isDraftKind, profileUrl, type ContactStatus, type DraftKind, type FollowupKind, type StartDraftsResult } from "./outreach-shared"
import { isWroteStatus, wroteDayOk, type WroteStatus } from "./overview-shared"
import type { AgingRule, Filters, RunState, Schedule, SourceKey, Status } from "./types"

export type WriteResult = { ok: true } | { ok: false; error: string }

const isActionId = (v: unknown): v is string => typeof v === "string" && /^[0-9a-f-]{36}$/i.test(v)
const isDay = (v: unknown): v is string => typeof v === "string" && /^\d{4}-\d{2}-\d{2}$/.test(v)

/** Every write goes through here: only from the dashboard on this computer, and any error becomes { ok: false } with words the toast can show. */
async function write(fn: () => WriteResult): Promise<WriteResult> {
  if (!onThisComputer(await headers())) return { ok: false, error: "not from this app" }
  let result: WriteResult
  try {
    result = fn()
  } catch (e) {
    console.error("[actions] write failed:", e)
    const busy = e instanceof Error && /locked|busy/i.test(e.message)
    return { ok: false, error: busy ? "the database is busy with a run" : "the database couldn't be written" }
  }
  if (result.ok) updateTag(JOBS_TAG)
  return result
}

/** Thrown inside a transaction to roll it back and report `error`. */
class Refused extends Error {}

function refusing(fn: () => void): WriteResult {
  try {
    fn()
    return { ok: true }
  } catch (e) {
    if (e instanceof Refused) return { ok: false, error: e.message }
    throw e
  }
}

const currentStatus = (conn: DatabaseSync, jobId: string): Status => {
  const row = conn.prepare("SELECT status FROM jobs WHERE id = ?").get(Number(jobId)) as { status: string } | undefined
  if (!row) throw new Refused("this job isn't in the database")
  return row.status as Status
}

/**
 * Moves a job from one status to another and records it in its history, tagged with the action's
 * id so Undo can take it back. Refused if the job isn't in `from` any more (changed in another tab).
 * Leaving New / To apply also forgets the opened posting: there's nothing left to ask about.
 * Saving to To apply queues the job for tailoring (when Settings' switch is on) and starts the
 * worker without waiting for it; any other move takes it out of the queue (TAILORING_SPEC §5).
 */
export async function saveStatus(input: { jobId: string; from: Status; to: Status; actionId: string; reason?: string }): Promise<WriteResult> {
  const { jobId, from, to, actionId } = input ?? {}
  const reason = typeof input?.reason === "string" ? input.reason.trim().slice(0, 200) : ""
  if (!isJobId(jobId) || !isStatus(from) || !isStatus(to) || !isActionId(actionId) || from === to) return { ok: false, error: "the change wasn't valid" }
  let queued: "resume" | "drafts" | null = null
  const result = await write(() =>
    refusing(() =>
      inTransaction((conn) => {
        if (currentStatus(conn, jobId) !== from) throw new Refused("it was changed somewhere else; reload to see it")
        // A repost of a job you applied to or saved can only be skipped (SPEC: never apply twice).
        if (to !== "skipped" && lockedRepost(conn, jobId)) throw new Refused("it's a repost of a job you already acted on")
        const now = utcNow()
        conn.prepare("UPDATE jobs SET status = ?, status_changed_at = ? WHERE id = ?").run(to, now, Number(jobId))
        conn
          .prepare("INSERT INTO status_history (job_id, status, changed_at, note, action_id) VALUES (?, ?, ?, ?, ?)")
          .run(Number(jobId), to, now, to === "closed" ? reason || "Closed by you" : null, actionId)
        if (!awaitsAnswer(to)) conn.prepare("DELETE FROM posting_opens WHERE job_id = ?").run(Number(jobId))
        queued = queueFor(conn, Number(jobId), to)
        bumpWriteCounter(conn)
      }),
    ),
  )
  if (result.ok && queued) startQueue(queued)
  return result
}

/** In To apply: queued for a resume (if the switch is on and it can be tailored), or for the drafts that stopped when it left. Anywhere else: out of both lines. */
function queueFor(conn: DatabaseSync, jobId: number, status: Status): "resume" | "drafts" | null {
  if (status === "saved") {
    const drafts = rejoinLine(conn, jobId)
    return enqueue(conn, jobId) ? "resume" : drafts ? "drafts" : null
  }
  dequeue(conn, jobId)
  leaveLine(conn, jobId)
  return null
}

/** Starts the queue worker after the write has committed, so it sees the job. Never fails the write. */
function startQueue(what: "resume" | "drafts") {
  try {
    if (what === "resume") kickTailorQueue()
    else kickDrafts()
  } catch (e) {
    console.error("[actions] the tailor queue didn't start:", e)
  }
}

/**
 * Undo: removes the history rows those actions wrote (Kumal agreed, Dec 2026) and puts the job back
 * in the status its remaining history ends with. `expect` is what the page shows now and `restoreTo`
 * where Undo puts it; if the database disagrees, nothing changes. `opened` puts back an opened
 * posting the undone action had cleared.
 */
export async function undoActions(input: {
  jobId: string
  actionIds: string[]
  expect: Status
  restoreTo: Status
  opened?: { date: string; answer: "notYet" | null }
}): Promise<WriteResult> {
  const { jobId, actionIds, expect, restoreTo, opened } = input ?? {}
  if (
    !isJobId(jobId) ||
    !Array.isArray(actionIds) ||
    !actionIds.length ||
    actionIds.length > 100 ||
    !actionIds.every(isActionId) ||
    !isStatus(expect) ||
    !isStatus(restoreTo) ||
    (opened !== undefined && (!isDay(opened?.date) || (opened.answer !== null && opened.answer !== "notYet")))
  )
    return { ok: false, error: "the undo wasn't valid" }
  let queued: "resume" | "drafts" | null = null
  const result = await write(() =>
    refusing(() =>
      inTransaction((conn) => {
        const status0 = currentStatus(conn, jobId)
        const del = conn.prepare("DELETE FROM status_history WHERE job_id = ? AND action_id = ?")
        // Already where Undo puts it, with none of those actions saved (their writes failed): nothing to do.
        const saved = conn.prepare("SELECT COUNT(*) AS n FROM status_history WHERE job_id = ? AND action_id IN (SELECT value FROM json_each(?))")
        if (status0 === restoreTo && !(saved.get(Number(jobId), JSON.stringify(actionIds)) as { n: number }).n) return
        if (status0 !== expect) throw new Refused("it was changed somewhere else; reload to see it")
        let removed = 0
        for (const a of actionIds) removed += Number(del.run(Number(jobId), a).changes)
        if (!removed) throw new Refused("there was nothing to undo")
        const last = conn
          .prepare("SELECT status, changed_at FROM status_history WHERE job_id = ? ORDER BY changed_at DESC, id DESC LIMIT 1")
          .get(Number(jobId)) as { status: string; changed_at: string } | undefined
        const status = (last?.status ?? "new") as Status
        if (status !== restoreTo) throw new Refused("its history doesn't match; reload to see it")
        conn.prepare("UPDATE jobs SET status = ?, status_changed_at = ? WHERE id = ?").run(status, last?.changed_at ?? utcNow(), Number(jobId))
        if (opened && awaitsAnswer(status)) upsertOpened(conn, jobId, opened.date, opened.answer)
        // Undo of a save: out of the queue, unless it's being tailored already (that run finishes).
        // Back in To apply (Undo of a Skip there): queued again, like a save.
        queued = queueFor(conn, Number(jobId), status)
        bumpWriteCounter(conn)
      }),
    ),
  )
  if (result.ok && queued) startQueue(queued)
  return result
}

/**
 * A new repost of a job you applied to (now or before) or still have saved: the same rule as the
 * page's isLockedRepost, read from the database.
 */
function lockedRepost(conn: DatabaseSync, jobId: string): boolean {
  const row = conn
    .prepare(
      `SELECT t.status AS target,
              EXISTS (SELECT 1 FROM status_history h WHERE h.job_id = t.id AND h.status IN ('applied', 'interviewing', 'offer')) AS applied
       FROM jobs j JOIN jobs t ON t.id = j.repost_of WHERE j.id = ? AND j.status = 'new'`,
    )
    .get(Number(jobId)) as { target: string; applied: number } | undefined
  return !!row && row.target !== "new" && (!!row.applied || row.target === "saved")
}

function upsertOpened(conn: DatabaseSync, jobId: string, date: string, answer: "notYet" | null) {
  conn
    .prepare(
      "INSERT INTO posting_opens (job_id, opened_on, answer, updated_at) VALUES (?, ?, ?, ?) " +
        "ON CONFLICT(job_id) DO UPDATE SET opened_on = excluded.opened_on, answer = excluded.answer, updated_at = excluded.updated_at",
    )
    .run(Number(jobId), date, answer === "notYet" ? "not_yet" : null, utcNow())
}

/** "Open posting" was clicked: remember it (dated today) so "Did you apply?" can ask, even after a reload. */
export async function saveOpened(input: { jobId: string }): Promise<WriteResult> {
  const jobId = input?.jobId
  if (!isJobId(jobId)) return { ok: false, error: "the job wasn't valid" }
  return write(() =>
    refusing(() =>
      inTransaction((conn) => {
        if (!awaitsAnswer(currentStatus(conn, jobId))) throw new Refused("it's already past To apply")
        upsertOpened(conn, jobId, localDay(new Date()), null)
        bumpWriteCounter(conn)
      }),
    ),
  )
}

/** "Not yet" on "Did you apply?": the reminder chip stays until you apply or skip. */
export async function saveNotYet(input: { jobId: string }): Promise<WriteResult> {
  const jobId = input?.jobId
  if (!isJobId(jobId)) return { ok: false, error: "the job wasn't valid" }
  return write(() =>
    refusing(() =>
      inTransaction((conn) => {
        if (!awaitsAnswer(currentStatus(conn, jobId))) throw new Refused("it's already past To apply")
        const row = conn.prepare("SELECT opened_on FROM posting_opens WHERE job_id = ?").get(Number(jobId)) as { opened_on: string } | undefined
        upsertOpened(conn, jobId, row?.opened_on ?? localDay(new Date()), "notYet")
        bumpWriteCounter(conn)
      }),
    ),
  )
}

/** Tailoring the To apply list: the switch, how many a morning catch-up adds, or drafting answers after (Settings). */
export async function saveTailorBatch(input: { on?: boolean; count?: number; draft?: boolean }): Promise<WriteResult> {
  return write(() => storeTailorBatch(input))
}

/** The aging rule and score cutoff from Settings, kept sane the same way the page does. */
export async function saveSettings(input: { aging?: AgingRule; cutoff?: number }): Promise<WriteResult> {
  return write(() => storeLists(input))
}

const putSetting = (conn: DatabaseSync, key: string, value: unknown) =>
  conn
    .prepare("INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at")
    .run(key, JSON.stringify(value), utcNow())

/**
 * What to look for (most years a job can require, places, remote), read by every run. The page
 * re-filters and re-scores after this (startRescore), so the lists follow it without collecting.
 */
export async function saveFilters(input: { filters: Filters }): Promise<WriteResult> {
  return write(() => storeFilters(input?.filters))
}

/**
 * Turn one source on or off for the next run. One source at a time, so two tabs can't undo each
 * other's switches. The last source that's on can't be turned off.
 */
export async function saveSource(input: { source: SourceKey; on: boolean }): Promise<WriteResult> {
  const { source, on } = input ?? {}
  if (!isSourceKey(source) || typeof on !== "boolean") return { ok: false, error: "the change wasn't valid" }
  return write(() =>
    refusing(() =>
      inTransaction((conn) => {
        const row = conn.prepare("SELECT value FROM app_settings WHERE key = 'sources'").get() as { value: string } | undefined
        let stored: unknown = undefined
        try {
          stored = row ? JSON.parse(row.value) : undefined
        } catch {
          // unreadable: the defaults (every source on), as Python reads it
        }
        const next = { ...parseSources(stored), [source]: on }
        if (!SOURCE_KEYS.some((k) => next[k])) throw new Refused("keep at least one source on")
        putSetting(conn, "sources", next)
        bumpWriteCounter(conn)
      }),
    ),
  )
}

/**
 * Check a paused company again from the next run on. Python paused it because its site blocked several
 * runs in a row (job_tracker/db.py _count_block); the count starts over. Marked as left over, so the next
 * run reads it even if its site already blocked one today.
 */
export async function resumeCompany(input: { id: number }): Promise<WriteResult> {
  const id = input?.id
  if (!Number.isInteger(id) || id < 1) return { ok: false, error: "the change wasn't valid" }
  return write(() =>
    refusing(() =>
      inTransaction((conn) => {
        const done = conn.prepare("UPDATE companies SET paused_at = NULL, blocked_runs = 0, left_over_at = COALESCE(left_over_at, ?) WHERE id = ? AND paused_at IS NOT NULL").run(utcNow(), id)
        // Already back on (another tab): nothing to change, and nothing wrong.
        if (!done.changes && !conn.prepare("SELECT 1 FROM companies WHERE id = ?").get(id)) throw new Refused("this company isn't in the database")
        bumpWriteCounter(conn)
      }),
    ),
  )
}

/* ---------------- Refresh and the daily run ---------------- */

export type RefreshResult = { ok: true; state: RunState } | { ok: false; busy: true; state: RunState } | { ok: false; busy: false; error: string }

/** Start a run of run_feed.py in the background, unless one is already going (then says so). */
export async function startRefresh(): Promise<RefreshResult> {
  // Only from the dashboard on this computer (not a page whose name points at 127.0.0.1).
  if (!onThisComputer(await headers())) return { ok: false, busy: false, error: "not from this app" }
  try {
    return await startRun("collect")
  } catch (e) {
    console.error("[actions] refresh didn't start:", e)
    return { ok: false, busy: false, error: "the run didn't start" }
  }
}

/** Re-apply the filters and re-score without collecting (run_feed.py --score-only), after a filter change. */
export async function startRescore(): Promise<RefreshResult> {
  if (!onThisComputer(await headers())) return { ok: false, busy: false, error: "not from this app" }
  try {
    return await startRun("score-only")
  } catch (e) {
    console.error("[actions] re-score didn't start:", e)
    return { ok: false, busy: false, error: "the re-score didn't start" }
  }
}

export type DailyRunResult = { ok: true; schedule: Schedule; warning: string | null } | { ok: false; schedule: Schedule; error: string }

/** Turn the daily 7:00 run on or off (writes or removes the LaunchAgent, through run_feed.py). */
export async function setDailyRun(on: unknown): Promise<DailyRunResult> {
  // It writes or removes a LaunchAgent: only from the dashboard on this computer.
  if (!onThisComputer(await headers())) throw new Error("not from this app")
  if (typeof on !== "boolean") return { ok: false, schedule: readSchedule(), error: "that wasn't on or off" }
  const result = await setSchedule(on)
  if (!result.ok) console.error("[actions] daily run:", result.error)
  return result // not cached, and the page applies it itself: no need to expire anything
}

/* ---------------- Tailor (the job page) ---------------- */

/** Start `python -m tailor --job <id>` in the background, unless a tailor run is already going (then says so). */
export async function startTailoring(jobId: unknown): Promise<StartTailorResult> {
  // It starts a Claude run on your plan: only from the dashboard on this computer (not a page
  // whose name points at 127.0.0.1, which Next's own Origin check lets through).
  if (!onThisComputer(await headers())) return { ok: false, busy: false, error: "not from this app" }
  if (!isJobId(jobId)) return { ok: false, busy: false, error: "that isn't a job" }
  try {
    if (!jobExists(jobId)) return { ok: false, busy: false, error: "this job isn't in the database" }
    return await startTailor(jobId)
  } catch (e) {
    console.error("[actions] tailoring didn't start:", e)
    return { ok: false, busy: false, error: "tailoring didn't start" }
  }
}

/** The usage-limit pause is over: start the queue that waited for it (checked again on the server, started once). */
export async function restartTailoring(): Promise<void> {
  if (!onThisComputer(await headers())) return
  try {
    restartQueue()
  } catch (e) {
    console.error("[actions] the tailor queue didn't start again:", e)
  }
}

/** Settings' "Tailor my To apply list now": the morning catch-up, started by hand. */
export async function startTopMatches(): Promise<StartTailorResult> {
  if (!onThisComputer(await headers())) return { ok: false, busy: false, error: "not from this app" }
  try {
    return await startTailorBatch()
  } catch (e) {
    console.error("[actions] the batch didn't start:", e)
    return { ok: false, busy: false, error: "tailoring didn't start" }
  }
}

/* ---------------- Email watcher ---------------- */

const isEmailId = (v: unknown): v is string => typeof v === "string" && /^[1-9]\d{0,11}$/.test(v)

/** Settings' "Check email now": `python -m inbox --check` in the background, unless one is going. */
export async function startEmail(): Promise<StartEmailResult> {
  // Refused without the state: it names your Gmail account.
  if (!onThisComputer(await headers())) throw new Error("not from this app")
  try {
    return await startEmailCheck()
  } catch (e) {
    console.error("[actions] the email check didn't start:", e)
    return { ok: false, busy: false, state: readEmailState(), error: "the check didn't start" }
  }
}

/** Settings' "Check email every hour" switch. It writes or removes a LaunchAgent: only on this computer. */
export async function setEmailOn(on: unknown): Promise<EmailWatchResult> {
  if (!onThisComputer(await headers())) throw new Error("not from this app")
  if (typeof on !== "boolean") return { ok: false, state: readEmailState(), error: "that wasn't on or off" }
  const result = await setEmailWatch(on)
  if (!result.ok) console.error("[actions] email switch:", result.error)
  return result
}

/** One email's write, refused (with words for the toast) when the email or job has changed. */
function emailWrite(fn: (conn: DatabaseSync) => void): Promise<WriteResult> {
  return write(() => {
    try {
      inTransaction((conn) => {
        fn(conn)
        bumpWriteCounter(conn)
      })
      return { ok: true }
    } catch (e) {
      if (e instanceof EmailRefused) return { ok: false, error: e.message }
      throw e
    }
  })
}

export type PickResult = WriteResult & { outcome?: EmailOutcome }

/** "Pick the job" for an unmatched email: link it and apply its rules (it may mark the job Applied). */
export async function pickEmailJob(input: { emailId: string; jobId: string }): Promise<PickResult> {
  const { emailId, jobId } = input ?? {}
  if (!isEmailId(emailId) || !isJobId(jobId)) return { ok: false, error: "that wasn't valid" }
  let outcome: EmailOutcome | undefined
  const r = await emailWrite((conn) => {
    outcome = pickJob(conn, emailId, jobId)
  })
  return r.ok ? { ok: true, outcome } : r
}

export type PutAwayResult = WriteResult & { marked?: string[] }

/** "Not in my tracker" (unmatched), Dismiss (a suggestion) or "Got it" (the interview flag). `marked`: the interview emails it cleared the flag of. */
export async function putAwayEmail(input: { emailId: string; how: "not_tracked" | "dismiss" | "seen"; others?: string[] }): Promise<PutAwayResult> {
  const { emailId, how } = input ?? {}
  const others = Array.isArray(input?.others) ? input.others : []
  if (!isEmailId(emailId) || !["not_tracked", "dismiss", "seen"].includes(how) || others.length > 50 || !others.every(isEmailId)) return { ok: false, error: "that wasn't valid" }
  let marked: string[] = []
  const r = await emailWrite((conn) => {
    // Dismiss and Not in my tracker put away this email only (its own flag with it); only Got it
    // clears the flag for the whole thread and job.
    if (how === "not_tracked") notTracked(conn, emailId)
    else if (how === "dismiss") dismissSuggestion(conn, emailId)
    else marked = markSeen(conn, [emailId, ...others])
  })
  return r.ok ? { ok: true, marked } : r
}

export type UndoEmailResult = WriteResult & { status?: Status; jobId?: string }

/** Undo an Applied an email made (Home and the job page). */
export async function undoEmailApplied(input: { emailId: string }): Promise<UndoEmailResult> {
  const emailId = input?.emailId
  if (!isEmailId(emailId)) return { ok: false, error: "that wasn't valid" }
  let back: { jobId: string; status: string } | undefined
  const r = await emailWrite((conn) => {
    back = undoApplied(conn, emailId)
  })
  return r.ok && back ? { ok: true, jobId: back.jobId, status: back.status as Status } : r
}

/** Undo of Got it, Dismiss, Not in my tracker or a pick (lib/email.ts revertEmail works out what to put back). */
export async function revertEmailAction(input: { emailId: string; how: PutAway; others?: string[] }): Promise<WriteResult> {
  const { emailId, how } = input ?? {}
  const others = Array.isArray(input?.others) ? input.others : []
  if (!isEmailId(emailId) || !["seen", "dismiss", "not_tracked", "pick"].includes(how) || others.length > 50 || !others.every(isEmailId))
    return { ok: false, error: "the undo wasn't valid" }
  return emailWrite((conn) => revertEmail(conn, emailId, how, others))
}

/* ---------------- Networking (the job page's Reach out, Home's Follow-ups due) ---------------- */

const isRowId = (v: unknown): v is string => typeof v === "string" && /^\d{1,12}$/.test(v)
const cleanText = (v: unknown, max: number): string | null => {
  if (typeof v !== "string") return null
  const s = v.replace(/\s+/g, " ").trim()
  return s && s.length <= max ? s : null
}

async function outreachWrite<T>(fn: (conn: DatabaseSync) => T): Promise<WriteResult & { value?: T }> {
  let value: T | undefined
  const r = await write(() => {
    try {
      inTransaction((conn) => {
        value = fn(conn)
        bumpWriteCounter(conn)
      })
      return { ok: true }
    } catch (e) {
      if (e instanceof OutreachRefused) return { ok: false, error: e.message }
      throw e
    }
  })
  return r.ok ? { ok: true, value } : r
}

/** "Write drafts": `python -m outreach --job <id>` in the background (it uses your Claude plan, so only from this computer). */
export async function startDraftWriting(jobId: unknown): Promise<StartDraftsResult> {
  if (!onThisComputer(await headers())) return { ok: false, busy: false, error: "not from this app" }
  if (!isJobId(jobId)) return { ok: false, busy: false, error: "that isn't a job" }
  try {
    if (!jobExists(jobId)) return { ok: false, busy: false, error: "this job isn't in the database" }
    return await startDrafts(jobId)
  } catch (e) {
    console.error("[actions] drafts didn't start:", e)
    return { ok: false, busy: false, error: "it didn't start" }
  }
}

export type ContactWriteResult = WriteResult & { id?: string; undo?: string }

/** Add a person to a job by hand (or the one the post names, with fromPost). */
export async function addPerson(input: { jobId: string; name: string; role?: string; linkedin?: string; fromPost?: boolean; wrote?: { day: string; status: WroteStatus } }): Promise<ContactWriteResult> {
  const name = cleanText(input?.name, 120)
  const role = input?.role ? cleanText(input.role, 120) : null
  const rawLink = typeof input?.linkedin === "string" ? input.linkedin.trim() : ""
  const linkedinUrl = rawLink ? profileUrl(rawLink) : null
  if (!isJobId(input?.jobId) || !name) return { ok: false, error: "a name is needed (up to 120 characters)" }
  if (input.role && !role) return { ok: false, error: "the role is too long (up to 120 characters)" }
  if (rawLink && !linkedinUrl) return { ok: false, error: "that isn't a LinkedIn profile link (linkedin.com/in/…)" }
  const today = localDay(new Date())
  const wrote = input.wrote ? { day: input.wrote.day, status: input.wrote.status } : undefined
  if (wrote && (typeof wrote.day !== "string" || !wroteDayOk(wrote.day, today) || !isWroteStatus(wrote.status))) return { ok: false, error: "pick the day you wrote, today or earlier" }
  const r = await outreachWrite((conn) => {
    const id = addContact(conn, { jobId: input.jobId, name, role, linkedinUrl, fromPost: input.fromPost === true, wrote })
    return { id, undo: keepUndo(conn, id, null, today) }
  })
  return r.ok ? { ok: true, ...r.value } : r
}

/** A person's status, from their menu. `undo` is the token that puts them back. */
export async function setPersonStatus(input: { id: string; status: ContactStatus; version: string }): Promise<ContactWriteResult> {
  const { id, status, version } = input ?? {}
  if (!isRowId(id) || !isContactStatus(status) || typeof version !== "string") return { ok: false, error: "that wasn't valid" }
  const today = localDay(new Date())
  const r = await outreachWrite((conn) => {
    const before = snapshotOf(conn, id)
    setContactStatus(conn, id, status, version, today)
    return keepUndo(conn, before.id, before, today)
  })
  return r.ok ? { ok: true, undo: r.value } : r
}

export async function removePerson(input: { id: string }): Promise<ContactWriteResult> {
  const id = input?.id
  if (!isRowId(id)) return { ok: false, error: "that wasn't valid" }
  const today = localDay(new Date())
  const r = await outreachWrite((conn) => {
    const before = snapshotOf(conn, id)
    removeContact(conn, id)
    return keepUndo(conn, before.id, before, today)
  })
  return r.ok ? { ok: true, undo: r.value } : r
}

/** Undo for any change to a person, by the token the change returned (the server kept how they were). */
export async function restorePerson(input: { token: string }): Promise<WriteResult & { id?: string }> {
  const token = input?.token
  if (!isActionId(token)) return { ok: false, error: "the undo wasn't valid" }
  const r = await outreachWrite((conn) => restoreContact(conn, token, localDay(new Date())))
  if (r.ok) dropUndo(token)
  return r.ok ? { ok: true, id: r.value } : r
}

/** Edit a draft (empty puts the written text back). */
export async function editDraft(input: { jobId: string; kind: DraftKind; text: string; version: string }): Promise<WriteResult & { version?: string }> {
  const { jobId, kind, text, version } = input ?? {}
  if (!isJobId(jobId) || !isDraftKind(kind) || typeof version !== "string") return { ok: false, error: "that wasn't valid" }
  if (typeof text !== "string" || text.length > DRAFT_MAX) return { ok: false, error: `a draft can be up to ${DRAFT_MAX} characters` }
  const r = await outreachWrite((conn) => saveDraft(conn, jobId, kind, text, version))
  return r.ok ? { ok: true, version: r.value } : r
}

export async function markInterviewedAction(input: { jobId: string }): Promise<WriteResult & { id?: string }> {
  const jobId = input?.jobId
  if (!isJobId(jobId)) return { ok: false, error: "that isn't a job" }
  const r = await outreachWrite((conn) => markInterviewed(conn, jobId, localDay(new Date())))
  return r.ok ? { ok: true, id: r.value } : r
}

export async function undoInterviewedAction(input: { id: string; jobId: string }): Promise<WriteResult> {
  const { id, jobId } = input ?? {}
  if (!isRowId(id) || !isJobId(jobId)) return { ok: false, error: "the undo wasn't valid" }
  return outreachWrite((conn) => undoInterviewed(conn, id, jobId))
}

/** Home's Done / Skip on a follow-up. A nudge returns the person as they were, for Undo. */
export async function settleFollowupAction(input: { kind: FollowupKind; refId: string; how: "done" | "skipped" }): Promise<ContactWriteResult> {
  const { kind, refId, how } = input ?? {}
  if (!["nudge", "check_in", "thank_you"].includes(kind) || !isRowId(refId) || (how !== "done" && how !== "skipped")) return { ok: false, error: "that wasn't valid" }
  const today = localDay(new Date())
  const r = await outreachWrite((conn) => {
    if (kind !== "nudge") return void settleFollowup(conn, kind, refId, how)
    const before = snapshotOf(conn, refId)
    settleNudge(conn, refId, how)
    return keepUndo(conn, before.id, before, today)
  })
  return r.ok ? { ok: true, undo: r.value ?? undefined } : r
}

export async function undoFollowupAction(input: { kind: "check_in" | "thank_you"; refId: string }): Promise<WriteResult> {
  const { kind, refId } = input ?? {}
  if ((kind !== "check_in" && kind !== "thank_you") || !isRowId(refId)) return { ok: false, error: "the undo wasn't valid" }
  return outreachWrite((conn) => unsettleFollowup(conn, kind, refId))
}
