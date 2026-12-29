import "server-only"

/**
 * Drafting by itself after tailoring (docs/ANSWERS_PLAN.md step 8), this side of it: Python puts a job in line
 * when its first resume is ready (answers/auto.py) and does the drafting. Here a job that leaves To apply leaves
 * the line, one that comes back rejoins it, and the worker is started when there's something for it.
 */
import { spawn } from "node:child_process"
import { closeSync, mkdirSync, openSync } from "node:fs"
import path from "node:path"
import type { DatabaseSync } from "node:sqlite"

import { db, dbPath } from "./db"
import { projectDir, uvCommand } from "./run"

export const waitingDrafts = (): number => (db().prepare("SELECT count(*) AS n FROM answer_runs WHERE state = 'queued'").get() as { n: number }).n

/** The job left To apply: its drafting stops where it is (a run going now sees it before its next step). */
export function leaveLine(conn: DatabaseSync, jobId: number): void {
  conn.prepare("UPDATE answer_runs SET state = 'stopped', error = 'left' WHERE job_id = ? AND state = 'queued'").run(jobId)
}

/** Back in To apply (Undo, or saved again): what stopped when it left is in line again. True when it is. */
export function rejoinLine(conn: DatabaseSync, jobId: number): boolean {
  return (
    conn
      .prepare("UPDATE answer_runs SET state = 'queued', error = NULL, finished_at = NULL WHERE id = (SELECT max(id) FROM answer_runs WHERE job_id = ?) AND state = 'stopped' AND error = 'left'")
      .run(jobId).changes > 0
  )
}

/** The setting turned off: nothing is drafted by itself, so nothing waits either. */
export function clearLine(conn: DatabaseSync): void {
  conn.prepare("UPDATE answer_runs SET state = 'stopped', error = 'off' WHERE state = 'queued'").run()
}

/** Starts `python -m answers --waiting` and leaves it to it. One works at a time: another start ends at once. Never throws. */
export function kickDrafts(onFailed: () => void = () => {}): void {
  const failed = (e: unknown) => {
    console.error("[drafting] the worker didn't start:", (e as NodeJS.ErrnoException).code ?? "unknown")
    onFailed()
  }
  const project = projectDir()
  const log = path.join(path.dirname(dbPath()), "logs", "last-answers.log")
  let out: number | null = null
  try {
    mkdirSync(/*turbopackIgnore: true*/ path.dirname(log), { recursive: true })
    out = openSync(/*turbopackIgnore: true*/ log, "a", 0o600)
    const child = spawn(/*turbopackIgnore: true*/ uvCommand(), ["run", "--project", project, "python", "-m", "answers", "--waiting", "--db", dbPath()], { cwd: project, detached: true, stdio: ["ignore", out, out], env: process.env })
    child.once("error", failed)
    child.unref()
  } catch (e) {
    failed(e)
  } finally {
    if (out !== null) closeSync(out)
  }
}
