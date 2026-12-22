import "server-only"

/**
 * The email watcher, read from the database (inbox/ writes it), plus starting a check, the hourly
 * switch, and the dashboard's writes for an email (pick its job, dismiss, "Got it", undo an Applied).
 *
 * Python owns "one check at a time" (data/email.lock). A check row the database calls running is
 * live while its pid is a `python -m inbox` process; a check this server just started counts as
 * running before Python has written its row. Output goes to data/logs/last-email-check.log.
 * The hourly LaunchAgent (inbox/schedule.py) is on when its file exists.
 */
import { execFile, execFileSync, spawn } from "node:child_process"
import { closeSync, existsSync, mkdirSync, openSync } from "node:fs"
import path from "node:path"

import { db, dbPath, localDay, localTime, utcNow } from "./db"
import { decide, EMAIL_KINDS, type EmailCheckInfo, type EmailItem, type EmailKind, type EmailOutcome, type EmailState } from "./email-shared"
import { isAlive, projectDir, uvCommand } from "./run"
import { agentsDir } from "./schedule"
import { dequeue } from "./tailor-batch"
import type { DatabaseSync } from "node:sqlite"

export const EMAIL_LABEL = "local.job-tracker.email"
const INTERVAL_MS = 3600_000
/** Applied-by-email moves stay on Home this long, with their Undo. */
const APPLIED_DAYS = 7

export const emailPlist = () => path.join(agentsDir(), `${EMAIL_LABEL}.plist`)
export const emailLog = () => path.join(path.dirname(dbPath()), "logs", "last-email-check.log")
const tokenFile = () => path.join(path.dirname(dbPath()), "gmail-token.json")

type Spawned = { pid: number; at: string; exited: boolean }
const holder = globalThis as unknown as { __jobTrackerEmail?: Spawned }

/** A live pid that really is an email check (after a reboot, a stale pid may be something else). */
function isInbox(pid: unknown): boolean {
  if (!isAlive(pid)) return false
  try {
    return /-m inbox\b/.test(execFileSync("/bin/ps", ["-o", "command=", "-p", String(pid)], { encoding: "utf8", timeout: 2000 }))
  } catch (e) {
    return (e as { status?: number }).status !== 1
  }
}

const hasTable = () => !!db().prepare("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'email_checks'").get()

function setting(key: string): unknown {
  const row = db().prepare("SELECT value FROM app_settings WHERE key = ?").get(key) as { value: string } | undefined
  try {
    return row ? JSON.parse(row.value) : undefined
  } catch {
    return undefined
  }
}

type CheckRow = { id: number; trigger: string; state: string; pid: number | null; started_at: string; finished_at: string | null; found: number; failed_part: string | null; error: string | null }

function checkInfo(r: CheckRow): EmailCheckInfo {
  const counts = db()
    .prepare(
      `SELECT SUM(kind = 'interview') AS interviews, SUM(outcome = 'applied') AS applied, SUM(outcome = 'suggested') AS suggested, SUM(outcome = 'unmatched') AS unmatched
       FROM email_messages WHERE check_id = ? AND kind != 'other'`,
    )
    .get(r.id) as { interviews: number | null; applied: number | null; suggested: number | null; unmatched: number | null }
  return {
    id: r.id,
    trigger: r.trigger === "hourly" || r.trigger === "daily" ? r.trigger : "manual",
    state: r.state === "ok" || r.state === "failed" ? r.state : "running",
    startedAt: r.started_at,
    finishedAt: r.finished_at,
    finishedTime: r.finished_at ? localTime(r.finished_at) : null,
    finishedDay: r.finished_at ? localDay(r.finished_at) : null,
    found: r.found,
    failedPart: r.failed_part === "gmail" || r.failed_part === "claude" ? r.failed_part : r.failed_part ? "other" : null,
    error: r.error,
    interviews: counts.interviews ?? 0,
    applied: counts.applied ?? 0,
    suggested: counts.suggested ?? 0,
    unmatched: counts.unmatched ?? 0,
  }
}

/** The signed-in Gmail address (for "Connected as …" and the links), or null. */
export function readAccount(): string | null {
  const v = setting("gmail_account")
  return typeof v === "string" && v ? v : null
}

export function readEmailState(): EmailState {
  const on = existsSync(/*turbopackIgnore: true*/ emailPlist())
  const connected = existsSync(/*turbopackIgnore: true*/ tokenFile())
  const account = readAccount()
  if (!hasTable()) return { connected, account, on, running: false, last: null, lastOk: null, nextTime: null }
  const rows = db().prepare("SELECT id, trigger, state, pid, started_at, finished_at, found, failed_part, error FROM email_checks ORDER BY id DESC LIMIT 5").all() as CheckRow[]
  const live = rows.find((r) => r.state === "running" && isInbox(r.pid))
  const ended = rows.find((r) => r.state !== "running")
  const spawned = holder.__jobTrackerEmail
  const spawnedNewer = !!spawned && (!rows[0] || Date.parse(rows[0].started_at) < Date.parse(spawned.at))
  const spawnedLive = !!spawned && spawnedNewer && !spawned.exited && isAlive(spawned.pid)
  const running = !!live || spawnedLive
  const startedTime = live ? localTime(live.started_at) : spawnedLive ? localTime(spawned!.at) : null
  const last = ended ? checkInfo(ended) : null
  const ok = db().prepare("SELECT finished_at FROM email_checks WHERE state = 'ok' ORDER BY id DESC LIMIT 1").get() as { finished_at: string | null } | undefined
  const lastOk = ok?.finished_at ? { day: localDay(ok.finished_at), time: localTime(ok.finished_at) } : null
  // launchd's StartInterval counts from when the agent loaded, so "about an hour after the last check" is the honest guess.
  const base = last?.finishedAt ?? null
  const nextTime = on ? localTime(new Date(Math.max(Date.now(), base ? Date.parse(base) + INTERVAL_MS : Date.now() + INTERVAL_MS))) : null
  return { connected, account, on, running, startedTime, last, lastOk, nextTime }
}

type ItemRow = {
  id: number
  gmail_id: string
  thread_id: string | null
  received_at: string
  sender: string | null
  subject: string | null
  kind: string
  company: string | null
  role: string | null
  summary: string | null
  job_id: number | null
  outcome: string
  seen_at: string | null
  updated_at: string
}

const COLUMNS = "id, gmail_id, thread_id, received_at, sender, subject, kind, company, role, summary, job_id, outcome, seen_at, updated_at"

/** "Acme Recruiting <no-reply@acme.com>" → "no-reply@acme.com" (DESIGN.md shows the address); a bare name stays as it is. */
export function senderName(from: string | null): string {
  const f = (from ?? "").trim()
  const m = f.match(/<([^>]+)>\s*$/)
  return (m ? m[1] : f.replace(/[<>"]/g, "")).trim() || "Unknown sender"
}

export function gmailUrl(gmailId: string, account: string | null): string {
  return `https://mail.google.com/mail/${account ? `?authuser=${encodeURIComponent(account)}` : ""}#all/${encodeURIComponent(gmailId)}`
}

function itemOf(r: ItemRow, account: string | null): EmailItem | null {
  if (!(EMAIL_KINDS as readonly string[]).includes(r.kind)) return null
  return {
    id: String(r.id),
    kind: r.kind as EmailKind,
    sender: senderName(r.sender),
    subject: r.subject ?? "",
    summary: r.summary ?? "",
    company: r.company,
    role: r.role,
    receivedAt: r.received_at,
    receivedDay: localDay(r.received_at),
    receivedTime: localTime(r.received_at),
    gmailUrl: gmailUrl(r.gmail_id, account),
    jobId: r.job_id === null ? null : String(r.job_id),
    outcome: r.outcome as EmailOutcome,
    seen: r.seen_at !== null,
    thread: r.thread_id ?? r.gmail_id,
    version: r.updated_at,
  }
}

/**
 * What Home shows: unseen interview emails (the flag), suggestions still waiting, unmatched emails,
 * and emails that marked a job Applied in the last 7 days (with their Undo). Newest first.
 */
export function readHomeEmails(account: string | null = readAccount()): EmailItem[] {
  if (!hasTable()) return []
  const since = new Date(Date.now() - APPLIED_DAYS * 86_400_000).toISOString()
  const rows = db()
    .prepare(
      `SELECT ${COLUMNS} FROM email_messages
       WHERE kind != 'other' AND (
         (kind = 'interview' AND seen_at IS NULL AND outcome NOT IN ('not_tracked', 'dismissed'))
         OR outcome IN ('suggested', 'unmatched')
         OR (outcome = 'applied' AND updated_at >= ?))
       ORDER BY received_at DESC, id DESC LIMIT 200`,
    )
    .all(since) as ItemRow[]
  return rows.flatMap((r) => itemOf(r, account) ?? [])
}

/** A job's emails, newest first. */
export function readJobEmails(jobId: string, account: string | null = readAccount()): EmailItem[] {
  if (!hasTable()) return []
  const rows = db().prepare(`SELECT ${COLUMNS} FROM email_messages WHERE job_id = ? AND kind != 'other' ORDER BY received_at DESC, id DESC LIMIT 50`).all(Number(jobId)) as ItemRow[]
  return rows.flatMap((r) => itemOf(r, account) ?? [])
}

/* ---------------- Starting a check, the switch ---------------- */

export type StartEmailResult = { ok: true; state: EmailState } | { ok: false; busy: boolean; state: EmailState; error?: string }

let starting: Promise<StartEmailResult> | null = null

/** "Check email now": `python -m inbox --check` in the background, unless one is going. */
export function startEmailCheck(): Promise<StartEmailResult> {
  if (starting) return starting.then((r) => (r.ok ? { ok: false, busy: true, state: readEmailState() } : r))
  starting = spawnCheck().finally(() => {
    starting = null
  })
  return starting
}

async function spawnCheck(): Promise<StartEmailResult> {
  const before = readEmailState()
  if (before.running) return { ok: false, busy: true, state: before }
  if (!before.connected) return { ok: false, busy: false, state: before, error: "Gmail isn't connected yet" }
  const project = projectDir()
  let out: number
  try {
    mkdirSync(/*turbopackIgnore: true*/ path.dirname(emailLog()), { recursive: true })
    out = openSync(/*turbopackIgnore: true*/ emailLog(), "w")
  } catch (e) {
    return { ok: false, busy: false, state: before, error: `couldn't write ${path.relative(project, emailLog())}: ${(e as Error).message}` }
  }
  try {
    const child = spawn(/*turbopackIgnore: true*/ uvCommand(), ["run", "--project", project, "python", "-m", "inbox", "--check", "--trigger", "manual", "--db", dbPath()], {
      cwd: project,
      detached: true,
      stdio: ["ignore", out, out],
      env: process.env,
    })
    const started = await new Promise<{ ok: true } | { ok: false; error: string }>((resolve) => {
      child.once("spawn", () => resolve({ ok: true }))
      child.once("error", (e: NodeJS.ErrnoException) => resolve({ ok: false, error: e.code === "ENOENT" ? `couldn't find ${uvCommand()}` : e.message }))
    })
    if (!started.ok || child.pid === undefined) return { ok: false, busy: false, state: before, error: started.ok ? "the check didn't start" : started.error }
    const record: Spawned = { pid: child.pid, at: utcNow(), exited: false }
    holder.__jobTrackerEmail = record
    child.once("exit", () => {
      record.exited = true
    })
    child.unref()
    return { ok: true, state: readEmailState() }
  } finally {
    closeSync(out)
  }
}

export type EmailWatchResult = { ok: true; state: EmailState; warning: string | null } | { ok: false; state: EmailState; error: string }

/** The Settings switch: `python -m inbox --schedule on|off`. Waits for Python (a couple of seconds). */
export function setEmailWatch(on: boolean): Promise<EmailWatchResult> {
  const project = projectDir()
  return new Promise((resolve) => {
    execFile(
      /*turbopackIgnore: true*/ uvCommand(),
      ["run", "--project", project, "python", "-m", "inbox", "--schedule", on ? "on" : "off", "--db", dbPath()],
      { cwd: project, env: process.env, timeout: 60_000 },
      (err, _stdout, stderr) => {
        const state = readEmailState()
        const lines = String(stderr).split("\n").map((l) => l.trim()).filter(Boolean)
        if (err) {
          const reason = lines.find((l) => l.startsWith("inbox: error: "))?.slice("inbox: error: ".length)
          const missing = (err as NodeJS.ErrnoException).code === "ENOENT"
          resolve({ ok: false, state, error: missing ? `couldn't find ${uvCommand()}` : (reason ?? "the command failed") })
          return
        }
        resolve({ ok: true, state, warning: lines.find((l) => l.startsWith("warning: "))?.slice("warning: ".length) ?? null })
      },
    )
  })
}

/* ---------------- Writes for one email (inside the caller's transaction) ---------------- */

export class EmailRefused extends Error {}

type EmailRow = {
  id: number
  kind: string
  job_id: number | null
  outcome: string
  action_id: string | null
  received_at: string
  thread_id: string | null
  gmail_id: string
  matched_by: string | null
  opened: string | null
}

function emailRow(conn: DatabaseSync, emailId: string): EmailRow {
  const row = conn.prepare("SELECT id, kind, job_id, outcome, action_id, received_at, thread_id, gmail_id, matched_by, opened FROM email_messages WHERE id = ?").get(Number(emailId)) as EmailRow | undefined
  if (!row || row.kind === "other") throw new EmailRefused("that email isn't in the tracker any more")
  return row
}

/** The dashboard's rule (actions.ts lockedRepost), read from the database. */
function locked(conn: DatabaseSync, jobId: number): boolean {
  const row = conn
    .prepare(
      `SELECT t.status AS target,
              EXISTS (SELECT 1 FROM status_history h WHERE h.job_id = t.id AND h.status IN ('applied', 'interviewing', 'offer')) AS applied
       FROM jobs j JOIN jobs t ON t.id = j.repost_of WHERE j.id = ? AND j.status = 'new'`,
    )
    .get(jobId) as { target: string; applied: number } | undefined
  return !!row && row.target !== "new" && (!!row.applied || row.target === "saved")
}

/**
 * "Pick the job" for an unmatched email: link it, then do what the check would have done
 * (inbox/actions.py act). Returns the outcome it stored.
 */
export function pickJob(conn: DatabaseSync, emailId: string, jobId: string): EmailOutcome {
  const e = emailRow(conn, emailId)
  if (e.outcome !== "unmatched") throw new EmailRefused("it was matched somewhere else; reload to see it")
  // A duplicate copy stands for its canonical record, the one the job page shows.
  const picked = conn.prepare("SELECT coalesce(duplicate_of, id) AS id FROM jobs WHERE id = ?").get(Number(jobId)) as { id: number } | undefined
  if (!picked) throw new EmailRefused("that job isn't in the database")
  const job = conn.prepare("SELECT id, status FROM jobs WHERE id = ?").get(picked.id) as { id: number; status: string }
  const now = utcNow()
  let outcome: EmailOutcome = decide(e.kind as EmailKind, job.status as never, locked(conn, job.id))
  if (outcome === "suggested") {
    const waiting = conn.prepare("SELECT 1 FROM email_messages WHERE job_id = ? AND kind = ? AND outcome = 'suggested' AND id != ?").get(job.id, e.kind, e.id)
    if (waiting) outcome = "none"
  }
  let actionId: string | null = null
  let opened: string | null = null
  if (outcome === "applied") {
    actionId = crypto.randomUUID()
    const last = (conn.prepare("SELECT MAX(changed_at) AS t FROM status_history WHERE job_id = ?").get(job.id) as { t: string | null }).t
    const when = last && last > e.received_at ? last : e.received_at
    conn.prepare("UPDATE jobs SET status = 'applied', status_changed_at = ? WHERE id = ?").run(when, job.id)
    dequeue(conn, job.id) // out of To apply: out of the tailor queue too
    conn.prepare("INSERT INTO status_history (job_id, status, changed_at, note, action_id) VALUES (?, 'applied', ?, 'From an email', ?)").run(job.id, when, actionId)
    const o = conn.prepare("SELECT opened_on, answer FROM posting_opens WHERE job_id = ?").get(job.id) as { opened_on: string; answer: string | null } | undefined
    opened = o ? JSON.stringify({ opened_on: o.opened_on, answer: o.answer }) : null
    conn.prepare("DELETE FROM posting_opens WHERE job_id = ?").run(job.id)
  }
  conn
    .prepare("UPDATE email_messages SET job_id = ?, matched_by = 'you', outcome = ?, action_id = ?, opened = ?, updated_at = ? WHERE id = ?")
    .run(job.id, outcome, actionId, opened, now, e.id)
  return outcome
}

/** "Not in my tracker": an unmatched email is put away (and its interview flag with it). */
export function notTracked(conn: DatabaseSync, emailId: string) {
  const e = emailRow(conn, emailId)
  if (e.outcome !== "unmatched") throw new EmailRefused("it was matched somewhere else; reload to see it")
  const now = utcNow()
  conn.prepare("UPDATE email_messages SET outcome = 'not_tracked', seen_at = coalesce(seen_at, ?), updated_at = ? WHERE id = ?").run(now, now, e.id)
}

/** Dismiss a suggestion (the job stays where it is). Also clears the email's interview flag. */
export function dismissSuggestion(conn: DatabaseSync, emailId: string) {
  const e = emailRow(conn, emailId)
  if (e.outcome !== "suggested") throw new EmailRefused("there's no suggestion to dismiss")
  const now = utcNow()
  conn.prepare("UPDATE email_messages SET outcome = 'dismissed', seen_at = coalesce(seen_at, ?), updated_at = ? WHERE id = ?").run(now, now, e.id)
}

/** "Got it" on the interview flag: every unseen interview email in those threads (or for that job). Returns the ids it marked. */
export function markSeen(conn: DatabaseSync, emailIds: string[]): string[] {
  const now = utcNow()
  const find = conn.prepare(
    `SELECT id FROM email_messages
     WHERE kind = 'interview' AND seen_at IS NULL AND (id = ? OR coalesce(thread_id, gmail_id) = (SELECT coalesce(thread_id, gmail_id) FROM email_messages WHERE id = ?)
           OR (job_id IS NOT NULL AND job_id = (SELECT job_id FROM email_messages WHERE id = ?)))`,
  )
  const mark = conn.prepare("UPDATE email_messages SET seen_at = ?, updated_at = ? WHERE id = ?")
  const marked = new Set<string>()
  for (const id of emailIds)
    for (const r of find.all(Number(id), Number(id), Number(id)) as { id: number }[]) {
      mark.run(now, now, r.id)
      marked.add(String(r.id))
    }
  return [...marked]
}

/**
 * Undo an Applied an email made: removes that history row and puts the job back where its history
 * now ends (the dashboard's Undo rule). Refused if the job moved on since. Returns where it went.
 */
export function undoApplied(conn: DatabaseSync, emailId: string): { jobId: string; status: string } {
  const e = emailRow(conn, emailId)
  if (e.outcome !== "applied" || !e.action_id || e.job_id === null) throw new EmailRefused("there's nothing to undo")
  const job = conn.prepare("SELECT status FROM jobs WHERE id = ?").get(e.job_id) as { status: string } | undefined
  if (!job) throw new EmailRefused("that job isn't in the database")
  if (job.status !== "applied") throw new EmailRefused("the job has moved on since; change it on its page")
  const removed = Number(conn.prepare("DELETE FROM status_history WHERE job_id = ? AND action_id = ?").run(e.job_id, e.action_id).changes)
  if (!removed) throw new EmailRefused("there was nothing to undo")
  const last = conn.prepare("SELECT status, changed_at FROM status_history WHERE job_id = ? ORDER BY changed_at DESC, id DESC LIMIT 1").get(e.job_id) as
    | { status: string; changed_at: string }
    | undefined
  const status = last?.status ?? "new"
  conn.prepare("UPDATE jobs SET status = ?, status_changed_at = ? WHERE id = ?").run(status, last?.changed_at ?? utcNow(), e.job_id)
  // The "Did you apply?" record the Applied removed comes back with the job (like the dashboard's Undo).
  const opened = parseOpened(e.opened)
  if (opened && (status === "new" || status === "saved"))
    conn
      .prepare(
        "INSERT INTO posting_opens (job_id, opened_on, answer, updated_at) VALUES (?, ?, ?, ?) " +
          "ON CONFLICT(job_id) DO UPDATE SET opened_on = excluded.opened_on, answer = excluded.answer, updated_at = excluded.updated_at",
      )
      .run(e.job_id, opened.opened_on, opened.answer, utcNow())
  conn.prepare("UPDATE email_messages SET outcome = 'undone', action_id = NULL, opened = NULL, updated_at = ? WHERE id = ?").run(utcNow(), e.id)
  return { jobId: String(e.job_id), status }
}

function parseOpened(raw: string | null): { opened_on: string; answer: string | null } | null {
  try {
    const v = raw ? JSON.parse(raw) : null
    return v && typeof v.opened_on === "string" && /^\d{4}-\d{2}-\d{2}$/.test(v.opened_on) && (v.answer === null || v.answer === "not_yet") ? v : null
  } catch {
    return null
  }
}

export type PutAway = "seen" | "dismiss" | "not_tracked" | "pick"

/**
 * Undo of Got it, Dismiss, Not in my tracker or a pick, worked out here from what that action
 * wrote (never from what the browser says it was). Refused when the email has moved on since.
 * - seen: the interview flag comes back on this email and `others` (the ones Got it marked).
 * - dismiss / not_tracked: back to a waiting suggestion / an email to match.
 * - pick: an Applied it made is undone first, then the email is unmatched again.
 */
export function revertEmail(conn: DatabaseSync, emailId: string, how: PutAway, others: string[] = []) {
  const e = emailRow(conn, emailId)
  const now = utcNow()
  const update = (sql: string, ...args: (string | number | null)[]) => conn.prepare(`UPDATE email_messages SET ${sql}, updated_at = ? WHERE id = ?`).run(...args, now, e.id)
  const flagBack = e.kind === "interview" ? "seen_at = NULL" : "seen_at = seen_at"
  if (how === "seen") {
    const unsee = conn.prepare("UPDATE email_messages SET seen_at = NULL, updated_at = ? WHERE id = ? AND kind = 'interview' AND seen_at IS NOT NULL")
    for (const id of [emailId, ...others]) unsee.run(now, Number(id))
  } else if (how === "dismiss") {
    if (e.outcome !== "dismissed") throw new EmailRefused("it changed since; reload to see it")
    update(`outcome = 'suggested', ${flagBack}`)
  } else if (how === "not_tracked") {
    if (e.outcome !== "not_tracked") throw new EmailRefused("it changed since; reload to see it")
    update(`outcome = 'unmatched', ${flagBack}`)
  } else {
    if (e.matched_by !== "you" || !["applied", "suggested", "none"].includes(e.outcome)) throw new EmailRefused("it changed since; reload to see it")
    if (e.outcome === "applied") undoApplied(conn, emailId)
    update("outcome = 'unmatched', job_id = NULL, matched_by = NULL, action_id = NULL, opened = NULL")
  }
}
