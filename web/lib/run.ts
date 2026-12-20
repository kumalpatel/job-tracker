import "server-only"

/**
 * Refresh: starting a run of run_feed.py in the background, and reading where it is.
 *
 * Python owns "one run at a time": every run_feed.py command that writes holds data/run.lock and
 * keeps data/run-progress.json up to date (job_tracker/runlock.py). This side can't take that lock,
 * so it reads the progress file: "running" with a live pid is a run going; "running" with a dead pid
 * is a run that crashed. A run this server just started counts as going even before Python has
 * written the file (Python takes a second or two to start).
 *
 * The run is started detached, so it carries on if the dev server restarts, with its output in
 * data/logs/last-refresh.log (overwritten each time).
 *
 * Set JOB_TRACKER_UV to the uv to use (default: "uv" on the PATH) and JOB_TRACKER_PROJECT to the
 * project folder (default: the parent of web/). The tests point JOB_TRACKER_UV at a fake script.
 */
import { execFileSync, spawn } from "node:child_process"
import { closeSync, mkdirSync, openSync, readFileSync } from "node:fs"
import path from "node:path"

import { db, dbPath, localTime, utcNow } from "./db"
import type { RunKind, RunStage, RunState } from "./types"

const STAGES: RunStage[] = ["starting", "boards", "indeed", "harvest", "processing", "scoring"]
const KINDS: RunKind[] = ["collect", "score-only", "sync-resume"]

/** A "running" file older than this is a run that died long ago (matches db.ABANDONED_AFTER). */
const ABANDONED_MS = 2 * 60 * 60 * 1000

export const projectDir = () => process.env.JOB_TRACKER_PROJECT ?? path.resolve(process.cwd(), "..")
export const uvCommand = () => process.env.JOB_TRACKER_UV ?? "uv"
export const progressFile = () => path.join(path.dirname(dbPath()), "run-progress.json")
export const refreshLog = () => path.join(path.dirname(dbPath()), "logs", "last-refresh.log")
/** A re-score's output, so it doesn't replace the last Refresh's log. */
export const rescoreLog = () => path.join(path.dirname(dbPath()), "logs", "last-rescore.log")

/** The run this server process started last, until Python takes over the progress file. */
const holder = globalThis as unknown as { __jobTrackerSpawn?: { pid: number; at: string; exited: boolean; kind: RunKind } }

export function isAlive(pid: unknown): boolean {
  if (typeof pid !== "number" || !Number.isInteger(pid) || pid <= 0) return false
  try {
    process.kill(pid, 0)
    return true
  } catch (e) {
    return (e as NodeJS.ErrnoException).code === "EPERM" // alive, just not ours
  }
}

/**
 * A live pid that really is a run_feed.py process: after a crash and a reboot, the pid in a stale
 * "running" file may belong to something else. If `ps` can't answer, a live pid is trusted.
 */
export function isRunFeed(pid: unknown): boolean {
  if (!isAlive(pid)) return false
  try {
    const command = execFileSync("/bin/ps", ["-o", "command=", "-p", String(pid)], { encoding: "utf8", timeout: 2000 })
    return command.includes("run_feed")
  } catch (e) {
    // ps exits 1 when the pid is gone; anything else (no ps) → trust isAlive.
    return (e as { status?: number }).status !== 1
  }
}

type ProgressFile = {
  state?: unknown
  pid?: unknown
  kind?: unknown
  started_at?: unknown
  stage?: unknown
  done?: unknown
  total?: unknown
  updated_at?: unknown
  finished_at?: unknown
  exit_code?: unknown
  run_id?: unknown
}

function readProgress(): ProgressFile | null {
  try {
    const v = JSON.parse(readFileSync(/*turbopackIgnore: true*/ progressFile(), "utf8"))
    return v && typeof v === "object" && !Array.isArray(v) ? (v as ProgressFile) : null
  } catch {
    return null
  }
}

const str = (v: unknown) => (typeof v === "string" && v ? v : null)
const int = (v: unknown) => (typeof v === "number" && Number.isInteger(v) && v >= 0 ? v : null)
const timeOf = (iso: string | null) => {
  if (!iso || Number.isNaN(Date.parse(iso))) return null
  return localTime(iso)
}

/** Where things stand: a run going (with its stage), or how the last one ended. */
export function readRunState(now = Date.now()): RunState {
  const p = readProgress()
  const kind = KINDS.includes(p?.kind as RunKind) ? (p!.kind as RunKind) : "collect"
  const startedAt = str(p?.started_at)
  const fresh = !!startedAt && now - Date.parse(startedAt) < ABANDONED_MS
  if (p?.state === "running" && fresh && isRunFeed(p.pid)) {
    const stage = STAGES.includes(p.stage as RunStage) ? (p.stage as RunStage) : "starting"
    return { running: true, kind, startedAt: startedAt!, startedTime: timeOf(startedAt) ?? "", stage, done: int(p.done), total: int(p.total) }
  }
  // Started here a moment ago and Python hasn't written its file yet.
  const spawned = holder.__jobTrackerSpawn
  if (spawned && !spawned.exited && isAlive(spawned.pid) && (!startedAt || Date.parse(startedAt) < Date.parse(spawned.at))) {
    return { running: true, kind: spawned.kind, startedAt: spawned.at, startedTime: timeOf(spawned.at) ?? "", stage: "starting", done: null, total: null }
  }
  if (!p || !startedAt) return { running: false, last: null }
  const crashed = p.state === "running" // and not alive (or abandoned)
  const runId = int(p.run_id)
  const row = runId !== null ? runRow(runId) : null
  return {
    running: false,
    last: {
      kind,
      startedAt,
      finishedTime: timeOf(str(p.finished_at)) ?? (crashed ? null : timeOf(str(p.updated_at))),
      exitCode: crashed ? null : int(p.exit_code),
      runId,
      runStatus: row?.status ?? null,
      runError: row?.error ?? null,
    },
  }
}

function runRow(id: number): { status: "ok" | "partial" | "failed"; error: string | null } | null {
  try {
    const r = db().prepare("SELECT status, error FROM runs WHERE id = ?").get(id) as { status: string; error: string | null } | undefined
    if (!r || !["ok", "partial", "failed"].includes(r.status)) return null
    return { status: r.status as "ok" | "partial" | "failed", error: r.error }
  } catch {
    return null
  }
}

export type StartResult = { ok: true; state: RunState } | { ok: false; busy: true; state: RunState } | { ok: false; busy: false; error: string }

/** A start on its way; a second click (or tab) meanwhile waits for it instead of spawning again. */
let starting: Promise<StartResult> | null = null

/**
 * Start `run_feed.py` in the background, unless a run is already going: a collect run (Refresh), or
 * `--score-only` (re-apply the filters and re-score, after a filter change in Settings).
 */
export function startRun(kind: "collect" | "score-only" = "collect"): Promise<StartResult> {
  if (starting) return starting.then((r) => (r.ok ? { ok: false, busy: true, state: readRunState() } : r))
  starting = spawnRun(kind).finally(() => {
    starting = null
  })
  return starting
}

async function spawnRun(kind: "collect" | "score-only"): Promise<StartResult> {
  const before = readRunState()
  if (before.running) return { ok: false, busy: true, state: before }
  const project = projectDir()
  const log = kind === "score-only" ? rescoreLog() : refreshLog()
  let out: number
  try {
    mkdirSync(/*turbopackIgnore: true*/ path.dirname(log), { recursive: true })
    out = openSync(/*turbopackIgnore: true*/ log, "w")
  } catch (e) {
    return { ok: false, busy: false, error: `couldn't write ${path.relative(project, log)}: ${(e as Error).message}` }
  }
  try {
    const child = spawn(/*turbopackIgnore: true*/ uvCommand(), ["run", "--project", project, "python", path.join(project, "run_feed.py"), "--db", dbPath(), ...(kind === "score-only" ? ["--score-only"] : [])], {
      cwd: project,
      detached: true, // its own process group: survives a dev-server restart
      stdio: ["ignore", out, out],
      env: process.env,
    })
    const started = await new Promise<{ ok: true } | { ok: false; error: string }>((resolve) => {
      child.once("spawn", () => resolve({ ok: true }))
      child.once("error", (e: NodeJS.ErrnoException) =>
        resolve({ ok: false, error: e.code === "ENOENT" ? `couldn't find ${uvCommand()} (set JOB_TRACKER_UV to its full path)` : e.message }),
      )
    })
    if (!started.ok || child.pid === undefined) return { ok: false, busy: false, error: started.ok ? "the run didn't start" : started.error }
    const record = { pid: child.pid, at: utcNow(), exited: false, kind }
    holder.__jobTrackerSpawn = record
    child.once("exit", () => {
      record.exited = true
    })
    child.unref()
    return { ok: true, state: readRunState() }
  } finally {
    closeSync(out)
  }
}
