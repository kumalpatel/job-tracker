#!/usr/bin/env node
/**
 * Stands in for `uv run … python …` in the browser tests (JOB_TRACKER_UV points here), so an email
 * check, a run and tailoring start and end the way the real ones do, without Gmail, Claude or the
 * job boards. It writes what Python writes (the same tables and progress files), a little slower
 * than instantly so the page sees "running" first.
 *
 * Its own command line keeps the real arguments (`-m inbox`, `run_feed.py`, `-m tailor`), which is
 * how the app tells a live check, run or tailor apart from a reused pid.
 */
import { existsSync, mkdirSync, renameSync, rmSync, writeFileSync } from "node:fs"
import path from "node:path"
import { DatabaseSync } from "node:sqlite"

const args = process.argv.slice(2)
const has = (a) => args.includes(a)
const after = (a) => args[args.indexOf(a) + 1]
// `run_feed.py --schedule upgrade` has no --db; nothing here reads the database for it.
const dbFile = has("--db") ? after("--db") : null
const dir = dbFile ? path.dirname(dbFile) : null
const now = () => new Date().toISOString().replace("Z", "+00:00")
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const STEP_MS = Number(process.env.E2E_FAKE_MS ?? 1500)

const bump = (conn) =>
  conn
    .prepare("INSERT INTO app_settings (key, value, updated_at) VALUES ('write_counter', '1', ?) ON CONFLICT(key) DO UPDATE SET value = CAST(CAST(value AS INTEGER) + 1 AS TEXT), updated_at = excluded.updated_at")
    .run(now())

/** Replaced in one step, like tailor/progress.py and the run's progress file. */
function writeJson(file, value) {
  const tmp = `${file}.${process.pid}.tmp`
  writeFileSync(tmp, JSON.stringify(value))
  renameSync(tmp, file)
}

async function emailCheck() {
  const conn = new DatabaseSync(dbFile)
  const started = now()
  const trigger = has("--trigger") ? after("--trigger") : "manual"
  const { lastInsertRowid: id } = conn.prepare("INSERT INTO email_checks (trigger, started_at, state, pid) VALUES (?, ?, 'running', ?)").run(trigger, started, process.pid)
  await sleep(STEP_MS)
  // One interview invite for the best job, so Home grows above where you are when it lands.
  const job = conn.prepare("SELECT id, company, title FROM jobs WHERE status = 'applied' ORDER BY id LIMIT 1").get()
  const t = now()
  conn.exec("BEGIN")
  conn
    .prepare(
      `INSERT INTO email_messages (gmail_id, thread_id, received_at, sender, subject, kind, company, role, summary, job_id, matched_by, outcome, check_id, created_at, updated_at)
       VALUES (?, ?, ?, 'recruiter@example.com', 'Interview invite', 'interview', ?, ?, 'Wants to set up a call', ?, 'auto', 'none', ?, ?, ?)`,
    )
    .run(`fake-${id}`, `thread-${id}`, t, job?.company ?? "Example Co", job?.title ?? "Analyst", job?.id ?? null, id, t, t)
  conn.prepare("UPDATE email_checks SET state = 'ok', finished_at = ?, found = 1, sorted = 1 WHERE id = ?").run(now(), id)
  bump(conn)
  conn.exec("COMMIT")
  conn.close()
}

/** A launchd agent's file on or off (the app reads only whether it's there). */
function schedule(label, on) {
  const agents = process.env.JOB_TRACKER_AGENTS_DIR
  mkdirSync(agents, { recursive: true })
  const plist = path.join(agents, `${label}.plist`)
  if (on) writeFileSync(plist, "<plist/>")
  else if (existsSync(plist)) rmSync(plist)
}

async function run(scoreOnly) {
  const file = path.join(dir, "run-progress.json")
  const kind = scoreOnly ? "score-only" : "collect"
  const started = now()
  writeJson(file, { state: "running", pid: process.pid, kind, started_at: started, stage: scoreOnly ? "scoring" : "checking", done: 1, total: 3, updated_at: started })
  await sleep(STEP_MS)
  const conn = new DatabaseSync(dbFile)
  conn.exec("BEGIN")
  // Every re-filter records the filters it used (job_tracker/targeting.py), so none is left pending.
  const saved = conn.prepare("SELECT value FROM app_settings WHERE key = 'filters'").get()
  conn.prepare("INSERT INTO app_settings (key, value, updated_at) VALUES ('filters_applied', ?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at").run(JSON.stringify(saved?.value ?? ""), now())
  // Only a collect run is a row in `runs`; it found the same boards' results as the last one.
  let runId = null
  if (!scoreOnly) {
    const last = conn.prepare("SELECT max(id) AS id FROM runs").get()?.id
    runId = Number(conn.prepare("INSERT INTO runs (started_at, finished_at, status, companies_checked, jobs_found) VALUES (?, ?, 'ok', 3, 0)").run(started, now()).lastInsertRowid)
    if (last)
      conn
        .prepare("INSERT INTO run_sources (run_id, company_id, source, started_at, duration_ms, ok, jobs_found, http_status, error) SELECT ?, company_id, source, ?, duration_ms, ok, jobs_found, http_status, error FROM run_sources WHERE run_id = ?")
        .run(runId, started, last)
  }
  bump(conn)
  conn.exec("COMMIT")
  conn.close()
  const finished = now()
  writeJson(file, { state: "finished", pid: process.pid, kind, started_at: started, stage: "done", updated_at: finished, finished_at: finished, exit_code: 0, run_id: runId })
}

async function tailor(jobId) {
  const file = path.join(dir, "tailor-progress.json")
  const conn = new DatabaseSync(dbFile)
  const job = conn.prepare("SELECT company, title FROM jobs WHERE id = ?").get(Number(jobId))
  conn.close()
  const base = { pid: process.pid, job: String(jobId), job_id: Number(jobId), company: job?.company ?? null, title: job?.title ?? null, started_at: now() }
  writeJson(file, { ...base, state: "running", step: 1, rewrite: null, updated_at: now() })
  await sleep(STEP_MS)
  // Ends the way a run that couldn't finish does: the job page shows why, and refreshes in place.
  writeJson(file, { ...base, state: "finished", step: 6, finished_at: now(), updated_at: now(), exit_code: 1, error: { kind: "error", message: "the test's fake tailor stopped here" } })
  process.exitCode = 1
}

/** `-m outreach --job <id>`: a running row, then five drafts and the person the post names, like outreach/cli.py. */
async function outreach(jobId) {
  const conn = new DatabaseSync(dbFile)
  const job = conn.prepare("SELECT company, title FROM jobs WHERE id = ?").get(Number(jobId))
  const { lastInsertRowid: runId } = conn.prepare("INSERT INTO outreach_runs (job_id, state, pid, started_at) VALUES (?, 'running', ?, ?)").run(Number(jobId), process.pid, now())
  await sleep(STEP_MS)
  const role = job?.title ?? "this role"
  const drafts = {
    connection: `Hi {first_name}, I saw the ${role} role. I built a job tracker in Python. Open to a quick chat?`,
    yes_reply: "Thank you, {first_name}! Here's the posting: {job_link}. My resume is attached.",
    nudge: "Hi {first_name}, just bumping this in case it got buried.",
    check_in: `Subject: ${role} application\n\nHi {first_name},\n\nI applied last week. Is there an update on timing?\n\nTest Person`,
    thank_you: "Subject: Thank you\n\nHi {first_name},\n\nThanks for your time today.\n\nTest Person",
  }
  const t = now()
  conn.exec("BEGIN")
  conn.prepare("DELETE FROM outreach_drafts WHERE job_id = ?").run(Number(jobId))
  for (const [kind, text] of Object.entries(drafts))
    conn.prepare("INSERT INTO outreach_drafts (job_id, kind, text, original, evidence, created_at, updated_at) VALUES (?, ?, ?, ?, '[]', ?, ?)").run(Number(jobId), kind, text, text, t, t)
  conn.prepare("UPDATE outreach_runs SET state = 'done', finished_at = ?, named_name = 'Jamie Rivera', named_role = 'recruiter' WHERE id = ?").run(now(), runId)
  conn.exec("COMMIT")
  conn.close()
}

/** `-m answers --job <id> --questions <ids>`: a running row and its step, then what answers/cli.py would store. */
async function answers(jobId, ids) {
  const conn = new DatabaseSync(dbFile)
  const { lastInsertRowid } = conn.prepare("INSERT INTO answer_runs (job_id, state, pid, queued_at, started_at) VALUES (?, 'running', ?, ?, ?)").run(Number(jobId), process.pid, now(), now())
  const runId = Number(lastInsertRowid)
  const step = (s) => writeJson(path.join(dir, "answers-progress.json"), { run_id: runId, job_id: Number(jobId), step: s, rewrite: 0, updated_at: now() })
  step("sort")
  await sleep(STEP_MS)
  step("draft")
  await sleep(STEP_MS)
  const t = now()
  const site = conn.prepare("SELECT company, url FROM company_sites ORDER BY rowid DESC LIMIT 1").get()
  const put = (id, text, reason, sources) =>
    conn
      .prepare("INSERT INTO answer_drafts (question_id, run_id, text, reason, sources, created_at) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(question_id) DO UPDATE SET run_id = excluded.run_id, text = excluded.text, reason = excluded.reason, sources = excluded.sources, created_at = excluded.created_at")
      .run(id, runId, text, reason, JSON.stringify(sources), t)
  conn.exec("BEGIN")
  for (const id of ids) {
    const { text } = conn.prepare("SELECT text FROM application_questions WHERE id = ?").get(id)
    if (/limit/.test(text)) {
      conn.prepare("UPDATE answer_runs SET state = 'failed', finished_at = ?, error = 'answer' WHERE id = ?").run(t, runId)
      conn.exec("COMMIT")
      process.exit(1)
    }
    if (/proud/.test(text)) put(id, null, "fact_check", [{ kind: "problem", text: "your team built it, not you alone" }])
    else if (/products/.test(text) && !site) put(id, null, "no_site", [])
    else
      put(id, `Drafted in run ${runId}. I haven't used it yet.`, null, [
        { kind: "library", label: "Job Tracker", text: "Built a tracker." },
        { kind: "company", label: "Product: Rocket", text: "Rocket is a small launcher.", url: "https://example.com/rocket", on: t },
        { kind: "try", text: "Launch one rocket first." },
      ])
  }
  if (site) {
    conn.prepare("UPDATE company_sites SET state = 'read', checked_at = ? WHERE company = ?").run(t, site.company)
    conn.prepare("DELETE FROM company_facts WHERE company = ?").run(site.company)
    conn.prepare("INSERT INTO company_facts (company, url, fact, sentence, checked_at) VALUES (?, 'https://example.com/rocket', 'Product: Rocket', 'Rocket is a small launcher.', ?)").run(site.company, t)
  }
  conn.prepare("UPDATE answer_runs SET state = 'done', finished_at = ? WHERE id = ?").run(t, runId)
  conn.exec("COMMIT")
  conn.close()
}

/** `-m answers --form <job>`: three of a form's questions, and when it was read (answers/form.py). */
function form(jobId) {
  const conn = new DatabaseSync(dbFile)
  const put = (key, text, options) =>
    conn.prepare("INSERT INTO application_questions (job_id, key, text, source, required, options, created_at) VALUES (?, ?, ?, 'form', 1, ?, ?) ON CONFLICT(job_id, key) DO UPDATE SET options = excluded.options").run(Number(jobId), key, text, JSON.stringify(options), now())
  put("do you require visa sponsorship", "Do you require visa sponsorship?", { choices: ["Yes", "No"] })
  put("which office suits you", "Which office suits you?", { choices: ["New York", "Boston", "Remote"], help: "Pick the closest one." })
  put("veteran status", "Veteran Status", { mine: true, choices: Array.from({ length: 9 }, (_, i) => `Choice ${i + 1}`) })
  conn.prepare("INSERT INTO app_settings (key, value, updated_at) VALUES ('greenhouse_forms', ?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value").run(JSON.stringify({ [jobId]: { state: "read", at: now(), read_at: now() } }), now())
  conn.close()
}

/** `-m job_tracker.add_job --stdin`: a look at a made-up posting, or saving and scoring it (job_tracker/add_job.py). */
async function addJob() {
  let raw = ""
  for await (const chunk of process.stdin) raw += chunk
  const req = JSON.parse(raw)
  const say = (answer) => console.log(JSON.stringify(answer))
  const conn = new DatabaseSync(dbFile)
  conn.exec("PRAGMA foreign_keys = ON")
  const known = (link) => conn.prepare("SELECT job_id FROM added_jobs WHERE link = ?").get(link)?.job_id
  await sleep(STEP_MS / 5)
  if (req.do === "look") {
    const link = req.link
    const why = { "linkedin.com": "linkedin", "indeed.com": "indeed", "blocked.example": "refused", "empty.example": "no_data", "gone.example": "gone", "down.example": "no_answer" }
    const cant = Object.entries(why).find(([host]) => link.includes(host))
    if (req.text === undefined && known(link)) return say({ state: "have", id: known(link) })
    if (req.text === undefined && cant) return say({ state: "cant", why: cant[1] })
    if (req.text === undefined && !link.startsWith("http")) return say({ state: "cant", why: "not_a_link" })
    if (req.text !== undefined && req.text.length < 200) return say({ state: "cant", why: "too_short" })
    const senior = link.includes("senior")
    const description = req.text ?? "Build dashboards in Python and SQL for the operations team. ".repeat(8)
    const fields = { title: req.text ? "" : senior ? "Senior Data Analyst" : "Data Analyst", company: req.text ? "" : "Saguaro Labs", location: "Tempe, AZ", pay: "$85k–$105k", description }
    const similar = link.includes("twin-b") ? known(link.replace("twin-b", "twin-a")) : null
    return say({ state: "found", fields, flags: senior ? ["Asks for 5+ years of professional experience"] : [], hidden: senior ? "level: title says 'senior'" : null, guessed: [], similar, repost: false, draft: { link } })
  }
  const t = now()
  if (req.do === "add") {
    const { title, company, location, description, pay } = req.fields
    if (/^a lot/.test(pay)) return say({ state: "invalid", field: "pay", message: "Write the pay like $85k–$105k or $40/hour, or leave it empty." })
    if (company === "Busy Co") return say({ state: "busy" })
    conn.exec("BEGIN IMMEDIATE")
    const { lastInsertRowid } = conn
      .prepare(`INSERT INTO jobs (source, external_id, company, title, role_family, locations, remote, employment_type, first_seen_at, last_seen_at, url, description, status, status_changed_at, excluded_reason, salary_min, salary_max, salary_currency, salary_period)
                VALUES ('added', ?, ?, ?, 'data', ?, 0, 'full_time', ?, ?, ?, ?, 'new', ?, ?, ?, ?, 'USD', 'year')`)
      .run(req.draft.link || `text:${t}`, company, title, JSON.stringify([location]), t, t, req.draft.link || null, description, t, /senior/i.test(title) ? "level: title says 'senior'" : null, pay ? 85000 : null, pay ? 105000 : null)
    const id = Number(lastInsertRowid)
    conn.prepare("INSERT INTO status_history (job_id, status, changed_at) VALUES (?, 'new', ?)").run(id, t)
    conn.prepare("INSERT INTO added_jobs (job_id, added_at, link, how, edited, checkable) VALUES (?, ?, ?, 'page', '[]', 1)").run(id, t, req.draft.link || null)
    bump(conn)
    conn.exec("COMMIT")
    return say({ state: "added", id })
  }
  await sleep(STEP_MS)
  conn.prepare("INSERT INTO job_scores (job_id, score, reasons, red_flags, scored_at) VALUES (?, 41, ?, '[]', ?) ON CONFLICT(job_id) DO NOTHING").run(req.id, JSON.stringify(["Matches your Python and SQL"]), t)
  say({ state: "scored", score: 41 })
}

const runFeed = args.some((a) => a.endsWith("run_feed.py"))
if (has("job_tracker.add_job")) await addJob()
else if (has("inbox") && has("--check")) await emailCheck()
else if (has("inbox") && has("--schedule")) schedule("local.job-tracker.email", after("--schedule") === "on")
// Check every morning (on/off); "upgrade" leaves the file as it is.
else if (runFeed && has("--schedule")) {
  if (after("--schedule") !== "upgrade") schedule("local.job-tracker.daily", after("--schedule") === "on")
}
else if (runFeed) await run(has("--score-only"))
else if (has("tailor") && has("--job")) await tailor(after("--job"))
// The queue worker a save starts: nothing to do here (the browser tests don't follow the queue).
else if (has("tailor") && has("--queue")) process.exit(0)
else if (has("outreach") && has("--job")) await outreach(after("--job"))
// Drafting in line after tailoring, the way answers/auto.py takes it: here, only what a test put in line.
else if (has("answers") && has("--waiting")) {
  const conn = new DatabaseSync(dbFile)
  const next = conn.prepare("SELECT id, job_id FROM answer_runs WHERE state = 'queued' ORDER BY id LIMIT 1").get()
  if (next) {
    const ids = conn.prepare("SELECT q.id FROM application_questions q WHERE q.job_id = ? AND q.id NOT IN (SELECT question_id FROM answer_drafts) AND q.id NOT IN (SELECT question_id FROM answer_edits) AND q.source = 'pasted'").all(next.job_id)
    conn.prepare("DELETE FROM answer_runs WHERE id = ?").run(next.id)
    await answers(next.job_id, ids.map((r) => r.id))
  }
  conn.close()
}
else if (has("answers") && has("--form")) form(after("--form"))
else if (has("answers") && has("--job")) await answers(after("--job"), after("--questions").split(",").map(Number))
