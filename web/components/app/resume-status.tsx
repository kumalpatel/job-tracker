"use client"

/**
 * A To apply job's tailored resume, on its To apply card and Home's To apply rows (DESIGN.md, To
 * apply: Resume status): a chip saying where it is (Ready, Needs answers, Tailoring…, Waiting,
 * Couldn't tailor, No resume yet) and, once there's a PDF, a button that opens it, so you can apply
 * from there. "Tailoring…" is the job the tailor run is on now; the rest come from the server
 * (lib/tailor.ts readToApplyResumes).
 */
import { AlertTriangle, Check, CircleDashed, Clock, FileText, LoaderCircle, MessageCircleQuestion } from "lucide-react"

import { buttonVariants } from "@/components/ui/button"
import { pauseShort, type ResumeStatus, type ToApplyResume } from "@/lib/tailor-shared"
import { cn } from "@/lib/utils"

import { chip, press } from "./styles"
import { useTailor } from "./tailor-provider"

type Shown = ResumeStatus | "tailoring"

const LOOK: Record<Shown, { label: string; icon: React.ElementType; className: string; spin?: boolean }> = {
  ready: { label: "Ready", icon: Check, className: "bg-success/10 text-success" },
  needs_answers: { label: "Needs answers", icon: MessageCircleQuestion, className: "bg-warning/10 text-warning" },
  tailoring: { label: "Tailoring…", icon: LoaderCircle, className: "bg-muted text-foreground", spin: true },
  waiting: { label: "Waiting", icon: Clock, className: "bg-muted text-muted-foreground" },
  failed: { label: "Couldn't tailor", icon: AlertTriangle, className: "bg-warning/10 text-warning" },
  none: { label: "No resume yet", icon: CircleDashed, className: "bg-muted text-muted-foreground" },
}

/** What the chip says for this job: the run going now wins, then what the server read. */
export function useResumeStatus(jobId: string, resume: ToApplyResume | undefined): Shown {
  const { state } = useTailor()
  if (state?.running && state.jobId === jobId) return "tailoring"
  return resume?.status ?? "none"
}

export function ResumeChip({ status, className }: { status: Shown; className?: string }) {
  const look = LOOK[status]
  return (
    <span className={cn(chip, "gap-1", look.className, className)}>
      <look.icon className={cn("size-3.5", look.spin && "animate-spin motion-reduce:animate-none")} aria-hidden />
      <span className="sr-only">Resume: </span>
      {look.label}
    </span>
  )
}

/** Why a waiting job waits, after its chip, while Claude's usage limit is reached. */
export function WaitingWhy({ status }: { status: Shown }) {
  const { state } = useTailor()
  // A queue run started by hand is about to take it, pause or not.
  if (status !== "waiting" || !state?.pause || (state.running && state.batch)) return null
  return <span className="text-xs text-muted-foreground">{pauseShort(state.pause)}</span>
}

/** "Resume": opens the tailored PDF in a new tab. Nothing when there's no PDF yet. */
export function ResumeButton({ jobTitle, resume, size = "default", className }: { jobTitle: string; resume: ToApplyResume | undefined; size?: "default" | "sm"; className?: string }) {
  if (!resume?.pdfId) return null
  return (
    <a href={`/api/tailor/pdf/${resume.pdfId}`} target="_blank" rel="noopener" className={cn(buttonVariants({ variant: "outline", size }), press, className)}>
      <FileText aria-hidden />
      Resume
      <span className="sr-only"> for {jobTitle} (opens in a new tab)</span>
    </a>
  )
}
