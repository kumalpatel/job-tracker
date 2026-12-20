"use client"

/**
 * "Did you apply?" check-in, plus the small "Opened, not marked applied" reminder. The check-in is
 * a non-modal card, not a dialog, so it never blocks the page.
 */
import { MousePointerClick } from "lucide-react"
import { useEffect, useId, useRef } from "react"

import { Button } from "@/components/ui/button"
import { formatDate } from "@/lib/format"
import type { Job } from "@/lib/types"
import { cn } from "@/lib/utils"

import { useLifecycle } from "./lifecycle-provider"
import { chip, focusRing, press } from "./styles"

/** The question card for whichever job the store wants to ask about. Renders nothing otherwise. */
export function CheckInPrompt({ className }: { className?: string }) {
  const { checkIn, checkInFocus, answerCheckIn, dismissCheckIn, opened, relativeDay } = useLifecycle()
  const yesRef = useRef<HTMLButtonElement>(null)

  // Bring keyboard users to the question when they come back from the posting, but not when it's
  // restored on page load (a first Enter would answer it). Keyed on the id, not the object: the
  // store rebuilds jobs on every update, and refocusing each time would let a stray Enter answer.
  const checkInId = checkIn?.id
  useEffect(() => {
    if (checkInId && checkInFocus) yesRef.current?.focus({ preventScroll: true })
  }, [checkInId, checkInFocus])

  if (!checkIn) return null
  const when = opened(checkIn.id)?.date
  return (
    <CheckInCard
      job={checkIn}
      when={when ? relativeDay(when) : "earlier"}
      yesRef={yesRef}
      onYes={() => answerCheckIn(checkIn.id, true)}
      onNotYet={() => answerCheckIn(checkIn.id, false)}
      onLater={dismissCheckIn}
      className={className}
    />
  )
}

/** The card itself, without the store (also shown on /styleguide). */
export function CheckInCard({
  job,
  when,
  yesRef,
  onYes,
  onNotYet,
  onLater,
  className,
}: {
  job: Pick<Job, "title" | "company">
  when: string
  yesRef?: React.Ref<HTMLButtonElement>
  onYes?: () => void
  onNotYet?: () => void
  onLater?: () => void
  className?: string
}) {
  const headingId = useId()
  return (
    <section
      data-no-shortcuts
      aria-labelledby={headingId}
      className={cn(
        "flex animate-in flex-col gap-3 rounded-2xl border border-brand/40 bg-raised p-4 text-raised-foreground shadow-lg fade-in slide-in-from-top-2 motion-reduce:animate-none sm:flex-row sm:items-center",
        className,
      )}
    >
      <div className="min-w-0 flex-1">
        <h2 id={headingId} className="font-bold">
          Did you apply to {job.title} at {job.company}?
        </h2>
        <p className="text-sm text-muted-foreground">You opened the posting {when}. Yes moves it to Applications, dated today.</p>
      </div>
      <div className="flex shrink-0 flex-wrap items-center gap-2">
        <Button ref={yesRef} variant="brand" className={press} onClick={onYes}>
          Yes, applied
        </Button>
        <Button variant="outline" className={press} onClick={onNotYet}>
          Not yet
        </Button>
        <Button variant="ghost" className={press} onClick={onLater}>
          Ask later
        </Button>
      </div>
    </section>
  )
}

/** Inline reminder for a job you opened but never marked applied. Click to answer. */
export function OpenedReminder({ job, className }: { job: Pick<Job, "id">; className?: string }) {
  const { opened, requestCheckIn } = useLifecycle()
  const o = opened(job.id)
  if (!o) return null
  return <OpenedChip date={o.date} onClick={() => requestCheckIn(job.id)} className={className} />
}

export function OpenedChip({ date, onClick, className }: { date: string; onClick?: () => void; className?: string }) {
  return (
    <button
      type="button"
      onClick={(e) => {
        e.stopPropagation()
        onClick?.()
      }}
      className={cn(chip, "bg-warning/10 text-warning transition-colors hover:bg-warning/12", focusRing, className)}
    >
      <MousePointerClick className="size-3.5" aria-hidden />
      Opened {formatDate(date)}, not marked applied
    </button>
  )
}
