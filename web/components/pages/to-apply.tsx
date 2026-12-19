"use client"

/** Saved jobs as cards: why it matched, when saved, next step, Mark as applied + Open posting. */
import { Bookmark, EllipsisVertical, Undo2, X } from "lucide-react"
import { useRef } from "react"

import { OpenedReminder } from "@/components/app/check-in"
import { justSavedLabel, MarkAppliedButton, PostingButton, TitleLink, useSavedWhen } from "@/components/app/job-parts"
import { useLifecycle } from "@/components/app/lifecycle-provider"
import { Empty, keepFocusAfter, MoreLink, PageHeader } from "@/components/app/page-parts"
import { JustMoved, Score } from "@/components/app/status"
import { press, shell } from "@/components/app/styles"
import { Button } from "@/components/ui/button"
import { DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { salaryText } from "@/lib/format"
import { ROUTES } from "@/lib/routes"
import type { Job } from "@/lib/types"
import { cn } from "@/lib/utils"

export function ToApply() {
  const { lists, counts } = useLifecycle()
  return (
    <main className={cn(shell, "flex-1 pt-6 pb-16 md:pt-10")}>
      <PageHeader title="To apply">
        {counts.saved
          ? `${counts.saved} ${counts.saved === 1 ? "job" : "jobs"} you saved and haven't sent yet, newest first. Apply on the company's site, then mark it here.`
          : "Jobs you save land here until you apply."}
      </PageHeader>

      {lists.toApply.length ? (
        <ul className="grid gap-4 md:grid-cols-2 md:gap-6 2xl:grid-cols-3">
          {lists.toApply.map((j) => (
            <Card key={j.id} job={j} />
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

function Card({ job }: { job: Job }) {
  const { recent, skip, moveTo } = useLifecycle()
  const savedWhen = useSavedWhen()
  const just = justSavedLabel(recent[job.id])
  const ref = useRef<HTMLLIElement>(null)
  return (
    <li
      ref={ref}
      className={cn(
        "flex min-w-0 animate-in flex-col gap-4 rounded-3xl border bg-card p-5 fade-in slide-in-from-top-1 motion-reduce:animate-none md:p-6",
        just && "border-brand/40",
      )}
    >
      <div className="flex items-start gap-4">
        <div className="min-w-0 flex-1">
          <h2 className="line-clamp-2 text-lg leading-snug font-bold">
            <TitleLink job={job} from="to-apply" />
          </h2>
          <p className="truncate text-sm text-muted-foreground" title={job.company}>
            <span className="font-semibold text-foreground">{job.company}</span> · {job.location}
          </p>
          <p className="text-sm text-muted-foreground">{salaryText(job.salary)}</p>
        </div>
        <Score score={job.score} />
        <DropdownMenu>
          <DropdownMenuTrigger render={<Button variant="ghost" size="icon-sm" className={cn("-mt-1 -mr-2", press)} aria-label={`More for ${job.title}`} />}>
            <EllipsisVertical aria-hidden />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-56">
            <DropdownMenuGroup>
              <DropdownMenuItem onClick={() => (keepFocusAfter(ref.current), moveTo(job.id, "new"))}>
                <Undo2 aria-hidden />
                Move back to New matches
              </DropdownMenuItem>
              <DropdownMenuItem onClick={() => (keepFocusAfter(ref.current), skip(job.id))}>
                <X aria-hidden />
                Not interested · skip it
              </DropdownMenuItem>
            </DropdownMenuGroup>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      <p className="text-sm">
        <span className="text-muted-foreground">Why it matched: </span>
        {job.reasons[0]}
      </p>

      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        {just && <JustMoved label={just} />}
        <span>{savedWhen(job)}</span>
        {job.next && <span>· {job.next}</span>}
      </div>
      <OpenedReminder job={job} />

      <div className="mt-auto flex flex-wrap items-center gap-2 border-t pt-4">
        <MarkAppliedButton job={job} size="default" />
        <PostingButton job={job} size="default" />
      </div>
    </li>
  )
}
