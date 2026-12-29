import "server-only"

/**
 * Draft answers on the job page: starting `python -m answers` in the background, where it is, the drafts it
 * wrote, and the company facts they lean on. Python holds data/tailor.lock while it runs, so it's never beside
 * tailoring; it records each run in answer_runs and its step in answers-progress.json. Personal: read per
 * request, never cached or logged. This side never writes a draft, and Python never writes your answers.
 */
import { spawn } from "node:child_process"
import { closeSync, mkdirSync, openSync, readFileSync } from "node:fs"
import path from "node:path"

import { aiRule } from "./ai-rule"
import { draftQuestionIds, formRule, readForm, readQuestions } from "./answers"
import { canDraft, type AppQuestion } from "./answers-shared"
import { db, dbPath, inTransaction, jobExists, localDay, localTime, utcNow } from "./db"
import { draftingJob, holder, isDrafting, latestRunId, type Spawned } from "./drafting-run"
import { cleanSite, companyKey, hostOf, type Company, type Draft, type Drafting, type DraftingState, type DraftStep, type NoDraft, type RunError, type SiteState, type Source } from "./drafting-shared"
import { safeUrl } from "./format"
import { isJobId } from "./lifecycle"
import { isAlive, projectDir, uvCommand } from "./run"
import { readTailored, readTailorState } from "./tailor"
import { readPause } from "./tailor-batch"

const answersLog = () => path.join(path.dirname(dbPath()), "logs", "last-answers.log")
const progressFile = () => path.join(path.dirname(dbPath()), "answers-progress.json")
/** At once, so one run stays short. The rest wait for the next press. */
export const DRAFT_AT_ONCE = 20

/* ---------------- What's there ---------------- */

const str = (v: unknown) => (typeof v === "string" && v ? v : null)

function sourcesOf(raw: string): { sources: Source[]; tryFirst: string | null; problems: string[] } {
  const out: { sources: Source[]; tryFirst: string | null; problems: string[] } = { sources: [], tryFirst: null, problems: [] }
  let items: unknown
  try {
    items = JSON.parse(raw)
  } catch {
    return out
  }
  for (const s of Array.isArray(items) ? (items as Record<string, unknown>[]) : []) {
    const text = str(s?.text) ?? ""
    const label = str(s?.label) ?? ""
    const url = safeUrl(str(s?.url))
    if (s?.kind === "try") out.tryFirst = text || null
    else if (s?.kind === "problem" && text) out.problems.push(text)
    else if (s?.kind === "company" && url && str(s.on)) out.sources.push({ kind: "company", label, text, url, on: localDay(str(s.on)!) })
    else if (s?.kind === "library" && label) out.sources.push({ kind: "library", label, text })
  }
  return out
}

const NO_DRAFT: readonly string[] = ["personal", "fact", "no_site", "no_facts", "fact_check"] satisfies NoDraft[]

/** Each question's draft, by its key. With an AI rule about applying, only points: a first draft from before is never shown. */
export function readDrafts(jobId: string, pointsOnly: boolean): Map<string, Draft> {
  const rows = db()
    .prepare("SELECT q.key, d.text, d.reason, d.sources, d.created_at FROM answer_drafts d JOIN application_questions q ON q.id = d.question_id WHERE q.job_id = ?")
    .all(Number(jobId)) as { key: string; text: string | null; reason: string | null; sources: string; created_at: string }[]
  const out = new Map<string, Draft>()
  for (const r of rows) {
    const on = localDay(r.created_at)
    const { sources, tryFirst, problems } = sourcesOf(r.sources)
    const points = r.reason === "points"
    if (r.text && (points || !pointsOnly)) out.set(r.key, { kind: points ? "points" : "draft", text: r.text, on, sources, tryFirst })
    else if (!r.text && r.reason && NO_DRAFT.includes(r.reason)) out.set(r.key, { kind: "none", why: r.reason as NoDraft, on, problems })
  }
  return out
}

function readCompany(name: string): Company | null {
  const key = companyKey(name)
  if (!key) return null
  const site = db().prepare("SELECT url, given_by, state, checked_at FROM company_sites WHERE company = ?").get(key) as { url: string; given_by: "posting" | "you"; state: SiteState | null; checked_at: string | null } | undefined
  const url = safeUrl(site?.url ?? null)
  if (!site || !url) return null
  const rows = db().prepare("SELECT fact, sentence, url, checked_at FROM company_facts WHERE company = ? ORDER BY id").all(key) as { fact: string; sentence: string; url: string; checked_at: string }[]
  return {
    url,
    givenBy: site.given_by,
    state: site.state,
    triedOn: site.checked_at ? localDay(site.checked_at) : null,
    readOn: rows[0] ? localDay(rows[0].checked_at) : null,
    facts: rows.flatMap((r) => (safeUrl(r.url) ? [{ about: r.fact, sentence: r.sentence, url: r.url }] : [])),
  }
}

type JobRow = { title: string; company: string; description: string | null; url: string | null; apply_url: string | null }
const jobRow = (jobId: string) => db().prepare("SELECT title, company, description, url, apply_url FROM jobs WHERE id = ?").get(Number(jobId)) as JobRow | undefined

/** What the job page shows beside the questions, and the questions with their drafts. */
export function withDrafts(jobId: string, questions: AppQuestion[]): { questions: AppQuestion[]; drafting: Drafting | null } {
  const job = jobRow(jobId)
  if (!job) return { questions, drafting: null }
  const rule = aiRule(job.company, job.description ?? "", safeUrl(job.url) ?? safeUrl(job.apply_url), [...questions.map((q) => [q.text, q.help].filter(Boolean).join(" ")), formRule(jobId)])
  const drafts = readDrafts(jobId, !!rule && !rule.interviewsOnly)
  return {
    // A draft shows only for a question that may have one, whatever is stored.
    questions: questions.map((q) => ({ ...q, draft: canDraft(q) ? (drafts.get(q.key) ?? null) : null })),
    drafting: { ...readDraftingState(jobId), rule, company: readCompany(job.company) },
  }
}

/* ---------------- The run ---------------- */

const ERRORS: readonly string[] = ["limit", "signed_out", "claude", "timeout", "answer", "error", "crashed"] satisfies RunError[]
const STEPS: readonly string[] = ["sort", "read", "draft", "check"] satisfies DraftStep[]

function stepOf(runId: number): { step: DraftStep; rewrite: number } {
  try {
    const p = JSON.parse(readFileSync(/*turbopackIgnore: true*/ progressFile(), "utf8")) as Record<string, unknown>
    if (p.run_id === runId && STEPS.includes(p.step as string)) return { step: p.step as DraftStep, rewrite: Number(p.rewrite) || 0 }
  } catch {
    // Not written yet, or being replaced.
  }
  return { step: "starting", rewrite: 0 }
}

/** Where drafting stands for a job, and what's in its way. */
export function readDraftingState(jobId: string): DraftingState {
  const conn = db()
  const busy = draftingJob()
  const tailor = readTailorState()
  const around = {
    other: busy && busy.jobId !== jobId ? busy : null,
    tailoring: tailor.running ? (tailor.company ?? "") : null,
    pause: readPause().pause,
  }
  const none = { made: 0, none: 0 }
  const spawned = holder.__jobTrackerAnswers
  // The worker drafting by itself reuses this job's row, so a live or waiting one comes before the last press.
  const row = conn.prepare("SELECT id, state, pid, started_at, error FROM answer_runs WHERE job_id = ? ORDER BY id DESC LIMIT 1").get(Number(jobId)) as { id: number; state: string; pid: number | null; started_at: string | null; error: string | null } | undefined
  if (row?.state === "running" && isDrafting(row.pid)) return { ...around, running: { ...stepOf(row.id), startedTime: row.started_at ? localTime(row.started_at) : "" }, last: null }
  const inLine = row?.state === "queued" && conn.prepare("SELECT 1 FROM jobs WHERE id = ? AND status = 'saved'").get(Number(jobId)) !== undefined
  if (spawned && spawned.jobId === jobId && latestRunId() === spawned.lastRunId && !(inLine && spawned.exited)) {
    if (!spawned.exited && isAlive(spawned.pid)) return { ...around, running: { step: "starting", rewrite: 0, startedTime: localTime(spawned.at) }, last: null }
    // It ended before Python wrote its row.
    if (spawned.exited) return { ...around, running: null, last: { ...none, error: spawned.code === 5 ? "busy" : "not_started" } }
  }
  if (!row) return { ...around, running: null, last: null }
  if (row.state === "queued") return { ...around, running: null, last: null, waiting: inLine }
  const wrote = conn.prepare("SELECT count(text) AS made, count(*) - count(text) AS none FROM answer_drafts WHERE run_id = ? AND question_id NOT IN (SELECT question_id FROM answer_edits)").get(row.id) as { made: number; none: number }
  const error: RunError | null = row.state === "running" ? "crashed" : row.state === "failed" ? (ERRORS.includes(row.error ?? "") ? (row.error as RunError) : "error") : null
  return { ...around, running: null, last: { made: wrote.made, none: wrote.none, error, left: row.state === "stopped" && row.error === "left" } }
}

export type StartResult = { ok: true } | { ok: false; error: string }
const no = (error: string): StartResult => ({ ok: false, error })
let starting: Promise<StartResult> | null = null

/** Drafts this job's written questions that have no answer of yours: the ones without a draft, or all of them again. */
export function startDrafting(jobId: unknown): Promise<StartResult> {
  if (starting) return starting.then((r) => (r.ok ? no("drafts are already being written") : r))
  starting = spawnDrafting(jobId).finally(() => {
    starting = null
  })
  return starting
}

async function spawnDrafting(jobId: unknown): Promise<StartResult> {
  if (!isJobId(jobId) || !jobExists(jobId)) return no("this job isn't in the database")
  const busy = draftingJob()
  if (busy) return no(busy.jobId === jobId ? "they're already being written" : `drafts for ${busy.company} are being written; one at a time`)
  if (readTailorState().running) return no("a resume is being tailored; try again when it's done")
  const { pause } = readPause()
  if (pause) return no(`Claude's usage limit was reached; try again after ${pause.at}`)
  const all = withDrafts(jobId, readQuestions(jobId, readTailored(jobId).latest?.questions ?? [])).questions.filter((q) => canDraft(q) && !q.answer && !(q.draft?.kind === "none" && (q.draft.why === "personal" || q.draft.why === "fact")))
  const without = all.filter((q) => !q.draft || q.draft.kind === "none")
  const wanted = (without.length ? without : all).slice(0, DRAFT_AT_ONCE)
  if (!wanted.length) return no("there's no question here to draft")
  const ids = draftQuestionIds(jobId, wanted)

  const project = projectDir()
  const log = answersLog()
  let out: number
  try {
    mkdirSync(/*turbopackIgnore: true*/ path.dirname(log), { recursive: true })
    out = openSync(/*turbopackIgnore: true*/ log, "w", 0o600)
  } catch {
    return no("the log in data/logs couldn't be written")
  }
  try {
    const lastRunId = latestRunId()
    const child = spawn(/*turbopackIgnore: true*/ uvCommand(), ["run", "--project", project, "python", "-m", "answers", "--job", jobId, "--questions", ids.join(","), "--db", dbPath()], {
      cwd: project,
      detached: true,
      stdio: ["ignore", out, out],
      env: process.env,
    })
    const started = await new Promise<StartResult>((resolve) => {
      child.once("spawn", () => resolve({ ok: true }))
      child.once("error", (e: NodeJS.ErrnoException) => resolve(no(e.code === "ENOENT" ? "couldn't find uv (set JOB_TRACKER_UV to its full path)" : "it didn't start")))
    })
    if (!started.ok || child.pid === undefined) return started.ok ? no("it didn't start") : started
    const record: Spawned = { pid: child.pid, at: utcNow(), jobId, exited: false, code: null, lastRunId }
    holder.__jobTrackerAnswers = record
    child.once("exit", (code) => {
      record.exited = true
      record.code = code
    })
    child.unref()
    return { ok: true }
  } finally {
    closeSync(out)
  }
}

/* ---------------- The form ---------------- */

const FORM_LIMIT_MS = 90_000
let reading: Promise<StartResult> | null = null
/** Reads a saved Greenhouse job's public form again (`python -m answers --form`), and waits for it. Nothing is sent. */
export function readFormNow(jobId: unknown): Promise<StartResult> {
  if (!isJobId(jobId) || !readForm(jobId)) return Promise.resolve(no("this isn't a saved Greenhouse job"))
  if (reading) return Promise.resolve(no("a form is being read already"))
  const project = projectDir()
  reading = new Promise<StartResult>((resolve) => {
    const child = spawn(/*turbopackIgnore: true*/ uvCommand(), ["run", "--project", project, "python", "-m", "answers", "--form", jobId, "--db", dbPath()], { cwd: project, stdio: "ignore", env: process.env, timeout: FORM_LIMIT_MS })
    child.once("error", () => resolve(no("it didn't start")))
    child.once("exit", (code) => resolve(code === 0 ? { ok: true } : no(code === 3 ? "the posting is no longer on Greenhouse" : "Greenhouse didn't give its questions")))
  }).finally(() => {
    reading = null
  })
  return reading
}

/* ---------------- The company's site ---------------- */

/** The site you gave for a job's company, for all its jobs. It's read the next time you draft; another site's facts go. */
export function saveSite(jobId: unknown, typed: unknown): StartResult {
  if (!isJobId(jobId) || typeof typed !== "string") return no("that wasn't valid")
  const key = companyKey(jobRow(jobId)?.company ?? "")
  if (!key) return no("this job has no company name to save it under")
  const site = cleanSite(typed)
  if (!site.ok) return no(site.error)
  inTransaction((conn) => {
    const before = conn.prepare("SELECT url FROM company_sites WHERE company = ?").get(key) as { url: string } | undefined
    if (before && hostOf(before.url) !== hostOf(site.url)) conn.prepare("DELETE FROM company_facts WHERE company = ?").run(key)
    conn
      .prepare("INSERT INTO company_sites (company, url, given_by, state, checked_at) VALUES (?, ?, 'you', NULL, NULL) ON CONFLICT(company) DO UPDATE SET url = excluded.url, given_by = 'you', state = NULL, checked_at = NULL")
      .run(key, site.url)
  })
  return { ok: true }
}
