import "server-only"

/**
 * The one door to the app's data. Pages and layouts call these; nothing else reads the database.
 * Everything comes from the SQLite file the Python pipeline fills (see lib/db.ts). Writes live in
 * lib/actions.ts.
 *
 * Caching (Next 16 Cache Components): each read checks a cheap data version first (latest run,
 * latest scoring, the dashboard's write counter), then calls a `"use cache"` function keyed on
 * that version and tagged JOBS_TAG. A new Python run or any dashboard write gives a new version, so
 * a reload always sees it; the server actions also call updateTag(JOBS_TAG). Reading the version
 * needs a request (`connection()`), so pages that use these render per request, inside Suspense.
 */
import { readFileSync, statSync } from "node:fs"
import path from "node:path"

import { cacheLife, cacheTag } from "next/cache"
import { headers } from "next/headers"
import { connection } from "next/server"

import { librarySuggestions, readFacts, readForm, readQuestions, savedJobIds } from "./answers"
import { needsFact, type Application, type FactKey, type Facts } from "./answers-shared"
import { withDrafts } from "./drafting"
import { dataVersion, db, dbPath, localDay, localTime, VISIBLE } from "./db"
import { parseFilters, parseSources } from "./filters"
import { safeUrl } from "./format"
import { TRY_PAUSED_AFTER_DAYS } from "./limits"
import { readSchedule } from "./schedule"
import { readEmailState, readHomeEmails, readJobEmails } from "./email"
import type { EmailInfo, EmailItem, EmailState } from "./email-shared"
import { readFollowups, readOutreach } from "./outreach"
import { addDays, type Followup, type Outreach } from "./outreach-shared"
import { readOverview, readPeopleNear } from "./overview"
import type { Overview, Person } from "./overview-shared"
import { hostIsThisComputer } from "./same-origin"
import { readTailored, readTailorState, readToApplyResumes } from "./tailor"
import { readBatch, readBatchFailure, readBatchSettings, readQueuedCount, readToday, readUntailoredCount } from "./tailor-batch"
import type { BatchSummary, Tailored, TailorBatchInfo, ToApplyResume } from "./tailor-shared"
import { clampAging, clampCutoff, isFamily, isJobId, isStatus } from "./lifecycle"
import type { AgingRule, Family, Filters, HiddenJob, Job, RepostKind, Resume, RunInfo, Schedule, Settings, Source, SourceCheck, SourceInfo, SourceKey, Status, StatusEvent } from "./types"

/** The cache tag on every read; lib/actions.ts expires it after each write. */
export const JOBS_TAG = "jobs"

export const DEFAULT_AGING: AgingRule = { olderAfterDays: 3, hideAfterDays: 14 }
export const DEFAULT_CUTOFF = 60

/** Every read starts here: per request, and only for a page opened on this computer (proxy.ts already refused the rest). */
async function here(): Promise<void> {
  await connection()
  if (!hostIsThisComputer(await headers())) throw new Error("not from this app")
}

/** Today's date (ISO), in the app's time zone, worked out for each request. */
export async function getToday(): Promise<string> {
  await here()
  return localDay(new Date())
}

/** Every job you can see (in any status), best match first. Lists don't carry the description. */
export async function getJobs(): Promise<Job[]> {
  await here()
  return cachedJobs(dataVersion())
}

/** One job, with its description, or null if there's no such job (or it's one the app hides). */
export async function getJob(id: string): Promise<Job | null> {
  await here()
  if (!isJobId(id)) return null
  return cachedJob(id, dataVersion())
}

/** A job's tailored resume: read per request from applications/ (files change outside the database). */
export async function getTailored(id: string): Promise<Tailored> {
  await here()
  if (!isJobId(id)) return { latest: null, sent: null, plan: { kind: "first" } }
  return { ...readTailored(id), batchFailure: readBatchFailure(id) }
}

/** The email watcher: its state and what Home shows. Read per request (checks write outside the dashboard). */
export async function getEmail(): Promise<EmailInfo> {
  await here()
  const state = readEmailState()
  return { ...state, items: readHomeEmails(state.account) }
}

/** Only the email watcher's state (the app layout: Settings and the end-of-check toast). */
export async function getEmailState(): Promise<EmailState> {
  await here()
  return readEmailState()
}

/** A job's emails, newest first. */
export async function getJobEmails(id: string): Promise<EmailItem[]> {
  await here()
  return isJobId(id) ? readJobEmails(id) : []
}

/** A job's Reach out section (people, drafts, interviews). Read per request: drafts runs write outside the dashboard. */
export async function getOutreach(id: string): Promise<Outreach | null> {
  await here()
  return isJobId(id) ? readOutreach(id) : null
}

/**
 * A job's application questions with your answers, and the facts About you that fill some in. Personal: read
 * per request, never cached, and only for a page opened on this computer.
 */
export async function getApplication(id: string): Promise<Application> {
  await here()
  if (!isJobId(id)) return { questions: [], facts: {}, drafting: null }
  return { ...withDrafts(id, readQuestions(id, readTailored(id).latest?.questions ?? [])), facts: readFacts(), form: readForm(id) }
}

/** Whether a job in To apply asks for a fact About you doesn't have (or whose day has passed), for the dot in the top bar. It's on every page, so a failed read only leaves the dot out. */
export async function getFactNeeded(): Promise<boolean> {
  await here()
  try {
    const facts = readFacts()
    const today = localDay(new Date())
    return savedJobIds().some((id) => needsFact(readQuestions(id, readTailored(id).latest?.questions ?? []), facts, today))
  } catch (e) {
    console.error("[about-you] couldn't check for missing facts:", e instanceof Error ? e.name : "error")
    return false
  }
}

/** The About you page: what you've set, and what your resume library already says. */
export async function getAboutYou(): Promise<{ facts: Facts; suggestions: Partial<Record<FactKey, string>> }> {
  await here()
  return { facts: readFacts(), suggestions: librarySuggestions() }
}

/** Applications' Companies and People views. Personal: read per request, never cached, and only for a page opened on this computer. */
export async function getOverview(): Promise<Overview> {
  await here()
  return readOverview()
}

/** The people you've contacted at a job's company (or one with nearly its name), for the line on its page. Personal, like getOverview. */
export async function getPeopleNear(id: string): Promise<Person[]> {
  await here()
  return isJobId(id) ? readPeopleNear(id) : []
}

/** Home's Follow-ups due (nudges, check-ins, thank-yous due today or earlier). */
export async function getFollowups(): Promise<Followup[]> {
  await here()
  return readFollowups()
}

/** Aging rule, score cutoff and the filters every new job is checked against. */
export async function getSettings(): Promise<Settings> {
  await here()
  return cachedSettings(dataVersion())
}

/** A batch the database calls running is live while a tailor run is going for it (or is just starting: the file names no job or batch for its first moment). */
function liveBatch(): (id: number) => boolean {
  const state = readTailorState()
  return (id: number) => state.running && (state.batch ? state.batch.id === id : state.jobId === null)
}

/**
 * Tailoring the To apply list, for Settings: its switch and count, the latest run and how many To
 * apply jobs have no resume yet. Read per request, like the tailor run itself (it writes outside
 * the dashboard).
 */
export async function getTailorBatch(): Promise<TailorBatchInfo> {
  await here()
  return { settings: readBatchSettings(), latest: readBatch(null, liveBatch()), untailored: readUntailoredCount(), queued: readQueuedCount() }
}

/** Home's Tailored resumes: every run of the queue that started today, as one summary. */
export async function getTodayTailoring(): Promise<BatchSummary | null> {
  await here()
  return readToday(localDay(new Date()), liveBatch())
}

/** Each To apply job's resume, for its card (read per request: the queue changes outside the dashboard). */
export async function getToApplyResumes(): Promise<Record<string, ToApplyResume>> {
  await here()
  return readToApplyResumes()
}

/** Postings you opened, by job id: when, and the "Did you apply?" answer so far. */
export async function getOpened(): Promise<Record<string, { date: string; answer: "notYet" | null }>> {
  await here()
  return cachedOpened(dataVersion())
}

/** The job boards the daily run reads, with what the last run found. */
export async function getSources(): Promise<SourceInfo[]> {
  await here()
  return cachedSources(dataVersion())
}

export async function getResume(): Promise<Resume> {
  await here()
  return cachedResume(dataVersion(), localDay(new Date()))
}

/** Whether the daily 7:00 run is on. Read from the file system each request (cheap); not cached. */
export async function getSchedule(): Promise<Schedule> {
  await here()
  return readSchedule()
}

/** When the daily run last finished (or today, "not yet", before the first one). */
export async function getLastRun(): Promise<RunInfo> {
  await here()
  return cachedLastRun(dataVersion(), localDay(new Date()))
}

/* ---------------- Cached reads (keyed on the data version) ---------------- */

async function cachedJobs(version: string): Promise<Job[]> {
  "use cache"
  cacheTag(JOBS_TAG)
  cacheLife("max")
  void version
  return readJobs()
}

async function cachedJob(id: string, version: string): Promise<Job | null> {
  "use cache"
  cacheTag(JOBS_TAG)
  cacheLife("max")
  void version
  return readJobs(Number(id))[0] ?? null
}

async function cachedSettings(version: string): Promise<Settings> {
  "use cache"
  cacheTag(JOBS_TAG)
  cacheLife("max")
  void version
  return readSettings()
}

async function cachedOpened(version: string) {
  "use cache"
  cacheTag(JOBS_TAG)
  cacheLife("max")
  void version
  const rows = db().prepare("SELECT job_id, opened_on, answer FROM posting_opens").all() as { job_id: number; opened_on: string; answer: string | null }[]
  return Object.fromEntries(rows.map((r) => [String(r.job_id), { date: r.opened_on, answer: r.answer === "not_yet" ? ("notYet" as const) : null }]))
}

async function cachedSources(version: string): Promise<SourceInfo[]> {
  "use cache"
  cacheTag(JOBS_TAG)
  cacheLife("max")
  void version
  return readSources()
}

async function cachedResume(version: string, today: string): Promise<Resume> {
  "use cache"
  cacheTag(JOBS_TAG)
  cacheLife("hours") // also follows edits to resume.md, which don't change the data version
  void version
  return readResume(today)
}

async function cachedLastRun(version: string, today: string): Promise<RunInfo> {
  "use cache"
  cacheTag(JOBS_TAG)
  cacheLife("max")
  void version
  const r = db().prepare("SELECT finished_at, status, error FROM runs WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 1").get() as
    | { finished_at: string; status: string; error: string | null }
    | undefined
  if (!r) return { date: today, time: "not yet", status: "none", error: null }
  const status = r.status === "ok" || r.status === "partial" || r.status === "failed" ? r.status : "failed"
  return { date: localDay(r.finished_at), time: localTime(r.finished_at), status, error: r.error }
}

/* ---------------- Jobs ---------------- */

type JobRow = {
  id: number
  title: string
  company: string
  locations: string
  remote: number
  source: string
  ats: string | null
  external_id: string
  role_family: string | null
  first_seen_at: string
  salary_min: number | null
  salary_max: number | null
  salary_currency: string | null
  salary_period: string | null
  url: string | null
  apply_url: string | null
  status: string
  repost_of: number | null
  move_for: string | null
  description: string | null
  score: number | null
  reasons: string | null
  red_flags: string | null
  added_at: string | null
  checkable: number | null
  excluded_reason: string | null
  listing_closed_at: string | null
}

type HistoryRow = { job_id: number; status: string; changed_at: string; note: string | null }

function readJobs(onlyId?: number): Job[] {
  const conn = db()
  const where = onlyId === undefined ? VISIBLE : `j.id = ? AND ${VISIBLE}`
  const rows = conn
    .prepare(
      `SELECT j.id, j.title, j.company, j.locations, j.remote, j.source, j.ats, j.external_id, j.role_family, j.first_seen_at,
              j.salary_min, j.salary_max, j.salary_currency, j.salary_period, j.url, j.apply_url, j.status, j.repost_of, j.move_for,
              ${onlyId === undefined ? "NULL" : "j.description"} AS description,
              s.score, s.reasons, s.red_flags, a.added_at, a.checkable, j.excluded_reason, j.listing_closed_at
       FROM jobs j LEFT JOIN job_scores s ON s.job_id = j.id LEFT JOIN added_jobs a ON a.job_id = j.id
       WHERE ${where}`,
    )
    .all(...(onlyId === undefined ? [] : [onlyId])) as JobRow[]
  if (!rows.length) return []

  const ids = rows.map((r) => r.id)
  const history = historyOf(ids)
  const reposts = repostInfo(rows.filter((r) => r.repost_of !== null).map((r) => r.repost_of as number))

  return rows
    // A new repost whose earlier record you've since moved back to New (Undo, Move back) is the same
    // job twice until the next run re-links them: show only the earlier one.
    .filter((r) => !(r.status === "new" && r.repost_of !== null && !reposts.has(r.repost_of)))
    .map((r) => toJob(r, history.get(r.id) ?? [], r.repost_of === null ? undefined : reposts.get(r.repost_of)))
    .sort((a, b) => b.score - a.score || Number(b.id) - Number(a.id))
}

/** Status history per job, oldest first. For the whole list, one query instead of one per job. */
function historyOf(ids: number[]): Map<number, HistoryRow[]> {
  const conn = db()
  const sql =
    ids.length === 1
      ? "SELECT job_id, status, changed_at, note FROM status_history WHERE job_id = ? ORDER BY changed_at, id"
      : `SELECT h.job_id, h.status, h.changed_at, h.note FROM status_history h
         WHERE h.job_id IN (SELECT value FROM json_each(?)) ORDER BY h.job_id, h.changed_at, h.id`
  const rows = conn.prepare(sql).all(ids.length === 1 ? ids[0] : JSON.stringify(ids)) as HistoryRow[]
  const out = new Map<number, HistoryRow[]>()
  for (const h of rows) {
    const list = out.get(h.job_id) ?? []
    list.push(h)
    out.set(h.job_id, list)
  }
  return out
}

/**
 * For each earlier record a repost points at: what you did with it and when. Applied (or further,
 * even if later closed) wins; then saved; then skipped or closed, which count as dismissed.
 */
function repostInfo(targetIds: number[]): Map<number, { kind: RepostKind; on: string }> {
  const out = new Map<number, { kind: RepostKind; on: string }>()
  if (!targetIds.length) return out
  const history = historyOf([...new Set(targetIds)])
  for (const [id, events] of history) {
    const first = (pred: (s: string) => boolean) => events.find((e) => pred(e.status))
    const applied = first((s) => s === "applied" || s === "interviewing" || s === "offer")
    const current = events[events.length - 1]?.status
    // A record you moved back to New isn't one you acted on any more: no label (Python agrees, dedupe.py Record.acted).
    if (current === "new") continue
    const saved = current === "saved" ? first((s) => s === "saved") : undefined
    const dismissed = current === "skipped" || current === "closed" ? [...events].reverse().find((e) => e.status === current) : undefined
    const pick: [RepostKind, HistoryRow] | null = applied ? ["applied", applied] : saved ? ["saved", saved] : dismissed ? ["dismissed", dismissed] : null
    if (pick) out.set(id, { kind: pick[0], on: localDay(pick[1].changed_at) })
  }
  return out
}

const SOURCE_NAME: Record<string, Source> = { greenhouse: "Greenhouse", lever: "Lever", ashby: "Ashby", workable: "Workable", workday: "Workday", indeed: "Indeed" }

function toJob(r: JobRow, events: HistoryRow[], repost: { kind: RepostKind; on: string } | undefined): Job {
  const status: Status = isStatus(r.status) ? r.status : "new"
  const history: StatusEvent[] = events.filter((e) => isStatus(e.status)).map((e) => ({ status: e.status as Status, date: localDay(e.changed_at) }))
  if (!history.length) history.push({ status: "new", date: localDay(r.first_seen_at) })
  const lastClosed = [...events].reverse().find((e) => e.status === "closed")
  return {
    id: String(r.id),
    title: r.title,
    company: r.company,
    // A Worth moving for job's remote flag isn't backed up by the posting (or it's remote only
    // somewhere else): don't call it "or remote" next to "Move to …".
    location: locationText(parseList(r.locations), !!r.remote && !r.move_for?.trim()),
    remote: !!r.remote,
    source: SOURCE_NAME[r.ats ?? r.source] ?? (r.source !== "added" ? "Indeed" : r.external_id.startsWith("text:") || !r.checkable ? "pasted text" : "a link"),
    // Every feed job has a family; one you acted on before the family rules changed may not.
    family: isFamily(r.role_family) ? (r.role_family as Family) : "software",
    score: r.score ?? 0,
    ...(r.added_at && {
      unscored: r.score === null,
      added: { on: localDay(r.added_at), hidden: r.excluded_reason?.replace(/^level: /, "") || undefined, checkable: !!r.checkable, closed: r.listing_closed_at !== null },
    }),
    foundOn: localDay(r.first_seen_at),
    salary: salaryOf(r),
    reasons: parseList(r.reasons),
    ...splitDegree(parseList(r.red_flags)),
    repostOf: repost && r.repost_of !== null ? { jobId: String(r.repost_of), ...repost } : undefined,
    about: r.description ?? "",
    does: [],
    wants: [],
    status,
    history,
    closedReason: status === "closed" ? (lastClosed?.note ?? undefined) : undefined,
    url: safeUrl(r.url) ?? safeUrl(r.apply_url),
    moveFor: r.move_for?.trim() || undefined,
  }
}

/**
 * The degree flag carries the posting's sentence ('Requires a PhD: “PhD in Statistics”',
 * job_tracker/degrees.py). Lists show the first part, before any other flag; the job page shows both.
 */
function splitDegree(flags: string[]): Pick<Job, "flags" | "degree"> {
  for (const flag of flags) {
    const m = /^(Requires a [^:“]+): “([^]*)”$/.exec(flag)
    if (m) return { flags: [m[1], ...flags.filter((f) => f !== flag)], degree: { label: m[1], sentence: m[2] } }
  }
  return { flags }
}

/** A JSON array of strings from the database; anything else becomes an empty list. */
function parseList(raw: string | null): string[] {
  if (!raw) return []
  try {
    const v: unknown = JSON.parse(raw)
    return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string" && x.trim() !== "") : []
  } catch {
    return []
  }
}

/** "Tempe, AZ", "Tempe, AZ + 2 more", "Tempe, AZ or remote", "Remote (US)". */
function locationText(locations: string[], remote: boolean): string {
  const first = locations[0]
  if (!first) return remote ? "Remote (US)" : "Location not listed"
  const more = locations.length > 1 ? ` + ${locations.length - 1} more` : ""
  const mentionsRemote = locations.some((l) => /remote/i.test(l))
  return `${first}${more}${remote && !mentionsRemote ? " or remote" : ""}`
}

const PER_YEAR: Record<string, number> = { year: 1, month: 12, week: 52, day: 260, hour: 2080 }

/** Yearly range in thousands of US dollars, if the posting gives one (hourly pay × 2080 hours, and so on). */
function salaryOf(r: Pick<JobRow, "salary_min" | "salary_max" | "salary_currency" | "salary_period">): [number, number] | undefined {
  if (r.salary_currency && r.salary_currency.toUpperCase() !== "USD") return undefined
  const lo = r.salary_min ?? r.salary_max
  const hi = r.salary_max ?? r.salary_min
  if (lo === null || hi === null || lo <= 0) return undefined
  // No period given: a number this size is a yearly salary; anything smaller is too unclear to show.
  const factor = r.salary_period ? PER_YEAR[r.salary_period] : lo >= 10_000 ? 1 : undefined
  if (!factor) return undefined
  const k = (v: number) => Math.round((v * factor) / 1000)
  return [k(Math.min(lo, hi)), k(Math.max(lo, hi))]
}

/* ---------------- Settings, sources, resume ---------------- */

function settingText(key: string): string | undefined {
  const r = db().prepare("SELECT value FROM app_settings WHERE key = ?").get(key) as { value: string } | undefined
  return r?.value
}

function settingValue(key: string): unknown {
  const text = settingText(key)
  if (text === undefined) return undefined
  try {
    return JSON.parse(text)
  } catch {
    return undefined
  }
}

/**
 * Whether the saved filters differ from the ones the stored jobs were filtered with. Python writes
 * `filters_applied` (the `filters` text it used, as a JSON string; "" for none) on every re-filter.
 * Before any re-filter has written it, only saved filters count as a difference.
 */
function filtersPending(): boolean {
  const saved = settingText("filters") ?? ""
  const applied = settingValue("filters_applied")
  return typeof applied === "string" ? applied !== saved : saved !== ""
}

function readSettings(): Settings {
  const aging = settingValue("aging") as Partial<AgingRule> | undefined
  const cutoff = settingValue("cutoff")
  const days = (v: unknown, fallback: number) => (typeof v === "number" && Number.isFinite(v) ? v : fallback)
  return {
    aging: clampAging(
      { olderAfterDays: days(aging?.olderAfterDays, DEFAULT_AGING.olderAfterDays), hideAfterDays: days(aging?.hideAfterDays, DEFAULT_AGING.hideAfterDays) },
      DEFAULT_AGING,
    ),
    cutoff: typeof cutoff === "number" && Number.isFinite(cutoff) ? clampCutoff(cutoff) : DEFAULT_CUTOFF,
    filters: parseFilters(settingValue("filters")),
    ...passingCounts(),
    salesHidden: readSalesHidden(),
    filtersPending: filtersPending(),
  }
}

/**
 * Untouched open jobs that pass the filters now: what a filter change moves (before the cutoff and
 * aging). `passing` is the daily feed's; `movingPassing` the Worth moving for ones, counted apart.
 */
function passingCounts(): { passing: number; movingPassing: number } {
  const r = db()
    .prepare(
      `SELECT COALESCE(SUM(move_for IS NULL), 0) AS passing, COALESCE(SUM(move_for IS NOT NULL), 0) AS moving
       FROM jobs WHERE status = 'new' AND duplicate_of IS NULL AND excluded_reason IS NULL
         AND listing_closed_at IS NULL AND role_family IS NOT NULL AND id NOT IN (SELECT job_id FROM added_jobs)`,
    )
    .get() as { passing: number; moving: number }
  return { passing: r.passing, movingPassing: r.moving }
}

/** excluded_reason of a job only the sales rule hides: SALES_REASON in job_tracker/filters.py (tests/test_sales_roles.py checks they match). */
const SALES_REASON = "sales role"

/** The untouched open jobs that would be in the lists if their title weren't a sales role, by title. */
function readSalesHidden(): HiddenJob[] {
  const rows = db()
    .prepare(
      `SELECT id, title, company FROM jobs
       WHERE status = 'new' AND duplicate_of IS NULL AND listing_closed_at IS NULL AND excluded_reason = ?
         AND id NOT IN (SELECT job_id FROM added_jobs)
       ORDER BY title COLLATE NOCASE, company COLLATE NOCASE, id`,
    )
    .all(SALES_REASON) as { id: number; title: string; company: string }[]
  return rows.map((r) => ({ id: String(r.id), title: r.title, company: r.company }))
}

/** How many failing boards a source lists by name; the rest are counted ("and 4 more"). */
const MAX_PROBLEMS = 3

function readSources(): SourceInfo[] {
  const conn = db()
  const boards = new Map(
    (conn.prepare("SELECT ats, COUNT(*) AS n FROM companies WHERE active = 1 GROUP BY ats").all() as { ats: string; n: number }[]).map((r) => [r.ats, r.n]),
  )
  const last = conn.prepare("SELECT id FROM runs WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 1").get() as { id: number } | undefined
  type Row = { source: string; company_id: number | null; ok: number; jobs_found: number; error: string | null; note: string | null; name: string | null; slug: string | null }
  const rows = last
    ? (conn
        .prepare(
          `SELECT rs.source, rs.company_id, rs.ok, rs.jobs_found, rs.error, rs.note, c.name, c.slug
             FROM run_sources rs LEFT JOIN companies c ON c.id = rs.company_id
            WHERE rs.run_id = ? ORDER BY rs.id`,
        )
        .all(last.id) as Row[])
    : []
  const bySource = new Map<string, Row[]>()
  for (const r of rows) bySource.set(r.source, [...(bySource.get(r.source) ?? []), r])

  const pausedRows = conn
    .prepare("SELECT id, name, ats, paused_at, ask_after FROM companies WHERE active = 1 AND paused_at IS NOT NULL ORDER BY name COLLATE NOCASE")
    .all() as { id: number; name: string; ats: string; paused_at: string; ask_after: string | null }[]
  const waitingRows = conn
    .prepare("SELECT name, ats FROM companies WHERE active = 1 AND paused_at IS NULL AND left_over_at IS NOT NULL ORDER BY left_over_at, name COLLATE NOCASE")
    .all() as { name: string; ats: string }[]

  const on = parseSources(settingValue("sources"))
  const info = (source: SourceKey, what: string, count: number | null): SourceInfo => {
    const mine = bySource.get(source) ?? []
    const found = mine.reduce((n, r) => n + r.jobs_found, 0)
    const paused = pausedRows.filter((c) => c.ats === source).map(({ id, name, paused_at, ask_after }) => {
      const [week, asked] = [addDays(localDay(paused_at), TRY_PAUSED_AFTER_DAYS), ask_after ? localDay(ask_after) : ""]
      return { id, name, again: asked > week ? asked : week } // its site may have asked for longer
    })
    const names = waitingRows.filter((c) => c.ats === source).map((c) => c.name)
    const waiting = { names: names.slice(0, MAX_PROBLEMS), more: Math.max(0, names.length - MAX_PROBLEMS) }
    const partly = mine.filter((r) => r.ok && r.note).map((r) => ({ name: r.name ?? r.slug ?? "A board", error: plainError(r.note) }))
    // A paused company has a line of its own, so it isn't named again among the ones that didn't answer.
    const check = checkOf(source, mine, new Set(paused.map((c) => c.id)))
    return { key: source, name: SOURCE_NAME[source], what, enabled: on[source], boards: count, found, check, ...(paused.length && { paused }), ...(partly.length && { partly }), ...(names.length && { waiting }) }
  }
  const board = (ats: SourceKey) => {
    const n = boards.get(ats) ?? 0
    return info(ats, `${n} company job ${n === 1 ? "board" : "boards"}`, n)
  }
  const sites = boards.get("workday") ?? 0
  const workday = info("workday", `${sites} company career ${sites === 1 ? "site" : "sites"} · Arizona and remote jobs only`, sites)
  return [board("greenhouse"), board("lever"), board("ashby"), board("workable"), workday, info("indeed", indeedSearches(parseFilters(settingValue("filters"))), null)]
}

/**
 * What Indeed will search (run_feed.py _what_to_check): the Phoenix search while Phoenix Metro or
 * Casa Grande & Maricopa is on (its 50 miles reach both towns), the remote one while Remote (US) is on.
 */
function indeedSearches(f: Filters): string {
  const metro = f.places.phoenix_metro
  const phoenix = metro || f.places.casa_grande_maricopa
  if (metro && f.remote) return "Search: tech roles near Phoenix, and remote in the US"
  if (metro) return "Search: tech roles near Phoenix (Remote (US) is off)"
  if (phoenix && f.remote) return "Search: remote tech roles in the US, and tech roles near Phoenix to reach Casa Grande & Maricopa"
  if (phoenix) return "Search: tech roles near Phoenix, to reach Casa Grande & Maricopa (Remote (US) is off)"
  if (f.remote) return "Search: remote tech roles in the US (Phoenix Metro and Casa Grande & Maricopa are off)"
  return "Not searched: Phoenix Metro, Casa Grande & Maricopa and Remote (US) are all off"
}

function checkOf(source: string, rows: { company_id: number | null; ok: number; error: string | null; name: string | null; slug: string | null }[], paused: Set<number>): SourceCheck {
  if (!rows.length) return { state: "unchecked" }
  const bad = rows.filter((r) => !r.ok)
  if (!bad.length) return { state: "ok", checked: rows.length }
  const named = bad.filter((r) => r.company_id === null || !paused.has(r.company_id))
  const problems = named.slice(0, MAX_PROBLEMS).map((r) => ({
    name: source === "indeed" ? "Indeed" : (r.name ?? r.slug ?? "A board"),
    error: plainError(r.error),
  }))
  return { state: bad.length === rows.length ? "failed" : "partial", checked: rows.length, failed: bad.length, problems, more: named.length - problems.length }
}

/** The run log's error, shortened for the screen ("indeed: all 6 searches returned 0 jobs (blocked?)" → without the prefix). */
function plainError(error: string | null): string {
  const text = (error ?? "no answer").replace(/^indeed:\s*/i, "").trim()
  return text.length > 140 ? `${text.slice(0, 139)}…` : text
}

/** data/resume.md (next to the database). Skills are the ones the last scoring used. */
function readResume(today: string): Resume {
  const file = path.join(path.dirname(dbPath()), "resume.md")
  let uploadedOn = today
  let text = ""
  try {
    uploadedOn = localDay(statSync(file).mtime)
    text = readFileSync(file, "utf8")
  } catch {
    // No resume yet: the panel still shows, with no skills.
  }
  const stored = settingValue("resume_skills")
  const skills = Array.isArray(stored) ? stored.filter((s): s is string => typeof s === "string") : skillsSection(text)
  return { fileName: path.basename(file), uploadedOn, skills }
}

/** Before the first scoring: the items under "## Skills", the way the resume lists them. */
function skillsSection(markdown: string): string[] {
  const out: string[] = []
  let inSkills = false
  for (const line of markdown.split("\n")) {
    if (line.startsWith("## ")) inSkills = /skills/i.test(line)
    else if (inSkills && /^\s*[-*]/.test(line)) {
      const items = line.split(":").slice(-1)[0].replace(/[()[\]]/g, ",")
      out.push(...items.split(",").map((s) => s.replace(/\*/g, "").trim()).filter(Boolean))
    }
  }
  return [...new Set(out)]
}
