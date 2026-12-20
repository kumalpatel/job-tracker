// @vitest-environment node
/**
 * lib/data.ts and lib/actions.ts against a real SQLite file (tests/fixtures/db.ts): what the app
 * shows, how rows become jobs, and that every write lands in the database.
 */
import { DatabaseSync } from "node:sqlite"

import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"

import { buildFixtureDb, type FixtureDb } from "./fixtures/db"
import { FAKE_JOBS } from "./fixtures/fake-data"

// Outside Next, the cache helpers and connection() have nothing to talk to.
vi.mock("next/cache", () => ({ cacheTag: () => {}, cacheLife: () => {}, updateTag: vi.fn() }))
vi.mock("next/server", () => ({ connection: async () => {} }))

let fx: FixtureDb
let data: typeof import("@/lib/data")
let actions: typeof import("@/lib/actions")
let dbm: typeof import("@/lib/db")

beforeAll(async () => {
  fx = buildFixtureDb()
  process.env.JOB_TRACKER_DB = fx.file
  delete process.env.JOB_TRACKER_TZ
  data = await import("@/lib/data")
  actions = await import("@/lib/actions")
  dbm = await import("@/lib/db")
}, 60_000)

afterAll(() => dbm?.closeDb())

/** A second connection, to check what really landed in the file. */
const peek = <T,>(sql: string, ...args: (string | number)[]) => {
  const c = new DatabaseSync(fx.file, { readOnly: true })
  try {
    return c.prepare(sql).all(...args) as T[]
  } finally {
    c.close()
  }
}

const uuid = () => crypto.randomUUID()

describe("reading", () => {
  it("returns every visible job, best match first, with unique ids", async () => {
    const jobs = await data.getJobs()
    expect(jobs.length).toBe(FAKE_JOBS.length + 1)
    expect(new Set(jobs.map((j) => j.id)).size).toBe(jobs.length)
    for (let i = 1; i < jobs.length; i++) expect(jobs[i - 1].score).toBeGreaterThanOrEqual(jobs[i].score)
  })

  it("hides filtered-out, duplicate and closed untouched jobs, but keeps a closed one you acted on", async () => {
    const ids = new Set((await data.getJobs()).map((j) => j.id))
    expect(ids.has(fx.extra.excluded)).toBe(false)
    expect(ids.has(fx.extra.duplicate)).toBe(false)
    expect(ids.has(fx.extra.closedUntouched)).toBe(false)
    expect(ids.has(fx.extra.closedApplied)).toBe(true)
    expect(await data.getJob(fx.extra.excluded)).toBeNull()
    expect(dbm.jobExists(fx.extra.duplicate)).toBe(false)
    expect(dbm.jobExists(fx.idOf(FAKE_JOBS[0].id))).toBe(true)
    expect(dbm.jobExists("no-such-job")).toBe(false)
  })

  it("maps a row to the job the pages expect", async () => {
    const fake = FAKE_JOBS.find((j) => j.salary && j.flags.some((f) => f !== "No salary listed"))!
    const job = (await data.getJobs()).find((j) => j.id === fx.idOf(fake.id))!
    expect(job).toMatchObject({
      title: fake.title,
      company: fake.company,
      family: fake.family,
      score: fake.score,
      salary: fake.salary,
      reasons: fake.reasons,
      flags: fake.flags.filter((f) => f !== "No salary listed"),
      foundOn: fake.foundOn,
      status: fake.status,
      source: fake.source,
    })
    expect(job.history).toEqual(fake.history)
    // Lists don't carry the description; the job page does.
    expect(job.about).toBe("")
    expect((await data.getJob(job.id))?.about).toBe(fake.about)
  })

  it("keeps a closed job's reason, and labels reposts with what you did and when", async () => {
    const jobs = await data.getJobs()
    const closed = FAKE_JOBS.find((j) => j.status === "closed" && j.closedReason)!
    expect(jobs.find((j) => j.id === fx.idOf(closed.id))?.closedReason).toBe(closed.closedReason)
    const repost = FAKE_JOBS.find((j) => j.repostOf)!
    const r = jobs.find((j) => j.id === fx.idOf(repost.id))!.repostOf!
    expect(r.jobId).toBe(fx.idOf(repost.repostOf!.jobId))
    expect(r.kind).toBe("applied")
  })

  it("says Dismissed for a repost of a job you skipped", async () => {
    const skipped = FAKE_JOBS.find((j) => j.status === "skipped")!
    const fresh = FAKE_JOBS.find((j) => j.status === "new" && !j.repostOf && j.score < 70)!
    const c = new DatabaseSync(fx.file)
    c.prepare("UPDATE jobs SET repost_of = ? WHERE id = ?").run(Number(fx.idOf(skipped.id)), Number(fx.idOf(fresh.id)))
    c.close()
    const job = await data.getJob(fx.idOf(fresh.id))
    expect(job?.repostOf).toEqual({ jobId: fx.idOf(skipped.id), kind: "dismissed", on: skipped.history.at(-1)!.date })
  })

  it("works out today per request, in Phoenix time", async () => {
    vi.useFakeTimers({ toFake: ["Date"] })
    try {
      vi.setSystemTime(new Date("2026-12-19T06:30:00Z")) // 11:30 PM on Dec 18 in Phoenix
      expect(await data.getToday()).toBe("2026-12-18")
      vi.setSystemTime(new Date("2026-12-19T07:30:00Z"))
      expect(await data.getToday()).toBe("2026-12-19")
    } finally {
      vi.useRealTimers()
    }
  })

  it("reads the last run, the sources and the resume", async () => {
    expect(await data.getLastRun()).toEqual({ date: "2026-12-18", time: "7:00 AM", status: "ok", error: null })
    const sources = await data.getSources()
    expect(sources.find((s) => s.name === "Greenhouse")).toMatchObject({ what: "2 company job boards", found: 58, enabled: true, check: { state: "ok", checked: 1 } })
    expect(sources.find((s) => s.name === "Lever")?.check).toEqual({ state: "failed", checked: 1, failed: 1, problems: [{ name: "Co 2", error: "HTTP 503" }] })
    expect(sources.find((s) => s.name === "Ashby")?.check).toEqual({ state: "unchecked" })
    expect(sources.find((s) => s.name === "Indeed")?.check).toEqual({ state: "ok", checked: 1 })
    expect(sources.find((s) => s.name === "Workable")).toMatchObject({ enabled: false, found: 0 })
    expect(sources.find((s) => s.name === "Indeed")?.found).toBe(12)
    const resume = await data.getResume()
    expect(resume.fileName).toBe("resume.md")
    expect(resume.skills).toContain("Python")
  })

  it("uses the default aging rule and cutoff until Settings saves others", async () => {
    expect(await data.getSettings()).toMatchObject({ aging: { olderAfterDays: 3, hideAfterDays: 14 }, cutoff: 60 })
  })
})

describe("writing", () => {
  const newJob = () => FAKE_JOBS.find((j) => j.status === "new" && !j.repostOf && j.score >= 70)!

  it("Save writes the status and a history row tagged with the action, and changes the data version", async () => {
    const id = fx.idOf(newJob().id)
    const before = dbm.dataVersion()
    const key = uuid()
    expect(await actions.saveStatus({ jobId: id, from: "new", to: "saved", actionId: key })).toEqual({ ok: true })
    expect(peek<{ status: string }>("SELECT status FROM jobs WHERE id = ?", Number(id))[0].status).toBe("saved")
    expect(peek("SELECT 1 FROM status_history WHERE job_id = ? AND action_id = ? AND status = 'saved'", Number(id), key)).toHaveLength(1)
    expect(dbm.dataVersion()).not.toBe(before)
    expect((await data.getJob(id))?.status).toBe("saved")
  })

  it("refuses a change from a status the job isn't in, and changes nothing", async () => {
    const id = fx.idOf(newJob().id)
    const r = await actions.saveStatus({ jobId: id, from: "new", to: "skipped", actionId: uuid() })
    expect(r.ok).toBe(false)
    expect(peek<{ status: string }>("SELECT status FROM jobs WHERE id = ?", Number(id))[0].status).toBe("saved")
  })

  it("rejects bad input", async () => {
    expect((await actions.saveStatus({ jobId: "1; DROP TABLE jobs", from: "new", to: "saved", actionId: uuid() })).ok).toBe(false)
    expect((await actions.saveStatus({ jobId: "1", from: "new", to: "hired" as never, actionId: uuid() })).ok).toBe(false)
    expect((await actions.saveStatus({ jobId: "1", from: "new", to: "saved", actionId: "x" })).ok).toBe(false)
    expect((await actions.saveSettings({ cutoff: Number.NaN })).ok).toBe(false)
  })

  it("Undo removes the rows its actions wrote and puts the status back", async () => {
    const id = fx.idOf(newJob().id)
    const save = peek<{ action_id: string }>("SELECT action_id FROM status_history WHERE job_id = ? AND action_id IS NOT NULL", Number(id))[0].action_id
    const apply = uuid()
    expect((await actions.saveStatus({ jobId: id, from: "saved", to: "applied", actionId: apply })).ok).toBe(true)
    expect(await actions.undoActions({ jobId: id, actionIds: [save, apply], expect: "applied", restoreTo: "new" })).toEqual({ ok: true })
    expect(peek<{ status: string }>("SELECT status FROM jobs WHERE id = ?", Number(id))[0].status).toBe("new")
    expect(peek("SELECT 1 FROM status_history WHERE job_id = ? AND action_id IS NOT NULL", Number(id))).toHaveLength(0)
    expect((await data.getJob(id))?.history).toEqual(newJob().history)
  })

  it("Close keeps its reason in the history note", async () => {
    const app = FAKE_JOBS.find((j) => j.status === "applied")!
    const id = fx.idOf(app.id)
    expect((await actions.saveStatus({ jobId: id, from: "applied", to: "closed", actionId: uuid(), reason: "Rejected" })).ok).toBe(true)
    expect((await data.getJob(id))?.closedReason).toBe("Rejected")
  })

  it("remembers opened postings and the 'Not yet' answer, and forgets them once applied", async () => {
    const id = fx.idOf(FAKE_JOBS.find((j) => j.status === "saved")!.id)
    expect((await actions.saveOpened({ jobId: id })).ok).toBe(true)
    expect((await data.getOpened())[id]).toEqual({ date: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/), answer: null })
    expect((await actions.saveNotYet({ jobId: id })).ok).toBe(true)
    expect((await data.getOpened())[id]?.answer).toBe("notYet")
    expect((await actions.saveStatus({ jobId: id, from: "saved", to: "applied", actionId: uuid() })).ok).toBe(true)
    expect((await data.getOpened())[id]).toBeUndefined()
  })

  it("saves the aging rule and cutoff, kept sane", async () => {
    expect((await actions.saveSettings({ aging: { olderAfterDays: 5, hideAfterDays: 2 }, cutoff: 123 })).ok).toBe(true)
    expect(await data.getSettings()).toMatchObject({ aging: { olderAfterDays: 5, hideAfterDays: 6 }, cutoff: 100 })
    expect((await actions.saveSettings({ aging: { olderAfterDays: 3, hideAfterDays: 14 }, cutoff: 60 })).ok).toBe(true)
  })
})

describe("server-side rules", () => {
  it("won't save or apply a repost of a job you applied to, but will skip it", async () => {
    const repost = FAKE_JOBS.find((j) => j.repostOf && j.status === "new")!
    const id = fx.idOf(repost.id)
    expect((await actions.saveStatus({ jobId: id, from: "new", to: "saved", actionId: uuid() })).ok).toBe(false)
    expect((await actions.saveStatus({ jobId: id, from: "new", to: "applied", actionId: uuid() })).ok).toBe(false)
    const key = uuid()
    expect((await actions.saveStatus({ jobId: id, from: "new", to: "skipped", actionId: key })).ok).toBe(true)
    expect((await actions.undoActions({ jobId: id, actionIds: [key], expect: "skipped", restoreTo: "new" })).ok).toBe(true)
  })

  it("an Undo of an action whose save failed succeeds without changing anything", async () => {
    const id = fx.idOf(FAKE_JOBS.find((j) => j.status === "new" && !j.repostOf)!.id)
    expect(await actions.undoActions({ jobId: id, actionIds: [uuid()], expect: "saved", restoreTo: "new" })).toEqual({ ok: true })
    expect(peek<{ status: string }>("SELECT status FROM jobs WHERE id = ?", Number(id))[0].status).toBe("new")
  })

  it("stores an empty close reason as 'Closed by you', and won't remember an opened posting past To apply", async () => {
    const app = FAKE_JOBS.filter((j) => j.status === "applied")[1]
    const id = fx.idOf(app.id)
    expect((await actions.saveStatus({ jobId: id, from: "applied", to: "closed", actionId: uuid(), reason: "  " })).ok).toBe(true)
    expect((await data.getJob(id))?.closedReason).toBe("Closed by you")
    expect((await actions.saveNotYet({ jobId: id })).ok).toBe(false)
  })

  it("hides a repost whose earlier record was moved back to New, and gives it no label", async () => {
    const saved = FAKE_JOBS.filter((j) => j.status === "saved" && !j.history.some((e) => e.status === "applied"))[1]
    const fresh = FAKE_JOBS.filter((j) => j.status === "new" && !j.repostOf && j.score < 70)[1]
    const c = new DatabaseSync(fx.file)
    c.prepare("UPDATE jobs SET repost_of = ? WHERE id = ?").run(Number(fx.idOf(saved.id)), Number(fx.idOf(fresh.id)))
    c.close()
    expect((await data.getJob(fx.idOf(fresh.id)))?.repostOf).toMatchObject({ kind: "saved" })
    const key = uuid()
    expect((await actions.saveStatus({ jobId: fx.idOf(saved.id), from: "saved", to: "new", actionId: key })).ok).toBe(true)
    expect(await data.getJob(fx.idOf(fresh.id))).toBeNull()
  })
})
