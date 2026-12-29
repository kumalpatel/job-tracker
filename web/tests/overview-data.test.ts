// @vitest-environment node
/**
 * What the Companies and People views read (lib/overview.ts), and adding someone you already wrote to. The
 * people and emails are made up; Python's schema makes the database.
 */
import { DatabaseSync } from "node:sqlite"

import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"

import { nudgesDue } from "@/lib/overview-shared"

import { buildFixtureDb, type FixtureDb } from "./fixtures/db"

let host = "127.0.0.1:3000"
vi.mock("next/cache", () => ({ cacheTag: () => {}, cacheLife: () => {}, updateTag: vi.fn() }))
vi.mock("next/server", () => ({ connection: async () => {} }))
vi.mock("next/headers", () => ({ headers: async () => new Headers({ host }) }))

let fx: FixtureDb
let overview: typeof import("@/lib/overview")
let data: typeof import("@/lib/data")
let actions: typeof import("@/lib/actions")
let outreach: typeof import("@/lib/outreach")
let dbm: typeof import("@/lib/db")
let raw: DatabaseSync

beforeAll(async () => {
  fx = buildFixtureDb()
  process.env.JOB_TRACKER_DB = fx.file
  overview = await import("@/lib/overview")
  data = await import("@/lib/data")
  actions = await import("@/lib/actions")
  outreach = await import("@/lib/outreach")
  dbm = await import("@/lib/db")
  raw = new DatabaseSync(fx.file)
}, 60_000)

afterAll(() => {
  raw?.close()
  dbm?.closeDb()
})

beforeEach(() => {
  host = "127.0.0.1:3000"
  raw.exec("DELETE FROM contacts; DELETE FROM interviews; DELETE FROM followups; DELETE FROM email_messages;")
})

const jobIn = (status: string) => String((raw.prepare("SELECT id FROM jobs WHERE status = ? ORDER BY id LIMIT 1").get(status) as { id: number }).id)
const today = () => dbm.localDay(new Date())
const daysAgo = (n: number) => dbm.localDay(new Date(Date.now() - n * 86_400_000))
const count = () => (raw.prepare("SELECT COUNT(*) AS n FROM contacts").get() as { n: number }).n
let mails = 0
function mail(jobId: string, kind: string, at: string, outcome = "applied") {
  raw.prepare("INSERT INTO email_messages (gmail_id, received_at, kind, job_id, outcome, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)").run(`m${++mails}`, at, kind, Number(jobId), outcome, at, at)
}

describe("the last thing that happened", () => {
  it("is the newest of stage changes, emails, messages, follow-ups and interviews", () => {
    const id = jobIn("applied")
    const last = () => overview.readLatest()[id]
    expect(last()).toMatchObject({ what: "Applied", stage: true })
    mail(id, "confirmation", "2027-01-01T10:00:00Z")
    expect(last()).toMatchObject({ what: "Confirmation email", day: "2027-01-01" })
    raw.prepare("INSERT INTO contacts (job_id, name, status, asked_at, created_at, updated_at) VALUES (?, 'Ana', 'asked', '2027-01-02T10:00:00+00:00', '', '')").run(Number(id))
    expect(last().what).toBe("You wrote to Ana")
    raw.prepare("UPDATE contacts SET nudged_at = '2027-01-06T10:00:00+00:00'").run()
    expect(last().what).toBe("You nudged Ana")
    raw.prepare("INSERT INTO followups VALUES ('check_in', ?, ?, 'done', '2027-01-07T10:00:00+00:00')").run(Number(id), Number(id))
    expect(last().what).toBe("You sent a check-in")
    raw.prepare("INSERT INTO interviews (job_id, day, created_at) VALUES (?, '2027-01-08', '2027-01-08T10:00:00+00:00')").run(Number(id))
    expect(last()).toMatchObject({ what: "Interviewed", day: "2027-01-08" })
  })

  it("leaves out emails about something else, ones not matched for tracking, and skipped follow-ups", () => {
    const id = jobIn("applied")
    mail(id, "other", "2027-01-01T10:00:00Z")
    for (const outcome of ["not_tracked", "dismissed", "undone"]) mail(id, "rejection", "2027-01-01T10:00:00Z", outcome)
    raw.prepare("INSERT INTO followups VALUES ('check_in', ?, ?, 'skipped', '2027-01-07T10:00:00+00:00')").run(Number(id), Number(id))
    expect(overview.readLatest()[id].what).toBe("Applied")
  })

  it("names the email, not the stage change it made at the same moment", () => {
    const id = jobIn("applied")
    const { changed_at } = raw.prepare("SELECT changed_at FROM status_history WHERE job_id = ? AND status = 'applied'").get(Number(id)) as { changed_at: string }
    mail(id, "confirmation", changed_at.replace("+00:00", "Z"))
    expect(overview.readLatest()[id].what).toBe("Confirmation email")
  })

  it("says nothing about jobs you haven't applied to", () => {
    expect(overview.readLatest()[jobIn("saved")]).toBeUndefined()
  })
})

describe("people", () => {
  it("lists everyone with their job, and says when its page doesn't exist", () => {
    const add = raw.prepare("INSERT INTO contacts (job_id, name, status, created_at, updated_at) VALUES (?, ?, 'to_message', '', '')")
    add.run(Number(jobIn("saved")), "Ana")
    add.run(Number(fx.extra.excluded), "Sam")
    expect(overview.readPeople().map((p) => [p.name, p.open, p.jobStatus])).toEqual([["Ana", true, "saved"], ["Sam", false, "new"]])
  })

  it("a job's page gets only the people at its company, or one with nearly the name", () => {
    const id = jobIn("applied")
    const { company } = raw.prepare("SELECT company FROM jobs WHERE id = ?").get(Number(id)) as { company: string }
    const other = raw.prepare("SELECT id FROM jobs WHERE company != ? AND status = 'saved' LIMIT 1").get(company) as { id: number }
    const add = raw.prepare("INSERT INTO contacts (job_id, name, status, created_at, updated_at) VALUES (?, ?, 'replied', '', '')")
    add.run(Number(id), "Here")
    add.run(other.id, "Elsewhere")
    expect(overview.readPeopleNear(id).map((p) => p.name)).toEqual(["Here"])
    expect(overview.readPeopleNear("999999")).toEqual([])
  })

  it("gives names only to a page opened on this computer", async () => {
    raw.prepare("INSERT INTO contacts (job_id, name, status, created_at, updated_at) VALUES (?, 'Ana', 'replied', '', '')").run(Number(jobIn("saved")))
    expect((await data.getOverview()).people).toHaveLength(1)
    host = "evil.example"
    await expect(data.getOverview()).rejects.toThrow("not from this app")
    await expect(data.getPeopleNear(jobIn("saved"))).rejects.toThrow("not from this app")
    expect((await actions.addPerson({ jobId: jobIn("saved"), name: "Eve" })).ok).toBe(false)
    expect(count()).toBe(1)
  })
})

describe("adding someone you already wrote to", () => {
  const add = (wrote: unknown, more = {}) => actions.addPerson({ jobId: jobIn("saved"), name: "Rosa Velez", wrote: wrote as { day: string; status: "asked" }, ...more })

  it("keeps the day you wrote, and Home lists the same nudges as People", async () => {
    const r = await add({ day: daysAgo(6), status: "asked" })
    expect(r.ok).toBe(true)
    const [p] = overview.readPeople()
    expect(p).toMatchObject({ name: "Rosa Velez", status: "asked", askedOn: daysAgo(6) })
    await add({ day: today(), status: "asked" })
    await add({ day: daysAgo(9), status: "replied" })
    await add({ day: daysAgo(9), status: "asked" }, { jobId: jobIn("closed") })
    const home = outreach.readFollowups().filter((f) => f.kind === "nudge")
    expect(home).toHaveLength(1)
    expect(nudgesDue(overview.readPeople(), today())).toBe(home.length)
  })

  it("stores the reply without a reply date", async () => {
    await add({ day: daysAgo(3), status: "replied" })
    expect(overview.readPeople()[0]).toMatchObject({ status: "replied", askedOn: daysAgo(3), nudgedOn: null })
  })

  it("refuses a day to come, a made-up day and a made-up status, and stores nothing", async () => {
    const tomorrow = dbm.localDay(new Date(Date.now() + 86_400_000))
    for (const w of [{ day: tomorrow, status: "asked" }, { day: "2026-02-30", status: "asked" }, { day: null, status: "asked" }, { day: today(), status: "referred" }, { day: today() }]) expect((await add(w)).ok, JSON.stringify(w)).toBe(false)
    expect(count()).toBe(0)
  })

  it("Undo takes them off again; without a day they're still To message", async () => {
    const r = await add({ day: today(), status: "asked" })
    expect((await actions.restorePerson({ token: r.undo! })).ok).toBe(true)
    expect(count()).toBe(0)
    await actions.addPerson({ jobId: jobIn("saved"), name: "Ben" })
    expect(overview.readPeople()[0]).toMatchObject({ status: "to_message", askedOn: null })
  })
})
