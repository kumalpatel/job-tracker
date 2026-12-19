/**
 * The shapes the app works with. lib/data.ts returns these; nothing else knows where they come
 * from (fake data today, SQLite later).
 */

/** One record per job for its whole life: New → To apply (saved) → Applied → Interviewing → Offer, or Closed / Skipped. */
export type Status = "new" | "saved" | "applied" | "interviewing" | "offer" | "closed" | "skipped"

export type Family = "software" | "data"
export type Source = "Greenhouse" | "Lever" | "Ashby" | "Workable" | "Indeed"

/** A dated status change. Dates are ISO days ("2026-12-18"), with no time or time zone. */
export type StatusEvent = { status: Status; date: string }

export type Job = {
  id: string
  title: string
  company: string
  location: string
  remote: boolean
  source: Source
  family: Family
  /** 0–100 match to the resume. */
  score: number
  /** ISO date the daily run first found it. Aging counts from here. */
  foundOn: string
  /** Yearly salary range in thousands of dollars, if the posting lists one. */
  salary?: [number, number]
  /** Top reasons it matched, best first. */
  reasons: string[]
  /** Red flags, in their actual words ("Asks for 5+ years of professional experience"). */
  flags: string[]
  /** A repost of a job you already applied to: it can be skipped but not saved again. */
  repostOf?: { jobId: string; appliedOn: string }
  about: string
  does: string[]
  wants: string[]
  /** Where the job is now. */
  status: Status
  /** Dated status changes, oldest first. Always starts with the first status the job had. */
  history: StatusEvent[]
  /** The next thing to do, in plain words ("Tech screen Mon, Dec 21 at 10:00"). */
  next?: string
  /** When status is closed: why. */
  closedReason?: string
  /** The company's own posting page (http/https only; null when the source gave none or an unsafe one). */
  url: string | null
}

/** Untouched new jobs move to Older after `olderAfterDays`, and are hidden after `hideAfterDays`. */
export type AgingRule = { olderAfterDays: number; hideAfterDays: number }

export type Filters = {
  families: Family[]
  /** The experience bands you can pick from, and the ones picked. */
  levelOptions: string[]
  levels: string[]
  places: string[]
  includeRemote: boolean
  /** Who the remote filter lets in, in plain words. */
  remoteNote: string
}

export type Settings = {
  aging: AgingRule
  /** Untouched jobs scoring below this are kept out of the lists. */
  cutoff: number
  filters: Filters
}

export type SourceInfo = {
  name: Source
  /** What it reads, in plain words ("61 company job boards"). */
  what: string
  enabled: boolean
  /** Postings found on the last run. */
  found: number
  health: "ok" | "slow"
}

export type Resume = {
  fileName: string
  /** ISO date. */
  uploadedOn: string
  pages: number
  skills: string[]
}

export type RunInfo = {
  /** ISO date of the last run. */
  date: string
  /** Time of the last run, as shown ("7:00 AM"). */
  time: string
}
