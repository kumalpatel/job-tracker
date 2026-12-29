"use client"

/**
 * Saved jobs as cards: why it matched, when saved, next step, its tailored resume's status, Mark as
 * applied + Open posting (+ Resume once it's tailored).
 */
import { Bookmark } from "lucide-react"

import { AddJob } from "@/components/app/add-job"
import { OpenedReminder } from "@/components/app/check-in"
import { ResumeButton, ResumeChip, useResumeStatus, WaitingWhy } from "@/components/app/resume-status"
import { ClosedPostingChip, DegreeNote, justSavedLabel, MarkAppliedButton, MoveBackMenu, MoveChip, PostingButton, TitleLink, useSavedWhen } from "@/components/app/job-parts"
import { useLifecycle } from "@/components/app/lifecycle-provider"
import { Empty, MoreLink, PageHeader } from "@/components/app/page-parts"
import { useReturnSpot } from "@/components/app/settings-spot"
import { JustMoved, Score } from "@/components/app/status"
import { aboveRowLink, clickableCard, shell } from "@/components/app/styles"
import { salaryText } from "@/lib/format"
import type { ToApplyResume } from "@/lib/tailor-shared"
import { ROUTES } from "@/lib/routes"
import type { Job } from "@/lib/types"
import { cn } from "@/lib/utils"

export function ToApply({ resumes }: { /** Each job's tailored resume, by job id (read per request); undefined while it loads, so no chip guesses. */ resumes?: Record<string, ToApplyResume> }) {
  useReturnSpot(!!resumes)
  const { lists, counts } = useLifecycle()
  return (
    <main className={cn(shell, "flex-1 pt-6 pb-16 md:pt-10")}>
      <PageHeader title="To apply" aside={<AddJob />}>
        {counts.saved
          ? `${counts.saved} ${counts.saved === 1 ? "job" : "jobs"} you saved and haven't sent yet, newest first. Apply on the company's site, then mark it here.`
          : "Jobs you save land here until you apply."}
      </PageHeader>

      {lists.toApply.length ? (
        <ul className="grid gap-4 md:grid-cols-2 md:gap-6 2xl:grid-cols-3">
          {lists.toApply.map((j) => (
            <Card key={j.id} job={j} resume={resumes?.[j.id]} known={!!resumes} />
          ))}
        </ul>
      ) : (
        <div className="rounded-3xl border bg-card">
          <Empty icon={Bookmark} title="Nothing to apply to">
            <p>Save a job from New matches and it moves here, with a Mark as applied button.</p>
            <MoreLink label="Go to New matches" href={ROUTES.newMatches} className="mt-3" />
          </Empty>
        </div>
      )}
    </main>
  )
}

function Card({ job, resume, known }: { job: Job; resume?: ToApplyResume; known: boolean }) {
  const { recent } = useLifecycle()
  const status = useResumeStatus(job.id, resume)
  const savedWhen = useSavedWhen()
  const just = justSavedLabel(recent[job.id])
  return (
    <li
      className={cn(
        "group/row flex min-w-0 animate-in flex-col gap-4 rounded-3xl border bg-card p-5 fade-in slide-in-from-top-1 motion-reduce:animate-none md:p-6",
        clickableCard,
        just && "border-brand/40",
      )}
    >
      <div className="flex items-start gap-4">
        <div className="min-w-0 flex-1">
          <h2 className="line-clamp-2 text-lg leading-snug font-bold">
            <TitleLink job={job} from="to-apply" stretched />
          </h2>
          <p className="truncate text-sm text-muted-foreground" title={job.company}>
            <span className="font-semibold text-foreground">{job.company}</span> · {job.location}
          </p>
          <p className="text-sm text-muted-foreground">{salaryText(job.salary)}</p>
        </div>
        <Score score={job.score} unscored={job.unscored} className="self-center" />
        <MoveBackMenu job={job} notInterested className="-mr-2 self-center" />
      </div>

      {job.reasons.length > 0 && (
        <p className="text-sm">
          <span className="text-muted-foreground">Why it matched: </span>
          {job.reasons[0]}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        {just && <JustMoved label={just} />}
        <span>{savedWhen(job)}</span>
        {job.next && <span>· {job.next}</span>}
        <ClosedPostingChip job={job} />
        <MoveChip job={job} />
        {(known || status === "tailoring") && <ResumeChip status={status} />}
        <WaitingWhy status={status} />
      </div>
      <DegreeNote job={job} />
      <OpenedReminder job={job} className={aboveRowLink} />

      <div className="mt-auto flex flex-wrap items-center gap-2 border-t pt-4">
        <MarkAppliedButton job={job} size="default" className={aboveRowLink} />
        <PostingButton job={job} size="default" className={aboveRowLink} />
        <ResumeButton jobTitle={job.title} resume={resume} className={aboveRowLink} />
      </div>
    </li>
  )
}
