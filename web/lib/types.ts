/**
 * The shapes the app works with. lib/data.ts returns these from the SQLite file in /data; nothing
 * else knows where they come from.
 */

/** One record per job for its whole life: New → To apply (saved) → Applied → Interviewing → Offer, or Closed / Skipped. */
export type Status = "new" | "saved" | "applied" | "interviewing" | "offer" | "closed" | "skipped"

/** The 15 role types (SPEC.md), keyed as in the database's role_families table. Every job has one. */
export type Family =
  | "software"
  | "web"
  | "mobile"
  | "ai_ml"
  | "data"
  | "devops_cloud"
  | "qa"
  | "security"
  | "it_systems"
  | "networks"
  | "hardware"
  | "solutions_support"
  | "analysis_projects"
  | "ux_writing"
  | "product_platform"
export type Source = "Greenhouse" | "Lever" | "Ashby" | "Workable" | "Workday" | "Indeed"
/** Where an added job was read, when it wasn't one of those. */
export type AddedSource = "a link" | "pasted text"

/** A dated status change. Dates are ISO days ("2026-12-18"), with no time or time zone. */
export type RepostKind = "applied" | "saved" | "dismissed"

export type StatusEvent = { status: Status; date: string }

export type Job = {
  id: string
  title: string
  company: string
  location: string
  remote: boolean
  source: Source | AddedSource
  family: Family
  /** 0–100 match to the resume. */
  score: number
  /** Added a moment ago: its score isn't there yet (`score` is 0). */
  unscored?: boolean
  /** You added it yourself (docs/ADD_JOB_PLAN.md): it always shows, whatever the filters, the cutoff and its age say. */
  added?: AddedInfo
  /** ISO date the daily run first found it. Aging counts from here. */
  foundOn: string
  /** Yearly salary range in thousands of dollars, if the posting lists one. */
  salary?: [number, number]
  /** Top reasons it matched, best first. */
  reasons: string[]
  /** Red flags, in their actual words ("Asks for 5+ years of professional experience"). */
  flags: string[]
  /** The posting requires a degree above a bachelor's: the flag ("Requires a PhD", first in `flags`) and the posting's own words. */
  degree?: { label: string; sentence: string }
  /**
   * A repost of a job you already acted on, with the date you did. Applied or saved: it can be
   * skipped but not saved or applied to again. Dismissed (you skipped it): shown with that label,
   * and you can still save it.
   */
  repostOf?: { jobId: string; kind: RepostKind; on: string }
  /** The posting's description, as plain paragraphs. Empty in lists; only the job page loads it. */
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
  /**
   * Set for a job that passes only as "Worth moving for": where you'd move to ("Boston, MA",
   * "Remote - CO"). Untouched, it lives on /moving instead of New matches.
   */
  moveFor?: string
  /** The company's own posting page (http/https only; null when the source gave none or an unsafe one). */
  url: string | null
}

export type AddedInfo = {
  /** ISO date you added it. */
  on: string
  /** Why your filters would hide it ("title says 'senior'"), if they would. */
  hidden?: string
  /** The tracker can ask whether the posting is still open (never for pasted text, LinkedIn or Indeed). */
  checkable: boolean
  /** The posting is gone. Your status stays as it is. */
  closed: boolean
}

/** Untouched new jobs move to Older after `olderAfterDays`, and are hidden after `hideAfterDays`. */
export type AgingRule = { olderAfterDays: number; hideAfterDays: number }

/** The places Settings can turn on or off (job_tracker/targeting.py PLACE_KEYS). */
export type PlaceKey = "phoenix_metro" | "tucson" | "prescott" | "casa_grande_maricopa"
/** The sources a run can check (job_tracker/targeting.py SOURCE_KEYS). */
export type SourceKey = "greenhouse" | "lever" | "ashby" | "workable" | "workday" | "indeed"

/** What the run looks for, saved in app_settings ("filters") and read by every run. */
export type Filters = {
  /** Drop jobs that require more years than this (preferred years never count). null: no limit. */
  maxRequiredYears: number | null
  places: Record<PlaceKey, boolean>
  /** Remote jobs open anywhere in the US. */
  remote: boolean
  /** Keep jobs elsewhere in the US that fail only on location, in their own Worth moving for list. */
  worthMoving: boolean
}

/** A job kept out of the lists, as Settings names it. */
export type HiddenJob = { id: string; title: string; company: string }

export type Settings = {
  aging: AgingRule
  /** Untouched jobs scoring below this are kept out of the lists. */
  cutoff: number
  filters: Filters
  /** Untouched open jobs that pass the filters right now (before the score cutoff and aging). */
  passing: number
  /** Of those, how many are Worth moving for ones (not counted in `passing`). */
  movingPassing: number
  /** Untouched open jobs only the sales rule hides (job_tracker/filters.py), for Settings to list. */
  salesHidden: HiddenJob[]
  /** The saved filters aren't the ones the lists were last filtered with: a re-score is due. */
  filtersPending: boolean
}

export type SourceInfo = {
  key: SourceKey
  name: Source
  /** What it reads, in plain words ("61 company job boards"). */
  what: string
  /** On in Settings: the next run checks it. */
  enabled: boolean
  /** Active boards (company boards only; null for Indeed). A board source with none has nothing to check. */
  boards: number | null
  /** Postings found on the last run. */
  found: number
  /** How this source did on the last run. */
  check: SourceCheck
  /** Companies whose site blocked several checks in a row: tried again after a week, or when you turn them back on. */
  paused?: PausedCompany[]
  /** Companies a check had no time for, or wasn't allowed to ask (Workday care). They go first in the next one. */
  waiting?: { names: string[]; /** Not named. */ more: number }
  /** Boards that answered on the last run but weren't read to the end, and why. */
  partly?: SourceProblem[]
}

/** `id` is the companies row; `again` the ISO day a check tries it again by itself. */
export type PausedCompany = { id: number; name: string; again: string }

/** One board (or Indeed) that didn't answer on the last run. */
export type SourceProblem = { name: string; error: string }

export type SourceCheck =
  /** Every board (or the Indeed search) answered. `checked` boards were read. */
  | { state: "ok"; checked: number }
  /** Some boards answered, some didn't. */
  | { state: "partial"; checked: number; failed: number; problems: SourceProblem[]; /** Failing ones not listed (nor paused). */ more?: number }
  /** Nothing from this source answered. */
  | { state: "failed"; checked: number; failed: number; problems: SourceProblem[]; /** Failing ones not listed (nor paused). */ more?: number }
  /** The last run didn't read it (no run yet, or a run limited to other sources). */
  | { state: "unchecked" }

export type Resume = {
  fileName: string
  /** ISO date. */
  uploadedOn: string
  /** Unknown for a Markdown resume. */
  pages?: number
  skills: string[]
}

export type RunInfo = {
  /** ISO date of the last run. */
  date: string
  /** Time of the last run, as shown ("7:00 AM"). */
  time: string
  /** How the last run went. "none" before the first one. Optional: older fixtures leave it out. */
  status?: "ok" | "partial" | "failed" | "none"
  /** Why it failed ("interrupted"), when it did. */
  error?: string | null
}

/** Where a run is, from data/run-progress.json (written by run_feed.py; see job_tracker/runlock.py). */
export type RunStage = "starting" | "boards" | "indeed" | "harvest" | "processing" | "scoring"
export type RunKind = "collect" | "score-only" | "sync-resume"

export type RunState =
  | {
      running: true
      kind: RunKind
      /** "7:02 AM", in the app's time zone. */
      startedTime: string
      startedAt: string
      stage: RunStage
      done: number | null
      total: number | null
    }
  | {
      running: false
      /** The last run this app knows about, or null if none ever wrote a progress file. */
      last: {
        kind: RunKind
        startedAt: string
        finishedTime: string | null
        /** 0 worked, 1 failed, 3 another run was going; null if the process died without saying. */
        exitCode: number | null
        /** The run log row it wrote (collect runs only). */
        runId: number | null
        /** That row's status: "partial" when some boards didn't answer. */
        runStatus: "ok" | "partial" | "failed" | null
        runError: string | null
      } | null
    }

/** The daily 7:00 run (a launchd LaunchAgent). */
export type Schedule = {
  on: boolean
  time: string
  /** The Mac's time zone: launchd's 7:00 is by the Mac's clock, Arizona time only on America/Phoenix. */
  timeZone?: string | null
}
