// @vitest-environment node
/**
 * lib/run.ts and lib/schedule.ts: reading the progress file run_feed.py writes, starting a run in the
 * background (one at a time), and the daily switch. `uv` is a fake shell script, so nothing real
 * runs and the real ~/Library/LaunchAgents is never touched.
 */
import { chmodSync, existsSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs"
import os from "node:os"
import path from "node:path"

import { spawn } from "node:child_process"

import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"

import { buildFixtureDb, type FixtureDb } from "./fixtures/db"

vi.mock("next/cache", () => ({ cacheTag: () => {}, cacheLife: () => {}, updateTag: vi.fn() }))
vi.mock("next/server", () => ({ connection: async () => {} }))

let fx: FixtureDb
let run: typeof import("@/lib/run")
let schedule: typeof import("@/lib/schedule")
let dbm: typeof import("@/lib/db")
let tmp: string
let progress: string

/**
 * Stands in for `uv run … run_feed.py`: writes a running progress file with its own pid, waits
 * FAKE_SLEEP seconds, then writes a finished one. With --schedule on|off it writes or removes the plist.
 */
const FAKE_UV = `#!/bin/sh
for a; do last="$prev:$a"; prev="$a"; done
case "$last" in
  --schedule:on) mkdir -p "$JOB_TRACKER_AGENTS_DIR"; echo plist > "$JOB_TRACKER_AGENTS_DIR/local.job-tracker.daily.plist"; echo "warning: test warning" >&2; exit 0;;
  --schedule:off) rm -f "$JOB_TRACKER_AGENTS_DIR/local.job-tracker.daily.plist"; exit 0;;
  --schedule:*) echo "schedule: launchctl said no" >&2; exit 1;;
esac
kind=collect
prev=""
for a; do
  [ "$prev" = "--db" ] && db="$a"
  [ "$a" = "--score-only" ] && kind=score-only
  prev="$a"
done
dir=$(dirname "$db")
now=$(date -u +%Y-%m-%dT%H:%M:%S+00:00)
printf '{"state":"running","pid":%d,"kind":"%s","started_at":"%s","stage":"boards","done":1,"total":4}' $$ "$kind" "$now" > "$dir/run-progress.json"
echo "fake $kind run on $db"
sleep "\${FAKE_SLEEP:-1}"
printf '{"state":"finished","pid":%d,"kind":"%s","started_at":"%s","finished_at":"%s","exit_code":0,"run_id":1}' $$ "$kind" "$now" "$now" > "$dir/run-progress.json"
`

beforeAll(async () => {
  fx = buildFixtureDb()
  process.env.JOB_TRACKER_DB = fx.file
  delete process.env.JOB_TRACKER_TZ
  tmp = mkdtempSync(path.join(os.tmpdir(), "job-tracker-run-"))
  const uv = path.join(tmp, "uv")
  writeFileSync(uv, FAKE_UV)
  chmodSync(uv, 0o755)
  process.env.JOB_TRACKER_UV = uv
  process.env.JOB_TRACKER_PROJECT = tmp
  process.env.JOB_TRACKER_AGENTS_DIR = path.join(tmp, "LaunchAgents")
  run = await import("@/lib/run")
  schedule = await import("@/lib/schedule")
  dbm = await import("@/lib/db")
  progress = run.progressFile()
}, 60_000)

afterAll(() => dbm?.closeDb())

const write = (v: unknown) => writeFileSync(progress, JSON.stringify(v))
const ago = (ms: number) => new Date(Date.now() - ms).toISOString().replace(/\.\d{3}Z$/, "+00:00")
const DEAD_PID = 2 ** 22 - 1 // above macOS's pid range

describe("reading the progress file", () => {
  beforeEach(() => writeFileSync(progress, ""))

  it("is not running when there's no usable file", () => {
    expect(run.readRunState()).toEqual({ running: false, last: null })
    writeFileSync(progress, "{half")
    expect(run.readRunState()).toEqual({ running: false, last: null })
  })

  it("is running while a run_feed process has that pid, with its stage and time", async () => {
    // A stand-in process whose command line names run_feed, like the real one.
    const child = spawn("/bin/sh", ["-c", "sleep 30", "run_feed.py"], { stdio: "ignore" })
    await new Promise((r) => child.once("spawn", r))
    try {
      write({ state: "running", pid: child.pid, kind: "collect", started_at: "2026-12-18T14:02:00+00:00", stage: "boards", done: 3, total: 79 })
      expect(run.readRunState(Date.parse("2026-12-18T14:05:00Z"))).toEqual({
        running: true,
        kind: "collect",
        startedAt: "2026-12-18T14:02:00+00:00",
        startedTime: "7:02 AM",
        stage: "boards",
        done: 3,
        total: 79,
      })
    } finally {
      child.kill()
    }
  })

  it("treats a live pid that isn't run_feed (a reused pid) as a crashed run", () => {
    write({ state: "running", pid: process.pid, kind: "collect", started_at: ago(60_000), stage: "boards" })
    expect(run.readRunState().running).toBe(false)
  })

  it("treats a dead pid as a crashed run", () => {
    write({ state: "running", pid: DEAD_PID, kind: "collect", started_at: ago(60_000), stage: "indeed" })
    const s = run.readRunState()
    expect(s).toMatchObject({ running: false, last: { exitCode: null, finishedTime: null } })
  })

  it("treats a run started over 2 hours ago as gone, even if the pid lives", () => {
    write({ state: "running", pid: process.pid, kind: "collect", started_at: ago(3 * 60 * 60 * 1000), stage: "boards" })
    expect(run.readRunState().running).toBe(false) // (also not run_feed; the age check comes first)
  })

  it("reads how a finished run went, with its run log row", () => {
    write({ state: "finished", pid: DEAD_PID, kind: "collect", started_at: "2026-12-18T14:02:00+00:00", finished_at: "2026-12-18T14:09:00+00:00", exit_code: 0, run_id: 1 })
    expect(run.readRunState()).toEqual({
      running: false,
      last: { kind: "collect", startedAt: "2026-12-18T14:02:00+00:00", finishedTime: "7:09 AM", exitCode: 0, runId: 1, runStatus: "ok", runError: null },
    })
  })

  it("ignores junk values", () => {
    write({ state: "running", pid: "1", kind: "rm -rf", started_at: ago(1000), stage: "boards" })
    expect(run.readRunState().running).toBe(false)
  })
})

describe("starting a run", () => {
  it("starts one in the background, refuses a second, and reads its end", async () => {
    writeFileSync(progress, "")
    process.env.FAKE_SLEEP = "2"
    const [first, same] = await Promise.all([run.startRun(), run.startRun()]) // two clicks at once
    expect(first).toMatchObject({ ok: true, state: { running: true } })
    expect(same).toMatchObject({ ok: false, busy: true })
    const second = await run.startRun()
    expect(second).toMatchObject({ ok: false, busy: true, state: { running: true } })
    await vi.waitFor(() => expect(run.readRunState()).toMatchObject({ running: true, stage: "boards", done: 1, total: 4 }), { timeout: 5000 })
    await vi.waitFor(() => expect(run.readRunState()).toMatchObject({ running: false, last: { exitCode: 0, runId: 1 } }), { timeout: 8000, interval: 200 })
    expect(readFileSync(run.refreshLog(), "utf8")).toContain(`fake collect run on ${fx.file}`)
  }, 15_000)

  it("starts a re-score (--score-only) after a filter change", async () => {
    process.env.FAKE_SLEEP = "1"
    await vi.waitFor(() => expect(run.readRunState().running).toBe(false), { timeout: 8000 })
    const r = await run.startRun("score-only")
    expect(r).toMatchObject({ ok: true, state: { running: true, kind: "score-only" } })
    await vi.waitFor(() => expect(run.readRunState()).toMatchObject({ running: false, last: { kind: "score-only", exitCode: 0 } }), { timeout: 8000, interval: 200 })
    expect(readFileSync(run.rescoreLog(), "utf8")).toContain(`fake score-only run on ${fx.file}`)
    expect(readFileSync(run.refreshLog(), "utf8")).toContain("fake collect run") // the last Refresh's log is kept
  }, 15_000)

  it("says so when uv can't be found", async () => {
    const real = process.env.JOB_TRACKER_UV
    process.env.JOB_TRACKER_UV = path.join(tmp, "no-such-uv")
    try {
      await vi.waitFor(() => expect(run.readRunState().running).toBe(false), { timeout: 8000 })
      const r = await run.startRun()
      expect(r).toMatchObject({ ok: false, busy: false })
      expect(!r.ok && !r.busy && r.error).toMatch(/couldn't find .*no-such-uv/)
    } finally {
      process.env.JOB_TRACKER_UV = real
    }
  }, 15_000)
})

describe("the daily run", () => {
  it("is off without the LaunchAgent file, on with it, and switches through run_feed.py", async () => {
    process.env.JOB_TRACKER_MAC_TZ = "America/Phoenix"
    expect(schedule.readSchedule()).toEqual({ on: false, time: "7:00 AM", timeZone: "America/Phoenix" })
    const on = await schedule.setSchedule(true)
    expect(on).toEqual({ ok: true, schedule: { on: true, time: "7:00 AM", timeZone: "America/Phoenix" }, warning: "test warning" })
    expect(existsSync(schedule.plistFile())).toBe(true)
    const off = await schedule.setSchedule(false)
    expect(off).toMatchObject({ ok: true, schedule: { on: false } })
    expect(existsSync(schedule.plistFile())).toBe(false)
  })

  it("passes on Python's reason when it can't", async () => {
    const real = process.env.JOB_TRACKER_UV
    const failing = path.join(tmp, "uv-fails")
    writeFileSync(failing, '#!/bin/sh\necho "schedule: launchctl said no" >&2\nexit 1\n')
    chmodSync(failing, 0o755)
    process.env.JOB_TRACKER_UV = failing
    try {
      expect(await schedule.setSchedule(true)).toEqual({ ok: false, schedule: { on: false, time: "7:00 AM", timeZone: "America/Phoenix" }, error: "launchctl said no" })
    } finally {
      process.env.JOB_TRACKER_UV = real
    }
  })

  it("uses ~/Library/LaunchAgents by default", () => {
    const real = process.env.JOB_TRACKER_AGENTS_DIR
    delete process.env.JOB_TRACKER_AGENTS_DIR
    try {
      expect(schedule.plistFile()).toBe(path.join(os.homedir(), "Library", "LaunchAgents", "local.job-tracker.daily.plist"))
    } finally {
      process.env.JOB_TRACKER_AGENTS_DIR = real
    }
  })
})

