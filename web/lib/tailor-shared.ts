/**
 * The Tailor button's types and words, shared by the server (lib/tailor.ts) and the job page.
 * Pure: no Node, no React.
 */

import { questionKind, questionText, type QuestionKind } from "./question-kind"

/** The six steps as `python -m tailor` runs them (tailor/pipeline.py). Phase 1: no cover letter. */
export const TAILOR_STEPS = [
  "Reading the job",
  "Matching requirements to your library",
  "Writing the resume",
  "Fact check",
  "Building to one page",
  "Keyword match and questions",
] as const

export type TailorFailure = {
  /** fact_check: exit 3 · too_long: exit 4 · busy: exit 5 · error: exit 1 or 2 · crashed: the process is gone. */
  kind: "fact_check" | "too_long" | "busy" | "error" | "crashed"
  /** The command's own message, last line first for "error". */
  message: string
  failures: { claimId: string; text: string; problem: string }[]
  questions: string[]
  dropped: string[]
}

/** Where a run of the tailor queue is (tailor/batch.py): its `index`-th job (from 1) of `total` (which grows as you save more). */
export type BatchProgress = { id: number; index: number; total: number; trigger: BatchTrigger }
/** save: a save to To apply started it · daily: after the 7:00 check · manual: "Tailor my To apply list now". */
export type BatchTrigger = "daily" | "manual" | "save"

/** How a single job's run ended, when a queue run took the lock straight after it (so the page still hears of it). */
export type PreviousRun = { jobId: string | null; company: string | null; title: string | null; startedAt: string | null; exitCode: number | null; failure: TailorFailure | null }

/**
 * Claude's usage limit stopped a run (tailor/pause.py): jobs you save wait until it resets. `until`
 * is that moment (ISO) and `at` its words ("3:00 PM", "Dec 24 at 3:00 PM"); `known` is false when
 * Claude didn't say when, and it's an hour from the stop instead.
 */
export type TailorPause = { until: string; at: string; known: boolean; /** "Tailor jobs I save" is on, so the queue starts again by itself. */ resumes: boolean }

/** A batch's stop_reason for the usage limit (tailor/claude.py claude_level). */
export const LIMIT_REASON = "Claude's usage limit was reached"

/** `pause`: while it's on. `restart`: it's over and jobs still wait, so the app starts the queue again. */
export type TailorRunState = { pause?: TailorPause; restart?: true } & (
  | {
      running: true
      /** null between a batch's jobs. */
      jobId: string | null
      company: string | null
      title: string | null
      /** 0 while starting, then 1–6. */
      step: number
      rewrite: number | null
      startedAt: string
      startedTime: string
      /** Set while a run of the queue is going (it tailors one job after another). */
      batch?: BatchProgress | null
      /** The single job's run this one took over from, if any. */
      previous?: PreviousRun | null
    }
  | {
      running: false
      last: {
        jobId: string | null
        company: string | null
        title: string | null
        startedAt: string
        finishedTime: string | null
        exitCode: number | null
        failure: TailorFailure | null
        /** The run was a run of the queue: how it went. Its jobId is null (no job page takes its ending). */
        batch?: BatchSummary | null
      } | null
      /** The single job's run the last queue run took over from: its page still shows how it ended. */
      previous?: PreviousRun | null
    }
)

/** Why a queued job waits, on its To apply card: "Claude's usage limit, until 3:00 PM". */
export const pauseShort = (p: TailorPause) => (p.known ? `Claude's usage limit, until ${p.at}` : `Claude's usage limit, tries again after ${p.at}`)

/** What happens to the jobs waiting, as a sentence. */
export const pauseRest = (p: TailorPause) =>
  p.resumes
    ? `Jobs you save wait in To apply until ${p.at}${p.known ? ", when it resets" : " (Claude didn't say when it resets)"}. They start again on their own while the dashboard is open, or when you next open it.`
    : `Tailor jobs I save is off, so nothing starts again on its own: use Tailor my To apply list now after ${p.at}.`

/** By hand still works during a pause, with this under the button. */
export const pauseByHand = (p: TailorPause) => `Claude's usage limit was reached, so this may stop too${p.known ? ` before it resets (${p.at})` : ""}.`

/* ---------------- tailoring the To apply list ---------------- */

export type BatchOutcome = "ready" | "needs_answers" | "failed" | "skipped"

/** A run of the queue (or, for Home, all of today's), for Home, Settings and the end-of-run toast. */
export type BatchSummary = {
  id: number
  trigger: BatchTrigger
  /** crashed: still "running" in the database, but no tailor run is going (the Mac shut down, say). */
  state: "running" | "done" | "stopped" | "failed" | "crashed"
  /** ISO day and "7:02 AM", in the app's time zone. */
  startedOn: string
  startedTime: string
  finishedTime: string | null
  /** How many jobs it took on (the queue can grow while it runs). */
  total: number
  stopReason: string | null
  /** Every job it got to, in the order they were tailored, skipped ones included (runs from before the queue), less jobs you've skipped or closed since. */
  /** hasPage false: the job has no page now (say a filter change hid it), so its row isn't a link. */
  /** toApply false: it has left To apply since, so its failure no longer needs you. */
  jobs: { jobId: string; title: string; company: string; outcome: BatchOutcome; hasPage?: boolean; toApply?: boolean }[]
  /** How many jobs the batch's record says it got to, including any left out of jobs; jobs.length when absent. */
  reached?: number
  /** How many jobs are queued now: a stop with none left waiting needs nothing from you. */
  waiting?: number
  ready: number
  /** Tailored, for a job that asks something whose answer could change the resume. */
  needAnswers: number
  /** Couldn't be tailored. */
  failed: number
  skipped: number
}

/** What Settings reads about tailoring the To apply list. */
export type TailorBatchInfo = {
  settings: TailorBatchSettings
  latest: BatchSummary | null
  /** To apply jobs with no resume yet that can be tailored (no failure that would repeat). */
  untailored: number
  /** How many of those are queued already. */
  queued: number
}

/**
 * A To apply job's resume, for its card: ready / needs_answers (its newest resume), waiting (in
 * the queue), failed (a run couldn't tailor it and nothing was made since), none (not tailored
 * and not queued: saved while the switch was off, or before saving queued). "Tailoring…" isn't
 * stored: it's the job the tailor run is on now.
 */
export type ResumeStatus = "ready" | "needs_answers" | "waiting" | "failed" | "none"
export type ToApplyResume = { status: ResumeStatus; /** The newest resume's applications row, when its PDF is there to open. */ pdfId: number | null }

/** The Settings that drive it: `app_settings` key `tailor_batch`. */
export type TailorBatchSettings = { on: boolean; count: number; /** Draft a saved job's written answers once its first resume is ready. */ draft: boolean }
export const BATCH_DEFAULT: TailorBatchSettings = { on: true, count: 5, draft: true }
export const BATCH_MAX = 15
export const clampBatchCount = (n: number) => Math.min(BATCH_MAX, Math.max(0, Math.round(n)))

/**
 * "3 resumes ready, 1 needs answers, 1 couldn't be tailored" · "2 resumes need answers" ·
 * "1 job couldn't be tailored" · "No resumes tailored". Only the first part names what it counts.
 */
export function batchHeadline(b: Pick<BatchSummary, "ready" | "needAnswers" | "failed">): string {
  const parts: string[] = []
  const add = (n: number, noun: string, rest: string) => {
    if (n) parts.push(`${n} ${parts.length ? "" : `${n === 1 ? noun : `${noun}s`} `}${rest}`)
  }
  add(b.ready, "resume", "ready")
  add(b.needAnswers, "resume", b.needAnswers === 1 ? "needs answers" : "need answers")
  add(b.failed, "job", "couldn't be tailored")
  return parts.join(", ") || "No resumes tailored"
}

/** Why a batch ended early, as a sentence, or null when it tried every job. */
export function batchStopped(b: Pick<BatchSummary, "state" | "stopReason" | "jobs" | "reached" | "total">): string | null {
  const why = b.state === "crashed" ? "it ended unexpectedly" : b.state === "stopped" || b.state === "failed" ? (b.stopReason ?? "something went wrong") : null
  if (!why) return null
  const done = b.reached ?? b.jobs.length
  return done === 0 ? `Stopped before the first one: ${why}.` : `Stopped after ${done} of ${b.total}: ${why}.`
}

/** "Tailoring 3 of 5", or just "Tailoring" for a run of one (a single save, the most common). */
export const batchStep = (p: Pick<BatchProgress, "index" | "total">) => (p.total <= 1 ? "Tailoring" : `Tailoring ${Math.max(1, p.index)} of ${p.total}`)

export type MissingStatus = "ask" | "in_library" | "not_in_library" | "left_off" | "never_used"
export const MISSING_ORDER: MissingStatus[] = ["ask", "in_library", "not_in_library", "left_off", "never_used"]
export const MISSING_LABEL: Record<MissingStatus, string> = {
  ask: "You might have these · see Suggestions below",
  in_library: "In your library, not on this page",
  not_in_library: "Not in your library",
  left_off: "Only on entries left off tech resumes",
  never_used: "Your library says you've never used these",
}

/**
 * The questions.md sections that can make a resume Needs answers; every other one is a suggestion, and
 * a resume with only those is Ready. The same list as tailor/output.py BLOCKING (a test keeps them equal).
 */
export const BLOCKING_SECTIONS: readonly string[] = ["Questions the job asks"]
export type QuestionSection = { heading: string; items: string[] }
export const isBlocking = (s: QuestionSection) => BLOCKING_SECTIONS.includes(s.heading)
/** What the job itself asks, by kind: only the "resume" ones hold the resume back. */
export const askedQuestions = (sections: QuestionSection[], kind: QuestionKind) =>
  sections.filter(isBlocking).flatMap((s) => s.items.filter((q) => questionKind(q) === kind).map(questionText))
export const needsAnswers = (sections: QuestionSection[]) => askedQuestions(sections, "resume").length > 0

/** The questions.md sections, in the order the page shows them. */
export const QUESTION_SECTIONS = [
  "Questions the job asks",
  "Requirements the library doesn't cover",
  "Claims the fact check couldn't back",
  "Keywords you might have",
  "Library additions to consider",
] as const

export type TailoredResume = {
  /** The applications row's id: the PDF is served by it. */
  id: number
  folder: string
  /** When it was last written: the day (ISO, the app's time zone) and the time ("2:16 PM"). */
  madeOn: string
  madeTime: string
  /** Whether its files are still on disk. */
  present: boolean
  sent: boolean
  needsAnswers: boolean
  keywords: {
    base: number
    tailored: number
    gained: string[]
    missing: { term: string; status: MissingStatus }[]
  } | null
  questions: QuestionSection[]
}

/** What tailoring again does with the folders (mirrors tailor/output.py choose_folder). */
export type TailorPlan = { kind: "first" } | { kind: "replace" } | { kind: "new-copy"; /** ISO day in the app's time zone, or null if the history doesn't say. */ appliedOn: string | null } | { kind: "replace-copy" }

export type Tailored = {
  /** The newest resume for this job, or null if it was never tailored. */
  latest: TailoredResume | null
  /** The newest sent one, when a newer copy exists ("Open the one you sent"). */
  sent: TailoredResume | null
  plan: TailorPlan
  /** A run of the queue couldn't tailor this job, and no resume was made since (`at`: when it gave up). */
  batchFailure?: { at: string; failure: TailorFailure; /** The next 7:00 run tries it again (not the fact check or one page). */ retried: boolean } | null
}

/** "Step 3 of 6 · Writing the resume · rewrite 1 of 2". */
export function stepText(step: number, rewrite: number | null): string {
  if (step < 1 || step > TAILOR_STEPS.length) return "Starting"
  return `Step ${step} of ${TAILOR_STEPS.length} · ${TAILOR_STEPS[step - 1]}${rewrite && step <= 4 ? ` · rewrite ${rewrite} of 2` : ""}`
}

/** "Step 2 of 6", for the line on another job's page. */
export const shortStep = (step: number) => (step >= 1 && step <= TAILOR_STEPS.length ? `Step ${step} of ${TAILOR_STEPS.length}` : "Starting")

/** `questions.md` → its sections with items, in the page's order (unknown headings after, in file order). */
export function parseQuestions(md: string): QuestionSection[] {
  const found: QuestionSection[] = []
  let current: QuestionSection | null = null
  for (const raw of md.split(/\r?\n/)) {
    const line = raw.trim()
    const h = /^##\s+(.+)$/.exec(line)
    if (h) {
      current = { heading: h[1].trim(), items: [] }
      found.push(current)
      continue
    }
    if (/^#\s/.test(line)) {
      current = null
      continue
    }
    const item = /^[-*]\s+(?:\[[ xX]\]\s+)?(.+)$/.exec(line)
    if (item && current) current.items.push(item[1].trim())
  }
  const known = QUESTION_SECTIONS as readonly string[]
  const rank = (h: string) => (known.includes(h) ? known.indexOf(h) : known.length)
  return found.filter((s) => s.items.length > 0).sort((a, b) => rank(a.heading) - rank(b.heading))
}
