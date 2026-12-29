// @vitest-environment node
/** The everyday dashboard's command and log (scripts/dashboard.mts, scripts/dashboard-log.mts): what doesn't need launchd. */
import { chmodSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs"
import os from "node:os"
import path from "node:path"
import { spawnSync } from "node:child_process"
import { afterAll, describe, expect, it } from "vitest"

import { append, clean } from "@/scripts/dashboard-log.mjs"
import { agentPath, changedFiles, hashes, isBuilt, notInstalled, plist, which } from "@/scripts/dashboard.mjs"

const tmp = mkdtempSync(path.join(os.tmpdir(), "dashboard-test-"))
afterAll(() => rmSync(tmp, { recursive: true, force: true }))

describe("the log", () => {
  it("keeps where it went wrong, the kind of error and the line of code", () => {
    expect(clean("[actions] write failed: Error: database is locked")).toBe("[actions] write failed: Error, database is locked")
    expect(clean("[tailor] the queue worker didn't start: spawn uv ENOENT")).toBe("[tailor] the queue worker didn't start: ENOENT, spawn uv")
    expect(clean("    at saveStatus (/Users/alex/Library/Application Support/x/.next/server/chunks/ssr/a_b.js:12:345)")).toBe("    at saveStatus (a_b.js:12:345)")
    expect(clean("\u001b[31m⨯\u001b[0m TypeError: Cannot read 'Ana Lopez'")).toBe("TypeError")
    expect(clean("   ▲ Next.js 16.5.3")).toBe("▲ Next.js 16.5.3")
  })

  it("never keeps names, emails, links or anything else it doesn't know", () => {
    const secrets = ["Ana Lopez", "ana.lopez@example.com", "https://jobs.example.com/acme/123?token=abc", "/Users/alex/secret.txt"]
    for (const s of secrets)
      for (const line of [s, `Error: ${s}`, `[email] couldn't read ${s}`, `[actions] write failed: Error: no such column: ${s}`, `[x] ${s}`, `  at ${s}`, `    at f (${s}:1:2)`, `- Local: ${s}`, `[actions] note: ${s.toLowerCase()}`, `[ana] ${s}`, `[actions] ${s.toLowerCase()}: x`, `    at Ana.Lopez (https://x.io/jobs/ana-lopez.js:1:2)`, `    at AnaLopez node:ana@example.com:1:2`, `AnaLopezError: ${s}`]) {
        const kept = clean(line) ?? ""
        for (const bit of ["ana", "lopez", "@", "://", "example", "acme", "token", "/users", "alex"]) expect(kept.toLowerCase(), `${line} → ${kept}`).not.toContain(bit)
      }
    expect(clean("[inbox] mail from ana lopez")).toBeNull()
    expect(clean("[tailor] mail from ana lopez")).toBe("[tailor] (details left out)")
  })

  it("knows the wording of every line the app logs", () => {
    const calls = ["lib", "app"].flatMap((d) => (readdirSync(d, { recursive: true }) as string[]).filter((f) => /\.tsx?$/.test(f)).flatMap((f) => [...readFileSync(path.join(d, f), "utf8").matchAll(/console\.\w+\(["`]([^"`$(]*)/g)].map((m) => m[1])))
    expect(calls.length).toBeGreaterThan(15)
    for (const c of calls) expect(clean(`${c.trim().replace(/^(\[add-job\])$/, "$1 read failed:")} spawn uv ENOENT`), c).toMatch(/^\[[a-z-]+\] [a-z][a-z' -]+: ENOENT, spawn uv$/)
  })

  it("stays small and readable only by you, and keeps the newest lines", () => {
    const file = path.join(tmp, "logs", "dashboard.log")
    for (let i = 0; i < 400; i++) append(file, [`line ${i}`], 4000)
    const text = readFileSync(file, "utf8")
    expect(text.length).toBeLessThanOrEqual(4000)
    expect(text).toContain("line 399\n")
    expect(text).toMatch(/^\d{4}-\d\d-\d\dT[\d:]+Z line /)
    expect(statSync(file).mode & 0o777).toBe(0o600)
  })

  it("catches everything a server prints, and why it crashed", () => {
    const file = path.join(tmp, "crash.log")
    const script = `console.log("Ana Lopez <ana@example.com>"); console.error("[actions] write failed:", new Error("database is locked")); setTimeout(() => { throw new TypeError("https://example.com/ana") }, 10)`
    const r = spawnSync(process.execPath, ["--import", "./scripts/dashboard-log.mts", "-e", script], { cwd: path.resolve("."), env: { ...process.env, JOB_TRACKER_DASHBOARD_LOG: file }, encoding: "utf8" })
    expect(r.status).toBe(1)
    expect(r.stdout).toBe("")
    const text = readFileSync(file, "utf8")
    expect(text).toContain("[actions] write failed: Error, database is locked")
    expect(text).toMatch(/crashed:\n.*TypeError\n/)
    expect(text).toContain("stopped (exit 1)")
    expect(text).not.toMatch(/ana|example/i)
  })
})

describe("the LaunchAgent", () => {
  const file = plist({ label: "l", node: "/opt/homebrew/bin/node", current: "/a & b/current", port: 3000, env: { PATH: "/x", JOB_TRACKER_DB: "/d<b" } })
  it("listens on this computer only, starts at login and comes back after a crash", () => {
    expect(file).toMatch(/<string>-H<\/string>\s*<string>127\.0\.0\.1<\/string>\s*<string>-p<\/string>\s*<string>3000<\/string>/)
    expect(file).toMatch(/<key>KeepAlive<\/key>\s*<true\/>/)
    expect(file).toMatch(/<key>RunAtLoad<\/key>\s*<true\/>/)
    expect(file).not.toMatch(/<string>dev<\/string>|--inspect/)
    expect(file).toContain("<string>/a &amp; b/current</string>")
    expect(file).toContain("<string>/d&lt;b</string>")
  })

  it("names the folders uv, claude and xelatex are in, and says what's missing", () => {
    for (const [dir, name] of [["one", "uv"], ["two", "claude"], ["three", "node"]]) {
      mkdirSync(path.join(tmp, dir), { recursive: true })
      writeFileSync(path.join(tmp, dir, name), "")
      chmodSync(path.join(tmp, dir, name), 0o755)
    }
    const got = agentPath(`relative:${tmp}/none:${tmp}/one:${tmp}/two:${tmp}/three`)
    expect(got.path).toBe(`${tmp}/one:${tmp}/two:${tmp}/three:/usr/bin:/bin:/usr/sbin:/sbin`)
    expect(got.missing).toEqual(["xelatex"])
    // Node's folder has a uv as well: the terminal's comes first, not the one beside Node.
    writeFileSync(path.join(tmp, "three", "uv"), "")
    chmodSync(path.join(tmp, "three", "uv"), 0o755)
    const both = agentPath(`${tmp}/one/:${tmp}/two:${tmp}/three`)
    expect(which("uv", both.path)).toBe(`${tmp}/one/uv`)
  })
})

describe("has the code changed", () => {
  it("counts what's in a build, not tests, tools or packages", () => {
    for (const f of ["app/page.tsx", "lib/data.ts", "proxy.ts", "package-lock.json", "next.config.ts", "scripts/dashboard-log.mts", "public/a.svg"]) expect(isBuilt(f), f).toBe(true)
    for (const f of ["tests/a.test.ts", "e2e/a.spec.ts", "node_modules/next/x.js", ".next/BUILD_ID", ".next-e2e/x", "scripts/dashboard.mts", "tsconfig.tsbuildinfo", "README.md", "app/.DS_Store", ".env.local", "key.pem"]) expect(isBuilt(f), f).toBe(false)
  })
  it("notices packages that were never installed", () => {
    const wanted = { packages: { "": {}, "node_modules/next": { version: "2" }, "node_modules/a": { version: "1" }, "node_modules/linux-only": { version: "1", optional: true } } }
    expect(notInstalled(wanted, { packages: { "node_modules/next": { version: "1" }, "node_modules/a": { version: "1" } } })).toEqual(["next"])
  })
  it("names files changed, added and removed", () => {
    const web = path.join(tmp, "web")
    mkdirSync(path.join(web, "lib"), { recursive: true })
    writeFileSync(path.join(web, "lib", "a.ts"), "1")
    writeFileSync(path.join(web, "lib", "b.ts"), "1")
    const then = hashes(web)
    expect(changedFiles(then, hashes(web))).toEqual([])
    writeFileSync(path.join(web, "lib", "a.ts"), "2")
    writeFileSync(path.join(web, "c.ts"), "1")
    rmSync(path.join(web, "lib", "b.ts"))
    expect(changedFiles(then, hashes(web))).toEqual(["c.ts", "lib/a.ts", "lib/b.ts"])
  })
})
