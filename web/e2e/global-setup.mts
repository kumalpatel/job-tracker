/**
 * Builds a throwaway database from the test fixtures, then builds and starts the app on its own
 * port against it, so the browser tests never touch your data or your `npm run dev` server.
 *
 * The build goes to .next-e2e (NEXT_DIST_DIR), so it doesn't replace your own `next build`.
 * Python's side (email check, Refresh, tailoring) is e2e/fake-uv.mjs.
 */
import { execFileSync, spawn } from "node:child_process"
import { chmodSync, mkdirSync, rmSync, writeFileSync } from "node:fs"
import path from "node:path"
import { DatabaseSync } from "node:sqlite"

import { buildFixtureDb } from "../tests/fixtures/db"

export const E2E_PORT = 3217
const WEB = path.resolve(import.meta.dirname, "..")

async function up(url: string) {
  try {
    await fetch(url, { signal: AbortSignal.timeout(2000) })
    return true
  } catch {
    return false
  }
}

export default async function globalSetup() {
  const base = `http://127.0.0.1:${E2E_PORT}`
  // Something already on the port (a server a crashed run left behind) would answer for this one,
  // with another database: refuse instead.
  if (await up(base)) throw new Error(`port ${E2E_PORT} is already in use; stop what's on it (lsof -i :${E2E_PORT}) and run again`)

  const { file, dir } = buildFixtureDb()
  let server: ReturnType<typeof spawn> | null = null
  const stop = () => {
    // Its own process group: stop next and its workers together. Already gone is fine.
    try {
      if (server?.pid) process.kill(-server.pid, "SIGTERM")
    } catch {}
    // The throwaway database this run made (in the system temp folder), and nothing else.
    rmSync(dir, { recursive: true, force: true })
  }
  try {
    // "Connected" to Gmail: the token file is next to the database, the account in app_settings.
    writeFileSync(path.join(dir, "gmail-token.json"), "{}")
    const conn = new DatabaseSync(file)
    conn.prepare("INSERT INTO app_settings (key, value, updated_at) VALUES ('gmail_account', ?, ?)").run(JSON.stringify("test@example.com"), new Date().toISOString())
    conn.close()
    mkdirSync(path.join(dir, "agents"), { recursive: true })
    const fakeUv = path.join(WEB, "e2e", "fake-uv.mjs")
    chmodSync(fakeUv, 0o755)

    const env = {
      ...process.env,
      JOB_TRACKER_DB: file,
      JOB_TRACKER_UV: fakeUv,
      JOB_TRACKER_PROJECT: dir,
      JOB_TRACKER_AGENTS_DIR: path.join(dir, "agents"),
      JOB_TRACKER_MAC_TZ: "America/Phoenix",
      NEXT_DIST_DIR: ".next-e2e",
    }
    // For the tests that start a check "from elsewhere" (Playwright passes this to its workers).
    process.env.E2E_DB = file
    const next = path.join(WEB, "node_modules", ".bin", "next")
    if (!process.env.E2E_SKIP_BUILD) execFileSync(next, ["build"], { cwd: WEB, env, stdio: "inherit" })
    // Cached reads from an earlier test run (another throwaway database) mustn't show up in this one.
    rmSync(path.join(WEB, ".next-e2e", "cache"), { recursive: true, force: true })
    const started = spawn(next, ["start", "-H", "127.0.0.1", "-p", String(E2E_PORT)], { cwd: WEB, env, stdio: ["ignore", "inherit", "inherit"], detached: true })
    server = started
    let exited: number | null = null
    started.once("exit", (code) => (exited = code ?? -1))
    for (let i = 0; i < 60 && exited === null && !(await up(base)); i++) await new Promise((r) => setTimeout(r, 500))
    if (exited !== null) throw new Error(`the test server stopped (exit ${exited})`)
    if (!(await up(base))) throw new Error(`the test server didn't start at ${base}`)
  } catch (e) {
    stop()
    throw e
  }
  return stop
}
