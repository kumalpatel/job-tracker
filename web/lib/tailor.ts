import "server-only"

/**
 * The job page's Tailor button: starting `python -m tailor --job <id>` in the background, reading
 * where it is, and reading a job's tailored resume folder.
 *
 * Python owns "one tailor run at a time": the run holds data/tailor.lock and keeps
 * data/tailor-progress.json up to date (tailor/progress.py), the same way Refresh works with
 * run_feed.py. A "running" file whose process is gone is a run that crashed. A run this server just
 * started counts as going before Python has written its file, and an exit that happened before it
 * could (bad arguments, exit 2; another run holding the lock, exit 5) is read from the process.
 *
 * Output goes to data/logs/last-tailor.log (overwritten each time). The run is detached, so it
 * carries on if the dev server restarts or you leave the page.
 */
import { execFileSync, spawn } from "node:child_process"
import { closeSync, existsSync, mkdirSync, openSync, readFileSync, realpathSync } from "node:fs"
import path from "node:path"

import { db, dbPath, localDay, localTime, utcNow } from "./db"
import { kickDrafts, waitingDrafts } from "./drafting-queue"
import { draftingJob } from "./drafting-run"
import { isAlive, projectDir, uvCommand } from "./run"
import { putBackRestart, readBatch, readBatchSettings, readPause, readQueuedCount, readUntailoredCount, takeRestart } from "./tailor-batch"
import { folderPath, readQuestions, resumeOutcome } from "./tailor-files"
import { needsAnswers, MISSING_ORDER, type BatchProgress, type MissingStatus, type PreviousRun, type Tailored, type TailoredResume, type TailorFailure, type TailorPlan, type TailorRunState, type ToApplyResume } from "./tailor-shared"

const SENT_STATUSES = ["applied", "interviewing", "offer"]

export const tailorProgressFile = () => path.join(path.dirname(dbPath()), "tailor-progress.json")
export const tailorLog = () => path.join(path.dirname(dbPath()), "logs", "last-tailor.log")
/** "Tailor my To apply list now"'s output (the 7:00 run's goes to daily.log). */
export const batchLog = () => path.join(path.dirname(dbPath()), "logs", "last-tailor-batch.log")
/** The queue worker a save starts. Appended to, not overwritten: a start that finds a worker going exits at once and mustn't wipe its log. */
export const queueLog = () => path.join(path.dirname(dbPath()), "logs", "tailor-queue.log")

type Spawned = { pid: number; at: string; jobId: string | null; batch: boolean; exited: boolean; code: number | null; /** The progress file as it was at the spawn. */ fileStamp: string }
const holder = globalThis as unknown as { __jobTrackerTailor?: Spawned }

/** What a catch-up will take on: every queued job plus up to "How many" more (tailor/batch.py catch_up). */
function catchUpSize(): number {
  const untailored = readUntailoredCount()
  const queued = readQueuedCount()
  return Math.min(untailored, queued + Math.min(readBatchSettings().count, Math.max(0, untailored - queued)))
}

/** A live pid that is really a tailor process (after a reboot, a stale pid may be something else). */
export function isTailor(pid: unknown): boolean {
  if (!isAlive(pid)) return false
  try {
    const command = execFileSync("/bin/ps", ["-o", "command=", "-p", String(pid)], { encoding: "utf8", timeout: 2000 })
    return /-m tailor\b/.test(command)
  } catch (e) {
    return (e as { status?: number }).status !== 1
  }
}

const str = (v: unknown) => (typeof v === "string" && v ? v : null)
const int = (v: unknown) => (typeof v === "number" && Number.isInteger(v) ? v : null)
const strings = (v: unknown) => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [])
const timeOf = (iso: string | null) => (iso && !Number.isNaN(Date.parse(iso)) ? localTime(iso) : null)
const idOf = (v: unknown) => {
  const n = int(v)
  return n !== null && n > 0 ? String(n) : null
}

const stampOf = (p: Record<string, unknown> | null) => JSON.stringify([p?.started_at ?? null, p?.updated_at ?? null, p?.state ?? null])

function readJson(file: string): Record<string, unknown> | null {
  try {
    const v = JSON.parse(readFileSync(/*turbopackIgnore: true*/ file, "utf8"))
    return v && typeof v === "object" && !Array.isArray(v) ? v : null
  } catch {
    return null
  }
}

/** The log's last "tailor: …" line, for an error the progress file doesn't describe. */
function lastLogLine(file = tailorLog()): string {
  try {
    const lines = readFileSync(/*turbopackIgnore: true*/ file, "utf8").split("\n").map((l) => l.trim()).filter(Boolean)
    return [...lines].reverse().find((l) => l.startsWith("tailor:")) ?? lines.at(-1) ?? ""
  } catch {
    return ""
  }
}

function failureOf(raw: unknown, exitCode: number | null): TailorFailure | null {
  if (exitCode === 0) return null
  const e = raw && typeof raw === "object" ? (raw as Record<string, unknown>) : {}
  const kind = exitCode === null ? "crashed" : exitCode === 3 ? "fact_check" : exitCode === 4 ? "too_long" : exitCode === 5 ? "busy" : "error"
  const failures = Array.isArray(e.failures)
    ? e.failures.flatMap((f) => {
        const x = f && typeof f === "object" ? (f as Record<string, unknown>) : null
        return x ? [{ claimId: str(x.claim_id) ?? "", text: str(x.text) ?? "", problem: str(x.problem) ?? "" }] : []
      })
    : []
  let message = str(e.message) ?? ""
  if (kind === "error") {
    // The first line is the one that says what went wrong; the rest is in the log.
    message = message.split("\n")[0] || lastLogLine().replace(/^tailor:\s*(error:\s*)?/, "")
  }
  return { kind, message, failures, questions: strings(e.questions), dropped: strings(e.dropped) }
}

/** The progress file's "batch" field (tailor/progress.py), or null for a single job's run. */
function batchOf(raw: unknown): BatchProgress | null {
  const b = raw && typeof raw === "object" ? (raw as Record<string, unknown>) : null
  const id = int(b?.id)
  const total = int(b?.total)
  if (!b || id === null || total === null) return null
  return { id, index: Math.max(0, int(b.index) ?? 0), total: Math.max(0, total), trigger: b.trigger === "daily" || b.trigger === "save" ? b.trigger : "manual" }
}

/** The progress file's "previous": the single job's run a queue run took over from (tailor/progress.py). */
function previousOf(raw: unknown): PreviousRun | null {
  const p = raw && typeof raw === "object" ? (raw as Record<string, unknown>) : null
  if (!p) return null
  const exitCode = int(p.exit_code)
  return { jobId: idOf(p.job_id), company: str(p.company), title: str(p.title), startedAt: str(p.started_at), exitCode, failure: failureOf(p.error, exitCode) }
}

const resumesWait = () => readBatchSettings().on && readQueuedCount() > 0

/** Where tailoring stands: a run going (with its step), or how the last one ended, and the usage-limit pause. */
export function readTailorState(): TailorRunState {
  const state = readRun()
  const { pause, over } = readPause()
  if (pause) return { ...state, pause }
  // With the switch off nothing is tailored on its own, what a run started by hand left included.
  return over && !state.running && (resumesWait() || (readBatchSettings().draft && waitingDrafts() > 0)) ? { ...state, restart: true } : state
}

function readRun(): TailorRunState {
  const p = readJson(tailorProgressFile())
  const batch = batchOf(p?.batch)
  // A batch's "started_at" is its current job's; the batch's own start is in its field.
  const startedAt = batch ? (str((p?.batch as Record<string, unknown>).started_at) ?? str(p?.started_at)) : str(p?.started_at)
  const jobStartedAt = str(p?.started_at)
  // A live `python -m tailor` is running however long it has taken (it holds the lock, so it
  // would turn a new start away anyway); a dead or reused pid is a crash.
  if (p?.state === "running" && startedAt && isTailor(p.pid)) {
    const step = int(p.step) ?? 0
    return {
      running: true,
      jobId: idOf(p.job_id),
      company: str(p.company),
      title: str(p.title),
      step: Math.max(0, Math.min(6, step)),
      rewrite: int(p.rewrite),
      startedAt: startedAt!,
      startedTime: timeOf(jobStartedAt) ?? "",
      ...(batch ? { batch } : {}),
      ...(p.previous ? { previous: previousOf(p.previous) } : {}),
    }
  }
  const spawned = holder.__jobTrackerTailor
  const spawnedNewer = !!spawned && (!startedAt || Date.parse(startedAt) < Date.parse(spawned.at))
  if (spawned && spawnedNewer && !spawned.exited && isAlive(spawned.pid)) {
    return {
      running: true,
      jobId: spawned.jobId,
      company: null,
      title: null,
      step: 0,
      rewrite: null,
      startedAt: spawned.at,
      startedTime: timeOf(spawned.at) ?? "",
      ...(spawned.batch ? { batch: { id: 0, index: 0, total: catchUpSize(), trigger: "manual" as const } } : {}),
    }
  }
  // It ended before Python wrote its file (exit 2, or 5: another run held the lock). Only while
  // the file is as it was at the spawn: if another run has written it since (the one that held
  // the lock), that run's outcome is the news.
  if (spawned && spawnedNewer && spawned.exited && stampOf(p) === spawned.fileStamp) {
    const job = spawned.jobId ? jobName(spawned.jobId) : null
    return {
      running: false,
      last: {
        jobId: spawned.jobId,
        company: job?.company ?? null,
        title: job?.title ?? null,
        startedAt: spawned.at,
        finishedTime: null,
        exitCode: spawned.code,
        failure: spawned.code === 0 ? null : failureOf({ message: lastLogLine(spawned.batch ? batchLog() : tailorLog()) }, spawned.code),
        ...(spawned.batch ? { batch: null } : {}),
      },
    }
  }
  if (!p || !startedAt) return { running: false, last: null }
  const crashed = p.state === "running"
  const exitCode = crashed ? null : int(p.exit_code)
  return {
    running: false,
    last: {
      jobId: idOf(p.job_id),
      company: str(p.company),
      title: str(p.title),
      startedAt,
      finishedTime: crashed ? null : timeOf(str(p.finished_at)),
      exitCode,
      failure: batch ? null : failureOf(p.error, exitCode),
      ...(batch ? { batch: readBatch(batch.id, () => false) } : {}),
    },
    ...(p.previous ? { previous: previousOf(p.previous) } : {}),
  }
}

function jobName(id: string): { company: string; title: string } | null {
  try {
    return (db().prepare("SELECT company, title FROM jobs WHERE id = ?").get(Number(id)) as { company: string; title: string } | undefined) ?? null
  } catch {
    return null
  }
}

export type StartTailorResult = { ok: true; state: TailorRunState } | { ok: false; busy: true; state: TailorRunState } | { ok: false; busy: false; error: string }

let starting: Promise<StartTailorResult> | null = null

/** Start `python -m tailor --job <id>` in the background, unless a tailor run is already going. */
export function startTailor(jobId: string): Promise<StartTailorResult> {
  if (starting) return starting.then((r) => (r.ok ? { ok: false, busy: true, state: readTailorState() } : r))
  starting = spawnTailor(jobId).finally(() => {
    starting = null
  })
  return starting
}

/**
 * "Tailor my To apply list now": `python -m tailor --batch` in the background, which queues up to
 * Settings' count of To apply jobs with no resume and works the queue. Refused while a tailor run
 * is going (busy), or with the count at 0 and nothing queued.
 */
export function startTailorBatch(): Promise<StartTailorResult> {
  if (starting) return starting.then((r) => (r.ok ? { ok: false, busy: true, state: readTailorState() } : r))
  starting = (async (): Promise<StartTailorResult> => {
    if (readBatchSettings().count === 0 && readQueuedCount() === 0) return { ok: false, busy: false, error: "the number to tailor is 0" }
    return spawnTailor(null)
  })().finally(() => {
    starting = null
  })
  return starting
}

/**
 * A save queued its job: start `python -m tailor --queue` in the background, and don't wait for it.
 * Python keeps it to one worker (tailor-queue.lock): if one is going, or waiting for a job page's
 * run to finish, this start exits at once and that worker takes the job. Nothing starts while
 * Claude's usage limit is reached: the job waits in the queue. Never throws.
 */
export function kickTailorQueue(onFailed: () => void = () => {}): void {
  if (readPause().pause) return
  const project = projectDir()
  const log = queueLog()
  let out: number
  try {
    mkdirSync(/*turbopackIgnore: true*/ path.dirname(log), { recursive: true })
    out = openSync(/*turbopackIgnore: true*/ log, "a")
  } catch (e) {
    console.error("[tailor] couldn't open the queue log:", (e as Error).message)
    onFailed()
    return
  }
  try {
    const child = spawn(/*turbopackIgnore: true*/ uvCommand(), ["run", "--project", project, "python", "-m", "tailor", "--queue", "--db", dbPath()], {
      cwd: project,
      detached: true,
      stdio: ["ignore", out, out],
      env: process.env,
    })
    child.once("error", (e) => {
      console.error("[tailor] the queue worker didn't start:", e.message)
      onFailed()
    })
    child.unref()
  } catch (e) {
    console.error("[tailor] the queue worker didn't start:", (e as Error).message)
    onFailed()
  } finally {
    closeSync(out)
  }
}

/**
 * The usage-limit pause is over and jobs still wait, for a resume or for drafts: start again. Whichever tab asks
 * first takes the record of the pause with it, so the queue is started once however many are open.
 */
export function restartQueue(): void {
  if (!readTailorState().restart || !takeRestart()) return
  // The queue goes on to the drafts by itself.
  if (resumesWait()) kickTailorQueue(putBackRestart)
  else kickDrafts(putBackRestart)
}

async function spawnTailor(jobId: string | null): Promise<StartTailorResult> {
  const before = readTailorState()
  if (before.running) return { ok: false, busy: true, state: before }
  // Drafting answers holds the same lock. The queue waits its turn for it; so does one job's run, when the drafting is by itself.
  const drafting = jobId === null ? null : draftingJob()
  if (drafting && !drafting.auto) return { ok: false, busy: false, error: `answers for ${drafting.company} are being drafted; try again in a minute` }
  const fileStamp = stampOf(readJson(tailorProgressFile()))
  const project = projectDir()
  const batch = jobId === null
  const log = batch ? batchLog() : tailorLog()
  let out: number
  try {
    mkdirSync(/*turbopackIgnore: true*/ path.dirname(log), { recursive: true })
    out = openSync(/*turbopackIgnore: true*/ log, "w")
  } catch (e) {
    return { ok: false, busy: false, error: `couldn't write ${path.relative(project, log)}: ${(e as Error).message}` }
  }
  try {
    const child = spawn(/*turbopackIgnore: true*/ uvCommand(), ["run", "--project", project, "python", "-m", "tailor", ...(batch ? ["--batch", "--trigger", "manual"] : ["--job", jobId]), "--db", dbPath()], {
      cwd: project,
      detached: true,
      stdio: ["ignore", out, out],
      env: process.env,
    })
    const started = await new Promise<{ ok: true } | { ok: false; error: string }>((resolve) => {
      child.once("spawn", () => resolve({ ok: true }))
      child.once("error", (e: NodeJS.ErrnoException) =>
        resolve({ ok: false, error: e.code === "ENOENT" ? `couldn't find ${uvCommand()} (set JOB_TRACKER_UV to its full path)` : e.message }),
      )
    })
    if (!started.ok || child.pid === undefined) return { ok: false, busy: false, error: started.ok ? "tailoring didn't start" : started.error }
    const record: Spawned = { pid: child.pid, at: utcNow(), jobId, batch, exited: false, code: null, fileStamp }
    holder.__jobTrackerTailor = record
    child.once("exit", (code) => {
      record.exited = true
      record.code = code
    })
    child.unref()
    return { ok: true, state: readTailorState() }
  } finally {
    closeSync(out)
  }
}

/* ---------------- a job's tailored resume ---------------- */

type Row = { id: number; folder: string; created_at: string; updated_at: string; sent_at: string | null }

/** When the job was first applied (or later); "" if it is but the history doesn't say; null if never. Mirrors output.applied_at. */
function appliedAt(jobId: number): string | null {
  const conn = db()
  const row = conn
    .prepare("SELECT MIN(changed_at) AS at FROM status_history WHERE job_id = ? AND status IN ('applied', 'interviewing', 'offer')")
    .get(jobId) as { at: string | null } | undefined
  if (row?.at) return row.at
  const s = conn.prepare("SELECT status FROM jobs WHERE id = ?").get(jobId) as { status: string } | undefined
  return s && SENT_STATUSES.includes(s.status) ? "" : null
}

const isMissingStatus = (v: unknown): v is MissingStatus => typeof v === "string" && (MISSING_ORDER as string[]).includes(v)

function readResume(row: Row, sent: boolean): TailoredResume {
  const dir = folderPath(row.folder)
  const present = !!dir && existsSync(/*turbopackIgnore: true*/ path.join(dir, "resume.pdf"))
  let keywords: TailoredResume["keywords"] = null
  let questions: TailoredResume["questions"] = []
  if (dir && present) {
    const km = readJson(path.join(dir, "keyword_match.json"))
    const score = (v: unknown) => {
      const s = (v as { score?: unknown } | null)?.score
      return typeof s === "number" ? Math.round(s) : null
    }
    const base = score(km?.base)
    const tailored = score(km?.tailored)
    if (km && base !== null && tailored !== null) {
      const missing = Array.isArray(km.still_missing)
        ? km.still_missing.flatMap((m) => {
            const x = m as { term?: unknown; status?: unknown } | null
            return x && typeof x.term === "string" && isMissingStatus(x.status) ? [{ term: x.term, status: x.status }] : []
          })
        : []
      keywords = { base, tailored, gained: strings(km.gained), missing }
    }
    questions = readQuestions(dir) ?? []
  }
  return {
    id: row.id,
    folder: path.basename(row.folder),
    madeOn: localDay(row.updated_at),
    madeTime: localTime(row.updated_at),
    present,
    sent,
    needsAnswers: needsAnswers(questions),
    keywords,
    questions,
  }
}

/**
 * Which folders are "what I sent" and what tailoring again would do, worked out the same way
 * tailor/output.py choose_folder does before it writes anything. Pure, so it's tested on its own.
 */
export function planFor(rows: Pick<Row, "created_at" | "sent_at">[], applied: string | null): { sent: boolean[]; plan: TailorPlan } {
  const anySent = rows.some((r) => r.sent_at !== null)
  const sent = rows.map((r) => r.sent_at !== null || (applied !== null && (applied ? r.created_at <= applied : !anySent)))
  const unsent = sent.some((s) => !s)
  if (applied === null) {
    // Not applied now, but a folder may still be sent (applied, tailored again, then the status undone).
    if (unsent) return { sent, plan: { kind: "replace" } }
    return { sent, plan: rows.length ? { kind: "new-copy", appliedOn: null } : { kind: "first" } }
  }
  if (unsent) return { sent, plan: { kind: "replace-copy" } }
  return { sent, plan: { kind: "new-copy", appliedOn: applied ? localDay(applied) : null } }
}

/** The job's newest tailored resume (and the one you sent, if a newer copy exists), and what tailoring again does. */
export function readTailored(jobId: string): Tailored {
  const id = Number(jobId)
  const all = db()
    .prepare("SELECT id, folder, created_at, updated_at, sent_at FROM applications WHERE job_id = ? ORDER BY updated_at DESC, id DESC")
    .all(id) as Row[]
  // Only folders directly inside applications/ (tailor replaces nothing else, and the app reads nothing else).
  const rows = all.filter((r) => folderPath(r.folder) !== null)
  const { sent, plan } = planFor(rows, appliedAt(id))
  if (rows.length === 0) return { latest: null, sent: null, plan }
  const latest = readResume(rows[0], sent[0])
  const sentIndex = latest.sent ? -1 : sent.indexOf(true)
  return { latest, sent: sentIndex >= 0 ? readResume(rows[sentIndex], true) : null, plan }
}

/** The resume.pdf of an applications row, or null if it isn't one this app may serve. */
export function resumePdfPath(applicationId: number): string | null {
  const row = db().prepare("SELECT folder FROM applications WHERE id = ?").get(applicationId) as { folder: string } | undefined
  if (!row) return null
  const dir = folderPath(row.folder)
  if (!dir) return null
  const pdf = path.join(dir, "resume.pdf")
  try {
    const real = realpathSync(/*turbopackIgnore: true*/ pdf)
    return path.dirname(real) === dir ? real : null
  } catch {
    return null
  }
}

/**
 * Each To apply job's resume, for its card (keyed by job id): its newest resume (Ready or Needs
 * answers, with the PDF to open), else waiting in the queue, else a run that couldn't tailor it.
 * Jobs with none of those are left out ("none").
 */
export function readToApplyResumes(): Record<string, ToApplyResume> {
  let rows: { id: number; app_id: number | null; folder: string | null; needs: number | null; queued: number; failed: number }[]
  try {
    rows = db()
      .prepare(
        `SELECT j.id,
                (SELECT a.id FROM applications a WHERE a.job_id = j.id ORDER BY a.updated_at DESC, a.id DESC LIMIT 1) AS app_id,
                (SELECT a.folder FROM applications a WHERE a.job_id = j.id ORDER BY a.updated_at DESC, a.id DESC LIMIT 1) AS folder,
                (SELECT a.needs_answers FROM applications a WHERE a.job_id = j.id ORDER BY a.updated_at DESC, a.id DESC LIMIT 1) AS needs,
                EXISTS (SELECT 1 FROM tailor_queue q WHERE q.job_id = j.id) AS queued,
                EXISTS (SELECT 1 FROM tailor_batch_jobs b WHERE b.job_id = j.id AND b.outcome = 'failed') AS failed
         FROM jobs j WHERE j.status = 'saved'`,
      )
      .all() as typeof rows
  } catch {
    return {} // a database from before the queue
  }
  const out: Record<string, ToApplyResume> = {}
  for (const r of rows) {
    if (r.app_id !== null) out[String(r.id)] = { status: resumeOutcome(r.folder ?? "", r.needs === 1), pdfId: resumePdfPath(r.app_id) ? r.app_id : null }
    else if (r.queued) out[String(r.id)] = { status: "waiting", pdfId: null }
    else if (r.failed) out[String(r.id)] = { status: "failed", pdfId: null }
  }
  return out
}
