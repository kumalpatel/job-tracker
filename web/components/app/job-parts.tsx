"use client"

/** The pieces a job is shown with in lists: meta line, title link, chips, rows and actions. */
import { AlertTriangle, Bookmark, Check, CircleSlash, EllipsisVertical, ExternalLink, History, MapPin, Undo2, X } from "lucide-react"
import Link from "next/link"
import { useRef } from "react"

import { Button } from "@/components/ui/button"
import { DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { safeUrl, salaryText } from "@/lib/format"
import { dateOf, isLockedRepost, placeOf, repostLabel, type From, type ListFilter } from "@/lib/lifecycle"
import { jobHref } from "@/lib/routes"
import type { ToApplyResume } from "@/lib/tailor-shared"
import type { Family, Job } from "@/lib/types"
import { cn } from "@/lib/utils"

import { OpenedReminder } from "./check-in"
import { useLifecycle, type Action } from "./lifecycle-provider"
import { keepFocusAfter } from "./page-parts"
import { ResumeButton, ResumeChip, useResumeStatus, WaitingWhy } from "./resume-status"
import { JustMoved, Score } from "./status"
import { aboveRowLink, chip, clickableRow, focusRing, press, stretchedLink } from "./styles"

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

/**
 * The job title as a link to its page, remembering which list (and filter) it came from.
 * `stretched` makes it cover its whole row (the row needs `clickableRow`), so the row is clickable.
 */
export function TitleLink({
  job,
  from,
  filter,
  stretched,
  className,
}: {
  job: Job
  from: From
  filter?: ListFilter | null
  stretched?: boolean
  className?: string
}) {
  return (
    <Link
      href={jobHref(job.id, from, filter)}
      title={job.title}
      data-job-link={job.id}
      className={cn(
        "rounded-md decoration-brand decoration-2 underline-offset-4 hover:underline",
        stretched && cn(stretchedLink, "group-hover/row:underline"),
        focusRing,
        className,
      )}
    >
      {job.title}
    </Link>
  )
}

export function RepostChip({ job }: { job: Pick<Job, "repostOf"> }) {
  if (!job.repostOf) return null
  return (
    <span className={cn(chip, "gap-1 bg-warning/10 text-warning")}>
      <History className="size-3.5" aria-hidden />
      {repostLabel(job.repostOf)}
    </span>
  )
}

/**
 * "Move to Boston, MA": on a Worth moving for job, where you'd move to. One wording for every case
 * (on-site, hybrid, tied to an office, remote only in another state). Stays on after it's saved.
 */
export function MoveChip({ job, className }: { job: Pick<Job, "moveFor">; className?: string }) {
  if (!job.moveFor) return null
  return (
    <span className={cn(chip, "max-w-full min-w-0 shrink gap-1 bg-muted text-foreground", className)} title={`Move to ${job.moveFor}`}>
      <MapPin className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
      <span className="truncate">Move to {job.moveFor}</span>
    </span>
  )
}

/** Why a job you added would have been hidden: "Your filters would hide this: title says 'senior'." */
export const wouldHide = (reason: string) => `Your filters would hide this: ${reason}.`

/** On a job you added whose posting is gone. It keeps its place and status. */
export function ClosedPostingChip({ job }: { job: Pick<Job, "added"> }) {
  if (!job.added?.closed) return null
  return (
    <span className={cn(chip, "gap-1 bg-muted text-foreground")}>
      <CircleSlash className="size-3.5 text-muted-foreground" aria-hidden />
      Posting closed
    </span>
  )
}

/** The first red flag in its actual words, with a count of the rest. */
export function FlagNote({ job, className }: { job: Pick<Job, "flags">; className?: string }) {
  const flags = job.flags.filter((f) => f !== "No salary listed")
  if (!flags.length) return null
  return (
    <span className={cn("inline-flex min-w-0 items-center gap-1 text-xs font-semibold text-warning", className)} title={flags.join(" · ")}>
      <AlertTriangle className="size-3.5 shrink-0" aria-hidden />
      <span className="truncate">
        {flags[0]}
        {flags.length > 1 && ` · +${flags.length - 1} more`}
      </span>
    </span>
  )
}

/** "Requires a master's degree": in every list that doesn't already show a job's flags (FlagNote puts it first). */
export function DegreeNote({ job, className }: { job: Pick<Job, "degree">; className?: string }) {
  return job.degree ? <FlagNote job={{ flags: [job.degree.label] }} className={className} /> : null
}

/** One untouched new job: score, title, company, age in plain words, Save / Skip. */
export function MatchRow({ job, from, family }: { job: Job; from: From; family?: Family | null }) {
  const { save, skip, ageNote, recent } = useLifecycle()
  const justBack = recent[job.id]?.kind === "undo"
  return (
    <li
      className={cn(
        "group/row flex animate-in flex-col gap-3 px-5 py-3.5 fade-in motion-reduce:animate-none sm:flex-row sm:items-center sm:gap-4 md:px-6",
        clickableRow,
        justBack && "bg-brand/5",
      )}
    >
      <div className="flex min-w-0 flex-1 items-center gap-4">
        <Score score={job.score} unscored={job.unscored} className="w-9 shrink-0 justify-end" />
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <h3 className="truncate leading-snug font-bold">
            <TitleLink job={job} from={from} filter={family} stretched />
          </h3>
          <Meta job={job} />
          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <span className="text-xs text-muted-foreground">{from === "added" ? ageNote(job).replace("Added by you", "Added") : ageNote(job)}</span>
            <ClosedPostingChip job={job} />
            <MoveChip job={job} />
            <RepostChip job={job} />
            {/* Above the row link, so its tooltip (every flag) still shows on hover. */}
            <FlagNote job={job} className={aboveRowLink} />
            <OpenedReminder job={job} className={aboveRowLink} />
            {justBack && <JustMoved label="Back here" />}
          </div>
          {job.added?.hidden && <p className="mt-1 text-xs text-muted-foreground">{wouldHide(job.added.hidden)}</p>}
        </div>
      </div>
      <div className="flex shrink-0 items-center gap-2 pl-13 sm:pl-0">
        {!isLockedRepost(job) && (
          <Button
            variant="outline"
            size="sm"
            onClick={(e) => {
              keepFocusAfter(e.currentTarget.closest("li"))
              save(job.id)
            }}
            className={cn("hover:border-brand hover:text-brand", aboveRowLink, press)}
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
          className={cn(aboveRowLink, press)}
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
export function ToApplyRow({ job, from, resume, known = false }: { job: Job; from: From; resume?: ToApplyResume; /** The resumes have loaded (else no chip guesses). */ known?: boolean }) {
  const { recent } = useLifecycle()
  const status = useResumeStatus(job.id, resume)
  const showChip = known || status === "tailoring"
  const savedWhen = useSavedWhen()
  const just = justSavedLabel(recent[job.id])
  return (
    <li
      className={cn(
        "group/row flex animate-in flex-col gap-2.5 px-5 py-3.5 fade-in slide-in-from-top-1 motion-reduce:animate-none md:px-6",
        clickableRow,
        just && "bg-brand/5",
      )}
    >
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <h3 className="truncate leading-snug font-bold">
            <TitleLink job={job} from={from} stretched />
          </h3>
          <p className="truncate text-sm text-muted-foreground">
            <span className="font-semibold text-foreground">{job.company}</span> · {savedWhen(job)}
          </p>
        </div>
        <MoveBackMenu job={job} notInterested className="-mt-1 -mr-2" />
      </div>
      {(just || job.next || showChip || job.added?.closed) && (
        <div className="flex flex-wrap items-center gap-2">
          {just && <JustMoved label={just} />}
          {job.next && <span className="text-xs text-muted-foreground">{job.next}</span>}
          <ClosedPostingChip job={job} />
          {showChip && <ResumeChip status={status} />}
          <WaitingWhy status={status} />
        </div>
      )}
      <DegreeNote job={job} />
      <OpenedReminder job={job} className={aboveRowLink} />
      <div className="flex flex-wrap items-center gap-2">
        <MarkAppliedButton job={job} className={aboveRowLink} />
        <PostingButton job={job} className={aboveRowLink} />
        <ResumeButton jobTitle={job.title} resume={resume} size="sm" className={aboveRowLink} />
      </div>
    </li>
  )
}

/**
 * The ⋯ menu on a saved or skipped row: "Move back to New matches" (or Worth moving for, for a job
 * that needs a move), plus "Not interested · skip it"
 * on a saved job. Focus moves to the next row after the job leaves the list.
 */
export function MoveBackMenu({ job, notInterested, className }: { job: Job; notInterested?: boolean; className?: string }) {
  const { moveTo, skip } = useLifecycle()
  // The menu itself is portalled, so the row is found from the trigger.
  const trigger = useRef<HTMLButtonElement>(null)
  const row = () => trigger.current?.closest("li")
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        ref={trigger}
        render={<Button variant="ghost" size="icon" className={cn("shrink-0", aboveRowLink, press, className)} aria-label={`More for ${job.title}`} />}
      >
        <EllipsisVertical aria-hidden />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-auto min-w-56">
        <DropdownMenuGroup>
          <DropdownMenuItem onClick={() => (keepFocusAfter(row()), moveTo(job.id, "new"))}>
            <Undo2 aria-hidden />
            Move back to {placeOf("new", !!job.moveFor, !!job.added)}
          </DropdownMenuItem>
          {notInterested && (
            <DropdownMenuItem onClick={() => (keepFocusAfter(row()), skip(job.id))}>
              <X aria-hidden />
              Not interested · skip it
            </DropdownMenuItem>
          )}
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
