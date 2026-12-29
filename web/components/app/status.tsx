/**
 * Score and status pieces. Every colour here travels with its word, so meaning never rests on
 * colour alone.
 */
import { Check, X } from "lucide-react"

import { formatDate } from "@/lib/format"
import { dateOf, FLOW, isExit, progressIndex, STATUS_LABEL, TIER_LABEL, tierOf } from "@/lib/lifecycle"
import type { Job } from "@/lib/types"
import { cn } from "@/lib/utils"

import { chip, STATUS_STYLE, TIER_STYLE } from "./styles"

/** Score as a number in its tier colour, with the tier's name for screen readers. */
export function Score({ score, unscored, size = "md", className }: { score: number; /** Just added: no score yet. */ unscored?: boolean; size?: "sm" | "md" | "lg"; className?: string }) {
  const tier = tierOf(score)
  if (unscored)
    return (
      <span className={cn("inline-flex items-baseline text-xs font-semibold text-muted-foreground", className)}>
        {size === "lg" ? (
          <span className="text-sm">Not scored yet</span>
        ) : (
          <>
            <span aria-hidden>–</span>
            <span className="sr-only">Not scored yet</span>
          </>
        )}
      </span>
    )
  return (
    <span className={cn("inline-flex items-baseline", className)}>
      <span
        className={cn(
          "font-black tracking-tighter tabular-nums",
          TIER_STYLE[tier].text,
          size === "sm" && "text-base",
          size === "md" && "text-2xl leading-none",
          size === "lg" && "text-5xl leading-none",
        )}
      >
        {score}
      </span>
      <span className="sr-only"> · {TIER_LABEL[tier]}</span>
    </span>
  )
}

export function TierChip({ score, className }: { score: number; className?: string }) {
  const tier = tierOf(score)
  const t = TIER_STYLE[tier]
  return (
    <span className={cn(chip, t.soft, t.text, className)}>
      <span className={cn("size-2 rounded-full", t.fill)} aria-hidden />
      {TIER_LABEL[tier]}
    </span>
  )
}

/** Status word with the date it got there ("Applied since Dec 3"). Closed shows its reason. */
export function StatusChip({ job, className }: { job: Pick<Job, "status" | "history" | "closedReason">; className?: string }) {
  const st = STATUS_STYLE[job.status]
  const date = job.status === "new" ? undefined : dateOf(job.history, job.status)
  return (
    <span className={cn(chip, st.soft, st.text, className)}>
      <span className={cn("size-2 rounded-full", st.fill)} aria-hidden />
      {job.status === "closed" && job.closedReason ? job.closedReason : STATUS_LABEL[job.status]}
      {date && <span className="font-normal">since {formatDate(date)}</span>}
    </span>
  )
}

/**
 * The whole lifecycle in one row: New → To apply → Applied → Interviewing → Offer, each step with
 * its word and the date it was reached. Closed / Skipped show as a labelled exit.
 */
export function LifecycleSteps({ job, className }: { job: Pick<Job, "status" | "history" | "closedReason">; className?: string }) {
  const exited = isExit(job.status)
  const reachedIdx = progressIndex(job)
  const exitDate = exited ? dateOf(job.history, job.status) : undefined
  const summary = FLOW.map((s, i) => {
    const d = dateOf(job.history, s)
    return i <= reachedIdx && d ? `${STATUS_LABEL[s]} ${formatDate(d)}` : null
  })
    .filter(Boolean)
    .join(", ")

  return (
    <ol
      aria-label={`Progress: ${summary}${exited ? `, then ${STATUS_LABEL[job.status]}${job.closedReason ? ` (${job.closedReason})` : ""}` : `; now ${STATUS_LABEL[job.status]}`}`}
      className={cn("flex w-full items-start", className)}
    >
      {FLOW.map((s, i) => {
        const date = dateOf(job.history, s)
        const done = i < reachedIdx || (exited && i === reachedIdx)
        const current = !exited && i === reachedIdx
        const style = STATUS_STYLE[s]
        return (
          <li key={s} className="flex min-w-0 flex-1 flex-col gap-1" aria-hidden>
            <span className={cn("h-1.5 rounded-full", done || current ? style.fill : "bg-muted", exited && "opacity-50")} />
            <span className="flex min-w-0 flex-col pr-1">
              <span
                className={cn(
                  "text-xs leading-tight hyphens-auto wrap-break-word",
                  current ? cn("font-bold", style.text) : done ? "font-semibold" : "text-muted-foreground",
                )}
              >
                {STATUS_LABEL[s]}
              </span>
              <span className="truncate text-xs text-muted-foreground tabular-nums">{(done || current) && date ? formatDate(date) : " "}</span>
            </span>
          </li>
        )
      })}
      {exited && (
        <li className="ml-2 flex shrink-0 flex-col gap-1" aria-hidden>
          <span className="flex h-1.5 items-center">
            <X className="size-3 text-stage-closed" strokeWidth={3} />
          </span>
          <span className="flex flex-col">
            <span className="text-xs font-bold text-stage-closed">{job.closedReason ?? STATUS_LABEL[job.status]}</span>
            <span className="text-xs text-muted-foreground tabular-nums">{exitDate ? formatDate(exitDate) : ""}</span>
          </span>
        </li>
      )}
    </ol>
  )
}

/** "Just saved", "Back here": a short-lived tick on a job that just moved. */
export function JustMoved({ label, className }: { label: string; className?: string }) {
  return (
    <span className={cn(chip, "gap-1 bg-success/15 text-success", className)}>
      <Check className="size-3.5" aria-hidden />
      {label}
    </span>
  )
}
