import "server-only"

/**
 * The daily 7:00 run, a launchd LaunchAgent that Python writes and removes
 * (`run_feed.py --schedule on|off`, job_tracker/schedule.py). "On" means its file exists; this side
 * only reads that, and turns it on or off by running the same command.
 *
 * Set JOB_TRACKER_AGENTS_DIR to use another folder than ~/Library/LaunchAgents (the tests do); it is
 * passed on to Python with the rest of the environment.
 */
import { execFile } from "node:child_process"
import { existsSync, readFileSync, readlinkSync } from "node:fs"
import os from "node:os"
import path from "node:path"

import { dbPath } from "./db"
import { projectDir, uvCommand } from "./run"
import type { Schedule } from "./types"

export const LABEL = "local.job-tracker.daily"
/** Shown as is; matches HOUR and MINUTE in job_tracker/schedule.py. */
export const DAILY_TIME = "7:00 AM"

export const agentsDir = () => process.env.JOB_TRACKER_AGENTS_DIR || path.join(os.homedir(), "Library", "LaunchAgents")
export const plistFile = () => path.join(agentsDir(), `${LABEL}.plist`)

/** The Mac's time zone ("America/Phoenix"), which launchd's 7:00 follows; null if unknown. */
export function macTimeZone(): string | null {
  if (process.env.JOB_TRACKER_MAC_TZ) return process.env.JOB_TRACKER_MAC_TZ // tests
  try {
    const target = readlinkSync("/etc/localtime")
    const i = target.indexOf("zoneinfo/")
    return i >= 0 ? target.slice(i + "zoneinfo/".length) : null
  } catch {
    return null
  }
}

export function readSchedule(): Schedule {
  return { on: existsSync(/*turbopackIgnore: true*/ plistFile()), time: DAILY_TIME, timeZone: macTimeZone() }
}

/**
 * On, but written before overnight tailoring: its command has no --daily, so the 7:00 run collects
 * and never tailors (job_tracker/schedule.py is_outdated). launchd's files are XML plists.
 */
export function scheduleOutdated(): boolean {
  let text: string
  try {
    text = readFileSync(/*turbopackIgnore: true*/ plistFile(), "utf8")
  } catch {
    return false // off
  }
  return !/<string>--daily<\/string>/.test(text)
}

const upgrade = globalThis as unknown as { __jobTrackerScheduleUpgrade?: Promise<void>; __jobTrackerScheduleUpgradeFailed?: boolean }

/**
 * Bring an outdated daily-check file up to date (`run_feed.py --schedule upgrade`, which keeps the
 * file's own database): Settings calls this as it loads (Kumal, Dec 2026: update the old file by
 * itself). One at a time, and only while the file is outdated. A failure (say a check is going,
 * which Python refuses to interrupt) is only logged and not tried again until the server restarts,
 * so a broken launchctl isn't called on every visit; the old file keeps working as before.
 */
export function upgradeOutdatedSchedule(): Promise<void> {
  if (upgrade.__jobTrackerScheduleUpgradeFailed || !scheduleOutdated()) return Promise.resolve()
  const project = projectDir()
  upgrade.__jobTrackerScheduleUpgrade ??= new Promise<void>((resolve) => {
    execFile(
      /*turbopackIgnore: true*/ uvCommand(),
      ["run", "--project", project, "python", path.join(project, "run_feed.py"), "--schedule", "upgrade"],
      { cwd: project, env: process.env, timeout: 60_000 },
      (err, _stdout, stderr) => {
        if (err) {
          upgrade.__jobTrackerScheduleUpgradeFailed = true
          console.error("[schedule] couldn't update the daily check for overnight tailoring:", String(stderr).trim() || err.message)
        }
        resolve()
      },
    )
  }).finally(() => {
    upgrade.__jobTrackerScheduleUpgrade = undefined
  })
  return upgrade.__jobTrackerScheduleUpgrade
}

export type ScheduleResult = { ok: true; schedule: Schedule; warning: string | null } | { ok: false; schedule: Schedule; error: string }

/** Turn the daily run on or off. Waits for Python (a couple of seconds). */
export function setSchedule(on: boolean): Promise<ScheduleResult> {
  const project = projectDir()
  return new Promise((resolve) => {
    execFile(
      /*turbopackIgnore: true*/ uvCommand(),
      ["run", "--project", project, "python", path.join(project, "run_feed.py"), "--db", dbPath(), "--schedule", on ? "on" : "off"],
      { cwd: project, env: process.env, timeout: 60_000 },
      (err, _stdout, stderr) => {
        const schedule = readSchedule()
        const lines = String(stderr).split("\n").map((l) => l.trim()).filter(Boolean)
        if (err) {
          const reason = lines.find((l) => l.startsWith("schedule: "))?.slice("schedule: ".length)
          const missing = (err as NodeJS.ErrnoException).code === "ENOENT"
          resolve({ ok: false, schedule, error: missing ? `couldn't find ${uvCommand()}` : (reason ?? "the command failed") })
          return
        }
        const warning = lines.find((l) => l.startsWith("warning: "))?.slice("warning: ".length) ?? null
        resolve({ ok: true, schedule, warning })
      },
    )
  })
}
