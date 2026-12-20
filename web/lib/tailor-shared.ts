/**
 * The Tailor button's types and words, shared by the server (lib/tailor.ts) and the job page.
 * Pure: no Node, no React.
 */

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

export type TailorRunState =
  | {
      running: true
      jobId: string | null
      company: string | null
      title: string | null
      /** 0 while starting, then 1–6. */
      step: number
      rewrite: number | null
      startedAt: string
      startedTime: string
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
      } | null
    }

export type MissingStatus = "ask" | "in_library" | "not_in_library" | "left_off" | "never_used"
export const MISSING_ORDER: MissingStatus[] = ["ask", "in_library", "not_in_library", "left_off", "never_used"]
export const MISSING_LABEL: Record<MissingStatus, string> = {
  ask: "You might have these · see Questions below",
  in_library: "In your library, not on this page",
  not_in_library: "Not in your library",
  left_off: "Only on entries left off tech resumes",
  never_used: "Your library says you've never used these",
}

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
  questions: { heading: string; items: string[] }[]
}

/** What tailoring again does with the folders (mirrors tailor/output.py choose_folder). */
export type TailorPlan = { kind: "first" } | { kind: "replace" } | { kind: "new-copy"; /** ISO day in the app's time zone, or null if the history doesn't say. */ appliedOn: string | null } | { kind: "replace-copy" }

export type Tailored = {
  /** The newest resume for this job, or null if it was never tailored. */
  latest: TailoredResume | null
  /** The newest sent one, when a newer copy exists ("Open the one you sent"). */
  sent: TailoredResume | null
  plan: TailorPlan
}

/** "Step 3 of 6 · Writing the resume · rewrite 1 of 2". */
export function stepText(step: number, rewrite: number | null): string {
  if (step < 1 || step > TAILOR_STEPS.length) return "Starting"
  return `Step ${step} of ${TAILOR_STEPS.length} · ${TAILOR_STEPS[step - 1]}${rewrite && step <= 4 ? ` · rewrite ${rewrite} of 2` : ""}`
}

/** "Step 2 of 6", for the line on another job's page. */
export const shortStep = (step: number) => (step >= 1 && step <= TAILOR_STEPS.length ? `Step ${step} of ${TAILOR_STEPS.length}` : "Starting")

/** `questions.md` → its sections with items, in the page's order (unknown headings after, in file order). */
export function parseQuestions(md: string): { heading: string; items: string[] }[] {
  const found: { heading: string; items: string[] }[] = []
  let current: { heading: string; items: string[] } | null = null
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
