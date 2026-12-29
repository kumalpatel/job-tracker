// @vitest-environment node
/** Added jobs as lib/data.ts reads them, and the route that asks Python. */
import { chmodSync, readFileSync, writeFileSync } from "node:fs"
import path from "node:path"
import { DatabaseSync } from "node:sqlite"

import { afterAll, beforeAll, expect, it, vi } from "vitest"

import { buildFixtureDb, type FixtureDb } from "./fixtures/db"

vi.mock("next/cache", () => ({ cacheTag: () => {}, cacheLife: () => {}, updateTag: vi.fn() }))
vi.mock("next/server", () => ({ connection: async () => {} }))

let fx: FixtureDb
beforeAll(() => {
  fx = buildFixtureDb()
  process.env.JOB_TRACKER_DB = fx.file
  const c = new DatabaseSync(fx.file)
  const add = c.prepare("INSERT INTO added_jobs (job_id, added_at, link, how, checkable) VALUES (?, '2026-12-19T03:00:00+00:00', NULL, ?, ?)")
  add.run(Number(fx.extra.excluded), "greenhouse", 1)
  add.run(Number(fx.extra.closedUntouched), "text", 0)
  c.prepare("DELETE FROM job_scores WHERE job_id = ?").run(Number(fx.extra.excluded))
  c.close()
}, 60_000)
afterAll(async () => (await import("@/lib/db")).closeDb())

it("always shows an added job, and says why it would be hidden, if it's closed and if it's scored", async () => {
  const { getJobs, getJob } = await import("@/lib/data")
  const { jobExists } = await import("@/lib/db")
  const jobs = new Map((await getJobs()).map((j) => [j.id, j]))
  expect(jobs.get(fx.extra.excluded)).toMatchObject({ unscored: true, added: { on: "2026-12-18", hidden: "senior title", checkable: true, closed: false } })
  expect(jobs.get(fx.extra.closedUntouched)).toMatchObject({ unscored: false, added: { checkable: false, closed: true } })
  expect(jobs.has(fx.extra.duplicate)).toBe(false)
  expect(jobs.get(fx.idOf("gen-28"))?.added).toBeUndefined()
  expect(jobExists(fx.extra.excluded)).toBe(true)
  expect(await getJob(fx.extra.excluded)).not.toBeNull()
})

it("the route: only this app, only the three requests, nothing in the command line or the log", async () => {
  const seen = path.join(fx.dir, "seen.txt")
  const uv = path.join(fx.dir, "uv.sh")
  const { POST } = await import("@/app/api/add-job/route")
  const post = (body: unknown, origin = "http://127.0.0.1:3000") =>
    POST(new Request("http://127.0.0.1:3000/api/add-job", { method: "POST", headers: { host: "127.0.0.1:3000", origin }, body: JSON.stringify(body) }))
  const log = vi.spyOn(console, "error").mockImplementation(() => {})
  const old = process.env.JOB_TRACKER_UV
  process.env.JOB_TRACKER_UV = uv
  try {
    writeFileSync(uv, `#!/bin/sh\necho "$@" > "${seen}"\ncat >> "${seen}.in"\necho '{"state":"cant","why":"gone"}'\n`)
    chmodSync(uv, 0o755)
    expect((await post({ do: "look", link: "https://secret.example" }, "https://evil.example")).status).toBe(403)
    for (const bad of [null, {}, { do: "delete" }, { do: "look" }, { do: "score", id: "1; rm" }]) expect((await post(bad)).status).toBe(400)
    expect(await (await post({ do: "look", link: "https://secret.example", extra: 1 })).json()).toEqual({ state: "cant", why: "gone" })
    expect(readFileSync(seen, "utf8")).toContain("-m job_tracker.add_job --stdin --db")
    expect(readFileSync(seen, "utf8")).not.toContain("secret")
    expect(JSON.parse(readFileSync(`${seen}.in`, "utf8"))).toEqual({ do: "look", link: "https://secret.example" })
    writeFileSync(uv, "#!/bin/sh\necho 'boom https://secret.example' >&2\nexit 3\n")
    expect(await (await post({ do: "look", link: "https://secret.example" })).json()).toEqual({ state: "error" })
    process.env.JOB_TRACKER_UV = "/nonexistent/uv"
    expect(await (await post({ do: "score", id: 1 })).json()).toEqual({ state: "error" })
    expect(JSON.stringify(log.mock.calls)).not.toContain("secret")
  } finally {
    process.env.JOB_TRACKER_UV = old
    log.mockRestore()
  }
})
