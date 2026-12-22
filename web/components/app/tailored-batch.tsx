"use client"

/**
 * Overnight tailoring on Home (DESIGN.md, Home: Tailored resumes): while a batch runs, "Tailoring 3
 * of 5 · <Role> at <Company>"; when it's done, "4 resumes ready, 1 needs a look" and a row per job,
 * each opening its job page's Tailored resume section. Shown on the day the batch ran; hidden when
 * there's no batch today (or it had nothing to tailor).
 */
import { AlertTriangle, Check, ChevronDown, LoaderCircle, MessageCircleQuestion } from "lucide-react"
import Link from "next/link"
import { useState } from "react"

import { Button } from "@/components/ui/button"
import { jobHref } from "@/lib/routes"
import { batchHeadline, batchStep, batchStopped, type BatchOutcome, type BatchSummary } from "@/lib/tailor-shared"
import { cn } from "@/lib/utils"

import { Block } from "./page-parts"
import { chip, clickableRow, focusRing, press, stretchedLink } from "./styles"
import { useTailor } from "./tailor-provider"

/** Rows shown before "Show N more" (calm home: a handful, then more on request). */
const SHOWN = 5

const OUTCOME: Record<Exclude<BatchOutcome, "skipped">, { label: string; icon: React.ElementType; className: string }> = {
  ready: { label: "Ready", icon: Check, className: "bg-success/10 text-success" },
  needs_answers: { label: "Needs answers", icon: MessageCircleQuestion, className: "bg-warning/10 text-warning" },
  failed: { label: "Couldn't tailor", icon: AlertTriangle, className: "bg-warning/10 text-warning" },
}

export function OutcomeChip({ outcome }: { outcome: Exclude<BatchOutcome, "skipped"> }) {
  const o = OUTCOME[outcome]
  return (
    <span className={cn(chip, "gap-1", o.className)}>
      <o.icon className="size-3.5" aria-hidden />
      {o.label}
    </span>
  )
}

/** "from the 7:00 AM check" / "started from Settings at 2:14 PM". */
export function batchWhen(b: Pick<BatchSummary, "trigger" | "startedTime">) {
  return b.trigger === "daily" ? `after the morning check at ${b.startedTime}` : `started from Settings at ${b.startedTime}`
}

export function TailoredBatch({ latest, today, dailyOn = true }: { latest: BatchSummary | null; today: string; /** Check every morning is on (where the rest get tailored). */ dailyOn?: boolean }) {
  const { state } = useTailor()
  const [all, setAll] = useState(false)
  const live = state?.running && state.batch ? state.batch : null
  // A batch that just ended: the provider read its summary as it ended, before this page reloaded.
  const ended = state && !state.running ? state.last?.batch : null
  const freshest = ended && (!latest || ended.id >= latest.id) ? ended : latest
  const b = freshest && freshest.startedOn === today ? freshest : null
  // The batch going now may be newer than the one the page was read with.
  const current = live && b && live.id !== b.id ? null : b
  if (!live && (!current || current.total === 0)) return null

  const rows = (current?.jobs ?? []).filter((j) => j.outcome !== "skipped")
  const shown = all ? rows : rows.slice(0, SHOWN)
  const stopped = current && !live ? batchStopped(current) : null
  const skipped = current?.skipped ?? 0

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
      <span className="font-semibold text-foreground">{batchHeadline(current!)}</span> · {batchWhen(current!)}
    </>
  )

  return (
    <Block id="tailored" title="Tailored resumes" note={note} className="scroll-mt-20">
      {stopped && (
        <p className="mx-5 mb-3 flex items-start gap-2 rounded-2xl bg-warning/10 p-3 text-sm md:mx-6">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
          <span>
            <span className="font-bold text-warning">{stopped}</span> {dailyOn ? "The rest are tailored on the next morning check." : "The rest are tailored when you use Tailor top matches now."}
          </span>
        </p>
      )}
      {rows.length > 0 && (
        // Two columns from 1024px, so a short row doesn't leave a wide empty stretch between title and chip.
        <ol className="grid grid-cols-1 lg:grid-cols-2">
          {shown.map((j) => (
            <li key={j.jobId} className={cn("flex min-w-0 items-center gap-3 border-t px-5 py-3 md:px-6 lg:odd:border-r", j.hasPage !== false && clickableRow)}>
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
      {(rows.length > SHOWN || skipped > 0) && (
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-t px-5 py-3 md:px-6">
          <p className="text-sm text-muted-foreground">
            {skipped > 0 ? `${skipped} skipped: saved, skipped or tailored before ${skipped === 1 ? "its" : "their"} turn.` : ""}
          </p>
          {rows.length > SHOWN && (
            <Button variant="ghost" size="sm" onClick={() => setAll((v) => !v)} aria-expanded={all} className={press}>
              {all ? "Show fewer" : `Show ${rows.length - SHOWN} more`}
              <ChevronDown className={cn("transition-transform motion-reduce:transition-none", all && "rotate-180")} aria-hidden />
            </Button>
          )}
        </div>
      )}
    </Block>
  )
}
