// @vitest-environment node
/**
 * Tailoring the To apply list, server side: reading the latest run and today's runs and how each
 * job went, how many To apply jobs have no resume, a run's failure for a job page, saving the
 * Settings (and its beacon path), refusing "Tailor my To apply list now" at 0, and the old
 * daily-check file.
 */
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs"
import os from "node:os"
import path from "node:path"
import { DatabaseSync } from "node:sqlite"

import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"

import { batchHeadline, batchStopped } from "@/lib/tailor-shared"

import { buildFixtureDb, type FixtureDb } from "./fixtures/db"

vi.mock("next/cache", () => ({ cacheTag: () => {}, cacheLife: () => {}, updateTag: vi.fn() }))
vi.mock("next/server", () => ({ connection: async () => {} }))

let fx: FixtureDb
let batch: typeof import("@/lib/tailor-batch")
let store: typeof import("@/lib/settings-store")
let tailor: typeof import("@/lib/tailor")
let dbm: typeof import("@/lib/db")
let raw: DatabaseSync

beforeAll(async () => {
  fx = buildFixtureDb()
  process.env.JOB_TRACKER_DB = fx.file
  delete process.env.JOB_TRACKER_TZ
  process.env.JOB_TRACKER_PROJECT = mkdtempSync(path.join(os.tmpdir(), "job-tracker-batch-"))
  batch = await import("@/lib/tailor-batch")
  store = await import("@/lib/settings-store")
  tailor = await import("@/lib/tailor")
  dbm = await import("@/lib/db")
  raw = new DatabaseSync(fx.file)
}, 60_000)

afterAll(() => {
  raw?.close()
  dbm?.closeDb()
})

beforeEach(() => {
  raw.exec("DELETE FROM tailor_batch_jobs; DELETE FROM tailor_batches; DELETE FROM applications; DELETE FROM app_settings WHERE key IN ('tailor_batch', 'tailor_pause'); DELETE FROM tailor_queue")
})

const id = (n: number) => fx.idOf(`gen-${n}`)
const addBatch = (state: string, at = "2026-12-20T14:04:00+00:00", reason: string | null = null) =>
  Number(raw.prepare("INSERT INTO tailor_batches (trigger, started_at, finished_at, state, total, stop_reason) VALUES ('daily', ?, ?, ?, 4, ?)").run(at, at, state, reason).lastInsertRowid)
const addJob = (b: number, job: string, pos: number, outcome: string, error: unknown = null, at = "2026-12-20T14:10:00+00:00") =>
  raw.prepare("INSERT INTO tailor_batch_jobs (batch_id, job_id, position, outcome, error, finished_at) VALUES (?, ?, ?, ?, ?, ?)").run(b, Number(job), pos, outcome, error ? JSON.stringify(error) : null, at)

describe("reading a batch", () => {
  it("the latest, with each job in order and the ready, needs answers and couldn't tailor counts", () => {
    addBatch("done", "2026-12-19T14:04:00+00:00")
    const b = addBatch("done")
    addJob(b, id(1), 1, "ready")
    addJob(b, id(2), 2, "needs_answers")
    addJob(b, id(3), 3, "failed", { kind: "too_long", message: "x", dropped: [] })
    addJob(b, id(4), 4, "skipped")
    const s = batch.readBatch(null, () => false)!
    expect(s.id).toBe(b)
    expect(s.jobs.map((j) => [j.jobId, j.outcome])).toEqual([[id(1), "ready"], [id(2), "needs_answers"], [id(3), "failed"], [id(4), "skipped"]])
    expect([s.ready, s.needAnswers, s.failed, s.skipped, s.total]).toEqual([1, 1, 1, 1, 4])
    expect([s.startedOn, s.startedTime, s.trigger]).toEqual(["2026-12-20", "7:04 AM", "daily"])
  })

  it("a job tailored again after the batch shows its newest resume, not the batch's outcome; the batch record is kept", () => {
    // The database's own needs_answers is always wrong here: only questions.md decides.
    const resume = (job: string, folder: string, at: string, needs: number) => {
      raw.prepare("INSERT INTO applications (job_id, folder, created_at, updated_at, needs_answers) VALUES (?, ?, ?, ?, ?)").run(Number(job), folder, at, at, 1 - needs)
      const dir = path.join(process.env.JOB_TRACKER_PROJECT!, folder)
      mkdirSync(dir, { recursive: true })
      writeFileSync(path.join(dir, "questions.md"), `## ${needs ? "Questions the job asks" : "Keywords you might have"}\n\n- [ ] Have you used Go?\n`)
    }
    const b = addBatch("done")
    const batchAt = "2026-12-20T14:10:00+00:00"
    const later = "2026-12-20T16:00:00+00:00"
    addJob(b, id(1), 1, "needs_answers")
    resume(id(1), "applications/one-batch", batchAt, 1)
    resume(id(1), "applications/one-again", later, 0) // tailored by hand: no questions now
    addJob(b, id(2), 2, "ready")
    resume(id(2), "applications/two-batch", batchAt, 0)
    resume(id(2), "applications/two-again", later, 1) // tailored again: now it asks something
    addJob(b, id(3), 3, "failed", { kind: "fact_check", message: "m" })
    resume(id(3), "applications/three-hand", later, 0) // couldn't tailor in the batch, tailored by hand since
    addJob(b, id(4), 4, "failed", { kind: "too_long", message: "m", dropped: [] }) // still no resume
    const s = batch.readBatch(null, () => false)!
    expect(s.jobs.map((j) => [j.jobId, j.outcome])).toEqual([[id(1), "ready"], [id(2), "needs_answers"], [id(3), "ready"], [id(4), "failed"]])
    expect([s.ready, s.needAnswers, s.failed]).toEqual([2, 1, 1])
    const stored = raw.prepare("SELECT outcome FROM tailor_batch_jobs WHERE batch_id = ? ORDER BY position").all(b) as { outcome: string }[]
    expect(stored.map((r) => r.outcome)).toEqual(["needs_answers", "ready", "failed", "failed"])
  })

  it("leaves out a job skipped or closed since the batch, from the rows and the counts; the batch record is kept", () => {
    const b = addBatch("stopped", undefined, "Claude's usage limit")
    addJob(b, id(1), 1, "ready")
    addJob(b, id(2), 2, "ready")
    addJob(b, id(3), 3, "needs_answers")
    addJob(b, id(4), 4, "skipped") // the batch's own skip stays
    const status = (job: string, s: string) => raw.prepare("UPDATE jobs SET status = ? WHERE id = ?").run(s, Number(job))
    const before = raw.prepare("SELECT id, status FROM jobs WHERE id IN (?, ?, ?)").all(Number(id(2)), Number(id(3)), Number(id(4))) as { id: number; status: string }[]
    try {
      status(id(2), "skipped") // you skipped it after the batch tailored it
      status(id(3), "closed")
      status(id(4), "skipped")
      const s = batch.readBatch(null, () => false)!
      expect(s.jobs.map((j) => [j.jobId, j.outcome])).toEqual([[id(1), "ready"], [id(4), "skipped"]])
      expect([s.ready, s.needAnswers, s.failed, s.skipped]).toEqual([1, 0, 0, 1])
      expect(batchHeadline(s)).toBe("1 resume ready")
      expect(batchStopped(s)).toBe("Stopped after 4 of 4: Claude's usage limit.") // still how far the batch got
      const stored = raw.prepare("SELECT job_id, outcome FROM tailor_batch_jobs WHERE batch_id = ? ORDER BY position").all(b) as { job_id: number; outcome: string }[]
      expect(stored.map((r) => [String(r.job_id), r.outcome])).toEqual([[id(1), "ready"], [id(2), "ready"], [id(3), "needs_answers"], [id(4), "skipped"]])
    } finally {
      for (const r of before) status(String(r.id), r.status)
    }
  })

  it("marks a job hidden since the batch (excluded now) as having no page", () => {
    const b = addBatch("done")
    addJob(b, id(1), 1, "ready")
    addJob(b, id(2), 2, "failed", { kind: "fact_check", message: "m" })
    const before = raw.prepare("SELECT excluded_reason FROM jobs WHERE id = ?").get(Number(id(2))) as { excluded_reason: string | null }
    raw.prepare("UPDATE jobs SET excluded_reason = 'filter' WHERE id = ?").run(Number(id(2)))
    try {
      expect(batch.readBatch(null, () => false)!.jobs.map((j) => j.hasPage)).toEqual([true, false])
    } finally {
      raw.prepare("UPDATE jobs SET excluded_reason = ? WHERE id = ?").run(before.excluded_reason, Number(id(2)))
    }
  })

  it("one the database still calls running, with no tailor run going, ended unexpectedly", () => {
    const b = addBatch("running")
    expect(batch.readBatch(null, () => false)!.state).toBe("crashed")
    expect(batch.readBatch(null, (x) => x === b)!.state).toBe("running")
  })

  it("none yet", () => {
    expect(batch.readBatch(null, () => false)).toBeNull()
  })
})

describe("today's runs, for Home", () => {
  it("every run that started today as one summary: each job once, as its latest run left it; the latest run's state", () => {
    const today = "2026-12-20"
    addBatch("done", "2026-12-19T14:04:00+00:00") // yesterday: left out
    const morning = addBatch("done", "2026-12-20T14:04:00+00:00")
    addJob(morning, id(1), 1, "ready", null, "2026-12-20T14:10:00+00:00")
    addJob(morning, id(2), 2, "failed", { kind: "error", message: "m" }, "2026-12-20T14:12:00+00:00")
    const save = Number(raw.prepare("INSERT INTO tailor_batches (trigger, started_at, finished_at, state, total, stop_reason) VALUES ('save', ?, ?, 'stopped', 2, ?)").run("2026-12-20T20:00:00+00:00", "2026-12-20T20:05:00+00:00", "Claude's usage limit was reached").lastInsertRowid)
    addJob(save, id(2), 1, "needs_answers", null, "2026-12-20T20:03:00+00:00") // tried again and tailored
    const t = batch.readToday(today, () => false)!
    expect(t.id).toBe(save)
    expect(t.trigger).toBe("save")
    expect(t.jobs.map((j) => [j.jobId, j.outcome])).toEqual([[id(1), "ready"], [id(2), "needs_answers"]])
    expect([t.ready, t.needAnswers, t.failed, t.reached, t.total]).toEqual([1, 1, 0, 1, 2])
    expect(batchStopped(t)).toBe("Stopped after 1 of 2: Claude's usage limit was reached.")
    expect(batch.readToday("2026-12-21", () => false)).toBeNull()
    // A run from 11:55 PM that ended after midnight counts on the day it ended too.
    raw.prepare("INSERT INTO tailor_batches (trigger, started_at, finished_at, state, total) VALUES ('save', ?, ?, 'done', 1)").run("2026-12-21T06:55:00+00:00", "2026-12-21T07:02:00+00:00")
    expect(batch.readToday("2026-12-21", () => false)).not.toBeNull()
  })
})

describe("To apply jobs with no resume yet", () => {
  it("counts saved jobs that can be tailored: not tailored, not failed the fact check or one page", () => {
    const saved = (raw.prepare("SELECT id FROM jobs WHERE status = 'saved' AND listing_closed_at IS NULL ORDER BY id").all() as { id: number }[]).map((r) => String(r.id))
    expect(saved.length).toBeGreaterThan(2)
    expect(batch.readUntailoredCount()).toBe(saved.length)
    raw.prepare("INSERT INTO applications (job_id, folder, created_at, updated_at) VALUES (?, 'applications/a', 't', 't')").run(Number(saved[0]))
    addJob(addBatch("done"), saved[1], 1, "failed", { kind: "too_long", message: "m", dropped: [] })
    addJob(addBatch("done"), saved[2], 1, "failed", { kind: "error", message: "m" })
    expect(batch.readUntailoredCount()).toBe(saved.length - 2)
  })
})

describe("a batch's failure on the job page", () => {
  it("shows until a resume is made after it", () => {
    const b = addBatch("done")
    addJob(b, id(1), 1, "failed", { kind: "fact_check", message: "m", failures: [{ claim_id: "summary", text: "Led 12", problem: "No" }], questions: ["Did you lead?"] })
    const f = batch.readBatchFailure(id(1))!
    expect(f.retried).toBe(false)
    expect(f.failure).toEqual({ kind: "fact_check", message: "m", failures: [{ claimId: "summary", text: "Led 12", problem: "No" }], questions: ["Did you lead?"], dropped: [] })
    raw.prepare("INSERT INTO applications (job_id, folder, created_at, updated_at) VALUES (?, 'applications/b', ?, ?)").run(Number(id(1)), "2026-12-20T15:00:00+00:00", "2026-12-20T15:00:00+00:00")
    expect(batch.readBatchFailure(id(1))).toBeNull()
  })

  it("an error keeps only its first line", () => {
    addJob(addBatch("done"), id(2), 1, "failed", { kind: "error", message: "parse: the posting gave no keywords\nmore" })
    expect(batch.readBatchFailure(id(2))!.failure.message).toBe("parse: the posting gave no keywords")
    expect(batch.readBatchFailure(id(2))!.retried).toBe(true)
  })
})

describe("the Settings", () => {
  const stored = () => JSON.parse((raw.prepare("SELECT value FROM app_settings WHERE key = 'tailor_batch'").get() as { value: string }).value)

  it("default on and 5; reads like Python does", () => {
    expect(batch.readBatchSettings()).toEqual({ on: true, count: 5, draft: true })
    expect(batch.parseBatchSettings({ on: "yes", count: 99 })).toEqual({ on: true, count: 15, draft: true })
    expect(batch.parseBatchSettings({ on: false, count: 2.5, draft: false })).toEqual({ on: false, count: 5, draft: false })
  })

  it("saves the switch and the count separately, each keeping the other; the count stays 0 to 15", () => {
    expect(store.storeTailorBatch({ count: 9 })).toEqual({ ok: true })
    expect(store.storeTailorBatch({ on: false })).toEqual({ ok: true })
    expect(store.storeTailorBatch({ draft: false })).toEqual({ ok: true })
    expect(stored()).toEqual({ on: false, count: 9, draft: false })
    expect(store.storeTailorBatch({ draft: "no" })).toMatchObject({ ok: false })
    store.storeTailorBatch({ count: 40 })
    expect(stored().count).toBe(15)
    store.storeTailorBatch({ count: -3 })
    expect(stored().count).toBe(0)
    expect(store.storeTailorBatch({ on: "no" })).toMatchObject({ ok: false })
    expect(store.storeTailorBatch({})).toMatchObject({ ok: false })
  })

  it("the page-unload beacon path (storeLists) takes it too", () => {
    expect(store.storeLists({ tailor: { count: 7 } })).toEqual({ ok: true })
    expect(stored()).toEqual({ on: true, count: 7, draft: true })
  })
})

describe("the usage-limit pause", () => {
  const setPause = (until: string, known = true) =>
    raw.prepare("INSERT OR REPLACE INTO app_settings (key, value, updated_at) VALUES ('tailor_pause', ?, 't')").run(JSON.stringify({ until, known }))
  const inMinutes = (n: number) => new Date(Date.now() + n * 60_000).toISOString()
  const queueOne = () => {
    const saved = (raw.prepare("SELECT id FROM jobs WHERE status = 'saved' AND listing_closed_at IS NULL LIMIT 1").get() as { id: number }).id
    raw.prepare("INSERT OR IGNORE INTO tailor_queue (job_id, queued_at) VALUES (?, 't')").run(saved)
  }

  it("on: says until when, with the day when it isn't today", () => {
    const now = new Date("2026-12-22T18:00:00Z")
    setPause("2026-12-22T22:00:00+00:00")
    expect(batch.readPause(now)).toEqual({ pause: { until: "2026-12-22T22:00:00.000Z", at: "3:00 PM", known: true, resumes: true }, over: false })
    setPause("2026-12-24T22:00:00+00:00", false)
    expect(batch.readPause(now).pause).toMatchObject({ at: "Dec 24 at 3:00 PM", known: false })
    setPause("2036-01-01T00:00:00+00:00") // misread: no pause
    expect(batch.readPause(now)).toEqual({ pause: null, over: false })
  })

  it("over with jobs waiting: asks for a restart, claimed once", () => {
    setPause(inMinutes(30))
    queueOne()
    expect(tailor.readTailorState()).toMatchObject({ pause: { known: true } })
    expect(tailor.readTailorState().restart).toBeUndefined()
    expect(batch.takeRestart()).toBe(false) // still on: not to be claimed
    setPause(inMinutes(-1))
    expect(tailor.readTailorState()).toMatchObject({ restart: true })
    expect(batch.takeRestart()).toBe(true)
    expect(batch.takeRestart()).toBe(false) // another tab
    expect(tailor.readTailorState().restart).toBeUndefined()
  })

  it("over with the switch off: nothing starts on its own; a start that failed is left to do", () => {
    setPause(inMinutes(-1))
    queueOne()
    raw.prepare("INSERT INTO app_settings (key, value, updated_at) VALUES ('tailor_batch', ?, 't')").run(JSON.stringify({ on: false, count: 5 }))
    expect(tailor.readTailorState().restart).toBeUndefined()
    raw.exec("DELETE FROM app_settings WHERE key = 'tailor_batch'")
    expect(batch.takeRestart()).toBe(true)
    batch.putBackRestart()
    expect(batch.readPause(new Date(Date.now() + 2000)).over).toBe(true)
  })

  it("over with only drafts waiting: restarts for them, unless drafting is off", () => {
    setPause(inMinutes(-1))
    raw.exec("INSERT INTO answer_runs (job_id, state, queued_at, error) SELECT id, 'queued', 't', 'limit' FROM jobs LIMIT 1")
    expect(tailor.readTailorState()).toMatchObject({ restart: true })
    raw.prepare("INSERT INTO app_settings (key, value, updated_at) VALUES ('tailor_batch', ?, 't')").run(JSON.stringify({ draft: false }))
    expect(tailor.readTailorState().restart).toBeUndefined()
    raw.exec("DELETE FROM app_settings WHERE key = 'tailor_batch'; DELETE FROM answer_runs")
  })

  it("over with nothing waiting: nothing to restart", () => {
    setPause(inMinutes(-1))
    expect(tailor.readTailorState().restart).toBeUndefined()
  })
})

describe("Tailor my To apply list now", () => {
  it("is refused with the count at 0", async () => {
    store.storeTailorBatch({ count: 0 })
    expect(await tailor.startTailorBatch()).toEqual({ ok: false, busy: false, error: "the number to tailor is 0" })
  })

  it("at 0, still works what's already queued (left there by a usage-limit stop, say)", async () => {
    store.storeTailorBatch({ count: 0 })
    const saved = (raw.prepare("SELECT id FROM jobs WHERE status = 'saved' AND listing_closed_at IS NULL LIMIT 1").get() as { id: number }).id
    raw.prepare("INSERT OR IGNORE INTO tailor_queue (job_id, queued_at) VALUES (?, 't')").run(saved)
    try {
      expect(await tailor.startTailorBatch()).not.toEqual({ ok: false, busy: false, error: "the number to tailor is 0" })
    } finally {
      raw.prepare("DELETE FROM tailor_queue").run()
    }
  })
})

describe("the daily-check file from before overnight tailoring", () => {
  it("is outdated without --daily, current with it, and not outdated when off", async () => {
    const agents = mkdtempSync(path.join(os.tmpdir(), "job-tracker-agents-"))
    process.env.JOB_TRACKER_AGENTS_DIR = agents
    const schedule = await import("@/lib/schedule")
    expect(schedule.scheduleOutdated()).toBe(false)
    mkdirSync(agents, { recursive: true })
    const plist = (extra: string) =>
      `<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict><key>ProgramArguments</key><array><string>uv</string><string>--db</string><string>x.db</string>${extra}</array></dict></plist>`
    writeFileSync(schedule.plistFile(), plist(""))
    expect(schedule.scheduleOutdated()).toBe(true)
    writeFileSync(schedule.plistFile(), plist("<string>--daily</string>"))
    expect(schedule.scheduleOutdated()).toBe(false)
  })
})
