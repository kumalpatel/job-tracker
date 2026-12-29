// @vitest-environment node
/**
 * Only the dashboard open on this computer may read or change anything (lib/same-origin.ts): the gate in front
 * of every request (proxy.ts), and behind it every read, action and data route. The sweeps go through whatever
 * the files export, so a new one without the check fails here.
 */
import { readdirSync, readFileSync } from "node:fs"
import path from "node:path"
import { DatabaseSync } from "node:sqlite"

import { NextRequest } from "next/server"
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"

import { buildFixtureDb, type FixtureDb } from "./fixtures/db"

let host = "127.0.0.1:3000"
vi.mock("next/cache", () => ({ cacheTag: () => {}, cacheLife: () => {}, updateTag: vi.fn() }))
vi.mock("next/server", async (orig) => ({ ...(await orig<typeof import("next/server")>()), connection: async () => {} }))
vi.mock("next/headers", () => ({ headers: async () => new Headers({ host }) }))

/** What the start and switch actions would set going. Stubs: nothing can really start here, whatever breaks. */
const going = vi.hoisted(() => vi.fn(() => ({ ok: true })))
vi.mock("@/lib/run", async (orig) => ({ ...(await orig<typeof import("@/lib/run")>()), startRun: going }))
vi.mock("@/lib/schedule", async (orig) => ({ ...(await orig<typeof import("@/lib/schedule")>()), setSchedule: going }))
vi.mock("@/lib/tailor", async (orig) => ({ ...(await orig<typeof import("@/lib/tailor")>()), startTailor: going, startTailorBatch: going, restartQueue: going, kickTailorQueue: going }))
vi.mock("@/lib/email", async (orig) => ({ ...(await orig<typeof import("@/lib/email")>()), startEmailCheck: going, setEmailWatch: going }))
vi.mock("@/lib/outreach", async (orig) => ({ ...(await orig<typeof import("@/lib/outreach")>()), startDrafts: going }))

let fx: FixtureDb
let raw: DatabaseSync
let proxy: typeof import("@/proxy").proxy
let actions: typeof import("@/lib/actions")
let data: typeof import("@/lib/data")
let dbm: typeof import("@/lib/db")

beforeAll(async () => {
  fx = buildFixtureDb()
  process.env.JOB_TRACKER_DB = fx.file
  ;({ proxy } = await import("@/proxy"))
  actions = await import("@/lib/actions")
  data = await import("@/lib/data")
  dbm = await import("@/lib/db")
  raw = new DatabaseSync(fx.file)
}, 60_000)
afterAll(() => {
  raw?.close()
  dbm?.closeDb()
})
beforeEach(() => {
  host = "127.0.0.1:3000"
})

const ask = (url: string, headers: Record<string, string>, method = "GET") => proxy(new NextRequest(`http://localhost:3000${url}`, { method, headers }))
const NONE: Record<string, string> = {}
const LINK: Record<string, string> = { "sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate", "sec-fetch-dest": "document" }

describe("the gate", () => {
  it("lets the dashboard, a typed address, a bookmark and the terminal in, by either name and on any port", () => {
    for (const h of ["127.0.0.1:3000", "localhost:3000", "LOCALHOST:3217", "127.0.0.1:4311", "[::1]:3000", "localhost"])
      for (const site of [NONE, { "sec-fetch-site": "none" }, { "sec-fetch-site": "same-origin" }]) for (const u of ["/", "/applications?view=people", "/api/run"]) expect(ask(u, { host: h, ...site }).status, `${h} ${u}`).toBe(200)
  })

  it("lets a link from an email or another site open a page, and nothing else", () => {
    const me = { host: "127.0.0.1:3000" }
    for (const site of ["cross-site", "same-site"]) {
      for (const u of ["/", "/job/1", "/settings"]) expect(ask(u, { ...me, ...LINK, "sec-fetch-site": site }).status).toBe(200)
      expect(ask("/api/run", { ...me, ...LINK, "sec-fetch-site": site }).status, "a data route").toBe(403)
      expect(ask("/", { ...me, ...LINK, "sec-fetch-site": site, "sec-fetch-dest": "iframe" }).status, "in a frame").toBe(403)
      expect(ask("/", { ...me, "sec-fetch-site": site, "sec-fetch-mode": "cors", "sec-fetch-dest": "empty" }).status, "fetched").toBe(403)
      expect(ask("/", { ...me, "sec-fetch-site": site, "sec-fetch-mode": "no-cors", "sec-fetch-dest": "script" }).status, "as a script").toBe(403)
    }
  })

  it("refuses every other host name, however it's asked", () => {
    for (const h of ["evil.example:3000", "evil.example", "localhost.evil.example:3000", "127.0.0.1.evil.example", "evil@127.0.0.1", "localhost:3000/x", "192.168.1.5:3000", "0.0.0.0:3000", ""])
      for (const u of ["/", "/job/1", "/applications", "/api/email", "/_next/data/x.json", "/anything"]) for (const site of [NONE, { "sec-fetch-site": "same-origin" }, LINK]) expect(ask(u, { host: h, ...site }).status, `${h} ${u}`).toBe(403)
    expect(proxy(new NextRequest("http://localhost:3000/")).status, "no host at all").toBe(403)
  })

  it("lets only the dashboard's own pages change something", () => {
    const post = (headers: Record<string, string>, method = "POST") => ask("/job/1", headers, method).status
    for (const h of ["127.0.0.1:3000", "localhost:3000", "127.0.0.1:3217"]) expect(post({ host: h, origin: `http://${h}`, "sec-fetch-site": "same-origin" }), h).toBe(200)
    expect(post({ host: "127.0.0.1:3000" }), "no origin").toBe(403)
    expect(post({ host: "127.0.0.1:3000", origin: "null" })).toBe(403)
    expect(post({ host: "127.0.0.1:3000", origin: "https://evil.example", ...LINK }), "a form on another site").toBe(403)
    expect(post({ host: "127.0.0.1:3000", origin: "http://127.0.0.1:3219", "sec-fetch-site": "same-site" }), "another port").toBe(403)
    expect(post({ host: "evil.example:3000", origin: "http://evil.example:3000", "sec-fetch-site": "same-origin" }), "a rebound name").toBe(403)
    for (const m of ["PUT", "DELETE", "PATCH", "OPTIONS"]) expect(post({ host: "127.0.0.1:3000" }, m), m).toBe(403)
  })

  it("has no matcher to slip past, and an unknown job is still a 404 page", async () => {
    expect(Object.keys(await import("@/proxy"))).toEqual(["proxy"])
    const to = (u: string) => ask(u, { host: "127.0.0.1:3000" }).headers.get("x-middleware-rewrite")
    expect(to("/job/999999")).toMatch(/_job-not-found$/)
    expect(to("/job/%E0%A4%A")).toMatch(/_job-not-found$/)
    expect(to(`/job/${fx.idOf("gen-28")}`)).toBeNull()
  })
})

describe("behind the gate", () => {
  it("every read refuses another host name", async () => {
    const reads = Object.entries(data).filter(([, v]) => typeof v === "function") as [string, (id: string) => Promise<unknown>][]
    expect(reads.length).toBeGreaterThan(15)
    host = "evil.example:3000"
    for (const [name, read] of reads) await expect(read("1"), name).rejects.toThrow("not from this app")
  })

  it("every action checks, itself or through write()", () => {
    const source = readFileSync(path.resolve("lib/actions.ts"), "utf8")
    const bodies = source.split(/^export async function /m).slice(1)
    expect(bodies.length).toBe(Object.values(actions).filter((v) => typeof v === "function").length)
    for (const b of bodies) expect(b.split(/^}$/m)[0], b.slice(0, 30)).toMatch(/onThisComputer\(await headers\(\)\)|\b(write|emailWrite|outreachWrite)\(/)
  })

  it("actions change nothing for another host name", async () => {
    const saved = raw.prepare("SELECT id FROM jobs WHERE status = 'saved' LIMIT 1").get() as { id: number }
    const jobId = String(saved.id)
    const added = await actions.addPerson({ jobId, name: "Ana" })
    const state = () => JSON.stringify(["jobs", "status_history", "contacts", "app_settings", "posting_opens", "interviews"].map((t) => raw.prepare(`SELECT * FROM ${t}`).all()))
    const before = state()
    host = "evil.example:3000"
    const tries = [
      actions.saveStatus({ jobId, from: "saved", to: "skipped", actionId: "00000000-0000-4000-8000-000000000000" }),
      actions.saveOpened({ jobId }),
      actions.saveSettings({ cutoff: 1 }),
      actions.saveTailorBatch({ on: false }),
      actions.saveSource({ source: "indeed", on: false }),
      actions.addPerson({ jobId, name: "Eve" }),
      actions.removePerson({ id: added.id! }),
      actions.restorePerson({ token: added.undo! }),
      actions.markInterviewedAction({ jobId }),
      actions.startRefresh(),
      actions.startRescore(),
      actions.startTailoring(jobId),
      actions.startTopMatches(),
      actions.startDraftWriting(jobId),
    ]
    for (const r of await Promise.all(tries)) expect(r).toMatchObject({ ok: false, error: "not from this app" })
    // These answer with the state they changed (your email address, the schedule): nothing at all when refused.
    await expect(actions.setDailyRun(false)).rejects.toThrow("not from this app")
    await expect(actions.startEmail()).rejects.toThrow("not from this app")
    await expect(actions.setEmailOn(true)).rejects.toThrow("not from this app")
    await actions.restartTailoring()
    expect(state()).toBe(before)
    expect(going).not.toHaveBeenCalled()
    host = "localhost:3000"
    expect((await actions.removePerson({ id: added.id! })).ok).toBe(true)
  })

  it("every data route refuses another host name and another site", async () => {
    const files = (readdirSync(path.resolve("app/api"), { recursive: true }) as string[]).filter((f) => f.endsWith("route.ts"))
    expect(files.length).toBeGreaterThan(8)
    for (const f of files) {
      const route = (await import(path.resolve("app/api", f))) as Record<string, (req: Request, ctx: unknown) => Promise<Response>>
      for (const method of ["GET", "POST", "PUT", "PATCH", "DELETE"].filter((m) => route[m]))
        for (const headers of [{ host: "evil.example:3000", origin: "http://evil.example:3000", "sec-fetch-site": "same-origin" }, { host: "127.0.0.1:3000", origin: "https://evil.example", "sec-fetch-site": "cross-site" }]) {
          const res = await route[method](new Request("http://localhost:3000/api/x?job=1", { method, headers, ...(method !== "GET" && { body: "{}" }) }), { params: Promise.resolve({ id: "1" }) })
          expect(res.status, `${method} ${f} ${headers.host}`).toBe(403)
        }
    }
  }, 30_000)
})
