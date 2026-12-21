// @vitest-environment node
/**
 * The email watcher's server side: reading what Home and a job page show, the check's state, and
 * the writes for one email (pick its job, Not in my tracker, Dismiss, Got it, undo an Applied).
 * The emails are made up; Python's schema makes the database.
 */
import { mkdtempSync, writeFileSync } from "node:fs"
import os from "node:os"
import path from "node:path"
import { DatabaseSync } from "node:sqlite"

import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"

import { buildFixtureDb, type FixtureDb } from "./fixtures/db"

vi.mock("next/cache", () => ({ cacheTag: () => {}, cacheLife: () => {}, updateTag: vi.fn() }))
vi.mock("next/server", () => ({ connection: async () => {} }))

let fx: FixtureDb
let email: typeof import("@/lib/email")
let shared: typeof import("@/lib/email-shared")
let dbm: typeof import("@/lib/db")
let raw: DatabaseSync

const NOW = new Date().toISOString().replace(/\.\d{3}Z$/, "+00:00")

beforeAll(async () => {
  fx = buildFixtureDb()
  process.env.JOB_TRACKER_DB = fx.file
  process.env.JOB_TRACKER_AGENTS_DIR = mkdtempSync(path.join(os.tmpdir(), "job-tracker-agents-"))
  email = await import("@/lib/email")
  shared = await import("@/lib/email-shared")
  dbm = await import("@/lib/db")
  raw = new DatabaseSync(fx.file)
}, 60_000)

afterAll(() => {
  raw?.close()
  dbm?.closeDb()
})

let n = 0
function addEmail(cols: Record<string, unknown>): string {
  n += 1
  const row = {
    gmail_id: `g${n}`, thread_id: `t${n}`, received_at: NOW, sender: "Acme Talent <talent@acme.example>", subject: "Your application",
    kind: "interview", company: "Acme", role: null, summary: "Book a call.", job_id: null, outcome: "unmatched", created_at: NOW, updated_at: NOW,
    ...cols,
  } // prettier-ignore
  const names = Object.keys(row)
  const r = raw.prepare(`INSERT INTO email_messages (${names.join(", ")}) VALUES (${names.map(() => "?").join(", ")})`).run(...(Object.values(row) as never[]))
  return String(r.lastInsertRowid)
}

const jobStatus = (id: string) => (raw.prepare("SELECT status FROM jobs WHERE id = ?").get(Number(id)) as { status: string }).status
const outcomeOf = (id: string) => (raw.prepare("SELECT outcome, seen_at, job_id FROM email_messages WHERE id = ?").get(Number(id)) as { outcome: string; seen_at: string | null; job_id: number | null })

function jobIn(status: string): string {
  const row = raw.prepare("SELECT id FROM jobs WHERE status = ? AND repost_of IS NULL ORDER BY id LIMIT 1").get(status) as { id: number } | undefined
  if (!row) throw new Error(`the fixture has no ${status} job`)
  return String(row.id)
}

beforeEach(() => {
  raw.exec("DELETE FROM email_messages; DELETE FROM email_checks;")
})

describe("rules", () => {
  it("decide matches inbox/actions.py", () => {
    expect(shared.decide("confirmation", "saved", false)).toBe("applied")
    expect(shared.decide("confirmation", "skipped", false)).toBe("suggested")
    expect(shared.decide("confirmation", "applied", false)).toBe("none")
    expect(shared.decide("interview", "applied", false)).toBe("suggested")
    expect(shared.decide("interview", "offer", false)).toBe("none")
    expect(shared.decide("rejection", "interviewing", false)).toBe("suggested")
    expect(shared.decide("rejection", "skipped", false)).toBe("none")
    expect(shared.decide("offer", "new", true)).toBe("none")
  })

  it("a suggestion follows the job's live status", () => {
    const item = { kind: "interview" as const, outcome: "suggested" as const, jobId: "1" }
    expect(shared.suggestionOf(item, "applied")).toBe("interviewing")
    expect(shared.suggestionOf(item, "interviewing")).toBeNull()
    expect(shared.suggestionOf({ ...item, outcome: "dismissed" }, "applied")).toBeNull()
  })

  it("words a check", () => {
    expect(shared.checkSummary({ found: 0, interviews: 0, applied: 0, suggested: 0, unmatched: 0 })).toBe("nothing new")
    expect(shared.checkSummary({ found: 3, interviews: 1, applied: 2, suggested: 0, unmatched: 0 })).toBe("1 interview invite, 2 marked Applied")
    expect(shared.checkSummary({ found: 2, interviews: 0, applied: 0, suggested: 2, unmatched: 1 })).toBe("2 moves to confirm, 1 email to match")
  })

  it("names the sender and links to Gmail in the right account", () => {
    expect(email.senderName('"Acme Talent" <talent@acme.example>')).toBe("talent@acme.example")
    expect(email.senderName("no-reply@acme.example")).toBe("no-reply@acme.example")
    expect(email.gmailUrl("18c2", "me@example.com")).toBe("https://mail.google.com/mail/?authuser=me%40example.com#all/18c2")
  })
})

describe("reading", () => {
  it("Home gets unseen interviews, suggestions, unmatched and recent Applied; never other mail", () => {
    const job = jobIn("applied")
    const interview = addEmail({ kind: "interview", outcome: "none", job_id: Number(job) })
    const seen = addEmail({ kind: "interview", outcome: "none", job_id: Number(job), seen_at: NOW })
    const suggested = addEmail({ kind: "offer", outcome: "suggested", job_id: Number(job) })
    const unmatched = addEmail({ kind: "rejection", outcome: "unmatched" })
    const applied = addEmail({ kind: "confirmation", outcome: "applied", job_id: Number(job) })
    const oldApplied = addEmail({ kind: "confirmation", outcome: "applied", job_id: Number(job), updated_at: "2026-01-01T00:00:00+00:00" })
    addEmail({ kind: "other", outcome: "none", sender: null, subject: null, summary: null })
    const ids = email.readHomeEmails().map((e) => e.id)
    expect(ids).toEqual(expect.arrayContaining([interview, suggested, unmatched, applied]))
    expect(ids).not.toContain(seen)
    expect(ids).not.toContain(oldApplied)
    expect(ids).toHaveLength(4)
  })

  it("a job page gets that job's emails, newest first", () => {
    const job = jobIn("applied")
    const a = addEmail({ job_id: Number(job), outcome: "none", received_at: "2026-12-01T10:00:00+00:00" })
    const b = addEmail({ job_id: Number(job), outcome: "none", received_at: "2026-12-10T10:00:00+00:00" })
    expect(email.readJobEmails(job).map((e) => e.id)).toEqual([b, a])
  })

  it("the state: not connected, off, and the last check that ended", () => {
    raw.prepare("INSERT INTO email_checks (trigger, started_at, finished_at, state, found, failed_part, error) VALUES ('hourly', ?, ?, 'failed', 0, 'claude', ?)").run(NOW, NOW, "Claude's usage limit was reached")
    raw.prepare("INSERT INTO email_checks (trigger, started_at, state, pid) VALUES ('hourly', ?, 'running', 999999999)").run(NOW)
    const s = email.readEmailState()
    expect(s).toMatchObject({ connected: false, on: false, running: false, nextTime: null })
    expect(s.last).toMatchObject({ state: "failed", failedPart: "claude", error: "Claude's usage limit was reached" })
  })

  it("on and connected once the files are there", () => {
    writeFileSync(path.join(path.dirname(fx.file), "gmail-token.json"), "{}")
    writeFileSync(email.emailPlist(), "x")
    const s = email.readEmailState()
    expect(s.connected && s.on).toBe(true)
  })
})

describe("writes", () => {
  it("picking a job for a confirmation marks it Applied, and Undo puts it back", () => {
    const job = jobIn("saved")
    const e = addEmail({ kind: "confirmation", outcome: "unmatched" })
    expect(dbm.inTransaction((c) => email.pickJob(c, e, job))).toBe("applied")
    expect(jobStatus(job)).toBe("applied")
    expect(outcomeOf(e).outcome).toBe("applied")
    expect(dbm.inTransaction((c) => email.undoApplied(c, e))).toEqual({ jobId: job, status: "saved" })
    expect(jobStatus(job)).toBe("saved")
    expect(outcomeOf(e).outcome).toBe("undone")
  })

  it("picking a job for an interview only suggests", () => {
    const job = jobIn("applied")
    const e = addEmail({ kind: "interview", outcome: "unmatched" })
    expect(dbm.inTransaction((c) => email.pickJob(c, e, job))).toBe("suggested")
    expect(jobStatus(job)).toBe("applied")
  })

  it("refuses a pick for an email that's already matched, and an undo after the job moved on", () => {
    const job = jobIn("saved")
    const e = addEmail({ kind: "confirmation", outcome: "unmatched" })
    dbm.inTransaction((c) => email.pickJob(c, e, job))
    expect(() => dbm.inTransaction((c) => email.pickJob(c, e, job))).toThrow(/matched somewhere else/)
    raw.prepare("UPDATE jobs SET status = 'interviewing' WHERE id = ?").run(Number(job))
    expect(() => dbm.inTransaction((c) => email.undoApplied(c, e))).toThrow(/moved on/)
    raw.prepare("UPDATE jobs SET status = 'applied' WHERE id = ?").run(Number(job))
  })

  it("Undo of a pick puts the email back unmatched and undoes its Applied", () => {
    const job = jobIn("saved")
    const e = addEmail({ kind: "confirmation", outcome: "unmatched" })
    dbm.inTransaction((c) => email.pickJob(c, e, job))
    dbm.inTransaction((c) => email.revertEmail(c, e, "pick"))
    expect(jobStatus(job)).toBe("saved")
    expect(outcomeOf(e).outcome).toBe("unmatched")
  })

  it("Got it returns what it marked, and Undo brings exactly those back", () => {
    const job = jobIn("interviewing")
    const a = addEmail({ kind: "interview", outcome: "none", job_id: Number(job), thread_id: "x" })
    const b = addEmail({ kind: "interview", outcome: "none", job_id: Number(job), thread_id: "y" })
    const marked = dbm.inTransaction((c) => email.markSeen(c, [a]))
    expect(marked.sort()).toEqual([a, b].sort())
    dbm.inTransaction((c) => email.revertEmail(c, a, "seen", marked.filter((m) => m !== a)))
    expect(outcomeOf(a).seen_at).toBeNull()
    expect(outcomeOf(b).seen_at).toBeNull()
  })

  it("Not in my tracker, Dismiss and Got it put an email away", () => {
    const job = jobIn("applied")
    const a = addEmail({ outcome: "unmatched" })
    const b = addEmail({ kind: "offer", outcome: "suggested", job_id: Number(job) })
    const c1 = addEmail({ kind: "interview", outcome: "none", job_id: Number(job), thread_id: "same" })
    const c2 = addEmail({ kind: "interview", outcome: "none", job_id: Number(job), thread_id: "same" })
    dbm.inTransaction((c) => email.notTracked(c, a))
    dbm.inTransaction((c) => email.dismissSuggestion(c, b))
    dbm.inTransaction((c) => email.markSeen(c, [c1]))
    expect(outcomeOf(a)).toMatchObject({ outcome: "not_tracked" })
    expect(outcomeOf(a).seen_at).not.toBeNull()
    expect(outcomeOf(b).outcome).toBe("dismissed")
    expect(outcomeOf(c2).seen_at).not.toBeNull() // the same thread
    expect(() => dbm.inTransaction((c) => email.dismissSuggestion(c, a))).toThrow(/no suggestion/)
  })

  it("Undo refuses what the email has moved on from, and only puts back what the action wrote", () => {
    const job = jobIn("applied")
    const e = addEmail({ kind: "offer", outcome: "suggested", job_id: Number(job) })
    expect(() => dbm.inTransaction((c) => email.revertEmail(c, e, "dismiss"))).toThrow(/changed since/)
    expect(() => dbm.inTransaction((c) => email.revertEmail(c, e, "pick"))).toThrow(/changed since/)
    dbm.inTransaction((c) => email.dismissSuggestion(c, e))
    dbm.inTransaction((c) => email.revertEmail(c, e, "dismiss"))
    expect(outcomeOf(e).outcome).toBe("suggested")
  })

  it("Dismiss doesn't clear the job's interview flag", async () => {
    const job = jobIn("applied")
    const invite = addEmail({ kind: "interview", outcome: "suggested", job_id: Number(job), thread_id: "i" })
    const offer = addEmail({ kind: "offer", outcome: "suggested", job_id: Number(job), thread_id: "o" })
    const { putAwayEmail } = await import("@/lib/actions")
    const r = await putAwayEmail({ emailId: offer, how: "dismiss" })
    expect(r.ok).toBe(true)
    expect(outcomeOf(invite).seen_at).toBeNull()
  })

  it("picking a duplicate copy matches its canonical job, and Undo of Applied restores the opened record", () => {
    const job = jobIn("saved")
    raw.prepare("INSERT INTO posting_opens (job_id, opened_on, answer, updated_at) VALUES (?, '2026-12-18', 'not_yet', '2026-12-18T00:00:00+00:00')").run(Number(job))
    const copy = jobIn("new")
    raw.prepare("UPDATE jobs SET duplicate_of = ? WHERE id = ?").run(Number(job), Number(copy))
    const e = addEmail({ kind: "confirmation", outcome: "unmatched" })
    dbm.inTransaction((c) => email.pickJob(c, e, copy))
    expect(outcomeOf(e).job_id).toBe(Number(job))
    expect(jobStatus(job)).toBe("applied")
    dbm.inTransaction((c) => email.undoApplied(c, e))
    expect(jobStatus(job)).toBe("saved")
    expect(raw.prepare("SELECT opened_on, answer FROM posting_opens WHERE job_id = ?").get(Number(job))).toEqual({ opened_on: "2026-12-18", answer: "not_yet" })
  })
})
