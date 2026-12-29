import "server-only"

/**
 * Networking's server side (SPEC.md, Networking): a job's contacts, drafts and interviews, Home's
 * follow-ups, starting `python -m outreach --job <id>` in the background, and the writes.
 *
 * Python owns "one drafts run at a time" (data/outreach.lock) and records each run in
 * outreach_runs. A "running" row whose process is gone is a run that crashed. A run this server just
 * started counts as going before Python has written its row, and an exit before it could (another
 * run held the lock, exit 5) is read from the process, like Tailor.
 *
 * Nothing here sends a message or calls LinkedIn.
 */
import { execFileSync, spawn } from "node:child_process"
import { randomUUID } from "node:crypto"
import { closeSync, mkdirSync, openSync, readFileSync } from "node:fs"
import path from "node:path"
import type { DatabaseSync } from "node:sqlite"

import { db, dbPath, localDay, localTime, utcNow } from "./db"
import type { WroteStatus } from "./overview-shared"
import { safeUrl } from "./format"
import { isAlive, projectDir, uvCommand } from "./run"
import {
  addDays,
  CHECK_IN_AFTER_DAYS,
  DRAFT_KINDS,
  isContactStatus,
  isDraftKind,
  badPlaceholders,
  nudgeDue,
  REACH_OUT_STATUSES,
  recipientFor,
  shownStatus,
  type Contact,
  type ContactSnapshot,
  type ContactStatus,
  type Draft,
  type DraftFailure,
  type DraftKind,
  type DraftRun,
  type Followup,
  type FollowupKind,
  type NamedPerson,
  type Outreach,
  type StartDraftsResult,
} from "./outreach-shared"

export const outreachLog = () => path.join(path.dirname(dbPath()), "logs", "last-outreach.log")

/** Thrown inside a write to refuse it with words for the toast. */
export class OutreachRefused extends Error {}

const hasTables = () => !!db().prepare("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'contacts'").get()

/* ---------------- reading ---------------- */

export type ContactRow = { id: number; job_id: number; name: string; role: string | null; linkedin_url: string | null; status: string; asked_at: string | null; nudged_at: string | null; from_post: number; updated_at: string }

export function contactOf(r: ContactRow, today: string): Contact {
  const stored: ContactStatus = isContactStatus(r.status) ? r.status : "to_message"
  const nudgedOn = r.nudged_at ? localDay(r.nudged_at) : null
  return {
    id: String(r.id),
    jobId: String(r.job_id),
    name: r.name,
    role: r.role,
    linkedinUrl: r.linkedin_url?.startsWith("https://www.linkedin.com/in/") ? r.linkedin_url : null,
    stored,
    status: shownStatus(stored, nudgedOn, today),
    askedOn: r.asked_at ? localDay(r.asked_at) : null,
    nudgedOn,
    fromPost: r.from_post === 1,
    version: `${r.updated_at}|${r.status}|${r.asked_at ?? ""}|${r.nudged_at ?? ""}`,
  }
}

type RunRow = { id: number; job_id: number; state: string; pid: number | null; started_at: string; error: string | null; named_name: string | null; named_role: string | null }

type Spawned = { pid: number; at: string; jobId: string; exited: boolean; code: number | null; lastRunId: number }
const holder = globalThis as unknown as { __jobTrackerOutreach?: Spawned }

/** A live pid that is really an outreach run (after a reboot a stale pid may be something else). */
function isOutreach(pid: unknown): boolean {
  if (!isAlive(pid)) return false
  try {
    return /-m outreach\b/.test(execFileSync("/bin/ps", ["-o", "command=", "-p", String(pid)], { encoding: "utf8", timeout: 2000 }))
  } catch (e) {
    return (e as { status?: number }).status !== 1
  }
}

function failureOf(raw: string | null): DraftFailure {
  try {
    const e = JSON.parse(raw ?? "") as Record<string, unknown>
    const kind = e.kind === "fact_check" || e.kind === "claude" ? e.kind : "error"
    const failures = Array.isArray(e.failures)
      ? e.failures.flatMap((f) => {
          const x = f && typeof f === "object" ? (f as Record<string, unknown>) : null
          return x ? [{ claimId: String(x.claim_id ?? ""), text: String(x.text ?? ""), problem: String(x.problem ?? "") }] : []
        })
      : []
    return { kind, message: typeof e.message === "string" ? e.message : "", failures }
  } catch {
    return { kind: "error", message: "", failures: [] }
  }
}

function lastLogLine(): string {
  try {
    const lines = readFileSync(/*turbopackIgnore: true*/ outreachLog(), "utf8").split("\n").map((l) => l.trim()).filter(Boolean)
    return ([...lines].reverse().find((l) => l.startsWith("outreach:")) ?? lines.at(-1) ?? "").replace(/^outreach:\s*/, "")
  } catch {
    return ""
  }
}

const latestRunId = () => (db().prepare("SELECT max(id) AS id FROM outreach_runs").get() as { id: number | null }).id ?? 0

/** The latest drafts run for a job: going, or how it ended. */
function runOf(jobId: string): { run: DraftRun | null; named: NamedPerson | null } {
  const conn = db()
  const row = conn.prepare("SELECT * FROM outreach_runs WHERE job_id = ? ORDER BY id DESC LIMIT 1").get(Number(jobId)) as RunRow | undefined
  const done = conn.prepare("SELECT named_name, named_role FROM outreach_runs WHERE job_id = ? AND state = 'done' ORDER BY id DESC LIMIT 1").get(Number(jobId)) as Pick<RunRow, "named_name" | "named_role"> | undefined
  const named: NamedPerson | null =
    done?.named_name && (done.named_role === "recruiter" || done.named_role === "hiring_manager") ? { name: done.named_name, role: done.named_role } : null
  const spawned = holder.__jobTrackerOutreach
  // Started here, and Python hasn't written a newer row for any job yet.
  if (spawned && spawned.jobId === jobId && latestRunId() === spawned.lastRunId) {
    if (!spawned.exited && isAlive(spawned.pid)) return { named, run: { id: 0, running: true, startedAt: spawned.at, startedTime: localTime(spawned.at), failure: null } }
    if (spawned.exited && spawned.code !== 0) {
      const message = spawned.code === 5 ? "drafts are being written for another job; try again when that's done" : lastLogLine() || "it stopped before it started"
      return { named, run: { id: 0, running: false, startedAt: spawned.at, startedTime: localTime(spawned.at), failure: { kind: "error", message, failures: [] } } }
    }
  }
  if (!row) return { named, run: null }
  const base = { id: row.id, startedAt: row.started_at, startedTime: localTime(row.started_at) }
  if (row.state === "running") {
    if (isOutreach(row.pid)) return { named, run: { ...base, running: true, failure: null } }
    return { named, run: { ...base, running: false, failure: { kind: "crashed", message: "", failures: [] } } }
  }
  return { named, run: { ...base, running: false, failure: row.state === "failed" ? failureOf(row.error) : null } }
}

/** The job whose drafts are being written now, if any. */
function runningJob(): { jobId: string; title: string; company: string } | null {
  const conn = db()
  const rows = conn
    .prepare("SELECT r.job_id, r.pid, j.title, j.company FROM outreach_runs r JOIN jobs j ON j.id = r.job_id WHERE r.state = 'running' ORDER BY r.id DESC LIMIT 5")
    .all() as { job_id: number; pid: number | null; title: string; company: string }[]
  const live = rows.find((r) => isOutreach(r.pid))
  if (live) return { jobId: String(live.job_id), title: live.title, company: live.company }
  const s = holder.__jobTrackerOutreach
  if (s && !s.exited && isAlive(s.pid) && latestRunId() === s.lastRunId) {
    const j = conn.prepare("SELECT title, company FROM jobs WHERE id = ?").get(Number(s.jobId)) as { title: string; company: string } | undefined
    return j ? { jobId: s.jobId, ...j } : null
  }
  return null
}

/** The school on data/resume.md's Education ("### B.S. Computer Science, Arizona State University" → "Arizona State University"). */
export function readSchool(): string | null {
  let text = ""
  try {
    text = readFileSync(/*turbopackIgnore: true*/ path.join(path.dirname(dbPath()), "resume.md"), "utf8")
  } catch {
    return null
  }
  let inEducation = false
  for (const line of text.split("\n")) {
    if (line.startsWith("## ")) inEducation = /education/i.test(line)
    else if (inEducation && line.startsWith("### ")) {
      const school = line.slice(4).split(",").at(-1)?.trim()
      return school || null
    }
  }
  return null
}

/** Everything the job page's Reach out section shows. */
export function readOutreach(jobId: string, today = localDay(new Date())): Outreach {
  const empty: Outreach = { contacts: [], drafts: [], named: null, run: null, busyWith: null, school: readSchool(), interviews: [] }
  if (!hasTables()) return empty
  const conn = db()
  const id = Number(jobId)
  const contacts = (conn.prepare("SELECT * FROM contacts WHERE job_id = ? ORDER BY id").all(id) as ContactRow[]).map((r) => contactOf(r, today))
  type DraftRow = { kind: string; text: string; original: string; updated_at: string }
  const drafts = (conn.prepare("SELECT kind, text, original, updated_at FROM outreach_drafts WHERE job_id = ?").all(id) as DraftRow[])
    .filter((d): d is DraftRow & { kind: DraftKind } => isDraftKind(d.kind))
    .map((d): Draft => ({ kind: d.kind, text: d.text, edited: d.text !== d.original, version: d.updated_at }))
    .sort((a, b) => DRAFT_KINDS.indexOf(a.kind) - DRAFT_KINDS.indexOf(b.kind))
  const { run, named } = runOf(jobId)
  const busy = runningJob()
  const interviews = (conn.prepare("SELECT id, day FROM interviews WHERE job_id = ? ORDER BY day, id").all(id) as { id: number; day: string }[]).map((r) => ({ id: String(r.id), day: r.day }))
  return { ...empty, contacts, drafts, named, run, busyWith: busy && busy.jobId !== jobId ? busy : null, interviews }
}

/** Just the run, for the job page's poll while drafts are being written. */
export function readDraftRun(jobId: string): DraftRun | null {
  return hasTables() ? runOf(jobId).run : null
}

const IN_REACH = REACH_OUT_STATUSES.map((s) => `'${s}'`).join(", ")

type JobBits = { job_id: number; title: string; company: string; url: string | null; apply_url: string | null }

/** Home's Follow-ups due: nudges, recruiter check-ins and thank-you notes due today or earlier, oldest first. */
export function readFollowups(today = localDay(new Date())): Followup[] {
  if (!hasTables()) return []
  const conn = db()
  const draftOf = (jobId: number, kind: DraftKind) => (conn.prepare("SELECT text FROM outreach_drafts WHERE job_id = ? AND kind = ?").get(jobId, kind) as { text: string } | undefined)?.text ?? null
  const peopleOf = (jobId: number) => {
    const run = conn.prepare("SELECT named_name, named_role FROM outreach_runs WHERE job_id = ? AND state = 'done' ORDER BY id DESC LIMIT 1").get(jobId) as { named_name: string | null; named_role: string | null } | undefined
    const named: NamedPerson | null = run?.named_name && (run.named_role === "recruiter" || run.named_role === "hiring_manager") ? { name: run.named_name, role: run.named_role } : null
    const contacts = conn.prepare("SELECT name, role FROM contacts WHERE job_id = ? ORDER BY id").all(jobId) as { name: string; role: string | null }[]
    return { named, contacts }
  }
  const to = (jobId: number, kind: DraftKind) => {
    const { named, contacts } = peopleOf(jobId)
    return recipientFor(kind, null, named, contacts)
  }
  const url = (j: JobBits) => safeUrl(j.url) ?? safeUrl(j.apply_url)
  const out: Followup[] = []

  // Nudges: asked, not nudged, 4 days on.
  const asked = conn
    .prepare(
      `SELECT c.*, j.id AS job_id, j.title, j.company, j.url, j.apply_url FROM contacts c JOIN jobs j ON j.id = c.job_id
       WHERE c.status = 'asked' AND c.nudged_at IS NULL AND c.asked_at IS NOT NULL AND j.status IN (${IN_REACH})`,
    )
    .all() as (ContactRow & JobBits)[]
  for (const r of asked) {
    const c = contactOf(r, today)
    const due = nudgeDue(c)
    if (!due || due > today) continue
    out.push({ key: `nudge:${c.id}`, kind: "nudge", refId: c.id, jobId: String(r.job_id), title: r.title, company: r.company, person: c.name, dueOn: due, since: c.askedOn!, draft: draftOf(r.job_id, "nudge"), jobUrl: url(r) })
  }

  // Check-ins: in Applied for 7+ days, and no interview, offer or rejection email since.
  const applied = conn
    .prepare(
      `SELECT j.id AS job_id, j.title, j.company, j.url, j.apply_url,
              (SELECT max(h.changed_at) FROM status_history h WHERE h.job_id = j.id AND h.status = 'applied') AS applied_at
       FROM jobs j
       WHERE j.status = 'applied'
         -- Settled since it last moved to Applied (a later re-apply brings a new check-in).
         AND NOT EXISTS (SELECT 1 FROM followups f WHERE f.kind = 'check_in' AND f.ref_id = j.id
                         AND f.at >= (SELECT max(h.changed_at) FROM status_history h WHERE h.job_id = j.id AND h.status = 'applied'))`,
    )
    .all() as (JobBits & { applied_at: string | null })[]
  for (const r of applied) {
    if (!r.applied_at) continue
    const since = localDay(r.applied_at)
    const due = addDays(since, CHECK_IN_AFTER_DAYS)
    if (due > today) continue
    const heard = conn.prepare("SELECT 1 FROM email_messages WHERE job_id = ? AND kind IN ('interview', 'offer', 'rejection') AND received_at >= ? LIMIT 1").get(r.job_id, r.applied_at)
    if (heard) continue
    out.push({ key: `check_in:${r.job_id}`, kind: "check_in", refId: String(r.job_id), jobId: String(r.job_id), title: r.title, company: r.company, person: to(r.job_id, "check_in"), dueOn: due, since, draft: draftOf(r.job_id, "check_in"), jobUrl: url(r) })
  }

  // Thank-yous: an interview you marked, not dealt with yet, while the job is still in Interviewing or Offer.
  const interviews = conn
    .prepare(
      `SELECT i.id, i.day, j.id AS job_id, j.title, j.company, j.url, j.apply_url FROM interviews i JOIN jobs j ON j.id = i.job_id
       WHERE j.status IN ('interviewing', 'offer') AND i.day <= ?
         AND NOT EXISTS (SELECT 1 FROM followups f WHERE f.kind = 'thank_you' AND f.ref_id = i.id)`,
    )
    .all(today) as (JobBits & { id: number; day: string })[]
  for (const r of interviews) {
    out.push({ key: `thank_you:${r.id}`, kind: "thank_you", refId: String(r.id), jobId: String(r.job_id), title: r.title, company: r.company, person: to(r.job_id, "thank_you"), dueOn: r.day, since: r.day, draft: draftOf(r.job_id, "thank_you"), jobUrl: url(r) })
  }

  // Thank-yous first (they lose their point by tomorrow), then nudges, then check-ins; oldest due first within each.
  const order: Record<FollowupKind, number> = { thank_you: 0, nudge: 1, check_in: 2 }
  return out.sort((a, b) => order[a.kind] - order[b.kind] || a.dueOn.localeCompare(b.dueOn) || a.key.localeCompare(b.key))
}

/* ---------------- starting a drafts run ---------------- */

let starting: Promise<StartDraftsResult> | null = null

/** "Write drafts": `python -m outreach --job <id>` in the background, unless one is going. */
export function startDrafts(jobId: string): Promise<StartDraftsResult> {
  if (starting) return starting.then(() => ({ ok: false, busy: true, error: "drafts are already being written" }))
  starting = spawnDrafts(jobId).finally(() => {
    starting = null
  })
  return starting
}

async function spawnDrafts(jobId: string): Promise<StartDraftsResult> {
  const busy = runningJob()
  if (busy) return { ok: false, busy: true, error: busy.jobId === jobId ? "they're already being written" : `writing drafts for ${busy.title} at ${busy.company}; one at a time` }
  const project = projectDir()
  const log = outreachLog()
  let out: number
  try {
    mkdirSync(/*turbopackIgnore: true*/ path.dirname(log), { recursive: true })
    out = openSync(/*turbopackIgnore: true*/ log, "w")
  } catch (e) {
    return { ok: false, busy: false, error: `couldn't write ${path.relative(project, log)}: ${(e as Error).message}` }
  }
  try {
    const lastRunId = latestRunId()
    const child = spawn(/*turbopackIgnore: true*/ uvCommand(), ["run", "--project", project, "python", "-m", "outreach", "--job", jobId, "--db", dbPath()], {
      cwd: project,
      detached: true,
      stdio: ["ignore", out, out],
      env: process.env,
    })
    const started = await new Promise<{ ok: true } | { ok: false; error: string }>((resolve) => {
      child.once("spawn", () => resolve({ ok: true }))
      child.once("error", (e: NodeJS.ErrnoException) => resolve({ ok: false, error: e.code === "ENOENT" ? `couldn't find ${uvCommand()} (set JOB_TRACKER_UV to its full path)` : e.message }))
    })
    if (!started.ok || child.pid === undefined) return { ok: false, busy: false, error: started.ok ? "it didn't start" : started.error }
    const record: Spawned = { pid: child.pid, at: utcNow(), jobId, exited: false, code: null, lastRunId }
    holder.__jobTrackerOutreach = record
    child.once("exit", (code) => {
      record.exited = true
      record.code = code
    })
    child.unref()
    return { ok: true }
  } finally {
    closeSync(out)
  }
}

/* ---------------- writes (each runs inside one transaction: lib/actions.ts) ---------------- */

function jobStatusOf(conn: DatabaseSync, jobId: string): string {
  const row = conn.prepare("SELECT status FROM jobs WHERE id = ?").get(Number(jobId)) as { status: string } | undefined
  if (!row) throw new OutreachRefused("this job isn't in the database")
  return row.status
}

function contactRow(conn: DatabaseSync, id: string): ContactRow {
  const row = conn.prepare("SELECT * FROM contacts WHERE id = ?").get(Number(id)) as ContactRow | undefined
  if (!row) throw new OutreachRefused("that person isn't on this job any more")
  return row
}

export function snapshotOf(conn: DatabaseSync, id: string): ContactSnapshot {
  const r = contactRow(conn, id) as ContactRow & { created_at: string }
  return { id: String(r.id), jobId: String(r.job_id), name: r.name, role: r.role, linkedinUrl: r.linkedin_url, status: isContactStatus(r.status) ? r.status : "to_message", askedAt: r.asked_at, nudgedAt: r.nudged_at, fromPost: r.from_post === 1, createdAt: r.created_at }
}

/** A moment on `day` (local) for something whose hour you didn't say: now for today, else about midday in Phoenix. */
export function momentOn(day: string, now = new Date()): string {
  if (localDay(now) === day) return utcNow(now)
  const midday = `${day}T19:00:00+00:00`
  return localDay(midday) === day ? midday : `${day}T12:00:00+00:00`
}

/** `wrote`: you already wrote to them, on that day, and how it stands (the caller checks the day). */
export function addContact(conn: DatabaseSync, input: { jobId: string; name: string; role: string | null; linkedinUrl: string | null; fromPost: boolean; wrote?: { day: string; status: WroteStatus } }): string {
  jobStatusOf(conn, input.jobId)
  const n = (conn.prepare("SELECT COUNT(*) AS n FROM contacts WHERE job_id = ?").get(Number(input.jobId)) as { n: number }).n
  if (n >= 50) throw new OutreachRefused("this job already has 50 people")
  if (input.fromPost && conn.prepare("SELECT 1 FROM contacts WHERE job_id = ? AND from_post = 1").get(Number(input.jobId))) throw new OutreachRefused("they're already in your people")
  const now = utcNow()
  const r = conn
    .prepare("INSERT INTO contacts (job_id, name, role, linkedin_url, status, asked_at, from_post, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)")
    .run(Number(input.jobId), input.name, input.role, input.linkedinUrl, input.wrote?.status ?? "to_message", input.wrote ? momentOn(input.wrote.day) : null, input.fromPost ? 1 : 0, now, now)
  return String(r.lastInsertRowid)
}

/**
 * A contact's status, chosen in its menu. Asked starts the 4-day clock (kept if they were already
 * Asked); Asked after anything else starts a fresh clock and nudge; To message clears both. `version`
 * refuses a change made from a page that was out of date.
 */
export function setContactStatus(conn: DatabaseSync, id: string, status: ContactStatus, version: string, today: string) {
  const row = contactRow(conn, id)
  const shown = contactOf(row, today)
  if (shown.version !== version) throw new OutreachRefused("it changed in another tab; reload to see it")
  const now = utcNow()
  // Asked again after anything but Asked (a reply, a referral, No reply shown after the nudge) is a fresh ask: a new clock and a new nudge.
  const fresh = status === "asked" && shown.status !== "asked"
  const askedAt = fresh ? now : status === "to_message" ? null : row.asked_at
  const nudgedAt = fresh || status === "to_message" ? null : row.nudged_at
  conn.prepare("UPDATE contacts SET status = ?, asked_at = ?, nudged_at = ?, updated_at = ? WHERE id = ?").run(status, askedAt, nudgedAt, now, Number(id))
}

/** Home's nudge row: Done (you sent the one nudge) or Skip (stop: No reply). */
export function settleNudge(conn: DatabaseSync, id: string, how: "done" | "skipped") {
  const row = contactRow(conn, id)
  if (row.status !== "asked" || row.nudged_at) throw new OutreachRefused("that nudge isn't due any more")
  const now = utcNow()
  if (how === "done") conn.prepare("UPDATE contacts SET nudged_at = ?, updated_at = ? WHERE id = ?").run(now, now, Number(id))
  else conn.prepare("UPDATE contacts SET status = 'no_reply', updated_at = ? WHERE id = ?").run(now, Number(id))
}

export function removeContact(conn: DatabaseSync, id: string) {
  contactRow(conn, id)
  conn.prepare("DELETE FROM contacts WHERE id = ?").run(Number(id))
}

/**
 * Undo for a change to a person: the server keeps how they were, under a one-time token the toast
 * holds, so the browser never says what to write. Refused when the person has changed since (another
 * tab, a later action), or after 30 minutes. Kept on globalThis so dev reloads keep it; a restart
 * of the dashboard forgets them, and that Undo says it can't be undone any more.
 */
/** `before` null: the change added them, so Undo takes them out (only if they're unchanged since). */
type UndoEntry = { id: string; jobId: string; before: ContactSnapshot | null; after: string | null; at: number }
const undoHolder = globalThis as unknown as { __jobTrackerOutreachUndo?: Map<string, UndoEntry> }
const undos = () => (undoHolder.__jobTrackerOutreachUndo ??= new Map())
const UNDO_MS = 30 * 60_000

/** The token for undoing a change just made to person `id` (call after the write, in the same transaction). `before` null for an add. */
export function keepUndo(conn: DatabaseSync, id: string, before: ContactSnapshot | null, today: string): string {
  const now = Date.now()
  for (const [k, v] of undos()) if (now - v.at > UNDO_MS) undos().delete(k)
  const row = conn.prepare("SELECT * FROM contacts WHERE id = ?").get(Number(id)) as ContactRow | undefined
  const token = randomUUID()
  undos().set(token, { id, jobId: before?.jobId ?? String(row?.job_id ?? ""), before, after: row ? contactOf(row, today).version : null, at: now })
  return token
}

/** Forget a token once its Undo is saved (not before: a failed commit leaves it usable). */
export function dropUndo(token: string) {
  undos().delete(token)
}

export function restoreContact(conn: DatabaseSync, token: string, today: string): string {
  const entry = undos().get(token)
  if (!entry || Date.now() - entry.at > UNDO_MS) throw new OutreachRefused("it can't be undone any more")
  const row = conn.prepare("SELECT * FROM contacts WHERE id = ?").get(Number(entry.id)) as ContactRow | undefined
  if (entry.after === null ? !!row : !row || String(row.job_id) !== entry.jobId || contactOf(row, today).version !== entry.after)
    throw new OutreachRefused("they've changed since; nothing was undone")
  const s = entry.before
  if (!s) {
    conn.prepare("DELETE FROM contacts WHERE id = ?").run(Number(entry.id))
    return entry.id
  }
  jobStatusOf(conn, s.jobId)
  if (!row) {
    // Coming back must keep addContact's rules: 50 a job, one from the post.
    const n = (conn.prepare("SELECT COUNT(*) AS n FROM contacts WHERE job_id = ?").get(Number(s.jobId)) as { n: number }).n
    if (n >= 50) throw new OutreachRefused("this job already has 50 people")
    if (s.fromPost && conn.prepare("SELECT 1 FROM contacts WHERE job_id = ? AND from_post = 1").get(Number(s.jobId))) throw new OutreachRefused("the person from the post is already back in your people")
  }
  const now = utcNow()
  if (row)
    conn
      .prepare("UPDATE contacts SET name = ?, role = ?, linkedin_url = ?, status = ?, asked_at = ?, nudged_at = ?, from_post = ?, updated_at = ? WHERE id = ?")
      .run(s.name, s.role, s.linkedinUrl, s.status, s.askedAt, s.nudgedAt, s.fromPost ? 1 : 0, now, Number(s.id))
  else
    conn
      .prepare("INSERT INTO contacts (id, job_id, name, role, linkedin_url, status, asked_at, nudged_at, from_post, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")
      .run(Number(s.id), Number(s.jobId), s.name, s.role, s.linkedinUrl, s.status, s.askedAt, s.nudgedAt, s.fromPost ? 1 : 0, s.createdAt, now)
  return s.id
}

/** Edit a draft. An empty edit puts back the text as written. */
export function saveDraft(conn: DatabaseSync, jobId: string, kind: DraftKind, text: string, version: string): string {
  const row = conn.prepare("SELECT original, updated_at FROM outreach_drafts WHERE job_id = ? AND kind = ?").get(Number(jobId), kind) as { original: string; updated_at: string } | undefined
  if (!row) throw new OutreachRefused("there's no draft to edit; write drafts first")
  if (row.updated_at !== version) throw new OutreachRefused("it changed in another tab or was written again; reload to see it")
  const wrong = badPlaceholders(text, kind)
  if (wrong) throw new OutreachRefused(wrong.replace(/\.$/, ""))
  // Never the same stamp twice in a row, so the version always moves on.
  let now = utcNow()
  for (let t = Date.parse(row.updated_at); now <= row.updated_at && !Number.isNaN(t); t += 1000) now = utcNow(new Date(t + 1000))
  conn.prepare("UPDATE outreach_drafts SET text = ?, updated_at = ? WHERE job_id = ? AND kind = ?").run(text.trim() || row.original, now, Number(jobId), kind)
  return now
}

/** "Mark interviewed": a thank-you note is due today. Returns the interview's id (for Undo). */
export function markInterviewed(conn: DatabaseSync, jobId: string, today: string): string {
  if (jobStatusOf(conn, jobId) !== "interviewing") throw new OutreachRefused("only a job in Interviewing can be marked interviewed")
  if (conn.prepare("SELECT 1 FROM interviews WHERE job_id = ? AND day = ?").get(Number(jobId), today)) throw new OutreachRefused("it's already marked for today")
  const r = conn.prepare("INSERT INTO interviews (job_id, day, created_at) VALUES (?, ?, ?)").run(Number(jobId), today, utcNow())
  return String(r.lastInsertRowid)
}

/** Undo of Mark interviewed: only that job's interview (an id freed by an Undo can be used again by another job). */
export function undoInterviewed(conn: DatabaseSync, id: string, jobId: string) {
  if (!conn.prepare("SELECT 1 FROM interviews WHERE id = ? AND job_id = ?").get(Number(id), Number(jobId))) throw new OutreachRefused("it's already undone")
  conn.prepare("DELETE FROM followups WHERE kind = 'thank_you' AND ref_id = ?").run(Number(id))
  conn.prepare("DELETE FROM interviews WHERE id = ?").run(Number(id))
}

/** Home's check-in and thank-you rows: Done or Skip. */
export function settleFollowup(conn: DatabaseSync, kind: "check_in" | "thank_you", refId: string, how: "done" | "skipped") {
  const jobId =
    kind === "check_in"
      ? (conn.prepare("SELECT id FROM jobs WHERE id = ?").get(Number(refId)) as { id: number } | undefined)?.id
      : (conn.prepare("SELECT job_id FROM interviews WHERE id = ?").get(Number(refId)) as { job_id: number } | undefined)?.job_id
  if (!jobId) throw new OutreachRefused("that follow-up isn't there any more")
  conn.prepare("INSERT INTO followups (kind, ref_id, job_id, how, at) VALUES (?, ?, ?, ?, ?) ON CONFLICT(kind, ref_id) DO UPDATE SET how = excluded.how, at = excluded.at").run(kind, Number(refId), jobId, how, utcNow())
}

export function unsettleFollowup(conn: DatabaseSync, kind: "check_in" | "thank_you", refId: string) {
  conn.prepare("DELETE FROM followups WHERE kind = ? AND ref_id = ?").run(kind, Number(refId))
}
