"use client"

/** The pieces a job is shown with in lists: meta line, title link, chips, rows and actions. */
import { AlertTriangle, Bookmark, Check, ExternalLink, History, X } from "lucide-react"
import Link from "next/link"

import { Button } from "@/components/ui/button"
import { formatDate, safeUrl, salaryText } from "@/lib/format"
import { dateOf, type From, type ListFilter } from "@/lib/lifecycle"
import { jobHref } from "@/lib/routes"
import type { Family, Job } from "@/lib/types"
import { cn } from "@/lib/utils"

import { OpenedReminder } from "./check-in"
import { useLifecycle, type Action } from "./lifecycle-provider"
import { keepFocusAfter } from "./page-parts"
import { JustMoved, Score } from "./status"
import { chip, focusRing, press } from "./styles"

type ButtonSize = "sm" | "default" | "lg"

/** "Cinder Labs · Remote (US) · $110k–$135k". "No salary listed" goes here, not in a warning. */
export function Meta({ job, className }: { job: Job; className?: string }) {
  const text = `${job.company} · ${job.location} · ${salaryText(job.salary)}`
  return (
    <p className={cn("truncate text-sm text-muted-foreground", className)} title={text}>
      <span className="font-semibold text-foreground">{job.company}</span> · {job.location} · {salaryText(job.salary)}
    </p>
  )
}

/** The job title as a link to its page, remembering which list (and filter) it came from. */
export function TitleLink({ job, from, filter, className }: { job: Job; from: From; filter?: ListFilter | null; className?: string }) {
  return (
    <Link
      href={jobHref(job.id, from, filter)}
      title={job.title}
      className={cn("rounded-md decoration-brand decoration-2 underline-offset-4 hover:underline", focusRing, className)}
    >
      {job.title}
    </Link>
  )
}

export function RepostChip({ job }: { job: Pick<Job, "repostOf"> }) {
  if (!job.repostOf) return null
  return (
    <span className={cn(chip, "gap-1 bg-warning/15 text-warning")}>
      <History className="size-3.5" aria-hidden />
      Already applied {formatDate(job.repostOf.appliedOn)}
    </span>
  )
}

/** The first red flag in its actual words, with a count of the rest. */
export function FlagNote({ job }: { job: Pick<Job, "flags"> }) {
  const flags = job.flags.filter((f) => f !== "No salary listed")
  if (!flags.length) return null
  return (
    <span className="inline-flex min-w-0 items-center gap-1 text-xs font-semibold text-warning" title={flags.join(" · ")}>
      <AlertTriangle className="size-3.5 shrink-0" aria-hidden />
      <span className="truncate">
        {flags[0]}
        {flags.length > 1 && ` · +${flags.length - 1} more`}
      </span>
    </span>
  )
}

/** One untouched new job: score, title, company, age in plain words, Save / Skip. */
export function MatchRow({ job, from, family }: { job: Job; from: From; family?: Family | null }) {
  const { save, skip, ageNote, recent } = useLifecycle()
  const justBack = recent[job.id]?.kind === "undo"
  return (
    <li
      className={cn(
        "flex animate-in flex-col gap-3 px-5 py-3.5 transition-colors fade-in hover:bg-muted/40 motion-reduce:animate-none sm:flex-row sm:items-center sm:gap-4 md:px-6",
        justBack && "bg-brand/5",
      )}
    >
      <div className="flex min-w-0 flex-1 items-start gap-4">
        <Score score={job.score} className="w-9 shrink-0 justify-end pt-0.5" />
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <h3 className="truncate leading-snug font-bold">
            <TitleLink job={job} from={from} filter={family} />
          </h3>
          <Meta job={job} />
          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <span className="text-xs text-muted-foreground">{ageNote(job)}</span>
            <RepostChip job={job} />
            <FlagNote job={job} />
            <OpenedReminder job={job} />
            {justBack && <JustMoved label="Back here" />}
          </div>
        </div>
      </div>
      <div className="flex shrink-0 items-center gap-2 pl-13 sm:pl-0">
        {!job.repostOf && (
          <Button
            variant="outline"
            size="sm"
            onClick={(e) => {
              keepFocusAfter(e.currentTarget.closest("li"))
              save(job.id)
            }}
            className={cn("hover:border-brand hover:text-brand", press)}
          >
            <Bookmark aria-hidden />
            Save
            <span className="sr-only"> {job.title} to To apply</span>
          </Button>
        )}
        <Button
          variant="ghost"
          size="sm"
          onClick={(e) => {
            keepFocusAfter(e.currentTarget.closest("li"))
            skip(job.id)
          }}
          className={press}
        >
          <X aria-hidden />
          Skip
          <span className="sr-only"> {job.title}</span>
        </Button>
      </div>
    </li>
  )
}

/** The filled accent button. Always visible on a saved job, never behind a menu. */
export function MarkAppliedButton({ job, size = "sm", className }: { job: Job; size?: ButtonSize; className?: string }) {
  const { markApplied } = useLifecycle()
  return (
    <Button
      variant="brand"
      size={size}
      onClick={(e) => {
        keepFocusAfter(e.currentTarget.closest("li"))
        markApplied(job.id)
      }}
      className={cn(press, className)}
    >
      <Check aria-hidden />
      Mark as applied
      <span className="sr-only"> to {job.title}</span>
    </Button>
  )
}

/** Opens the posting in a new tab and remembers it, so the app can ask "Did you apply?" on return. */
export function PostingButton({ job, size = "sm", label = "Open posting", className }: { job: Job; size?: ButtonSize; label?: string; className?: string }) {
  const { markOpened } = useLifecycle()
  // Checked again here: a posting link only ever opens as a plain web page.
  const url = safeUrl(job.url)
  return (
    <Button
      variant="outline"
      size={size}
      className={cn(press, className)}
      disabled={!url}
      title={url ? undefined : "No posting link for this job"}
      onClick={() => {
        if (!url) return
        markOpened(job.id)
        window.open(url, "_blank", "noopener,noreferrer")
      }}
    >
      <ExternalLink aria-hidden />
      {label}
      <span className="sr-only"> for {job.title} (opens in a new tab)</span>
    </Button>
  )
}

/** "Saved yesterday". */
export function useSavedWhen() {
  const { relativeDay } = useLifecycle()
  return (j: Job) => {
    const d = dateOf(j.history, "saved")
    return d ? `Saved ${relativeDay(d)}` : "Saved"
  }
}

/** The highlight a saved job gets right after it moved here. */
export function justSavedLabel(r: Action | undefined): string | null {
  if (!r || r.to !== "saved") return null
  if (r.kind === "undo") return "Back here"
  return r.headline === "Moved back" ? "Moved back" : "Just saved"
}

/** A saved job, compact (home): title, company, when saved, and the two actions that matter. */
export function ToApplyRow({ job, from }: { job: Job; from: From }) {
  const { recent } = useLifecycle()
  const savedWhen = useSavedWhen()
  const just = justSavedLabel(recent[job.id])
  return (
    <li className={cn("flex animate-in flex-col gap-2.5 px-5 py-3.5 transition-colors fade-in slide-in-from-top-1 motion-reduce:animate-none md:px-6", just && "bg-brand/5")}>
      <div className="min-w-0">
        <h3 className="truncate leading-snug font-bold">
          <TitleLink job={job} from={from} />
        </h3>
        <p className="truncate text-sm text-muted-foreground">
          <span className="font-semibold text-foreground">{job.company}</span> · {savedWhen(job)}
        </p>
      </div>
      {(just || job.next) && (
        <div className="flex flex-wrap items-center gap-2">
          {just && <JustMoved label={just} />}
          {job.next && <span className="text-xs text-muted-foreground">{job.next}</span>}
        </div>
      )}
      <OpenedReminder job={job} />
      <div className="flex flex-wrap items-center gap-2">
        <MarkAppliedButton job={job} />
        <PostingButton job={job} />
      </div>
    </li>
  )
}
