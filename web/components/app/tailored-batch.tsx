"use client"

/**
 * Tailoring on Home (DESIGN.md, Home: Tailored resumes), only while a run of the queue is going
 * ("Tailoring 3 of 5 · <Role> at <Company>") or when something needs you: today's latest run
 * stopped, or a job still in To apply couldn't be tailored today (a row each, opening its job
 * page's Tailored resume section). Resumes that came out fine are on To apply, not here.
 */
import { AlertTriangle, ChevronDown, LoaderCircle } from "lucide-react"
import Link from "next/link"
import { useState } from "react"

import { Button } from "@/components/ui/button"
import { jobHref } from "@/lib/routes"
import { batchStep, batchStopped, LIMIT_REASON, pauseRest, type BatchOutcome, type BatchSummary } from "@/lib/tailor-shared"
import { cn } from "@/lib/utils"

import { Block } from "./page-parts"
import { clickableRow, focusRing, press, stretchedLink } from "./styles"
import { ResumeChip } from "./resume-status"
import { useTailor } from "./tailor-provider"

/** Rows shown before "Show N more" (calm home: a handful, then more on request). */
const SHOWN = 5

/** The same chips as To apply's, so the two never drift apart. */
export function OutcomeChip({ outcome }: { outcome: Exclude<BatchOutcome, "skipped"> }) {
  return <ResumeChip status={outcome} />
}

/** "after the morning check at 7:04 AM" / "started from Settings at 2:14 PM" / "for jobs you saved, at 2:14 PM". */
export function batchWhen(b: Pick<BatchSummary, "trigger" | "startedTime">) {
  if (b.trigger === "daily") return `after the morning check at ${b.startedTime}`
  if (b.trigger === "save") return `for jobs you saved, at ${b.startedTime}`
  return `started from Settings at ${b.startedTime}`
}

/**
 * Today's summary with a run that just ended merged in (the page hasn't reloaded yet): its jobs
 * replace their earlier rows, and its state, stop reason and times are the news.
 */
function withEnded(today: BatchSummary | null, ended: BatchSummary | null | undefined, day: string): BatchSummary | null {
  if (!ended || ended.startedOn !== day || (today && ended.id < today.id)) return today
  const ids = new Set(ended.jobs.map((j) => j.jobId))
  const jobs = [...(today?.jobs ?? []).filter((j) => !ids.has(j.jobId)), ...ended.jobs]
  const count = (o: BatchOutcome) => jobs.filter((j) => j.outcome === o).length
  // The page and the provider read this at different moments; the queue only empties after a stop.
  const waiting = today?.id === ended.id ? Math.min(today.waiting ?? Infinity, ended.waiting ?? Infinity) : ended.waiting
  return { ...ended, waiting, jobs, ready: count("ready"), needAnswers: count("needs_answers"), failed: count("failed"), skipped: count("skipped") }
}

export function TailoredBatch({ latest, today, dailyOn = true }: { /** Today's runs as one summary (lib/tailor-batch readToday). */ latest: BatchSummary | null; today: string; /** Check every morning is on (where the rest get tailored). */ dailyOn?: boolean }) {
  const { state } = useTailor()
  const [all, setAll] = useState(false)
  const live = state?.running && state.batch ? state.batch : null
  // A run that just ended: the provider read its summary as it ended, before this page reloaded.
  const ended = state && !state.running ? state.last?.batch : null
  const b = withEnded(latest && latest.startedOn === today ? latest : null, ended, today)
  const rows = (b?.jobs ?? []).filter((j) => j.outcome === "failed" && j.toApply !== false)
  // Nothing left waiting (tailored by hand, or skipped, since): the stop needs nothing from you.
  const stopped = b && !live && b.waiting !== 0 ? batchStopped(b) : null
  const pause = b?.stopReason === LIMIT_REASON ? state?.pause : undefined
  if (!live && rows.length === 0 && !stopped) return null

  const shown = all ? rows : rows.slice(0, SHOWN)
  const when = b?.finishedTime ?? b?.startedTime

  const note = live ? (
    <span aria-live="polite" className="inline-flex items-center gap-2">
      <LoaderCircle className="size-4 shrink-0 animate-spin motion-reduce:animate-none" aria-hidden />
      <span>
        <span className="font-semibold text-foreground">{batchStep(live)}</span>
        {state?.running && state.title && state.company ? ` · ${state.title} at ${state.company}` : ""}
      </span>
    </span>
  ) : (
    <>
      <span className="font-semibold text-foreground">{rows.length ? `${rows.length} ${rows.length === 1 ? "job" : "jobs"} couldn't be tailored` : "Tailoring stopped"}</span>
      {rows.length ? " · last run at " : " at "}
      {when}
    </>
  )

  return (
    <Block id="tailored" title="Tailored resumes" note={note} className="scroll-mt-20">
      {stopped && (
        <p className="mx-5 mb-3 flex items-start gap-2 rounded-2xl bg-warning/10 p-3 text-sm md:mx-6">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
          <span>
            <span className="font-bold text-warning">{stopped}</span> {pause ? pauseRest(pause) : dailyOn ? "The rest wait in To apply for the next morning check, or the next job you save." : "The rest wait in To apply for the next job you save, or Tailor my To apply list now."}
          </span>
        </p>
      )}
      {rows.length > 0 && (
        // Two columns from 1024px, so a short row doesn't leave a wide empty stretch between title and
        // chip; a last row with no neighbour takes both.
        <ol className="grid grid-cols-1 lg:grid-cols-2">
          {shown.map((j) => (
            <li key={j.jobId} className={cn("flex min-w-0 items-center gap-3 border-t px-5 py-3 md:px-6 lg:odd:border-r lg:last:odd:col-span-2 lg:last:odd:border-r-0", j.hasPage !== false && clickableRow)}>
              <div className="flex min-w-0 flex-1 flex-col">
                {j.hasPage === false ? (
                  // Hidden since the batch (a filter change, a closed listing): there's no page to open.
                  <span className="truncate font-bold">{j.title || "Untitled job"}</span>
                ) : (
                  <Link href={`${jobHref(j.jobId, "home")}#tailor`} className={cn("truncate font-bold underline-offset-4 hover:underline", focusRing, "rounded-sm", stretchedLink)}>
                    {j.title || "Untitled job"}
                  </Link>
                )}
                <span className="truncate text-sm text-muted-foreground">
                  {j.company}
                  {j.hasPage === false && " · no longer in your lists"}
                </span>
              </div>
              <OutcomeChip outcome={j.outcome as Exclude<BatchOutcome, "skipped">} />
            </li>
          ))}
        </ol>
      )}
      {rows.length > SHOWN && (
        <div className="flex justify-end border-t px-5 py-3 md:px-6">
          <Button variant="ghost" size="sm" onClick={() => setAll((v) => !v)} aria-expanded={all} className={press}>
            {all ? "Show fewer" : `Show ${rows.length - SHOWN} more`}
            <ChevronDown className={cn("transition-transform motion-reduce:transition-none", all && "rotate-180")} aria-hidden />
          </Button>
        </div>
      )}
    </Block>
  )
}
