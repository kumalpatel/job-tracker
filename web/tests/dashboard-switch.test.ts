// @vitest-environment node
/**
 * ./dashboard from start to finish (scripts/dashboard.mts), in a made-up project whose "next" is a few lines and
 * with a stand-in for launchctl: nothing is ever loaded into the real launchd, and no real port or data is used.
 */
import { spawn, spawnSync } from "node:child_process"
import { chmodSync, cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, readlinkSync, realpathSync, rmSync, writeFileSync } from "node:fs"
import os from "node:os"
import path from "node:path"

import { afterAll, beforeAll, expect, it } from "vitest"

const PORT = 4391
const tmp = realpathSync(mkdtempSync(path.join(os.tmpdir(), "dashboard switch-")))
const web = path.join(tmp, "project", "web")
const live = path.join(tmp, "live", "dashboard")

/** Fails to build when app/page.txt says so, and stops at once (or never answers) when it says that. */
const NEXT = `
const fs = require("fs"), page = fs.readFileSync("app/page.txt", "utf8")
if (process.argv[2] === "build") { if (page === "broken") { console.log("page.txt: not a page"); process.exit(1) } process.exit(0) }
if (page === "crashes") process.exit(7)
const at = (f) => process.argv[process.argv.indexOf(f) + 1]
require("http").createServer((q, s) => { if (page !== "hangs") s.end(page) }).listen(Number(at("-p")), page === "open" ? "0.0.0.0" : at("-H"))
`
/** bootstrap starts the plist's command, bootout stops it, print says what's there. */
const LAUNCHCTL = `#!${process.execPath}
const fs = require("fs"), { spawn, execFileSync } = require("child_process"), file = ${JSON.stringify(path.join(tmp, "launchd.json"))}, [verb, , plist] = process.argv.slice(2)
const pid = fs.existsSync(file) ? Number(fs.readFileSync(file, "utf8")) : 0, alive = () => { try { process.kill(pid, 0); return true } catch { return false } }
if (verb === "print") { if (!pid) process.exit(113); console.log(alive() ? "\\tpid = " + pid : "\\tlast exit code = 7") }
if (verb === "bootout") { if (alive()) process.kill(pid); fs.rmSync(file, { force: true }) }
if (verb === "bootstrap") {
  const p = JSON.parse(execFileSync("/usr/bin/plutil", ["-convert", "json", "-o", "-", plist], { encoding: "utf8" }))
  const c = spawn(p.ProgramArguments[0], p.ProgramArguments.slice(1), { cwd: p.WorkingDirectory, env: p.EnvironmentVariables, stdio: "ignore", detached: true }); fs.writeFileSync(file, String(c.pid)); c.unref()
}
`
function dashboard(command: string, extra: Record<string, string> = {}) {
  const env = { ...process.env, JOB_TRACKER_DASHBOARD_TEST: path.join(tmp, "live"), JOB_TRACKER_DASHBOARD_PORT: String(PORT), JOB_TRACKER_DASHBOARD_LAUNCHCTL: path.join(tmp, "launchctl"), JOB_TRACKER_DB: path.join(tmp, "data", "x.db"), ...extra }
  const r = spawnSync(process.execPath, [path.join(web, "scripts", "dashboard.mts"), command], { env, encoding: "utf8" })
  return { code: r.status, out: r.stdout + r.stderr }
}
const page = (text: string) => writeFileSync(path.join(web, "app", "page.txt"), text)
/** A new connection each time: fetch would reuse one to the server that was just replaced. */
const answer = () => {
  const r = spawnSync("/usr/bin/curl", ["-s", "-m", "5", `http://127.0.0.1:${PORT}/`], { encoding: "utf8" })
  return r.status === 0 ? r.stdout : null
}
const current = () => path.basename(readlinkSync(path.join(live, "current")))
const versions = () => readdirSync(path.join(live, "versions"))

beforeAll(() => {
  mkdirSync(path.join(web, "app"), { recursive: true })
  mkdirSync(path.join(web, "node_modules", "next", "dist", "bin"), { recursive: true })
  mkdirSync(path.join(tmp, "data"))
  cpSync("scripts", path.join(web, "scripts"), { recursive: true })
  writeFileSync(path.join(web, "node_modules", "next", "dist", "bin", "next"), NEXT)
  for (const f of ["package-lock.json", "node_modules/.package-lock.json"]) writeFileSync(path.join(web, f), "{}")
  writeFileSync(path.join(tmp, "launchctl"), LAUNCHCTL)
  chmodSync(path.join(tmp, "launchctl"), 0o755)
})
afterAll(() => {
  dashboard("stop")
  rmSync(tmp, { recursive: true, force: true })
})

it.runIf(process.platform === "darwin")("builds, switches, goes back when it must, and says so", async () => {
  // Someone else on the port: built, but nothing is started or stopped.
  page("one")
  const other = spawn(process.execPath, ["-e", `require("http").createServer((q, s) => s.end("other")).listen(${PORT}, "127.0.0.1", () => console.log("up"))`], { stdio: ["ignore", "pipe", "ignore"] })
  await new Promise((r) => other.stdout.once("data", r))
  expect(dashboard("start").out).toContain("no finished version")
  let r = dashboard("update")
  expect([r.code, r.out]).toEqual([1, expect.stringMatching(/Built, but not running yet\. Port 4391 is in use by .* process \d+/)])
  expect(answer()).toBe("other")
  other.kill()
  await new Promise((done) => other.once("exit", done))

  r = dashboard("start")
  expect(r.out).toMatch(/Started: the version built .*\nThe code hasn't changed/)
  expect(answer()).toBe("one")
  const one = current()

  // A failed build says why and changes nothing.
  page("broken")
  r = dashboard("update")
  expect([r.code, r.out]).toEqual([1, expect.stringMatching(/The build failed:[^]*page\.txt: not a page[^]*Nothing changed: the version built .* is still running/)])
  expect([answer(), versions()]).toEqual(["one", [one]])
  expect(dashboard("status").out).toMatch(/Running at .*\nThe code has changed since it was built \(1 file: app\/page\.txt\)/)

  // Builds, but doesn't run, or would be open to the network: back to the last one that worked.
  for (const [bad, why] of [["crashes", /it keeps stopping \(last exit code: 7\)/], ["open", /it listened on \*, not only on 127\.0\.0\.1/]] as const) {
    page(bad)
    r = dashboard("update")
    expect([r.code, r.out]).toEqual([1, expect.stringMatching(why)])
    expect(r.out).toContain("Went back: the version built")
    expect([answer(), current(), versions()]).toEqual(["one", one, [one]])
  }

  page("two")
  expect(dashboard("update").out).toContain("Updated: the version built")
  expect(answer()).toBe("two")
  expect(versions()).toEqual([one, current()]) // the one before is kept

  // A lock left behind by something else's process number is taken over.
  writeFileSync(path.join(live, "busy"), String(process.pid))
  expect(dashboard("off").out).toMatch(/won't start by itself .* still running now/)
  const login = path.join(tmp, "live", "LaunchAgents", `local.job-tracker.dashboard-test-${PORT}.plist`)
  expect(existsSync(login)).toBe(false)
  expect(dashboard("stop").out).toContain("Stopped. Start it with")
  expect(answer()).toBeNull()
  expect(dashboard("status")).toEqual({ code: 1, out: expect.stringMatching(/Not running\.[^]*log in: no/) })
  dashboard("start")
  expect(existsSync(login), "off stays off").toBe(false)
  expect(dashboard("on").out).toContain("starts by itself")
  expect(readFileSync(login, "utf8")).toContain("<string>127.0.0.1</string>")
}, 120_000)

it("test mode never uses your database or port", () => {
  const wrong: Record<string, string>[] = [{ JOB_TRACKER_DB: "" }, { JOB_TRACKER_DASHBOARD_PORT: "3000" }, { JOB_TRACKER_DASHBOARD_PORT: "x" }]
  for (const extra of wrong) expect(dashboard("status", extra).out).toContain("Test mode needs its own")
})
