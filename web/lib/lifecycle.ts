/**
 * The lifecycle rules, as plain functions (no React), so they're easy to test and the UI and a
 * future database layer can share them: words for each status, aging, the score cutoff, and how
 * jobs are sorted into the lists the pages show.
 */
import { daysBetween, formatDate, plural } from "./format"
import type { AgingRule, Family, Job, Status, StatusEvent } from "./types"

/* ---------------- Words ---------------- */

/** The forward path, in order. Closed and Skipped are exits, not steps. */
export const STATUSES = ["new", "saved", "applied", "interviewing", "offer", "closed", "skipped"] as const satisfies Status[]
export const isStatus = (v: unknown): v is Status => typeof v === "string" && (STATUSES as readonly string[]).includes(v)
/** Job ids are the database's row ids, as strings. */
export const isJobId = (v: unknown): v is string => typeof v === "string" && /^\d{1,15}$/.test(v)

export const FLOW = ["new", "saved", "applied", "interviewing", "offer"] as const satisfies Status[]
/** The part of the path that counts as "an application" (after you've sent it). */
export const APPLICATION_STAGES = ["applied", "interviewing", "offer"] as const satisfies Status[]
export type ApplicationStage = (typeof APPLICATION_STAGES)[number]

/** "To apply" is the one word for saved jobs. */
export const STATUS_LABEL: Record<Status, string> = {
  new: "New",
  saved: "To apply",
  applied: "Applied",
  interviewing: "Interviewing",
  offer: "Offer",
  closed: "Closed",
  skipped: "Skipped",
}

export const STATUS_MEANING: Record<Status, string> = {
  new: "You haven't saved or skipped it yet",
  saved: "You plan to apply; not sent yet",
  applied: "Application sent; waiting to hear back",
  interviewing: "At least one interview booked or done",
  offer: "You have an offer to answer",
  closed: "Rejected, withdrawn or the posting closed",
  skipped: "You passed on it; it won't come back as new",
}

/** The section a job lives in for each status. Every confirmation names it. */
export const PLACE: Record<Status, string> = {
  new: "New matches",
  saved: "To apply",
  applied: "Applications",
  interviewing: "Applications",
  offer: "Applications",
  closed: "Closed",
  skipped: "Skipped",
}

/** The 15 role types, in the order the Role filter lists them (labels match the database). */
export const FAMILIES = [
  "software",
  "web",
  "mobile",
  "ai_ml",
  "data",
  "devops_cloud",
  "qa",
  "security",
  "it_systems",
  "networks",
  "hardware",
  "solutions_support",
  "analysis_projects",
  "ux_writing",
  "product_platform",
] as const satisfies readonly Family[]

export const FAMILY_LABEL: Record<Family, string> = {
  software: "Software",
  web: "Web",
  mobile: "Mobile",
  ai_ml: "AI & ML",
  data: "Data",
  devops_cloud: "DevOps & cloud",
  qa: "QA & testing",
  security: "Security",
  it_systems: "IT & systems",
  networks: "Networks, telecom & data center",
  hardware: "Hardware & electronics",
  solutions_support: "Solutions & support",
  analysis_projects: "Business analysis & projects",
  ux_writing: "UX & technical writing",
  product_platform: "Product & platform",
}

export const isApplication = (s: Status): s is ApplicationStage => (APPLICATION_STAGES as readonly Status[]).includes(s)
export const isExit = (s: Status) => s === "closed" || s === "skipped"
/** Statuses where "Did you apply?" still makes sense. */
export const awaitsAnswer = (s: Status | undefined) => s === "new" || s === "saved"

/** The date a job entered a status, if it ever did (latest entry wins). */
export function dateOf(history: StatusEvent[], status: Status): string | undefined {
  for (let i = history.length - 1; i >= 0; i--) if (history[i].status === status) return history[i].date
  return undefined
}

export const lastEvent = (history: StatusEvent[]) => history[history.length - 1]

/**
 * Index in FLOW of the step to show as reached. For a status in FLOW that's the status itself, so
 * moving a job back moves the bar back too. For Closed / Skipped it's the furthest step reached.
 */
export function progressIndex(job: Pick<Job, "status" | "history">): number {
  const flow = FLOW as readonly Status[]
  const own = flow.indexOf(job.status)
  if (own >= 0) return own
  return Math.max(0, ...job.history.map((e) => flow.indexOf(e.status)))
}

/** Where "Reopen" sends a closed job: the status it had before closing (Applied if unsure). */
export function reopenTo(job: Pick<Job, "history">): Status {
  const before = [...job.history].reverse().find((e) => e.status !== "closed")
  return before && before.status !== "new" ? before.status : "applied"
}

/* ---------------- Score ---------------- */

export type Tier = "strong" | "good" | "weak"
export const tierOf = (score: number): Tier => (score >= 85 ? "strong" : score >= 70 ? "good" : "weak")
export const TIER_LABEL: Record<Tier, string> = { strong: "Strong match", good: "Good match", weak: "Weak match" }
export const TIER_RANGE: Record<Tier, string> = { strong: "85–100", good: "70–84", weak: "below 70" }

export const clampCutoff = (score: number) => Math.min(100, Math.max(0, Math.round(score)))

/* ---------------- Aging ---------------- */

/** Where an untouched new job sits: New matches, Older, or hidden (search still finds it). */
export type AgeBucket = "fresh" | "older" | "hidden"

export function ageBucket(foundOn: string, rule: AgingRule, today: string): AgeBucket {
  const d = daysBetween(foundOn, today)
  if (d >= rule.hideAfterDays) return "hidden"
  if (d >= rule.olderAfterDays) return "older"
  return "fresh"
}

/** The most days the aging rule can be set to (Settings' day fields stop here too). */
export const MAX_AGING_DAYS = 60

/** Keep the rule sane: 1 to 60 days, and hiding always comes after Older. Client and server share it. */
export function clampAging(next: Partial<AgingRule>, current: AgingRule): AgingRule {
  const olderAfterDays = Math.min(MAX_AGING_DAYS - 1, Math.max(1, Math.round(next.olderAfterDays ?? current.olderAfterDays)))
  const hideAfterDays = Math.min(MAX_AGING_DAYS, Math.max(olderAfterDays + 1, Math.round(next.hideAfterDays ?? current.hideAfterDays)))
  return { olderAfterDays, hideAfterDays }
}

/**
 * Plain-words age note for an untouched new job, so nothing moves silently:
 *   "Found today" · "Found 2 days ago · moves to Older tomorrow"
 *   "Found 5 days ago · moved to Older" · "Found 15 days ago · hidden after 14 days untouched"
 */
export function ageNote(foundOn: string, rule: AgingRule, today: string): string {
  const d = daysBetween(foundOn, today)
  const found = d === 0 ? "Found today" : d === 1 ? "Found yesterday" : `Found ${d} days ago`
  const b = ageBucket(foundOn, rule, today)
  if (b === "hidden") return `${found} · hidden after ${plural(rule.hideAfterDays, "day")} untouched`
  if (b === "older") return rule.hideAfterDays - d === 1 ? `${found} · moved to Older · hides tomorrow` : `${found} · moved to Older`
  return rule.olderAfterDays - d === 1 && d > 0 ? `${found} · moves to Older tomorrow` : found
}

/**
 * What "New matches" holds, in words that can't overlap Older: with the default rule (Older after
 * 3 days) it's "found today or in the past 2 days".
 */
export function freshPhrase(rule: Pick<AgingRule, "olderAfterDays">) {
  const last = rule.olderAfterDays - 1
  if (last <= 0) return "found today"
  if (last === 1) return "found today or yesterday"
  return `found today or in the past ${last} days`
}

/* ---------------- What an action says ---------------- */

/** Where an untouched job lives: New matches, or Worth moving for when it needs a move (Job.moveFor). */
export const MOVING_PLACE = "Worth moving for"
/** Where a job you added yourself waits while it's New: a small block at the top of New matches. */
export const ADDED_PLACE = "Added by you"
export const placeOf = (status: Status, moving = false, added = false) => (status !== "new" ? PLACE[status] : added ? ADDED_PLACE : moving ? MOVING_PLACE : PLACE.new)

/**
 * "Saved" + "moved to To apply", "Skipped" + "hidden from New matches", and so on. `moving`: the job
 * is a Worth moving for one, so New is that list ("Skipped · hidden from Worth moving for").
 */
export function wording(to: Status, from: Status, moving = false, added = false): { headline: string; where: string } {
  switch (to) {
    case "saved":
      return isApplication(from) || from === "closed"
        ? { headline: "Moved back", where: `now in ${PLACE.saved}` }
        : { headline: "Saved", where: `moved to ${PLACE.saved}` }
    case "applied":
      return from === "new" || from === "saved" || from === "skipped"
        ? { headline: "Marked as applied", where: `moved to ${PLACE.applied}` }
        : { headline: "Moved to Applied", where: `still in ${PLACE.applied}` }
    case "interviewing":
      return { headline: "Moved to Interviewing", where: isApplication(from) ? `still in ${PLACE.interviewing}` : `now in ${PLACE.interviewing}` }
    case "offer":
      return { headline: "Moved to Offer", where: isApplication(from) ? `still in ${PLACE.offer}` : `now in ${PLACE.offer}` }
    case "closed":
      return { headline: "Closed", where: `moved to ${PLACE.closed}` }
    case "skipped":
      return { headline: "Skipped", where: from === "new" ? `${added ? "out of" : "hidden from"} ${placeOf("new", moving, added)}` : `moved to ${PLACE.skipped}` }
    case "new":
      return { headline: "Moved back", where: `now in ${placeOf("new", moving, added)}` }
  }
}

/** "Already applied Nov 20", "Already saved Dec 2", "Dismissed Dec 3": the label a repost carries. */
export function repostLabel(r: NonNullable<Job["repostOf"]>): string {
  const on = formatDate(r.on)
  return r.kind === "applied" ? `Already applied ${on}` : r.kind === "saved" ? `Already saved ${on}` : `Dismissed ${on}`
}

/**
 * A new repost of a job you applied to or saved: it can only be skipped. A repost of one you
 * dismissed can still be saved, so it isn't locked.
 */
export const isLockedRepost = (job: Pick<Job, "status" | "repostOf">) => job.status === "new" && !!job.repostOf && job.repostOf.kind !== "dismissed"

/** Why a save is refused, or null if it's allowed. */
export function saveBlocked(job: Pick<Job, "status" | "repostOf">): { headline: string; where: string } | null {
  if (isLockedRepost(job) && job.repostOf)
    return { headline: repostLabel(job.repostOf), where: "this is a repost, so it can't be saved again" }
  if (isApplication(job.status) || job.status === "saved") return { headline: `Already ${STATUS_LABEL[job.status]}`, where: `it's in ${PLACE[job.status]}` }
  return null
}

/** Why "Mark as applied" is refused, or null if it's allowed. */
export function applyBlocked(job: Pick<Job, "status" | "repostOf">): { headline: string; where: string } | null {
  if (isLockedRepost(job) && job.repostOf)
    return {
      headline: repostLabel(job.repostOf),
      where: job.repostOf.kind === "applied" ? "this is a repost of that application" : "mark the saved one as applied instead",
    }
  if (isApplication(job.status)) return { headline: "Already applied", where: `it's in ${PLACE[job.status]}` }
  return null
}

/* ---------------- Lists ---------------- */

export type Lists = {
  /**
   * Untouched new jobs inside the "older after" window, at or above the cutoff. Best match first.
   * New matches, Older, Below your cutoff and Skipped hold only jobs that don't need a move; the
   * moving* lists are the same for Worth moving for jobs (Job.moveFor).
   */
  newMatches: Job[]
  /** Untouched new jobs past "older after" but before "hide after", at or above the cutoff. Best match first. */
  older: Job[]
  /** Jobs you added yourself and kept for later, newest first: in no other New list, whatever their score or age. */
  added: Job[]
  /** Untouched new jobs past "hide after". Only search shows them. */
  hidden: Job[]
  /** Untouched, not hidden, scoring below the cutoff. Best match first. */
  belowCutoff: Job[]
  /** Saved. Most recently saved first. */
  toApply: Job[]
  /** Applied, interviewing or offer. Furthest along first, then most recent change first. */
  applications: Job[]
  /** Most recently closed first. */
  closed: Job[]
  /** Most recently skipped first. */
  skipped: Job[]
  /** Worth moving for: the same as newMatches, older, belowCutoff and skipped, for jobs that need a move. */
  moving: Job[]
  movingOlder: Job[]
  movingBelow: Job[]
  movingSkipped: Job[]
  /** New or saved jobs whose posting you opened but never marked applied. Most recent first. */
  openedNotApplied: Job[]
}

export type Counts = Record<Status, number> & {
  newMatches: number
  older: number
  hidden: number
  belowCutoff: number
  moving: number
  movingOlder: number
  movingBelow: number
  applications: number
  openedNotApplied: number
}

const STAGE_ORDER: Record<Status, number> = { offer: 0, interviewing: 1, applied: 2, saved: 3, new: 4, closed: 5, skipped: 6 }

export type ListOptions = {
  aging: AgingRule
  cutoff: number
  today: string
  /** Opened postings by job id, with the ISO date opened. */
  opened?: Record<string, { date: string }>
  /** Order of the latest action per job id (higher = more recent), to break same-day ties. */
  recency?: Map<string, number>
}

export function buildLists(jobs: Job[], { aging, cutoff, today, opened = {}, recency = new Map() }: ListOptions): Lists {
  const latest = (j: Job) => lastEvent(j.history).date
  const byScore = (a: Job, b: Job) => b.score - a.score
  const byLatest = (a: Job, b: Job) => latest(b).localeCompare(latest(a)) || (recency.get(b.id) ?? -1) - (recency.get(a.id) ?? -1)
  const untouched = jobs.filter((j) => j.status === "new" && !j.added)
  const bucket = (j: Job) => ageBucket(j.foundOn, aging, today)
  const near = untouched.filter((j) => !j.moveFor)
  const away = untouched.filter((j) => !!j.moveFor)
  const skipped = jobs.filter((j) => j.status === "skipped").sort(byLatest)
  return {
    added: jobs.filter((j) => j.status === "new" && j.added).sort((a, b) => b.added!.on.localeCompare(a.added!.on) || Number(b.id) - Number(a.id)),
    newMatches: near.filter((j) => bucket(j) === "fresh" && j.score >= cutoff).sort(byScore),
    older: near.filter((j) => bucket(j) === "older" && j.score >= cutoff).sort(byScore),
    belowCutoff: near.filter((j) => bucket(j) !== "hidden" && j.score < cutoff).sort(byScore),
    hidden: untouched.filter((j) => bucket(j) === "hidden").sort(byScore),
    moving: away.filter((j) => bucket(j) === "fresh" && j.score >= cutoff).sort(byScore),
    movingOlder: away.filter((j) => bucket(j) === "older" && j.score >= cutoff).sort(byScore),
    movingBelow: away.filter((j) => bucket(j) !== "hidden" && j.score < cutoff).sort(byScore),
    toApply: jobs
      .filter((j) => j.status === "saved")
      .sort((a, b) => (dateOf(b.history, "saved") ?? "").localeCompare(dateOf(a.history, "saved") ?? "") || byLatest(a, b)),
    applications: jobs.filter((j) => isApplication(j.status)).sort((a, b) => STAGE_ORDER[a.status] - STAGE_ORDER[b.status] || byLatest(a, b)),
    closed: jobs.filter((j) => j.status === "closed").sort(byLatest),
    skipped: skipped.filter((j) => !j.moveFor),
    movingSkipped: skipped.filter((j) => !!j.moveFor),
    openedNotApplied: jobs.filter((j) => opened[j.id] && awaitsAnswer(j.status)).sort((a, b) => opened[b.id].date.localeCompare(opened[a.id].date)),
  }
}

export function countsOf(jobs: Job[], lists: Lists): Counts {
  const counts: Counts = {
    new: 0,
    saved: 0,
    applied: 0,
    interviewing: 0,
    offer: 0,
    closed: 0,
    skipped: 0,
    newMatches: lists.newMatches.length,
    older: lists.older.length,
    hidden: lists.hidden.length,
    belowCutoff: lists.belowCutoff.length,
    moving: lists.moving.length,
    movingOlder: lists.movingOlder.length,
    movingBelow: lists.movingBelow.length,
    applications: lists.applications.length,
    openedNotApplied: lists.openedNotApplied.length,
  }
  for (const j of jobs) counts[j.status]++
  return counts
}

/** Every job, hidden ones included, by title, company or location. Best match first. */
export function searchJobs(jobs: Job[], query: string): Job[] {
  const q = query.trim().toLowerCase()
  if (!q) return []
  return jobs.filter((j) => `${j.title} ${j.company} ${j.location}`.toLowerCase().includes(q)).sort((a, b) => b.score - a.score)
}

/* ---------------- Stepping through a list on the job page ---------------- */

/** The list a job page was opened from. Carried in the URL (?from=new). */
export type From =
  | "new"
  | "added"
  | "older"
  | "below"
  | "skipped"
  | "moving"
  | "moving-older"
  | "moving-below"
  | "moving-skipped"
  | "to-apply"
  | "applications"
  | "closed"
export const FROMS: From[] = ["new", "added", "older", "below", "skipped", "moving", "moving-older", "moving-below", "moving-skipped", "to-apply", "applications", "closed"]
/** The Worth moving for page's lists (its main list and side column). */
export const MOVING_FROMS: From[] = ["moving", "moving-older", "moving-below", "moving-skipped"]
export const isFrom = (v: string | null | undefined): v is From => !!v && (FROMS as string[]).includes(v)
export const isFamily = (v: string | null | undefined): v is Family => !!v && (FAMILIES as readonly string[]).includes(v)

/** Lists the Role filter applies to: New matches and Worth moving for, each with its whole side column. */
export const FILTERABLE: From[] = ["new", "older", "below", "skipped", ...MOVING_FROMS]

export const isStage = (v: string | null | undefined): v is ApplicationStage => !!v && (APPLICATION_STAGES as readonly string[]).includes(v)

/** The filter a list was being viewed with: a role family on New matches, or one stage on Applications. */
export type ListFilter = Family | ApplicationStage

/** `filter`, if it's one that applies to that list; otherwise null. */
export function filterFor(from: From, filter: string | null | undefined): ListFilter | null {
  if (FILTERABLE.includes(from) && isFamily(filter)) return filter
  if (from === "applications" && isStage(filter)) return filter
  return null
}

/** The statuses a list holds, to tell when a job has left the list you're stepping through. */
export function statusesOf(from: From, filter?: ListFilter | null): Status[] {
  switch (from) {
    case "new":
    case "added":
    case "older":
    case "below":
    case "moving":
    case "moving-older":
    case "moving-below":
      return ["new"]
    case "skipped":
    case "moving-skipped":
      return ["skipped"]
    case "to-apply":
      return ["saved"]
    case "applications": {
      const stage = filterFor(from, filter)
      return isStage(stage) ? [stage] : [...APPLICATION_STAGES]
    }
    case "closed":
      return ["closed"]
  }
}

/**
 * The jobs a job page steps through, in the order that list shows them. For the New matches lists,
 * the role family you were viewing carries over; for Applications, the stage.
 */
export function listFor(from: From, lists: Lists, filter?: ListFilter | null): Job[] {
  const f = filterFor(from, filter)
  const inFamily = (j: Job) => !f || j.family === f
  switch (from) {
    case "new":
      return lists.newMatches.filter(inFamily)
    case "added":
      return lists.added
    case "older":
      return lists.older.filter(inFamily)
    case "below":
      return lists.belowCutoff.filter(inFamily)
    case "skipped":
      return lists.skipped.filter(inFamily)
    case "moving":
      return lists.moving.filter(inFamily)
    case "moving-older":
      return lists.movingOlder.filter(inFamily)
    case "moving-below":
      return lists.movingBelow.filter(inFamily)
    case "moving-skipped":
      return lists.movingSkipped.filter(inFamily)
    case "to-apply":
      return lists.toApply
    case "applications":
      // Same order as the Applications page and the home timeline: furthest along first.
      return f ? lists.applications.filter((j) => j.status === f) : lists.applications
    case "closed":
      return lists.closed
  }
}
