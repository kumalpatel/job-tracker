// @vitest-environment node
/**
 * lib/data.ts and lib/actions.ts against a real SQLite file (tests/fixtures/db.ts): what the app
 * shows, how rows become jobs, and that every write lands in the database.
 */
import { DatabaseSync } from "node:sqlite"

import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"

import { buildFixtureDb, type FixtureDb } from "./fixtures/db"
import { FAKE_JOBS } from "./fixtures/fake-data"
import { holdLock } from "./fixtures/hold-lock"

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

  it("splits the degree flag into a short label, first in the list, and the posting's sentence", async () => {
    const id = fx.idOf(FAKE_JOBS.find((j) => j.status === "new")!.id)
    const c = new DatabaseSync(fx.file)
    const before = c.prepare("SELECT red_flags FROM job_scores WHERE job_id = ?").get(id) as { red_flags: string }
    c.prepare("UPDATE job_scores SET red_flags = ? WHERE job_id = ?").run(JSON.stringify(["Asks for 10+ years", "Requires a PhD: “PhD in “hard” sciences: physics”"]), id)
    try {
      const job = (await data.getJobs()).find((j) => j.id === id)!
      expect(job.flags).toEqual(["Requires a PhD", "Asks for 10+ years"])
      expect(job.degree).toEqual({ label: "Requires a PhD", sentence: "PhD in “hard” sciences: physics" })
    } finally {
      c.prepare("UPDATE job_scores SET red_flags = ? WHERE job_id = ?").run(before.red_flags, id)
      c.close()
    }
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
    expect(sources.find((s) => s.name === "Lever")?.check).toEqual({ state: "failed", checked: 1, failed: 1, problems: [{ name: "Co 2", error: "HTTP 503" }], more: 0 })
    expect(sources.find((s) => s.name === "Ashby")?.check).toEqual({ state: "unchecked" })
    expect(sources.find((s) => s.name === "Indeed")?.check).toEqual({ state: "ok", checked: 1 })
    // On by default (Settings hasn't turned it off), but it has no boards to check.
    expect(sources.find((s) => s.name === "Workable")).toMatchObject({ key: "workable", enabled: true, boards: 0, found: 0 })
    expect(sources.find((s) => s.name === "Indeed")).toMatchObject({ key: "indeed", enabled: true, boards: null })
    expect(sources.find((s) => s.name === "Indeed")?.found).toBe(12)
    const resume = await data.getResume()
    expect(resume.fileName).toBe("resume.md")
    expect(resume.skills).toContain("Python")
  })

  it("uses the default aging rule, cutoff and filters until Settings saves others", async () => {
    expect(await data.getSettings()).toMatchObject({
      aging: { olderAfterDays: 3, hideAfterDays: 14 },
      cutoff: 60,
      filters: { maxRequiredYears: null, places: { phoenix_metro: true, tucson: true, prescott: true, casa_grande_maricopa: true }, remote: true },
    })
  })

  it("lists the untouched open jobs hidden only as sales roles, never one you acted on", async () => {
    const [fresh, dup, closed] = FAKE_JOBS.filter((j) => j.status === "new" && !j.repostOf).slice(-3)
    const saved = FAKE_JOBS.find((j) => j.status === "saved")!
    const ids = [fresh, dup, closed, saved].map((j) => Number(fx.idOf(j.id)))
    const c = new DatabaseSync(fx.file)
    const bump = () => c.exec("INSERT INTO app_settings (key, value, updated_at) VALUES ('write_counter', '900', 'x') ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1")
    try {
      for (const id of ids) c.prepare("UPDATE jobs SET excluded_reason = 'sales role' WHERE id = ?").run(id)
      c.prepare("UPDATE jobs SET duplicate_of = ? WHERE id = ?").run(ids[0], ids[1])
      c.prepare("UPDATE jobs SET listing_closed_at = 'x' WHERE id = ?").run(ids[2])
      bump()
      expect((await data.getSettings()).salesHidden).toEqual([{ id: String(ids[0]), title: fresh.title, company: fresh.company }])
      expect(await data.getJob(String(ids[0]))).toBeNull()
      expect((await data.getJob(String(ids[3])))?.status).toBe("saved")
    } finally {
      for (const id of ids) c.prepare("UPDATE jobs SET excluded_reason = NULL, duplicate_of = NULL, listing_closed_at = NULL WHERE id = ?").run(id)
      bump()
      c.close()
    }
  })

  it("counts the untouched open jobs that pass the filters", async () => {
    const c = new DatabaseSync(fx.file)
    const n = (c.prepare(
      "SELECT COUNT(*) AS n FROM jobs WHERE status = 'new' AND duplicate_of IS NULL AND excluded_reason IS NULL AND listing_closed_at IS NULL AND role_family IS NOT NULL",
    ).get() as { n: number }).n
    c.close()
    expect(n).toBeGreaterThan(0)
    expect((await data.getSettings()).passing).toBe(n)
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

  it("saves the aging rule and cutoff sent as a beacon as the page unloads, only from this app", async () => {
    const { POST } = await import("@/app/api/settings/lists/route")
    const send = (body: string, headers: Record<string, string>) =>
      POST(new Request("http://localhost:3000/api/settings/lists", { method: "POST", body, headers: { host: "127.0.0.1:3000", ...headers } }))
    const change = JSON.stringify({ aging: { olderAfterDays: 4, hideAfterDays: 21 }, cutoff: 45 })
    expect((await send(change, { origin: "https://evil.example" })).status).toBe(403)
    expect((await send(change, {})).status).toBe(403)
    expect((await send(change, { origin: "http://127.0.0.1:3000", "sec-fetch-site": "cross-site" })).status).toBe(403)
    expect((await send(change, { origin: "http://evil.example:3000", host: "evil.example:3000" })).status).toBe(403) // rebinding
    expect(await data.getSettings()).toMatchObject({ aging: { olderAfterDays: 3, hideAfterDays: 14 }, cutoff: 60 })
    expect((await send("not json", { origin: "http://127.0.0.1:3000" })).status).toBe(400)
    expect((await send(JSON.stringify({ cutoff: "high" }), { origin: "http://127.0.0.1:3000" })).status).toBe(400)
    expect((await send("[1,2]", { origin: "http://127.0.0.1:3000" })).status).toBe(400)
    expect((await send(JSON.stringify({ aging: { olderAfterDays: 4 } }), { origin: "http://127.0.0.1:3000" })).status).toBe(400)
    expect((await send(change, { origin: "http://127.0.0.1:3000", "sec-fetch-site": "same-origin" })).status).toBe(200)
    expect(await data.getSettings()).toMatchObject({ aging: { olderAfterDays: 4, hideAfterDays: 21 }, cutoff: 45 })
    // Kept sane, like the action.
    expect((await send(JSON.stringify({ cutoff: 140 }), { origin: "http://127.0.0.1:3000" })).status).toBe(200)
    expect((await data.getSettings()).cutoff).toBe(100)
    expect((await actions.saveSettings({ aging: { olderAfterDays: 3, hideAfterDays: 14 }, cutoff: 60 })).ok).toBe(true)
  })
})

describe("filters and sources", () => {
  const defaults = { maxRequiredYears: null, places: { phoenix_metro: true, tucson: true, prescott: true, casa_grande_maricopa: true }, remote: true, worthMoving: true }
  const stored = (key: string) => {
    const c = new DatabaseSync(fx.file)
    const r = c.prepare("SELECT value FROM app_settings WHERE key = ?").get(key) as { value: string } | undefined
    c.close()
    return r ? JSON.parse(r.value) : undefined
  }

  it("saves the filters in the shape Python reads, and reads them back", async () => {
    const f = { maxRequiredYears: 3, places: { phoenix_metro: true, tucson: false, prescott: true, casa_grande_maricopa: true }, remote: false, worthMoving: false }
    expect(await actions.saveFilters({ filters: f })).toEqual({ ok: true })
    expect(stored("filters")).toEqual({
      max_required_years: 3,
      places: { phoenix_metro: true, tucson: false, prescott: true, casa_grande_maricopa: true },
      remote: false,
      worth_moving: false,
    })
    expect((await data.getSettings()).filters).toEqual(f)
    expect((await actions.saveFilters({ filters: defaults })).ok).toBe(true)
  })

  it("refuses filters that aren't the right shape", async () => {
    const bad: unknown[] = [
      undefined,
      { ...defaults, maxRequiredYears: 31 }, // past what Python accepts
      { ...defaults, maxRequiredYears: 2.5 },
      { ...defaults, maxRequiredYears: -1 },
      { ...defaults, maxRequiredYears: "3" },
      { ...defaults, remote: "yes" },
      { ...defaults, worthMoving: "yes" },
      { ...defaults, places: { phoenix_metro: "yes" } },
      { ...defaults, places: { phoenix_metro: true, tucson: true, prescott: true, mars: true } },
    ]
    for (const filters of bad) expect((await actions.saveFilters({ filters } as never)).ok).toBe(false)
  })

  it("saves a change from a page loaded before Casa Grande & Maricopa and Worth moving for, keeping those as stored", async () => {
    const off = { ...defaults, places: { ...defaults.places, casa_grande_maricopa: false }, worthMoving: false }
    expect((await actions.saveFilters({ filters: off })).ok).toBe(true)
    const oldTab = { maxRequiredYears: null, remote: false, places: { phoenix_metro: true, tucson: false, prescott: true } }
    expect((await actions.saveFilters({ filters: oldTab } as never)).ok).toBe(true)
    expect(stored("filters")).toEqual({
      max_required_years: null,
      places: { phoenix_metro: true, tucson: false, prescott: true, casa_grande_maricopa: false },
      remote: false,
      worth_moving: false,
    })
    expect((await actions.saveFilters({ filters: defaults })).ok).toBe(true)
  })

  it("reads a broken stored value as the defaults, as Python does", async () => {
    const c = new DatabaseSync(fx.file)
    c.prepare("INSERT OR REPLACE INTO app_settings (key, value, updated_at) VALUES ('filters', '{\"remote\": 1, \"max_required_years\": 99}', 'x')").run()
    c.prepare("INSERT OR REPLACE INTO app_settings (key, value, updated_at) VALUES ('write_counter', '999', 'x')").run()
    c.close()
    expect((await data.getSettings()).filters).toEqual(defaults)
    expect((await actions.saveFilters({ filters: defaults })).ok).toBe(true)
  })

  it("says a re-score is due while the saved filters aren't the ones the jobs were filtered with", async () => {
    const put = (key: string, value: string) => {
      const c = new DatabaseSync(fx.file)
      c.prepare("INSERT OR REPLACE INTO app_settings (key, value, updated_at) VALUES (?, ?, 'x')").run(key, value)
      c.prepare("UPDATE app_settings SET value = CAST(CAST(value AS INTEGER) + 1 AS TEXT) WHERE key = 'write_counter'").run()
      c.close()
    }
    expect((await data.getSettings()).filtersPending).toBe(true) // saved by the tests above, never re-filtered
    const saved = stored("filters")
    put("filters_applied", JSON.stringify(JSON.stringify(saved)))
    expect((await data.getSettings()).filtersPending).toBe(false)
    expect((await actions.saveFilters({ filters: { ...defaults, remote: false } })).ok).toBe(true)
    expect((await data.getSettings()).filtersPending).toBe(true)
    expect((await actions.saveFilters({ filters: defaults })).ok).toBe(true)
  })

  it("names the Indeed searches the filters leave", async () => {
    const indeed = async () => (await data.getSources()).find((s) => s.key === "indeed")?.what
    expect(await indeed()).toBe("Search: tech roles near Phoenix, and remote in the US")
    expect((await actions.saveFilters({ filters: { ...defaults, remote: false } })).ok).toBe(true)
    expect(await indeed()).toBe("Search: tech roles near Phoenix (Remote (US) is off)")
    // Casa Grande & Maricopa keeps the Phoenix search: its 50 miles reach both towns.
    const noMetro = { phoenix_metro: false, tucson: true, prescott: true, casa_grande_maricopa: true }
    expect((await actions.saveFilters({ filters: { ...defaults, places: noMetro } })).ok).toBe(true)
    expect(await indeed()).toBe("Search: remote tech roles in the US, and tech roles near Phoenix to reach Casa Grande & Maricopa")
    expect((await actions.saveFilters({ filters: { ...defaults, remote: false, places: noMetro } })).ok).toBe(true)
    expect(await indeed()).toBe("Search: tech roles near Phoenix, to reach Casa Grande & Maricopa (Remote (US) is off)")
    // Casa Grande & Maricopa off doesn't change the Phoenix metro's wording.
    expect((await actions.saveFilters({ filters: { ...defaults, places: { ...defaults.places, casa_grande_maricopa: false } } })).ok).toBe(true)
    expect(await indeed()).toBe("Search: tech roles near Phoenix, and remote in the US")
    const noPhoenixSearch = { ...noMetro, casa_grande_maricopa: false }
    expect((await actions.saveFilters({ filters: { ...defaults, places: noPhoenixSearch } })).ok).toBe(true)
    expect(await indeed()).toBe("Search: remote tech roles in the US (Phoenix Metro and Casa Grande & Maricopa are off)")
    expect((await actions.saveFilters({ filters: { ...defaults, remote: false, places: noPhoenixSearch } })).ok).toBe(true)
    expect(await indeed()).toBe("Not searched: Phoenix Metro, Casa Grande & Maricopa and Remote (US) are all off")
    expect((await actions.saveFilters({ filters: defaults })).ok).toBe(true)
  })

  it("saves the beacon sent as Settings unloads, only from this app", async () => {
    const { POST } = await import("@/app/api/settings/filters/route")
    // Next's request URL says localhost even at 127.0.0.1: the Host header is what the browser asked for.
    const send = (body: string, headers: Record<string, string>) =>
      POST(new Request("http://localhost:3000/api/settings/filters", { method: "POST", body, headers: { host: "127.0.0.1:3000", ...headers } }))
    const f = { ...defaults, remote: false }
    expect((await send(JSON.stringify({ filters: f }), { origin: "https://evil.example" })).status).toBe(403)
    expect((await send(JSON.stringify({ filters: f }), {})).status).toBe(403)
    expect((await send(JSON.stringify({ filters: f }), { origin: "http://127.0.0.1:3000", "sec-fetch-site": "cross-site" })).status).toBe(403)
    expect((await send(JSON.stringify({ filters: f }), { origin: "http://localhost:3000" })).status).toBe(403) // not the host asked for
    expect((await send(JSON.stringify({ filters: f }), { origin: "http://evil.example:3000", host: "evil.example:3000" })).status).toBe(403) // rebinding
    expect((await send(JSON.stringify({ filters: f }), { origin: "null" })).status).toBe(403)
    expect(stored("filters").remote).toBe(true)
    expect((await send("not json", { origin: "http://127.0.0.1:3000" })).status).toBe(400)
    expect((await send(JSON.stringify({ filters: { remote: false } }), { origin: "http://127.0.0.1:3000" })).status).toBe(400)
    const ok = await send(JSON.stringify({ filters: f }), { origin: "http://127.0.0.1:3000", "sec-fetch-site": "same-origin" })
    expect(ok.status).toBe(200)
    expect(stored("filters").remote).toBe(false)
    expect((await data.getSettings()).filtersPending).toBe(true) // the next visit re-scores it
    expect((await actions.saveFilters({ filters: defaults })).ok).toBe(true)
  })

  it("turns a source off and on, one at a time, and never the last one", async () => {
    expect(await actions.saveSource({ source: "lever", on: false })).toEqual({ ok: true })
    expect(stored("sources")).toEqual({ greenhouse: true, lever: false, ashby: true, workable: true, workday: true, indeed: true })
    expect((await data.getSources()).find((s) => s.key === "lever")?.enabled).toBe(false)
    for (const s of ["greenhouse", "ashby", "workable", "workday"] as const) expect((await actions.saveSource({ source: s, on: false })).ok).toBe(true)
    expect(await actions.saveSource({ source: "indeed", on: false })).toEqual({ ok: false, error: "keep at least one source on" })
    expect(stored("sources").indeed).toBe(true)
    for (const s of ["greenhouse", "lever", "ashby", "workable", "workday"] as const) expect((await actions.saveSource({ source: s, on: true })).ok).toBe(true)
    expect((await actions.saveSource({ source: "linkedin" as never, on: false })).ok).toBe(false)
    expect((await actions.saveSource({ source: "lever", on: "no" as never })).ok).toBe(false)
  })
})

describe("Workday in Settings", () => {
  const workday = async () => (await data.getSources()).find((s) => s.key === "workday")!
  let id = 0
  beforeAll(() => {
    const c = new DatabaseSync(fx.file)
    const add = c.prepare("INSERT INTO companies (name, ats, slug, added_via, created_at, blocked_runs, paused_at) VALUES (?, 'workday', ?, 'seed', 't', ?, ?)")
    add.run("Intel", "intel.wd1/External", 0, null)
    id = Number(add.run("Boeing", "boeing.wd1/EXTERNAL_CAREERS", 3, "2026-12-18T14:00:00+00:00").lastInsertRowid)
    c.prepare(
      "INSERT INTO run_sources (run_id, company_id, source, started_at, duration_ms, ok, jobs_found, complete, note) VALUES (1, (SELECT id FROM companies WHERE name = 'Intel'), 'workday', 't', 5, 1, 40, 0, 'stopped at this app''s limit of 60 pages')",
    ).run()
    c.close()
  })

  it("counts the career sites, names the paused one, and says what was read only in part", async () => {
    expect(await workday()).toEqual({
      key: "workday",
      name: "Workday",
      what: "2 company career sites · Arizona and remote jobs only",
      enabled: true,
      boards: 2,
      found: 40,
      check: { state: "ok", checked: 1 },
      paused: [{ id, name: "Boeing", again: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/) }],
      partly: [{ name: "Intel", error: "stopped at this app's limit of 60 pages" }],
    })
  })

  it("doesn't name a paused company twice on the run that paused it", async () => {
    const c = new DatabaseSync(fx.file)
    c.prepare("INSERT INTO run_sources (run_id, company_id, source, started_at, duration_ms, ok, error) VALUES (1, ?, 'workday', 't', 5, 0, 'the site refused us (HTTP 403)')").run(id)
    c.close()
    expect((await workday()).check).toEqual({ state: "partial", checked: 2, failed: 1, problems: [], more: 0 })
  })

  it("turns a paused company back on with its count at zero", async () => {
    expect(await actions.resumeCompany({ id })).toEqual({ ok: true })
    // It goes first in the next check, even if its site already blocked one today (job_tracker/due.py).
    expect((await workday()).waiting).toEqual({ names: ["Boeing"], more: 0 })
    expect(peek("SELECT blocked_runs, paused_at FROM companies WHERE id = ?", id)).toEqual([{ blocked_runs: 0, paused_at: null }])
    expect((await workday()).paused).toBeUndefined()
    expect(await actions.resumeCompany({ id })).toEqual({ ok: true }) // a second click, or another tab
    expect((await actions.resumeCompany({ id: 99999 })).ok).toBe(false)
    for (const bad of [0, 1.5, "1", undefined]) expect((await actions.resumeCompany({ id: bad as never })).ok).toBe(false)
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

describe("parseFilters", () => {
  it("reads a place missing from a saved value as on, as Python does", async () => {
    const { parseFilters } = await import("@/lib/filters")
    const saved = { max_required_years: null, places: { phoenix_metro: true, tucson: false, prescott: true }, remote: true }
    expect(parseFilters(saved).places).toEqual({ phoenix_metro: true, tucson: false, prescott: true, casa_grande_maricopa: true })
    expect(parseFilters({ places: { casa_grande_maricopa: false } }).places.casa_grande_maricopa).toBe(false)
  })
})

describe("the tailor queue (TAILORING_SPEC §5)", () => {
  // Jobs no other test here touches: new, scored, not reposts, from the end of the list.
  const fresh = FAKE_JOBS.filter((j) => j.status === "new" && !j.repostOf).slice(-6)
  const idAt = (i: number) => fx.idOf(fresh[i].id)
  const queued = () => peek<{ job_id: number }>("SELECT job_id FROM tailor_queue ORDER BY job_id").map((r) => String(r.job_id))
  const status = (id: string) => peek<{ status: string }>("SELECT status FROM jobs WHERE id = ?", Number(id))[0].status
  const write = (sql: string, ...args: (string | number)[]) => {
    const c = new DatabaseSync(fx.file)
    try {
      return c.prepare(sql).run(...args)
    } finally {
      c.close()
    }
  }

  it("Save queues the job; Skip from To apply takes it out", async () => {
    const id = idAt(0)
    expect((await actions.saveStatus({ jobId: id, from: "new", to: "saved", actionId: uuid() })).ok).toBe(true)
    expect(queued()).toContain(id)
    expect((await actions.saveStatus({ jobId: id, from: "saved", to: "skipped", actionId: uuid() })).ok).toBe(true)
    expect(queued()).not.toContain(id)
  })

  it("Undo of the save takes it out; Undo of a Skip back into To apply queues it again", async () => {
    const id = idAt(1)
    const save = uuid()
    expect((await actions.saveStatus({ jobId: id, from: "new", to: "saved", actionId: save })).ok).toBe(true)
    expect(await actions.undoActions({ jobId: id, actionIds: [save], expect: "saved", restoreTo: "new" })).toEqual({ ok: true })
    expect(queued()).not.toContain(id)
    const again = uuid()
    const skip = uuid()
    await actions.saveStatus({ jobId: id, from: "new", to: "saved", actionId: again })
    await actions.saveStatus({ jobId: id, from: "saved", to: "skipped", actionId: skip })
    expect(queued()).not.toContain(id)
    expect(await actions.undoActions({ jobId: id, actionIds: [skip], expect: "skipped", restoreTo: "saved" })).toEqual({ ok: true })
    expect(status(id)).toBe("saved")
    expect(queued()).toContain(id)
  })

  it("Applied and Close take it out", async () => {
    const id = idAt(2)
    await actions.saveStatus({ jobId: id, from: "new", to: "saved", actionId: uuid() })
    await actions.saveStatus({ jobId: id, from: "saved", to: "applied", actionId: uuid() })
    expect(queued()).not.toContain(id)
  })

  it("never queues a job that's tailored already, or failed the fact check or one page", async () => {
    const [tailored, factCheck, plainError] = [idAt(3), idAt(4), idAt(5)]
    write("INSERT INTO applications (job_id, folder, created_at, updated_at) VALUES (?, 'applications/queue-test', 't', 't')", Number(tailored))
    const b = Number(write("INSERT INTO tailor_batches (trigger, started_at, state, total) VALUES ('save', 't', 'done', 2)").lastInsertRowid)
    const fail = "INSERT INTO tailor_batch_jobs (batch_id, job_id, position, outcome, error, finished_at) VALUES (?, ?, ?, 'failed', ?, 't')"
    write(fail, b, Number(factCheck), 1, JSON.stringify({ kind: "fact_check", message: "m" }))
    write(fail, b, Number(plainError), 2, JSON.stringify({ kind: "error", message: "m" }))
    for (const id of [tailored, factCheck, plainError]) await actions.saveStatus({ jobId: id, from: "new", to: "saved", actionId: uuid() })
    expect(queued()).not.toContain(tailored)
    expect(queued()).not.toContain(factCheck)
    expect(queued()).toContain(plainError) // may go away: tried again
    const resumes = await data.getToApplyResumes()
    expect(resumes[tailored].status).toBe("ready")
    expect(resumes[factCheck].status).toBe("failed")
    expect(resumes[plainError].status).toBe("waiting")
  })

  it("with the switch off, a save doesn't queue, and turning it off empties the queue", async () => {
    expect(queued().length).toBeGreaterThan(0)
    expect((await actions.saveTailorBatch({ on: false })).ok).toBe(true)
    expect(queued()).toEqual([])
    const id = idAt(0)
    await actions.undoActions({ jobId: id, actionIds: peek<{ action_id: string }>("SELECT action_id FROM status_history WHERE job_id = ? AND status = 'skipped'", Number(id)).map((r) => r.action_id), expect: "skipped", restoreTo: "saved" })
    expect(status(id)).toBe("saved")
    expect(queued()).toEqual([])
    expect((await actions.saveTailorBatch({ on: true })).ok).toBe(true)
  })
})

// Last: it moves a job the tests above count on.
describe("saving while a run is writing", () => {
  const status = (id: string) => peek<{ status: string }>("SELECT status FROM jobs WHERE id = ?", id)[0].status

  it("waits for a lock held for 2 seconds, then saves", async () => {
    const job = (await data.getJobs()).find((j) => j.status === "new" && !j.repostOf)!
    const { released } = await holdLock(fx.file, 2000)
    const started = Date.now()
    expect(await actions.saveStatus({ jobId: job.id, from: "new", to: "skipped", actionId: uuid() })).toEqual({ ok: true })
    expect(Date.now() - started).toBeGreaterThan(1000) // it really waited
    await released
    expect(status(job.id)).toBe("skipped")
  }, 15_000)

  it("gives up after 5 seconds, says why, and changes nothing", async () => {
    const job = (await data.getJobs()).find((j) => j.status === "new" && !j.repostOf)!
    const { released } = await holdLock(fx.file, 7000)
    const started = Date.now()
    expect(await actions.saveStatus({ jobId: job.id, from: "new", to: "skipped", actionId: uuid() })).toEqual({ ok: false, error: "the database is busy with a run" })
    expect(Date.now() - started).toBeGreaterThanOrEqual(4500)
    await released
    expect(status(job.id)).toBe("new")
  }, 20_000)
})
