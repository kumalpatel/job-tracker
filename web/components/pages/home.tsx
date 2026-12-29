"use client"

/**
 * The calm home. Four blocks, each a doorway to its own page: the lifecycle in numbers, best new
 * matches, to apply, and where applications stand. While saved jobs are being tailored, or when that
 * needs you, a Tailored resumes block sits under the numbers. The email watcher adds an interview flag above the numbers
 * and a From your email block under them, each only while it has something in it. Networking adds
 * Follow-ups due after From your email, on days a nudge, check-in or thank-you is due.
 */
import { Bookmark, ChartNoAxesGantt, ChevronRight, Sparkles } from "lucide-react"
import Link from "next/link"

import { FromYourEmail, InterviewFlag } from "@/components/app/email-parts"
import { MatchRow, ToApplyRow } from "@/components/app/job-parts"
import { FollowupsDue } from "@/components/app/outreach-parts"
import { useLifecycle } from "@/components/app/lifecycle-provider"
import { useNextCheck, useRun } from "@/components/app/run-provider"
import { Block, Empty, PageHeader } from "@/components/app/page-parts"
import { useReturnSpot } from "@/components/app/settings-spot"
import { TailoredBatch } from "@/components/app/tailored-batch"
import { focusRing, shell, STATUS_STYLE, typeScale } from "@/components/app/styles"
import { Timeline } from "@/components/app/timeline"
import { formatLongDate } from "@/lib/format"
import { freshPhrase } from "@/lib/lifecycle"
import { applicationsHref, ROUTES } from "@/lib/routes"
import type { EmailItem } from "@/lib/email-shared"
import type { Followup } from "@/lib/outreach-shared"
import type { BatchSummary, ToApplyResume } from "@/lib/tailor-shared"
import { cn } from "@/lib/utils"

const TOP_MATCHES = 5
const TOP_TO_APPLY = 3
const TOP_APPLICATIONS = 6

export function Home({
  batch = null,
  emails = [],
  followups = [],
  resumes,
}: {
  batch?: BatchSummary | null
  emails?: EmailItem[]
  followups?: Followup[]
  /** Each To apply job's resume, by job id; undefined while it loads. */
  resumes?: Record<string, ToApplyResume>
}) {
  useReturnSpot(!!resumes)
  const L = useLifecycle()
  const { lists, counts } = L
  const nextCheck = useNextCheck()
  const { schedule } = useRun()
  const nextInterview = lists.applications.find((j) => j.status === "interviewing" && j.next)?.next
  const active = lists.applications

  return (
    <main className={cn(shell, "flex flex-1 flex-col gap-6 pt-6 pb-16 md:gap-8 md:pt-10")}>
      <PageHeader title="Today" className="pb-0 md:pb-0" eyebrow={formatLongDate(L.today)}>
        {counts.newMatches} new {counts.newMatches === 1 ? "match" : "matches"} to decide on, {counts.saved} to apply to
        {nextInterview ? (
          <>
            , and next up: <span className="font-semibold text-foreground">{nextInterview}</span>.
          </>
        ) : (
          "."
        )}
      </PageHeader>

      <InterviewFlag items={emails} />

      <Numbers />

      <FromYourEmail items={emails} />

      <FollowupsDue items={followups} />

      <TailoredBatch latest={batch} today={L.today} dailyOn={schedule.on} />

      <div className="grid gap-6 md:gap-8 lg:grid-cols-12">
        <Block
          id="best"
          title="Best new matches"
          note={`Top ${Math.min(TOP_MATCHES, counts.newMatches)} of ${counts.newMatches}, ${freshPhrase(L.aging)}`}
          more={counts.newMatches > 0 ? { label: `Show all ${counts.newMatches}`, href: ROUTES.newMatches } : undefined}
          className="lg:col-span-7"
        >
          {lists.newMatches.length ? (
            <ol className="flex flex-col divide-y border-t">
              {lists.newMatches.slice(0, TOP_MATCHES).map((j) => (
                <MatchRow key={j.id} job={j} from="new" />
              ))}
            </ol>
          ) : (
            <Empty icon={Sparkles} title="You're caught up">
              Every new match has been saved or skipped. {nextCheck}
            </Empty>
          )}
        </Block>

        <Block
          id="to-apply"
          title="To apply"
          note={counts.saved ? "Saved, not sent yet · newest first" : "Saved, not sent yet"}
          more={counts.saved > TOP_TO_APPLY ? { label: `All ${counts.saved}`, href: ROUTES.toApply } : undefined}
          className="lg:col-span-5"
        >
          {lists.toApply.length ? (
            <ul className="flex flex-col divide-y border-t">
              {lists.toApply.slice(0, TOP_TO_APPLY).map((j) => (
                <ToApplyRow key={j.id} job={j} from="to-apply" resume={resumes?.[j.id]} known={!!resumes} />
              ))}
            </ul>
          ) : (
            <Empty icon={Bookmark} title="Nothing to apply to yet">
              Save a job from Best new matches and it lands here, with a Mark as applied button.
            </Empty>
          )}
        </Block>
      </div>

      <Block
        id="stand"
        title="Where your applications stand"
        note={counts.applications > 0 ? `Your ${Math.min(TOP_APPLICATIONS, active.length)} furthest along, over the last 6 weeks` : undefined}
        more={counts.applications > 0 ? { label: `See all ${counts.applications}`, href: ROUTES.applications } : undefined}
      >
        {active.length ? (
          <div className="border-t">
            <Timeline jobs={active.slice(0, TOP_APPLICATIONS)} from="applications" />
          </div>
        ) : (
          <Empty icon={ChartNoAxesGantt} title="No applications yet">
            When you mark a job as applied, it shows up here with its own bar.
          </Empty>
        )}
      </Block>
    </main>
  )
}

/** The lifecycle as five numbers, left to right. Each one opens its page. */
function Numbers() {
  const { counts, lists, aging } = useLifecycle()
  const offerNext = lists.applications.find((j) => j.status === "offer" && j.next)?.next
  const interviewNext = lists.applications.find((j) => j.status === "interviewing" && j.next)?.next
  const fresh = freshPhrase(aging)
  const tiles = [
    { key: "new", label: "New matches", n: counts.newMatches, note: fresh[0].toUpperCase() + fresh.slice(1), href: ROUTES.newMatches, dot: STATUS_STYLE.new.fill },
    { key: "saved", label: "To apply", n: counts.saved, note: "Saved, not sent yet", href: ROUTES.toApply, dot: STATUS_STYLE.saved.fill },
    { key: "applied", label: "Applied", n: counts.applied, note: "Waiting to hear back", href: applicationsHref("applied"), dot: STATUS_STYLE.applied.fill },
    {
      key: "interviewing",
      label: "Interviewing",
      n: counts.interviewing,
      note: interviewNext ?? "Interviews booked or done",
      href: applicationsHref("interviewing"),
      dot: STATUS_STYLE.interviewing.fill,
    },
    { key: "offer", label: "Offer", n: counts.offer, note: offerNext ?? "Offers to answer", href: applicationsHref("offer"), dot: STATUS_STYLE.offer.fill },
  ]
  return (
    <nav aria-label="Your job search, step by step">
      <ol className="grid grid-cols-2 gap-px overflow-hidden rounded-3xl border bg-border sm:grid-cols-3 lg:grid-cols-5">
        {tiles.map((t, i) => (
          <li key={t.key} className={cn("relative bg-card", i === 0 && "col-span-2 sm:col-span-1", i === 4 && "sm:col-span-2 lg:col-span-1")}>
            <Link
              href={t.href}
              className={cn("group flex h-full flex-col gap-1 px-5 py-4 transition-colors hover:bg-muted/50 lg:px-6 lg:py-5", focusRing, "focus-visible:ring-inset")}
            >
              <span className="flex items-center gap-2 text-sm font-bold">
                <span className={cn("size-2 rounded-full", t.dot)} aria-hidden />
                {t.label}
              </span>
              <span className={typeScale.bigNumber}>{t.n}</span>
              <span className="truncate text-xs text-muted-foreground" title={t.note}>
                {t.note}
              </span>
            </Link>
            {i < tiles.length - 1 && (
              <ChevronRight
                className="pointer-events-none absolute top-1/2 -right-3 z-10 hidden size-6 -translate-y-1/2 rounded-full border bg-card p-1 text-muted-foreground lg:block"
                aria-hidden
              />
            )}
          </li>
        ))}
      </ol>
    </nav>
  )
}
