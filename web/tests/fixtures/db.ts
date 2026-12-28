/**
 * A throwaway SQLite file for the data-module tests: the real schema (made by the Python code, so
 * it can't drift), filled with the fixture jobs, plus a few rows the app must never show.
 *
 * Fixture ids ("gen-28") become numbers 1, 2, 3…; `idOf` maps them.
 */
import { execFileSync } from "node:child_process"
import { existsSync, mkdtempSync, writeFileSync } from "node:fs"
import os from "node:os"
import path from "node:path"
import { DatabaseSync } from "node:sqlite"

import { FAKE_JOBS, FAKE_RESUME } from "./fake-data"

/** The repo: the nearest folder up from where the tests run that has run_feed.py (Playwright loads this file as CommonJS, without import.meta). */
function findRepo(from: string): string {
  for (let dir = path.resolve(from); ; dir = path.dirname(dir)) {
    if (existsSync(path.join(dir, "run_feed.py"))) return dir
    if (path.dirname(dir) === dir) throw new Error(`run_feed.py not found above ${from}`)
  }
}
const REPO = findRepo(process.cwd())

/** 7:00 AM in Phoenix (UTC-7) on an ISO day. */
const at7am = (day: string) => `${day}T14:00:00+00:00`

/** The flags as the scorer stores them: the degree one carries the posting's sentence. */
const storedFlags = (j: (typeof FAKE_JOBS)[number]) =>
  j.flags.filter((f) => f !== "No salary listed").map((f) => (f === j.degree?.label ? `${f}: “${j.degree.sentence}”` : f))

export type FixtureDb = { file: string; dir: string; idOf: (fakeId: string) => string; extra: { excluded: string; duplicate: string; closedUntouched: string; closedApplied: string } }

export function buildFixtureDb(): FixtureDb {
  const dir = mkdtempSync(path.join(os.tmpdir(), "job-tracker-test-"))
  const file = path.join(dir, "job_tracker.db")
  execFileSync("uv", ["run", "--project", REPO, "python", "-c", "import sys; from job_tracker import db; db.connect(sys.argv[1]).close()", file], {
    cwd: REPO,
    stdio: "pipe",
  })
  writeFileSync(path.join(dir, "resume.md"), `# Test Person\n\n## Skills\n\n- Languages: ${FAKE_RESUME.skills.join(", ")}\n`)

  const conn = new DatabaseSync(file)
  const ids = new Map(FAKE_JOBS.map((j, i) => [j.id, i + 1]))
  conn.exec("BEGIN")
  conn
    .prepare("INSERT INTO runs (id, started_at, finished_at, status, companies_checked, jobs_found) VALUES (1, ?, ?, 'ok', 3, 120)")
    .run("2026-12-18T13:55:00+00:00", at7am("2026-12-18"))
  for (const [i, ats] of ["greenhouse", "greenhouse", "lever"].entries())
    conn.prepare("INSERT INTO companies (name, ats, slug, added_via, created_at) VALUES (?, ?, ?, 'seed', ?)").run(`Co ${i}`, ats, `co-${i}`, at7am("2026-12-01"))
  conn.prepare("INSERT INTO run_sources (run_id, source, started_at, duration_ms, ok, jobs_found) VALUES (1, 'greenhouse', ?, 100, 1, 58)").run(at7am("2026-12-18"))
  conn.prepare("INSERT INTO run_sources (run_id, source, started_at, duration_ms, ok, jobs_found) VALUES (1, 'indeed', ?, 100, 1, 12)").run(at7am("2026-12-18"))
  // One board that didn't answer, so Settings has a failed source to show.
  conn
    .prepare("INSERT INTO run_sources (run_id, company_id, source, started_at, duration_ms, ok, jobs_found, http_status, error) VALUES (1, 3, 'lever', ?, 100, 0, 0, 503, 'HTTP 503')")
    .run(at7am("2026-12-18"))

  const insertJob = conn.prepare(
    `INSERT INTO jobs (id, source, ats, external_id, company, title, role_family, locations, remote, employment_type, salary_min, salary_max,
                       salary_currency, salary_period, first_seen_at, last_seen_at, url, apply_url, description, status, status_changed_at,
                       duplicate_of, excluded_reason, listing_closed_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'full_time', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
  )
  const insertHistory = conn.prepare("INSERT INTO status_history (job_id, status, changed_at, note) VALUES (?, ?, ?, ?)")
  const insertScore = conn.prepare("INSERT INTO job_scores (job_id, score, reasons, red_flags, scored_at) VALUES (?, ?, ?, ?, ?)")

  for (const j of FAKE_JOBS) {
    const id = ids.get(j.id)!
    const source = j.source.toLowerCase()
    const last = j.history[j.history.length - 1]
    insertJob.run(
      id,
      source,
      source === "indeed" ? null : source,
      j.id,
      j.company,
      j.title,
      j.family,
      JSON.stringify([j.location]),
      j.remote ? 1 : 0,
      j.salary ? j.salary[0] * 1000 : null,
      j.salary ? j.salary[1] * 1000 : null,
      j.salary ? "USD" : null,
      j.salary ? "year" : null,
      at7am(j.foundOn),
      at7am("2026-12-18"),
      j.url,
      j.url,
      j.about,
      j.status,
      at7am(last.date),
      null,
      null,
      null,
    )
    for (const [n, e] of j.history.entries())
      insertHistory.run(id, e.status, `${e.date}T15:00:${String(n).padStart(2, "0")}+00:00`, e.status === "closed" ? (j.closedReason ?? null) : null)
    insertScore.run(id, j.score, JSON.stringify(j.reasons), JSON.stringify(storedFlags(j)), at7am("2026-12-18"))
  }
  for (const j of FAKE_JOBS) if (j.repostOf) conn.prepare("UPDATE jobs SET repost_of = ? WHERE id = ?").run(ids.get(j.repostOf.jobId)!, ids.get(j.id)!)

  // Rows the app must never show as new: filtered out, a duplicate, and an untouched job whose listing closed.
  // And one it must keep: a job you applied to whose listing closed since.
  let next = FAKE_JOBS.length + 1
  const extra = (label: string, set: { status?: string; duplicate_of?: number; excluded_reason?: string; listing_closed_at?: string }) => {
    const id = next++
    insertJob.run(
      id, "greenhouse", "greenhouse", `extra-${label}`, "Hidden Co", `Hidden ${label}`, "software", "[]", 0, null, null, null, null,
      at7am("2026-12-18"), at7am("2026-12-18"), null, null, "", set.status ?? "new", at7am("2026-12-18"),
      set.duplicate_of ?? null, set.excluded_reason ?? null, set.listing_closed_at ?? null,
    ) // prettier-ignore
    insertHistory.run(id, "new", at7am("2026-12-17"), null)
    if (set.status && set.status !== "new") insertHistory.run(id, set.status, at7am("2026-12-18"), null)
    insertScore.run(id, 80, "[]", "[]", at7am("2026-12-18"))
    return String(id)
  }
  const extras = {
    excluded: extra("excluded", { excluded_reason: "senior title" }),
    duplicate: extra("duplicate", { duplicate_of: 1 }),
    closedUntouched: extra("closed", { listing_closed_at: at7am("2026-12-18") }),
    closedApplied: extra("applied", { status: "applied", listing_closed_at: at7am("2026-12-18") }),
  }
  conn.exec("COMMIT")
  conn.close()

  return {
    file,
    dir,
    idOf: (fakeId) => {
      const id = ids.get(fakeId)
      if (!id) throw new Error(`no fixture job ${fakeId}`)
      return String(id)
    },
    extra: extras,
  }
}
