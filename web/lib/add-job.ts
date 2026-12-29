import "server-only"

/**
 * Add a job (docs/ADD_JOB_PLAN.md): asks `python -m job_tracker.add_job` to look a link up, save it or
 * score it. The request goes in on stdin and the answer comes back on stdout, so a link or a posting's
 * text is never in a command line, a log or a file.
 */
import { spawn } from "node:child_process"

import type { AddAnswer, AddRequest } from "./add-job-shared"
import { dbPath } from "./db"
import { projectDir, uvCommand } from "./run"

/** Reading a slow site, or loading the scoring model, takes some seconds; past this it's stopped. */
const LONGEST_MS = 120_000

export function askPython(request: AddRequest): Promise<AddAnswer> {
  const project = projectDir()
  return new Promise((resolve) => {
    const failed = (why: string) => {
      console.error(`[add-job] ${request.do} failed: ${why}`)
      resolve({ state: "error" })
    }
    const child = spawn(/*turbopackIgnore: true*/ uvCommand(), ["run", "--project", project, "python", "-m", "job_tracker.add_job", "--stdin", "--db", dbPath()], {
      cwd: project,
      stdio: ["pipe", "pipe", "pipe"],
      env: process.env,
      timeout: LONGEST_MS,
    })
    let out = ""
    let err = ""
    child.stdout.setEncoding("utf8").on("data", (s: string) => (out += s))
    child.stderr.setEncoding("utf8").on("data", (s: string) => (err = (err + s).slice(-2000)))
    child.stdin.on("error", () => {}) // it stopped before reading: "close" says so
    child.once("error", (e: NodeJS.ErrnoException) => failed(e.code ?? "couldn't start"))
    child.once("close", (code) => {
      try {
        const answer = JSON.parse(out.trim().split("\n").at(-1) ?? "") as AddAnswer
        // Only the kind of error is logged, never what was asked.
        if (answer.state === "error") return failed(/^add_job: (\w+)/m.exec(err)?.[1] ?? "error")
        resolve(answer)
      } catch {
        failed(`exit ${code}`)
      }
    })
    child.stdin.end(JSON.stringify(request))
  })
}
