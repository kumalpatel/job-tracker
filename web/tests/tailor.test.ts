// @vitest-environment node
/**
 * lib/tailor.ts: reading tailor-progress.json, starting `python -m tailor` in the background (one at
 * a time), reading a job's tailored folder, what tailoring again does (mirrors tailor/output.py),
 * and which PDFs may be served. `uv` is a fake shell script, so nothing real runs.
 */
import { spawn } from "node:child_process"
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs"
import os from "node:os"
import path from "node:path"
import { DatabaseSync } from "node:sqlite"

import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"

import { parseQuestions, stepText } from "@/lib/tailor-shared"

import { buildFixtureDb, type FixtureDb } from "./fixtures/db"

vi.mock("next/cache", () => ({ cacheTag: () => {}, cacheLife: () => {}, updateTag: vi.fn() }))
vi.mock("next/server", () => ({ connection: async () => {} }))

let fx: FixtureDb
let tailor: typeof import("@/lib/tailor")
let dbm: typeof import("@/lib/db")
let tmp: string
let progress: string

/**
 * Stands in for `uv run … python -m tailor --job <id> --db <db>`: FAKE_TAILOR_EXIT=5 exits at once
 * like a run that found the lock taken; otherwise it writes running (step 3, rewrite 1), waits until
 * the test makes the file "let-it-finish" next to the database (or 20 seconds or so, if the test died),
 * and writes finished with FAKE_TAILOR_EXIT (default 0).
 */
const FAKE_UV = `#!/bin/sh
prev=""
for a; do
  [ "$prev" = "--db" ] && db="$a"
  [ "$prev" = "--job" ] && job="$a"
  prev="$a"
done
code=\${FAKE_TAILOR_EXIT:-0}
if [ "$code" = 5 ]; then echo "tailor: a tailor run is already going (for Globex); wait for it to finish" >&2; exit 5; fi
if [ "$code" = 2 ]; then echo "python -m tailor: error: argument --job: expected one argument" >&2; exit 2; fi
dir=$(dirname "$db")
now=$(date -u +%Y-%m-%dT%H:%M:%S+00:00)
printf '{"state":"running","pid":%d,"job":"%s","job_id":%s,"company":"Acme","title":"Engineer","started_at":"%s","step":3,"rewrite":1}' $$ "$job" "$job" "$now" > "$dir/tailor-progress.json"
echo "tailoring for Engineer at Acme" >&2
i=0
while [ ! -e "$dir/let-it-finish" ] && [ $i -lt 400 ]; do sleep 0.05; i=$((i + 1)); done
printf '{"state":"finished","pid":%d,"job":"%s","job_id":%s,"company":"Acme","title":"Engineer","started_at":"%s","finished_at":"%s","step":6,"exit_code":%s}' $$ "$job" "$job" "$now" "$now" "$code" > "$dir/tailor-progress.json"
exit "$code"
`

beforeAll(async () => {
  fx = buildFixtureDb()
  process.env.JOB_TRACKER_DB = fx.file
  delete process.env.JOB_TRACKER_TZ
  tmp = mkdtempSync(path.join(os.tmpdir(), "job-tracker-tailor-"))
  const uv = path.join(tmp, "uv")
  writeFileSync(uv, FAKE_UV)
  chmodSync(uv, 0o755)
  process.env.JOB_TRACKER_UV = uv
  process.env.JOB_TRACKER_PROJECT = tmp
  tailor = await import("@/lib/tailor")
  dbm = await import("@/lib/db")
  progress = tailor.tailorProgressFile()
}, 60_000)

afterAll(() => dbm?.closeDb())

const write = (v: unknown) => writeFileSync(progress, JSON.stringify(v))
const ago = (ms: number) => new Date(Date.now() - ms).toISOString().replace(/\.\d{3}Z$/, "+00:00")
const DEAD_PID = 2 ** 22 - 1

/**
 * A live process whose command line says `-m tailor`, like the real one, until it's killed. The shell
 * waits in its own `read`. With a command to run (`sleep 30`) it turns into that command a few
 * milliseconds later, and then `ps` no longer says `-m tailor`.
 */
async function liveTailor() {
  const child = spawn("/bin/sh", ["-c", "read _", "-m tailor"], { stdio: ["pipe", "ignore", "ignore"] })
  await new Promise((resolve, reject) => child.once("spawn", () => resolve(null)).once("error", reject))
  return child
}

describe("the words", () => {
  it("names the step, and the rewrite only while writing or checking", () => {
    expect(stepText(3, 1)).toBe("Step 3 of 6 · Writing the resume · rewrite 1 of 2")
    expect(stepText(4, 2)).toBe("Step 4 of 6 · Fact check · rewrite 2 of 2")
    expect(stepText(5, null)).toBe("Step 5 of 6 · Building to one page")
    expect(stepText(0, null)).toBe("Starting")
  })

  it("reads questions.md into its sections, in the page's order, without the intro", () => {
    const md = [
      "# Questions: Engineer at Acme",
      "",
      "This resume needs your answers before it's ready. Nothing below was guessed or filled in.",
      "",
      "## Keywords you might have",
      "",
      "- [ ] GraphQL (required keyword) isn't anywhere in the library.",
      "",
      "## Library additions to consider",
      "",
      "Only add these if they're true. The tailor step never writes to the library.",
      "",
      "- Add the React stack to the dashboards bullet.",
      "",
      "## Questions the job asks",
      "",
      "- [ ] The job asks: Can you start in January?",
      "- [x] The job asks: Are you over 18?",
      "",
      "## Claims the fact check couldn't back",
      "",
    ].join("\n")
    expect(parseQuestions(md)).toEqual([
      { heading: "Questions the job asks", items: ["The job asks: Can you start in January?", "The job asks: Are you over 18?"] },
      { heading: "Keywords you might have", items: ["GraphQL (required keyword) isn't anywhere in the library."] },
      { heading: "Library additions to consider", items: ["Add the React stack to the dashboards bullet."] },
    ])
  })
})

describe("reading the progress file", () => {
  beforeEach(() => writeFileSync(progress, ""))

  it("is not running when there's no usable file", () => {
    expect(tailor.readTailorState()).toEqual({ running: false, last: null })
  })

  it("is running while a tailor process has that pid, with its job and step", async () => {
    const child = await liveTailor()
    try {
      write({ state: "running", pid: child.pid, job: "7", job_id: 7, company: "Globex", title: "Engineer", started_at: "2026-12-18T21:14:00+00:00", step: 3, rewrite: 1 })
      expect(tailor.readTailorState()).toEqual({
        running: true,
        jobId: "7",
        company: "Globex",
        title: "Engineer",
        step: 3,
        rewrite: 1,
        startedAt: "2026-12-18T21:14:00+00:00",
        startedTime: "2:14 PM",
      })
    } finally {
      child.kill()
    }
  })

  it("a live tailor process is running however long it has taken", async () => {
    const child = await liveTailor()
    try {
      write({ state: "running", pid: child.pid, job_id: 7, started_at: ago(5 * 60 * 60 * 1000), step: 5 })
      expect(tailor.readTailorState()).toMatchObject({ running: true, step: 5 })
    } finally {
      child.kill()
    }
  })

  it("treats a dead pid, or a live one that isn't tailor, as a crash", () => {
    write({ state: "running", pid: DEAD_PID, job_id: 7, started_at: ago(60_000), step: 2 })
    expect(tailor.readTailorState()).toMatchObject({ running: false, last: { jobId: "7", exitCode: null, failure: { kind: "crashed" } } })
    write({ state: "running", pid: process.pid, job_id: 7, started_at: ago(60_000), step: 2 })
    expect(tailor.readTailorState().running).toBe(false)
  })

  it("reads each way a run can end", () => {
    const base = { state: "finished", pid: DEAD_PID, job_id: 7, company: "Globex", title: "Engineer", started_at: "2026-12-18T21:14:00+00:00", finished_at: "2026-12-18T21:16:00+00:00" }
    write({ ...base, exit_code: 0, folder: "applications/x" })
    expect(tailor.readTailorState()).toEqual({
      running: false,
      last: { jobId: "7", company: "Globex", title: "Engineer", startedAt: base.started_at, finishedTime: "2:16 PM", exitCode: 0, failure: null },
    })
    write({
      ...base,
      exit_code: 3,
      error: { kind: "fact_check", message: "m", failures: [{ claim_id: "summary", text: "Led a team", problem: "No lead role." }], questions: ["Did you lead a team?"] },
    })
    expect(tailor.readTailorState()).toMatchObject({
      last: { exitCode: 3, failure: { kind: "fact_check", failures: [{ claimId: "summary", text: "Led a team", problem: "No lead role." }], questions: ["Did you lead a team?"] } },
    })
    write({ ...base, exit_code: 4, error: { kind: "too_long", message: "m", dropped: ["team/dash"] } })
    expect(tailor.readTailorState()).toMatchObject({ last: { failure: { kind: "too_long", dropped: ["team/dash"] } } })
    write({ ...base, exit_code: 1, error: { kind: "error", message: "the claude command isn't on PATH (install Claude Code)\nmore" } })
    expect(tailor.readTailorState()).toMatchObject({ last: { failure: { kind: "error", message: "the claude command isn't on PATH (install Claude Code)" } } })
  })

  it("ignores junk values", () => {
    write({ state: "running", pid: "1", job_id: "1; rm", started_at: ago(1000), step: 99 })
    expect(tailor.readTailorState()).toMatchObject({ running: false, last: { jobId: null } })
  })
})

describe("starting a run", () => {
  const jobId = () => fx.idOf("gen-28")

  it("starts one in the background, refuses a second, and reads its end", async () => {
    writeFileSync(progress, "")
    const letItFinish = path.join(path.dirname(progress), "let-it-finish")
    rmSync(letItFinish, { force: true })
    delete process.env.FAKE_TAILOR_EXIT
    const [first, second] = await Promise.all([tailor.startTailor(jobId()), tailor.startTailor(jobId())])
    expect(first).toMatchObject({ ok: true, state: { running: true, jobId: jobId() } })
    expect(second).toMatchObject({ ok: false, busy: true })
    await vi.waitFor(() => expect(tailor.readTailorState()).toMatchObject({ running: true, step: 3, rewrite: 1 }), { timeout: 3000 })
    expect(await tailor.startTailor(jobId())).toMatchObject({ ok: false, busy: true })
    writeFileSync(letItFinish, "")
    await vi.waitFor(() => expect(tailor.readTailorState()).toMatchObject({ running: false, last: { exitCode: 0 } }), { timeout: 6000 })
    expect(readFileSync(tailor.tailorLog(), "utf8")).toContain("tailoring for Engineer at Acme")
  }, 15_000)

  it("a busy spawn doesn't hide the outcome of the run that held the lock", async () => {
    writeFileSync(progress, "")
    process.env.FAKE_TAILOR_EXIT = "5"
    expect(await tailor.startTailor(jobId())).toMatchObject({ ok: true })
    await vi.waitFor(() => expect(tailor.readTailorState()).toMatchObject({ last: { exitCode: 5 } }), { timeout: 3000 })
    // The terminal run that had the lock finishes and writes its file.
    write({ state: "finished", pid: DEAD_PID, job_id: 99, company: "Globex", started_at: ago(60_000), updated_at: ago(0), exit_code: 0 })
    expect(tailor.readTailorState()).toMatchObject({ running: false, last: { jobId: "99", exitCode: 0 } })
    delete process.env.FAKE_TAILOR_EXIT
  })

  it("reports a run that ended before it could write its file (another run had the lock, or bad arguments)", async () => {
    writeFileSync(progress, "")
    process.env.FAKE_TAILOR_EXIT = "5"
    expect(await tailor.startTailor(jobId())).toMatchObject({ ok: true })
    await vi.waitFor(() => expect(tailor.readTailorState()).toMatchObject({ running: false, last: { jobId: jobId(), exitCode: 5, failure: { kind: "busy" } } }), { timeout: 3000 })
    process.env.FAKE_TAILOR_EXIT = "2"
    expect(await tailor.startTailor(jobId())).toMatchObject({ ok: true })
    await vi.waitFor(
      () => expect(tailor.readTailorState()).toMatchObject({ last: { exitCode: 2, failure: { kind: "error", message: "python -m tailor: error: argument --job: expected one argument" } } }),
      { timeout: 3000 },
    )
    delete process.env.FAKE_TAILOR_EXIT
  }, 10_000)
})

describe("what tailoring again does (same rule as tailor/output.py choose_folder)", () => {
  const row = (created_at: string, sent_at: string | null = null) => ({ created_at, sent_at })

  it("sent folders but not applied now (an undone Applied): a new copy, never a replace", () => {
    expect(tailor.planFor([row("2026-12-18T10:00:00+00:00", "2026-12-19T10:00:00+00:00")], null)).toEqual({ sent: [true], plan: { kind: "new-copy", appliedOn: null } })
  })

  it("first time, and replacing the unsent folder", () => {
    expect(tailor.planFor([], null).plan).toEqual({ kind: "first" })
    expect(tailor.planFor([row("2026-12-18T10:00:00+00:00")], null)).toEqual({ sent: [false], plan: { kind: "replace" } })
  })

  it("after applying: what existed then is sent, and the next run makes a new copy", () => {
    const applied = "2026-12-19T10:00:00+00:00"
    expect(tailor.planFor([row("2026-12-18T10:00:00+00:00")], applied)).toEqual({ sent: [true], plan: { kind: "new-copy", appliedOn: "2026-12-19" } })
  })

  it("a copy made after applying is replaced, not piled up", () => {
    const applied = "2026-12-19T10:00:00+00:00"
    const rows = [row("2026-12-20T10:00:00+00:00"), row("2026-12-18T10:00:00+00:00", applied)]
    expect(tailor.planFor(rows, applied)).toEqual({ sent: [false, true], plan: { kind: "replace-copy" } })
  })

  it("applied with no date in the history: everything is sent unless something already was", () => {
    expect(tailor.planFor([row("a"), row("b")], "")).toEqual({ sent: [true, true], plan: { kind: "new-copy", appliedOn: null } })
    expect(tailor.planFor([row("c"), row("b", "x")], "")).toEqual({ sent: [false, true], plan: { kind: "replace-copy" } })
  })
})

describe("a job's tailored folder", () => {
  let conn: DatabaseSync
  const root = () => path.join(tmp, "applications")
  const id = () => fx.idOf("gen-28")

  const makeFolder = (name: string, files: Record<string, string>) => {
    const dir = path.join(root(), name)
    mkdirSync(dir, { recursive: true })
    for (const [f, body] of Object.entries(files)) writeFileSync(path.join(dir, f), body)
    return dir
  }
  const addRow = (folder: string, created: string, opts: { sent?: string; needs?: number; job?: string } = {}) =>
    Number(
      conn
        .prepare("INSERT INTO applications (job_id, folder, created_at, updated_at, needs_answers, keyword_match_base, keyword_match_tailored, sent_at) VALUES (?, ?, ?, ?, ?, 42, 42, ?)")
        .run(Number(opts.job ?? id()), folder, created, created, opts.needs ?? 1, opts.sent ?? null).lastInsertRowid,
    )

  beforeAll(() => {
    conn = new DatabaseSync(fx.file)
  })
  beforeEach(() => {
    conn.exec("DELETE FROM applications")
    rmSync(root(), { recursive: true, force: true })
    conn.prepare("UPDATE jobs SET status = 'saved' WHERE id = ?").run(Number(id()))
    conn.prepare("DELETE FROM status_history WHERE job_id = ? AND status IN ('applied', 'interviewing', 'offer')").run(Number(id()))
  })
  afterAll(() => conn.close())

  it("is empty for a job never tailored", () => {
    expect(tailor.readTailored(id())).toEqual({ latest: null, sent: null, plan: { kind: "first" } })
  })

  it("leaves out folders outside applications/ (tailor wouldn't replace them)", () => {
    addRow("/somewhere/else/2026-12-20-acme-engineer", "2026-12-20T21:16:00+00:00")
    expect(tailor.readTailored(id())).toEqual({ latest: null, sent: null, plan: { kind: "first" } })
  })

  it("reads the keyword match and the questions, and serves only its own PDF", () => {
    makeFolder("2026-12-20-acme-engineer", {
      "resume.pdf": "%PDF-1.4 fake",
      "keyword_match.json": JSON.stringify({
        base: { score: 42 },
        tailored: { score: 42 },
        gained: [],
        still_missing: [
          { term: "GraphQL", kind: "required", status: "ask" },
          { term: "MySQL", kind: "preferred", status: "never_used" },
          { term: "Nonsense", status: "made_up" },
        ],
      }),
      "questions.md": "# Q\n\n## Keywords you might have\n\n- [ ] GraphQL?\n",
    })
    const rowId = addRow("applications/2026-12-20-acme-engineer", "2026-12-20T21:16:00+00:00")
    const t = tailor.readTailored(id())
    expect(t.plan).toEqual({ kind: "replace" })
    expect(t.sent).toBeNull()
    expect(t.latest).toEqual({
      id: rowId,
      folder: "2026-12-20-acme-engineer",
      madeOn: "2026-12-20",
      madeTime: "2:16 PM",
      present: true,
      sent: false,
      needsAnswers: false, // only a suggestion, whatever the database says
      keywords: { base: 42, tailored: 42, gained: [], missing: [{ term: "GraphQL", status: "ask" }, { term: "MySQL", status: "never_used" }] },
      questions: [{ heading: "Keywords you might have", items: ["GraphQL?"] }],
    })
    expect(tailor.resumePdfPath(rowId)).toMatch(/2026-12-20-acme-engineer\/resume\.pdf$/)
    expect(tailor.resumePdfPath(rowId + 999)).toBeNull()
  })

  it("a condition or a question about the company leaves an old resume Ready, whatever the database says", () => {
    makeFolder("form", { "resume.pdf": "%PDF", "questions.md": "# Q\n\n## Questions the job asks\n\n- [ ] The job asks: Able to travel less than 10%?\n- [ ] The job asks: Which of our products is your favorite?\n" })
    addRow("applications/form", "2026-12-20T10:00:00+00:00", { needs: 1 })
    const latest = tailor.readTailored(id()).latest!
    expect(latest.needsAnswers).toBe(false)
    expect(latest.questions[0].items).toHaveLength(2) // still there to show
    expect(tailor.readToApplyResumes()[id()].status).toBe("ready")
  })

  it("Needs answers comes from questions.md: only what the job asks", () => {
    const file = (h: string) => ({ "resume.pdf": "%PDF", "questions.md": `# Q\n\n## ${h}\n\n- [ ] Have you used Go?\n` })
    makeFolder("asks", file("Questions the job asks"))
    makeFolder("claims", file("Claims the fact check couldn't back"))
    addRow("applications/asks", "2026-12-20T10:00:00+00:00", { needs: 0 })
    expect(tailor.readTailored(id()).latest!.needsAnswers).toBe(true)
    expect(tailor.readToApplyResumes()[id()].status).toBe("needs_answers")
    addRow("applications/claims", "2026-12-20T11:00:00+00:00", { needs: 1 })
    expect(tailor.readTailored(id()).latest!.needsAnswers).toBe(false)
    expect(tailor.readToApplyResumes()[id()].status).toBe("ready")
  })

  it("goes by the database when the folder is gone", () => {
    addRow("applications/gone", "2026-12-20T10:00:00+00:00", { needs: 1 })
    expect(tailor.readToApplyResumes()[id()].status).toBe("needs_answers")
  })

  it("says when the folder is gone", () => {
    addRow("applications/gone", "2026-12-20T21:16:00+00:00")
    expect(tailor.readTailored(id()).latest).toMatchObject({ present: false, keywords: null, questions: [] })
  })

  it("after applying, shows the newer copy and links the one you sent", () => {
    makeFolder("sent-one", { "resume.pdf": "%PDF sent" })
    makeFolder("sent-one-2", { "resume.pdf": "%PDF copy" })
    conn.prepare("UPDATE jobs SET status = 'applied' WHERE id = ?").run(Number(id()))
    conn.prepare("INSERT INTO status_history (job_id, status, changed_at) VALUES (?, 'applied', '2026-12-19T10:00:00+00:00')").run(Number(id()))
    const sentId = addRow("applications/sent-one", "2026-12-18T10:00:00+00:00", { sent: "2026-12-19T10:00:00+00:00" })
    addRow("applications/sent-one-2", "2026-12-20T10:00:00+00:00")
    const t = tailor.readTailored(id())
    expect(t.latest).toMatchObject({ folder: "sent-one-2", sent: false })
    expect(t.sent).toMatchObject({ id: sentId, folder: "sent-one", sent: true })
    expect(t.plan).toEqual({ kind: "replace-copy" })
  })

  it("never serves anything outside applications/", () => {
    const outside = mkdtempSync(path.join(os.tmpdir(), "job-tracker-outside-"))
    writeFileSync(path.join(outside, "resume.pdf"), "%PDF secret")
    expect(tailor.resumePdfPath(addRow(outside, "2026-12-20T10:00:00+00:00"))).toBeNull()
    expect(tailor.resumePdfPath(addRow("applications/../data", "2026-12-20T11:00:00+00:00"))).toBeNull()
    expect(tailor.resumePdfPath(addRow("applications/a/b", "2026-12-20T12:00:00+00:00"))).toBeNull()
    // A folder inside applications/ that is a link to somewhere else.
    mkdirSync(root(), { recursive: true })
    symlinkSync(outside, path.join(root(), "linked"))
    expect(tailor.resumePdfPath(addRow("applications/linked", "2026-12-20T13:00:00+00:00"))).toBeNull()
    // A resume.pdf that is a link out.
    const dir = makeFolder("pdf-link", {})
    symlinkSync(path.join(outside, "resume.pdf"), path.join(dir, "resume.pdf"))
    expect(tailor.resumePdfPath(addRow("applications/pdf-link", "2026-12-20T14:00:00+00:00"))).toBeNull()
  })
})

describe("only the dashboard on this computer may read a resume or start a run", () => {
  const h = (o: Record<string, string>) => new Headers(o)
  it("allows the app itself and a typed address, refuses other sites and other host names", async () => {
    const { onThisComputer } = await import("@/lib/same-origin")
    expect(onThisComputer(h({ host: "127.0.0.1:3000", "sec-fetch-site": "same-origin" }))).toBe(true)
    expect(onThisComputer(h({ host: "localhost:3000", "sec-fetch-site": "none" }))).toBe(true)
    expect(onThisComputer(h({ host: "[::1]:3000" }))).toBe(true)
    expect(onThisComputer(h({ host: "127.0.0.1:3000", "sec-fetch-site": "cross-site" }))).toBe(false)
    expect(onThisComputer(h({ host: "127.0.0.1:3000", "sec-fetch-site": "same-site" }))).toBe(false)
    expect(onThisComputer(h({ host: "evil.example:3000", "sec-fetch-site": "same-origin" }))).toBe(false) // DNS rebinding
    expect(onThisComputer(h({}))).toBe(false)
  })
})
