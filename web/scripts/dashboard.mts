/**
 * The everyday dashboard: a finished build, kept running by a LaunchAgent on 127.0.0.1:3000.
 *
 *   ./dashboard update   build the code as it is now, then switch over to it
 *   ./dashboard status   is it running, which version, and has the code changed since
 *   ./dashboard stop     stop it (until you start it or log in again)
 *   ./dashboard start    start it
 *   ./dashboard off      don't start it at login any more
 *   ./dashboard on       start it at login again
 *
 * Each update copies web/ (without tests) and its packages to a folder of its own and builds there, so
 * editing, `npm install` or a failed build never touches the one that's running. `current` points at the
 * version launchd runs; if a new one doesn't answer, it goes back to the last one that did (`last-good`).
 *
 * Everything it writes is in ~/Library/Application Support/job-tracker/dashboard (only that folder's own
 * versions are ever removed), plus ~/Library/LaunchAgents/local.job-tracker.dashboard.plist and the log,
 * data/logs/dashboard.log (scripts/dashboard-log.mts). The 7:00 run and the email check have their own files.
 *
 * Tests: JOB_TRACKER_DASHBOARD_TEST=<folder> keeps all of it in that folder, under another name and on
 * JOB_TRACKER_DASHBOARD_PORT, and passes JOB_TRACKER_* and TAILOR_* on to the server. It needs a JOB_TRACKER_DB.
 */
import { execFileSync, spawnSync } from "node:child_process"
import { createHash } from "node:crypto"
import { accessSync, constants, cpSync, existsSync, mkdirSync, readdirSync, readFileSync, readlinkSync, renameSync, rmSync, statSync, symlinkSync, writeFileSync } from "node:fs"
import { request } from "node:http"
import os from "node:os"
import path from "node:path"
import { fileURLToPath } from "node:url"

const WEB = path.resolve(import.meta.dirname, "..")
const PROJECT = path.dirname(WEB)
const HOST = "127.0.0.1"

/** Not part of the running app: packages (copied apart), build output, tests and tools. */
const NOT_BUILT = new Set(["node_modules", "tests", "e2e", "screenshots", "test-results", "playwright-report", "coverage", "out", "build", "next-env.d.ts", "README.md", "AGENTS.md", "CLAUDE.md", "eslint.config.mjs", "vitest.config.mts", "playwright.config.mts"])
const LOG_SCRIPT = path.join("scripts", "dashboard-log.mts")

/** Whether a file or folder of web/ (its path from there) goes into a version. Keys and .env files never do. */
export function isBuilt(rel: string): boolean {
  const top = rel.split(path.sep)[0]
  if (top === "scripts") return rel === "scripts" || rel === LOG_SCRIPT
  return !NOT_BUILT.has(top) && !top.startsWith(".next") && !top.endsWith(".tsbuildinfo") && !/^\.(DS_Store|gitignore|env.*)$|\.pem$/.test(path.basename(rel))
}

export type Hashes = Record<string, string>

/** Every file that goes into a version, with a fingerprint of what's in it. */
export function hashes(web: string): Hashes {
  const out: Hashes = {}
  const walk = (dir: string) => {
    for (const e of readdirSync(path.join(web, dir), { withFileTypes: true })) {
      const rel = path.join(dir, e.name)
      if (!isBuilt(rel)) continue
      if (e.isDirectory()) walk(rel)
      else if (e.isFile()) out[rel] = createHash("sha256").update(readFileSync(path.join(web, rel))).digest("hex").slice(0, 16)
    }
  }
  walk("")
  return out
}

export const changedFiles = (then: Hashes, now: Hashes): string[] => [...new Set([...Object.keys(then), ...Object.keys(now)])].filter((f) => then[f] !== now[f]).sort()

type Lock = { packages?: Record<string, { version?: string; optional?: boolean }> }
/** Packages package-lock.json asks for that aren't the ones installed (npm keeps its own list of those). */
export function notInstalled(wanted: Lock, installed: Lock): string[] {
  return Object.entries(wanted.packages ?? {}).filter(([k, v]) => k && !v.optional && installed.packages?.[k]?.version !== v.version).map(([k]) => k.replace(/^.*node_modules\//, ""))
}

const xml = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")

/** The LaunchAgent. It listens on 127.0.0.1 only: the address is part of the command, not a setting. */
export function plist(o: { label: string; node: string; current: string; port: number; env: Record<string, string> }): string {
  const s = (v: string) => `<string>${xml(v)}</string>`
  const args = [o.node, "--import", `./${LOG_SCRIPT}`, "node_modules/next/dist/bin/next", "start", "-H", HOST, "-p", String(o.port)]
  return `<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>EnvironmentVariables</key>
	<dict>
${Object.entries(o.env).map(([k, v]) => `\t\t<key>${xml(k)}</key>\n\t\t${s(v)}`).join("\n")}
	</dict>
	<key>KeepAlive</key>
	<true/>
	<key>Label</key>
	${s(o.label)}
	<key>ProcessType</key>
	<string>Interactive</string>
	<key>ProgramArguments</key>
	<array>
${args.map((a) => `\t\t${s(a)}`).join("\n")}
	</array>
	<key>RunAtLoad</key>
	<true/>
	<key>StandardErrorPath</key>
	<string>/dev/null</string>
	<key>StandardOutPath</key>
	<string>/dev/null</string>
	<key>WorkingDirectory</key>
	${s(o.current)}
</dict>
</plist>
`
}

/** The first `name` on a PATH, by its PATH entry (a Homebrew link stays right after an upgrade). */
export function which(name: string, searchPath: string): string | null {
  for (const dir of searchPath.split(":").filter((d) => path.isAbsolute(d))) {
    const file = path.join(dir, name)
    try {
      accessSync(file, constants.X_OK)
      if (statSync(file).isFile()) return file
    } catch {}
  }
  return null
}

/**
 * launchd starts programs with a bare PATH, so the file names the folders of what the dashboard starts, in
 * your terminal's order: when a name is in two of them, the dashboard picks the one your terminal does.
 */
export function agentPath(searchPath: string): { path: string; missing: string[] } {
  const found = ["node", "uv", "claude", "xelatex"].map((name) => ({ name, file: which(name, searchPath) }))
  const wanted = new Set(found.flatMap((f) => (f.file ? [path.dirname(f.file)] : [])))
  const dirs = searchPath.split(":").filter((d) => wanted.has(path.normalize(d).replace(/(.)\/$/, "$1")))
  return { path: [...new Set([...dirs, "/usr/bin", "/bin", "/usr/sbin", "/sbin"])].join(":"), missing: found.filter((f) => !f.file).map((f) => f.name) }
}

type Version = { id: string; builtAt: string; project: string; files: Hashes }

const TEST = process.env.JOB_TRACKER_DASHBOARD_TEST
const LABEL = TEST ? `local.job-tracker.dashboard-test-${process.env.JOB_TRACKER_DASHBOARD_PORT || 4500}` : "local.job-tracker.dashboard"
const PORT = TEST ? Number(process.env.JOB_TRACKER_DASHBOARD_PORT || 4500) : 3000
const ROOT = TEST ? path.join(path.resolve(TEST), "dashboard") : path.join(os.homedir(), "Library", "Application Support", "job-tracker", "dashboard")
const AGENTS = TEST ? path.join(path.resolve(TEST), "LaunchAgents") : path.join(os.homedir(), "Library", "LaunchAgents")
const DB = (TEST && process.env.JOB_TRACKER_DB) || path.join(PROJECT, "data", "job_tracker.db")
const LOG = path.join(path.dirname(DB), "logs", "dashboard.log")
const VERSIONS = path.join(ROOT, "versions")
const CURRENT = path.join(ROOT, "current")
/** launchd is always started from this copy; the one in LaunchAgents is only for logging in. */
const PLIST = path.join(ROOT, `${LABEL}.plist`)
const LOGIN_PLIST = path.join(AGENTS, `${LABEL}.plist`)
const OFF = path.join(ROOT, "off-at-login")
/** The last version that started and answered: what a failed switch goes back to. */
const GOOD = path.join(ROOT, "last-good")
const LAUNCHCTL = (TEST && process.env.JOB_TRACKER_DASHBOARD_LAUNCHCTL) || "/bin/launchctl"
const DOMAIN = `gui/${process.getuid?.()}`
const URL_ = `http://${HOST}:${PORT}`

class Stop extends Error {}
const say = (s: string) => console.log(s)
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))
const sh = (cmd: string, args: string[]) => {
  const r = spawnSync(cmd, args, { encoding: "utf8" })
  return { ok: r.status === 0, out: r.stdout ?? "", err: (r.stderr ?? "").trim() }
}

function readVersion(dir: string): Version | null {
  try {
    return JSON.parse(readFileSync(path.join(dir, "version.json"), "utf8")) as Version
  } catch {
    return null
  }
}
function currentId(): string | null {
  try {
    return path.basename(readlinkSync(CURRENT))
  } catch {
    return null
  }
}
const version = (id: string | null) => (id ? readVersion(path.join(VERSIONS, id)) : null)
function lastGood(): Version | null {
  try {
    return version(readFileSync(GOOD, "utf8").trim())
  } catch {
    return null
  }
}
const versionIds = () => (existsSync(VERSIONS) ? readdirSync(VERSIONS).filter((n) => /^\d{8}-\d{6}$/.test(n)).sort() : [])
/** The newest one whose build finished. */
const newest = () => version(versionIds().findLast((id) => version(id)) ?? null)
function setCurrent(id: string) {
  const tmp = `${CURRENT}.new`
  rmSync(tmp, { force: true })
  symlinkSync(path.join("versions", id), tmp)
  renameSync(tmp, CURRENT) // in one step
}
const builtAt = (v: Version) => new Date(v.builtAt).toLocaleString("en-US", { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" }).replace(/,(?= \d+:)/, " at")

/** The programs listening on a port (or, without one, every Node program that listens). */
function listeners(port?: number): { pid: number; address: string; port: number }[] {
  const out = sh("/usr/sbin/lsof", ["-nP", "-a", ...(port ? [`-iTCP:${port}`] : ["-c", "node", "-iTCP"]), "-sTCP:LISTEN", "-Fpn"]).out
  let pid = 0
  const found = []
  for (const l of out.split("\n")) {
    if (l[0] === "p") pid = Number(l.slice(1))
    const at = /^n(.*):(\d+)$/.exec(l)
    if (at) found.push({ pid, address: at[1], port: Number(at[2]) })
  }
  return found
}
const folderOf = (pid: number) => /^n(.*)$/m.exec(sh("/usr/sbin/lsof", ["-a", "-p", String(pid), "-d", "cwd", "-Fn"]).out)?.[1] ?? ""

/** What launchd says: is it loaded, its pid, and how it last ended. */
function agent(): { loaded: boolean; pid: number | null; lastExit: string | null } {
  const r = sh(LAUNCHCTL, ["print", `${DOMAIN}/${LABEL}`])
  return { loaded: r.ok, pid: Number(/^\tpid = (\d+)$/m.exec(r.out)?.[1]) || null, lastExit: /^\tlast exit code = (.+)$/m.exec(r.out)?.[1] ?? null }
}

/** The version that's really answering: the folder launchd's own process runs in. */
function running(): { pid: number; version: Version | null } | null {
  const { pid } = agent()
  if (!pid || !listeners(PORT).some((l) => l.pid === pid)) return null
  return { pid, version: readVersion(folderOf(pid)) }
}

/** Another program on the port, in words, or null. */
function inTheWay(): string | null {
  const mine = agent().pid
  const other = listeners(PORT).find((l) => l.pid !== mine)
  if (!other) return null
  const folder = folderOf(other.pid)
  const what = folder === WEB ? "a dashboard started from a terminal (npm run dev or npm start)" : "another program"
  return `Port ${PORT} is in use by ${what}, process ${other.pid}.${folder === WEB ? " Stop it with Ctrl+C in its terminal tab" : " Stop it"}, then run: ./dashboard start`
}

const answers = () =>
  new Promise<boolean>((resolve) => {
    // Reads where the last check stands: nothing is changed or started.
    const req = request({ host: HOST, port: PORT, path: "/api/run", timeout: 2000 }, (res) => {
      res.resume()
      resolve(res.statusCode === 200)
    })
    req.on("timeout", () => req.destroy())
    req.on("error", () => resolve(false))
    req.end()
  })

async function unload() {
  if (agent().loaded) sh(LAUNCHCTL, ["bootout", `${DOMAIN}/${LABEL}`])
  for (let i = 0; i < 60 && agent().loaded; i++) await sleep(250)
  if (agent().loaded) throw new Stop("launchd didn't stop the dashboard. Try again in a moment.")
}

/** Writes the LaunchAgent and starts it. Resolves once version `id` answers, on this computer's own address only. */
async function load(id: string): Promise<{ ok: true } | { ok: false; why: string }> {
  await unload()
  const blocked = inTheWay()
  if (blocked) return { ok: false, why: blocked }
  writePlists()
  let r = { ok: false, out: "", err: "" }
  // Unloading finishes in the background, so loading right after it can fail for a moment.
  for (let i = 0; i < 8 && !r.ok; i++) {
    if (i) await sleep(500)
    r = sh(LAUNCHCTL, ["bootstrap", DOMAIN, PLIST])
  }
  if (!r.ok) return { ok: false, why: `launchd didn't start it (${r.err || "no reason given"}). If you turned it off in System Settings, Login Items, turn it on there.` }
  for (const end = Date.now() + 20_000; Date.now() < end; ) {
    const now = running()
    if (now?.version?.id === id && (await answers())) {
      const open = listeners(PORT).find((l) => l.pid === now.pid && l.address !== HOST)
      if (!open) return { ok: true }
      await unload()
      return { ok: false, why: `it listened on ${open.address}, not only on ${HOST}, so it was stopped` }
    }
    await sleep(250)
  }
  const a = agent()
  return { ok: false, why: `${a.pid ? "it ran but didn't answer in 20 seconds" : `it keeps stopping (last exit code: ${a.lastExit ?? "none"})`}. See ${LOG}` }
}

function writePlists() {
  const found = agentPath(process.env.PATH ?? "")
  const node = which("node", process.env.PATH ?? "") ?? process.execPath
  const passed = TEST ? Object.fromEntries(Object.entries(process.env).filter(([k, v]) => /^(JOB_TRACKER_(?!DASHBOARD)|TAILOR_|E2E_)/.test(k) && v)) : {}
  const env = { ...(passed as Record<string, string>), JOB_TRACKER_DASHBOARD_LOG: LOG, JOB_TRACKER_DB: DB, JOB_TRACKER_PROJECT: passed.JOB_TRACKER_PROJECT ?? PROJECT, ...(TEST && { JOB_TRACKER_AGENTS_DIR: passed.JOB_TRACKER_AGENTS_DIR ?? AGENTS }), NEXT_TELEMETRY_DISABLED: "1", PATH: found.path }
  const text = plist({ label: LABEL, node, current: CURRENT, port: PORT, env })
  writeFileSync(PLIST, text)
  if (!existsSync(OFF)) writeLoginPlist(text)
  const missing = found.missing.filter((m) => m !== "node")
  if (missing.length) say(`Warning: can't find ${missing.join(" or ")}, so what needs ${missing.length > 1 ? "them" : "it"} won't work from the dashboard. Install and run: ./dashboard update`)
}
function writeLoginPlist(text: string) {
  mkdirSync(AGENTS, { recursive: true })
  writeFileSync(`${LOGIN_PLIST}.tmp`, text)
  renameSync(`${LOGIN_PLIST}.tmp`, LOGIN_PLIST)
}

/** Copies the code and packages to a folder of their own and builds there. */
function build(): Version {
  if (!existsSync(path.join(WEB, "node_modules", "next"))) throw new Stop("The packages aren't installed. Run: cd web && npm install")
  const lock = (file: string) => JSON.parse(readFileSync(path.join(WEB, file), "utf8")) as Lock
  const missing = notInstalled(lock("package-lock.json"), lock(path.join("node_modules", ".package-lock.json")))
  if (missing.length) throw new Stop(`The installed packages aren't the ones package-lock.json asks for (${missing.slice(0, 3).join(", ")}${missing.length > 3 ? "…" : ""}). Run: cd web && npm install\n`)
  const at = new Date()
  const p = (n: number) => String(n).padStart(2, "0")
  const id = `${at.getFullYear()}${p(at.getMonth() + 1)}${p(at.getDate())}-${p(at.getHours())}${p(at.getMinutes())}${p(at.getSeconds())}`
  const dir = path.join(VERSIONS, id)
  mkdirSync(VERSIONS, { recursive: true, mode: 0o700 })
  try {
    cpSync(WEB, dir, { recursive: true, filter: (from) => from === WEB || isBuilt(path.relative(WEB, from)) })
    const files = hashes(dir) // of the copy, so an edit made during the build shows as a change
    // Clones on APFS: quick, and it takes no room until a file changes.
    execFileSync("/bin/cp", ["-cR", path.join(WEB, "node_modules"), path.join(dir, "node_modules")])
    say("Building… (about a minute; the dashboard keeps running)")
    // Nothing of yours is in a build: it gets a database that doesn't exist.
    const env: Record<string, string | undefined> = { ...process.env, JOB_TRACKER_DB: path.join(dir, "no-database"), NEXT_TELEMETRY_DISABLED: "1" }
    delete env.NEXT_DIST_DIR
    delete env.NODE_ENV
    delete env.JOB_TRACKER_DASHBOARD_LOG
    const r = spawnSync(process.execPath, ["node_modules/next/dist/bin/next", "build"], { cwd: dir, env: env as NodeJS.ProcessEnv, encoding: "utf8", maxBuffer: 64 * 1024 * 1024 })
    if (r.status !== 0) throw new Stop(`The build failed:\n\n${`${r.stdout}\n${r.stderr}`.trim().split("\n").filter((l) => !/ExperimentalWarning|--trace-warnings/.test(l)).slice(-30).join("\n")}\n`)
    const v: Version = { id, builtAt: at.toISOString(), project: PROJECT, files }
    writeFileSync(path.join(dir, "version.json"), JSON.stringify(v)) // last: a folder without it isn't finished
    return v
  } catch (e) {
    rmSync(dir, { recursive: true, force: true })
    throw e
  }
}

/** Removes the versions this command made, except these and the one that's running. */
function prune(keep: (string | null | undefined)[]) {
  const live = running()?.version?.id
  for (const id of versionIds()) if (id !== live && !keep.includes(id)) rmSync(path.join(VERSIONS, id), { recursive: true, force: true })
}

/** Switches to a version, or back to the last good one if it doesn't answer. Ctrl+C waits until it's done. */
async function switchTo(v: Version): Promise<void> {
  const wait = () => say("Finishing the switch first…")
  process.on("SIGINT", wait).on("SIGTERM", wait)
  const tryIt = async (id: string) => {
    try {
      setCurrent(id)
      return await load(id)
    } catch (e) {
      return { ok: false as const, why: e instanceof Error ? e.message : String(e) }
    }
  }
  const good = lastGood()
  const r = await tryIt(v.id)
  if (r.ok) {
    writeFileSync(GOOD, v.id)
    prune([v.id, good?.id])
    return
  }
  if (!good || good.id === v.id) {
    await unload()
    throw new Stop(`The version built ${builtAt(v)} didn't start: ${r.why}`)
  }
  const back = await tryIt(good.id)
  if (back.ok) prune([good.id])
  throw new Stop(`The new version didn't start: ${r.why}\n${back.ok ? `Went back: the version built ${builtAt(good)} is running.` : `Going back to the version built ${builtAt(good)} failed too: ${back.why}`}`)
}

async function update() {
  const before = running()
  let v: Version
  try {
    v = build()
  } catch (e) {
    if (e instanceof Stop) throw new Stop(`${e.message}${before?.version ? `Nothing changed: the version built ${builtAt(before.version)} is still running.` : "Nothing changed."}`)
    throw e
  }
  const blocked = inTheWay()
  if (blocked) {
    // Logging in keeps starting the one that's known to work, if there is one.
    if (!lastGood()) setCurrent(v.id)
    prune([v.id, lastGood()?.id])
    throw new Stop(`Built, but not running yet. ${blocked}`)
  }
  await switchTo(v)
  say(`Updated: the version built ${builtAt(v)} is running at ${URL_}\nReload any dashboard tab you have open.`)
}

async function start() {
  const now = running()
  if (now) return say(`It's already running${now.version ? `: the version built ${builtAt(now.version)}` : ""}.`)
  const v = newest()
  if (!v) throw new Stop("There's no finished version yet. Run: ./dashboard update")
  const blocked = inTheWay()
  if (blocked) throw new Stop(`It didn't start. ${blocked}`)
  await switchTo(v)
  say(`Started: the version built ${builtAt(v)} is running at ${URL_}`)
  sayChanges(v)
}

async function stop() {
  const was = agent().loaded
  await unload()
  say(was ? `Stopped. ${existsSync(LOGIN_PLIST) ? "It starts again when you next log in, or with: ./dashboard start" : "Start it with: ./dashboard start"}` : "It wasn't running.")
}

function off() {
  mkdirSync(ROOT, { recursive: true, mode: 0o700 })
  writeFileSync(OFF, "")
  rmSync(LOGIN_PLIST, { force: true })
  say(`It won't start by itself when you log in.${agent().loaded ? " It's still running now; ./dashboard stop stops it." : ""}`)
}

function on() {
  if (!version(currentId())) throw new Stop("There's no finished version yet. Run: ./dashboard update")
  rmSync(OFF, { force: true })
  writePlists()
  say(`It starts by itself when you log in.${agent().loaded ? "" : " To start it now: ./dashboard start"}`)
  if (disabled()) say(DISABLED)
}

/** Turned off in System Settings: launchd then ignores the file. */
const disabled = () => sh(LAUNCHCTL, ["print-disabled", DOMAIN]).out.includes(`"${LABEL}" => disabled`)
const DISABLED = "But it's turned off in System Settings, General, Login Items: turn it on there."

function sayChanges(v: Version) {
  const changed = changedFiles(v.files, hashes(WEB))
  if (!changed.length) return say("The code hasn't changed since it was built.")
  say(`The code has changed since it was built (${changed.length} file${changed.length > 1 ? "s" : ""}: ${changed.slice(0, 3).join(", ")}${changed.length > 3 ? "…" : ""}). To switch to it: ./dashboard update`)
}

function status() {
  const now = running()
  const a = agent()
  if (now) say(`Running at ${URL_}${now.version ? `: the version built ${builtAt(now.version)}` : ""}.`)
  else say(a.loaded ? `Not answering: launchd keeps trying to start it (last exit code: ${a.lastExit ?? "none"}). See ${LOG}` : "Not running.")
  const blocked = inTheWay()
  if (blocked) say(blocked)
  const v = now?.version ?? newest()
  if (!v) say("There's no finished version yet. Run: ./dashboard update")
  else {
    if (!now) say(`Newest version: built ${builtAt(v)}.`)
    sayChanges(v)
  }
  say(`Starts by itself when you log in: ${existsSync(LOGIN_PLIST) ? "yes" : "no"}.`)
  if (existsSync(LOGIN_PLIST) && disabled()) say(DISABLED)
  for (const l of listeners()) if (l.port !== PORT && folderOf(l.pid) === WEB) say(`Also running from the project folder: another dashboard on port ${l.port} (process ${l.pid}).`)
  if (!now) process.exitCode = 1
}

/** One command at a time. A lock left by one that was killed is taken over. */
async function alone(fn: () => void | Promise<void>) {
  mkdirSync(ROOT, { recursive: true, mode: 0o700 })
  const file = path.join(ROOT, "busy")
  for (let tries = 0; ; tries++) {
    try {
      writeFileSync(file, String(process.pid), { flag: "wx" })
      break
    } catch {
      let live = false
      try {
        // Really one of ours: after a restart the number may belong to something else.
        const pid = Number(readFileSync(file, "utf8"))
        live = pid > 0 && sh("/bin/ps", ["-o", "command=", "-p", String(pid)]).out.includes("dashboard.mts")
      } catch {}
      if (live || tries) throw new Stop("Another ./dashboard command is still going. Try again when it's done.")
      rmSync(file, { force: true })
    }
  }
  try {
    await fn()
  } finally {
    rmSync(file, { force: true })
  }
}

/** A second copy of the project mustn't take over the dashboard of the first. */
function mine() {
  const v = version(currentId())
  if (v && v.project !== PROJECT && existsSync(path.join(v.project, "dashboard"))) throw new Stop(`The everyday dashboard belongs to ${v.project}. Run ./dashboard there.`)
}

async function main(command: string | undefined, extra: string[]) {
  const commands: Record<string, () => void | Promise<void>> = { update, start, stop, off, on }
  if (process.platform !== "darwin") throw new Stop("This needs a Mac (launchd).")
  if (TEST && (!process.env.JOB_TRACKER_DB || !(PORT > 1023) || PORT === 3000)) throw new Stop("Test mode needs its own JOB_TRACKER_DB and a JOB_TRACKER_DASHBOARD_PORT other than 3000.")
  if (command === "status" && !extra.length) return status()
  if (!command || !Object.hasOwn(commands, command) || extra.length) {
    say("./dashboard update   build the code as it is now, then switch over to it\n./dashboard status   is it running, which version, and has the code changed since\n./dashboard stop     stop it\n./dashboard start    start it\n./dashboard off      don't start it by itself when you log in\n./dashboard on       start it by itself again")
    if (command) process.exitCode = 2
    return
  }
  mine()
  await alone(commands[command])
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv[2], process.argv.slice(3)).catch((e) => {
    console.error(e instanceof Stop ? e.message : e)
    process.exitCode = 1
  })
}
