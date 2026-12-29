import "server-only"

/** Whether `python -m answers` is going, for lib/drafting.ts and for lib/tailor.ts, which mustn't start beside it. */
import { execFileSync } from "node:child_process"

import { db } from "./db"
import type { JobName } from "./drafting-shared"
import { isAlive } from "./run"

export type Spawned = { pid: number; at: string; jobId: string; exited: boolean; code: number | null; lastRunId: number }
/** The run this server process started last, until Python has written its row. */
export const holder = globalThis as unknown as { __jobTrackerAnswers?: Spawned }

/** A live pid that is really a drafting run (after a reboot a stale pid may be something else). */
export function isDrafting(pid: unknown): boolean {
  if (!isAlive(pid)) return false
  try {
    return /-m answers\b/.test(execFileSync("/bin/ps", ["-o", "command=", "-p", String(pid)], { encoding: "utf8", timeout: 2000 }))
  } catch (e) {
    return (e as { status?: number }).status !== 1
  }
}

export const latestRunId = () => (db().prepare("SELECT max(id) AS id FROM answer_runs").get() as { id: number | null }).id ?? 0

/** The job whose answers are being drafted now, if any. */
export function draftingJob(): (JobName & { /** By itself after tailoring: it steps aside for a press of Tailor (answers/auto.py). */ auto: boolean }) | null {
  const conn = db()
  const rows = conn
    .prepare("SELECT r.job_id, r.pid, r.error, j.title, j.company FROM answer_runs r JOIN jobs j ON j.id = r.job_id WHERE r.state = 'running' ORDER BY r.id DESC LIMIT 5")
    .all() as { job_id: number; pid: number | null; error: string | null; title: string; company: string }[]
  const live = rows.find((r) => isDrafting(r.pid))
  if (live) return { jobId: String(live.job_id), title: live.title, company: live.company, auto: live.error === "auto" || live.error === "again" }
  const s = holder.__jobTrackerAnswers
  if (!s || s.exited || !isAlive(s.pid) || latestRunId() !== s.lastRunId) return null
  const j = conn.prepare("SELECT title, company FROM jobs WHERE id = ?").get(Number(s.jobId)) as { title: string; company: string } | undefined
  return j ? { jobId: s.jobId, ...j, auto: false } : null
}
