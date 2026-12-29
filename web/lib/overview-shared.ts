/**
 * Companies you've applied to and people you've contacted (docs/COMPANIES_PEOPLE_PLAN.md): the shapes
 * and pure rules the server, the Applications page's Companies and People views and the job page share.
 *
 * Never a guess: only the same company name (companyKey) counts as the same company. A nearly equal
 * one is only ever a hint, and a date the tracker doesn't have is said to be missing.
 */
import { companyKey } from "./drafting-shared"
import { formatDate } from "./format"
import { isApplication, STATUS_LABEL } from "./lifecycle"
import { dueWords, nudgeDue, reachesOut, type Contact } from "./outreach-shared"
import type { Job, Status, StatusEvent } from "./types"

/** Someone on a job, with the job. `open`: the job has a page (one the app hides doesn't). */
export type Person = Contact & { title: string; company: string; jobStatus: Status; open: boolean }

/** Something that happened with an application: `at` (UTC ISO) orders them, `day` is the local day. */
export type Happening = { jobId: string; at: string; day: string; what: string; stage?: true }

/** What the Companies and People views need besides the jobs: everyone, and each application's newest happening. */
export type Overview = { people: Person[]; latest: Record<string, Happening> }
export const NO_OVERVIEW: Overview = { people: [], latest: {} }

/* ---------------- The same company ---------------- */

/** What a job whose posting names no company is stored with (job_tracker/models.py UNKNOWN_COMPANY). */
const UNKNOWN = "unknown company"

/** The key jobs at one company share, or "" when there's no name to go by (which matches nothing). */
export const sameCompanyKey = (name: string) => (name.trim().toLowerCase() === UNKNOWN ? "" : companyKey(name))

/** How alike two strings are, 0 to 100: rapidfuzz's ratio, as the email check uses (inbox/match.py). */
export function likeness(a: string, b: string): number {
  if (!a.length && !b.length) return 100
  let row = new Array<number>(b.length + 1).fill(0)
  for (const x of a) {
    const next = [0]
    for (let j = 1; j <= b.length; j++) next[j] = x === b[j - 1] ? row[j - 1] + 1 : Math.max(row[j], next[j - 1])
    row = next
  }
  return (200 * row[b.length]) / (a.length + b.length)
}

export const NEARLY = 92

/** Two different keys that may be one company: nearly the same spelling, or one name starts with the other. Only a hint. */
export function maybeSameCompany(a: string, b: string): boolean {
  if (!a || !b || a === b) return false
  return `${a} `.startsWith(`${b} `) || `${b} `.startsWith(`${a} `) || likeness(a, b) >= NEARLY
}

/* ---------------- Applications ---------------- */

/** An application: sent and going, or closed. Skipped and To apply jobs aren't. */
export const wasSent = (job: Pick<Job, "status">) => isApplication(job.status) || job.status === "closed"

/**
 * The day you applied: the first Applied since the job was last New, To apply or Skipped, so a job moved
 * back and forth keeps the right one. Null when it was never marked Applied (straight to Interviewing).
 */
export const appliedOn = (history: StatusEvent[]): string | null => appliedDays(history)[0] ?? null

function appliedDays(history: StatusEvent[]): string[] {
  const from = history.findLastIndex((e) => e.status === "new" || e.status === "saved" || e.status === "skipped")
  return history.slice(from + 1).filter((e) => e.status === "applied").map((e) => e.date)
}

const newestDay = (job: Job) => job.history[job.history.length - 1].date

/** Newest first: by the moment of the latest happening, else by the day of the last stage change. */
const activity = (job: Job, latest: Overview["latest"]) => latest[job.id]?.at ?? newestDay(job)
const byActivity = (latest: Overview["latest"]) => (a: Job, b: Job) => activity(b, latest).localeCompare(activity(a, latest)) || Number(b.id) - Number(a.id)

/** A stage change in words: "Rejected", "Moved to Interviewing". */
export function stageWords(status: Status, reason?: string | null): string {
  if (status === "closed") return reason && reason !== "Closed by you" ? reason : "Closed"
  return status === "applied" ? "Applied" : `Moved to ${STATUS_LABEL[status]}`
}

/** The last thing that happened, in words, or null when nothing has since you applied. */
export function lastThing(job: Job, latest: Overview["latest"]): string | null {
  const h = latest[job.id]
  const move = job.history[job.history.length - 1]
  // A stage change you just made is on the job before the page's own data has it.
  const stage = !h || h.stage || move.date > h.day
  if (!stage) return `${h.what}, ${formatDate(h.day)}`
  if (move.status === "applied") return appliedDays(job.history).length > 1 ? `Moved back to Applied, ${formatDate(move.date)}` : null
  return `${stageWords(move.status, job.closedReason)}, ${formatDate(move.date)}`
}

/* ---------------- Companies ---------------- */

export type CompanyGroup = {
  key: string
  /** The name on its newest application. */
  name: string
  jobs: Job[]
  people: Person[]
  /** Other companies in the list whose name is nearly this one. */
  similar: string[]
}

/** Every company you've applied to, newest activity first, with its applications and the people you've contacted there. */
export function companyGroups(jobs: Job[], { people, latest }: Overview): CompanyGroup[] {
  const groups = new Map<string, CompanyGroup>()
  for (const job of jobs.filter(wasSent).sort(byActivity(latest))) {
    const same = sameCompanyKey(job.company)
    // No name to go by: a group of its own, never joined with another.
    const key = same || `job ${job.id}`
    const g = groups.get(key)
    if (g) g.jobs.push(job)
    else groups.set(key, { key, name: job.company, jobs: [job], people: same ? people.filter((p) => sameCompanyKey(p.company) === same) : people.filter((p) => p.jobId === job.id), similar: [] })
  }
  const all = [...groups.values()]
  for (const g of all) g.similar = all.filter((o) => maybeSameCompany(g.key, o.key)).map((o) => o.name)
  return all
}

/* ---------------- People ---------------- */

/** The day you last wrote to someone, or null when it isn't stored. */
export const lastWrote = (c: Pick<Contact, "askedOn" | "nudgedOn">) => (c.askedOn && c.nudgedOn ? (c.askedOn > c.nudgedOn ? c.askedOn : c.nudgedOn) : (c.nudgedOn ?? c.askedOn))

/** The day a nudge is due, by Home's own rule: only for a job in To apply or further. */
export const dueOn = (p: Person) => (reachesOut(p.jobStatus) ? nudgeDue(p) : null)

export const answered = (p: Pick<Person, "status">) => p.status === "replied" || p.status === "referred"

/** One person: one entry per job. The same LinkedIn link is the same person; the same name alone isn't. */
export type PersonGroup = { key: string; name: string; linkedinUrl: string | null; entries: Person[] }

/** Everyone, a due nudge first (oldest first), then who you wrote to last; not written to yet at the end. */
export function personGroups(people: Person[], today: string): PersonGroup[] {
  const due = (p: Person) => {
    const d = dueOn(p)
    return d && d <= today ? d : null
  }
  const order = (a: Person, b: Person) => {
    const [x, y] = [due(a), due(b)]
    if (x || y) return x && y ? x.localeCompare(y) || Number(a.id) - Number(b.id) : x ? -1 : 1
    const waiting = Number(a.status === "to_message") - Number(b.status === "to_message")
    return waiting || (lastWrote(b) ?? "").localeCompare(lastWrote(a) ?? "") || Number(b.id) - Number(a.id)
  }
  const groups = new Map<string, PersonGroup>()
  for (const p of [...people].sort(order)) {
    const key = p.linkedinUrl?.toLowerCase() ?? `person ${p.id}`
    const g = groups.get(key)
    if (g) g.entries.push(p)
    else groups.set(key, { key, name: p.name, linkedinUrl: p.linkedinUrl, entries: [p] })
  }
  return [...groups.values()]
}

/** Nudges due today or earlier (the ones Home lists). */
export const nudgesDue = (people: Person[], today: string) => people.filter((p) => (dueOn(p) ?? "9999") <= today).length

/**
 * Who you know somewhere, for "You know …" (they replied or referred you) and "You wrote to …" (they
 * haven't). Someone only on your list isn't either. A name is said once; an answer wins.
 */
export function knownPeople(people: Person[]): { know: Person[]; wrote: Person[] } {
  const said = new Set<string>()
  const once = (p: Person) => {
    const name = p.name.trim().toLowerCase()
    if (said.has(name)) return false
    said.add(name)
    return true
  }
  const recent = [...people].sort((a, b) => (lastWrote(b) ?? "").localeCompare(lastWrote(a) ?? "") || Number(b.id) - Number(a.id))
  const know = recent.filter(answered).filter(once)
  const wrote = recent.filter((p) => !answered(p) && p.status !== "to_message").filter(once)
  return { know, wrote }
}

/** Ends with one full stop, also after "Verolina, Inc." */
export const sentence = (s: string) => (s.endsWith(".") ? s : `${s}.`)

/** "Priya Shah", "Priya Shah and Ana Ruiz", "Priya Shah, Ana Ruiz and 3 others". */
function names(all: string[]): string {
  if (all.length <= 2) return all.join(" and ")
  return `${all[0]}, ${all[1]} and ${all.length === 3 ? "1 other" : `${all.length - 2} others`}`
}

/** "You know Priya Shah." and "You wrote to Marcus Lee, Dec 15." (the day you first wrote; the second names who you wrote to last). */
export function knownWords({ know, wrote }: { know: Person[]; wrote: Person[] }): string[] {
  const out: string[] = []
  if (know.length) out.push(sentence(`You know ${names(know.map((p) => p.name))}`))
  if (wrote.length) {
    const day = wrote[0].askedOn ?? wrote[0].nudgedOn
    const more = wrote.length === 1 ? "" : `, and ${wrote.length === 2 ? "1 other" : `${wrote.length - 1} others`}`
    out.push(`You wrote to ${wrote[0].name}, ${day ? formatDate(day) : "day not recorded"}${more}.`)
  }
  return out
}

/** When you last wrote to someone and what's next, for their row in People. */
export function wroteWords(p: Person, today: string): string {
  if (p.status === "to_message") return "Not written to yet"
  const day = lastWrote(p)
  if (!day) return "Day you wrote not recorded"
  const said = `${day === p.nudgedOn ? "Nudged" : "Wrote"} ${day === today ? "today" : formatDate(day)}`
  const due = dueOn(p)
  if (!due) return said
  return `${said} · nudge ${dueWords(due, today)}`
}

/* ---------------- The job page's line ---------------- */

export type Here = { applied: Job[]; know: Person[]; wrote: Person[] }
/** Where a similar name was seen: an application there, else someone there. */
export type Similar = { company: string; applied?: Job; person?: Person }

/** What you've already got at this job's company, leaving out the job itself and its own people (they're on the page). */
export function atThisCompany(job: Job, jobs: Job[], people: Person[]): Here & { similar: Similar | null } {
  const key = sameCompanyKey(job.company)
  // A repost already says "Already applied Nov 20" about the job it repeats.
  const others = jobs.filter((j) => j.id !== job.id && wasSent(j) && !(job.status === "new" && j.id === job.repostOf?.jobId)).sort(byApplied)
  const elsewhere = people.filter((p) => p.jobId !== job.id)
  const applied = key ? others.filter((j) => sameCompanyKey(j.company) === key) : []
  const { know, wrote } = knownPeople(key ? elsewhere.filter((p) => sameCompanyKey(p.company) === key) : [])
  let similar: Similar | null = null
  const near = others.find((j) => maybeSameCompany(key, sameCompanyKey(j.company)))
  if (near) similar = { company: near.company, applied: near }
  else {
    const p = elsewhere.find((x) => x.status !== "to_message" && maybeSameCompany(key, sameCompanyKey(x.company)))
    if (p) similar = { company: p.company, person: p }
  }
  return { applied, know, wrote, similar }
}

const byApplied = (a: Job, b: Job) => (appliedOn(b.history) ?? newestDay(b)).localeCompare(appliedOn(a.history) ?? newestDay(a)) || Number(b.id) - Number(a.id)

/** "Dec 3 · Interviewing", "Nov 20 · Rejected", "date not recorded · Interviewing". */
export function appliedWords(job: Job): string {
  const day = appliedOn(job.history)
  return `${day ? formatDate(day) : "date not recorded"} · ${job.status === "closed" ? (job.closedReason ?? STATUS_LABEL.closed) : STATUS_LABEL[job.status]}`
}

/* ---------------- The find box ---------------- */

/** Every word typed has to be somewhere in the text, whatever the case. */
export function matches(query: string, ...text: (string | null)[]): boolean {
  const hay = text.join(" ").toLowerCase()
  return query.toLowerCase().split(/\s+/).every((w) => hay.includes(w))
}

/* ---------------- Someone you already wrote to ---------------- */

/** How it stands with someone you wrote to outside the tracker. */
export type WroteStatus = "asked" | "replied" | "no_reply"
export const isWroteStatus = (v: unknown): v is WroteStatus => v === "asked" || v === "replied" || v === "no_reply"
/** Older than this is a mistyped year. */
export const OLDEST_WROTE = "2020-01-01"

/** Whether you can have written on `day`: a real day, not in the future. */
export function wroteDayOk(day: string, today: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return false
  const t = Date.parse(`${day}T00:00:00Z`)
  return !Number.isNaN(t) && new Date(t).toISOString().slice(0, 10) === day && day <= today && day >= OLDEST_WROTE
}
