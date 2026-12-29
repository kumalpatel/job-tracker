"use client"

/**
 * Applications: a clickable split by stage (each sized by its count), then the timeline grouped by
 * stage (furthest along first; a stage with nothing in it is left out unless the page is filtered to it),
 * with Closed collapsed at the bottom. ?stage=interviewing shows one stage (and a job
 * opened from there steps through that stage only); ?stage=closed opens Closed.
 * ?view=companies and ?view=people show the same applications by company, and everyone you've contacted.
 */
import { ChartNoAxesGantt, ChevronDown } from "lucide-react"
import { useRouter, useSearchParams } from "next/navigation"
import { Suspense, useId, useState } from "react"

import { useLifecycle } from "@/components/app/lifecycle-provider"
import { Empty, PageHeader } from "@/components/app/page-parts"
import { CompaniesView, PeopleView, ViewSwitch } from "@/components/app/overview-parts"
import { useReturnSpot } from "@/components/app/settings-spot"
import { focusRing, press, shell, STATUS_STYLE } from "@/components/app/styles"
import { TimelineFrame, TimelineRow } from "@/components/app/timeline"
import { APPLICATION_STAGES, isStage, STATUS_LABEL, type ApplicationStage } from "@/lib/lifecycle"
import type { Overview } from "@/lib/overview-shared"
import { applicationsHref, readView } from "@/lib/routes"
import { cn } from "@/lib/utils"

/** The timeline's groups, furthest along first (the stage split above reads left to right, Applied first). */
const GROUPS: ApplicationStage[] = ["offer", "interviewing", "applied"]

export function Applications({ overview }: { overview: Promise<Overview> }) {
  useReturnSpot()
  const params = useSearchParams()
  const view = readView(params)
  const { lists, counts } = useLifecycle()
  return (
    <main className={cn(shell, "flex flex-1 flex-col gap-8 pt-6 pb-16 md:pt-10")}>
      <PageHeader title="Applications" aside={<ViewSwitch view={view} />}>
        {lists.applications.length} sent, and where each one stands.{counts.closed > 0 && ` ${counts.closed} closed.`}
      </PageHeader>
      {view === "timeline" ? (
        <TimelineView />
      ) : (
        <div className="-mt-4">
          <Suspense>{view === "companies" ? <CompaniesView overview={overview} /> : <PeopleView overview={overview} />}</Suspense>
        </div>
      )}
    </main>
  )
}

function TimelineView() {
  const params = useSearchParams()
  const router = useRouter()
  const { lists, counts } = useLifecycle()
  const raw = params.get("stage")
  const only = isStage(raw) ? raw : null
  const [closedOpen, setClosedOpen] = useState<boolean | null>(null)
  const showClosed = closedOpen ?? raw === "closed"
  const closedId = useId()
  const total = lists.applications.length
  // Unfiltered, only stages with something in them; filtered to one, that stage even when it's empty
  // ("None right now."), so a clicked tile never opens a blank page.
  const groups = (only ? [only] : GROUPS)
    .map((stage) => ({ stage, rows: lists.applications.filter((j) => j.status === stage) }))
    .filter((g) => only !== null || g.rows.length > 0)
  // Closed applications count: with only those, Closed shows below and there's no empty state.
  const nothingYet = groups.length === 0 && lists.closed.length === 0
  const setOnly = (s: ApplicationStage | null) => router.replace(applicationsHref(s ?? undefined), { scroll: false })

  return (
    <>
      <section aria-labelledby="split" className="-mt-4 flex flex-col gap-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 id="split" className="text-xl font-black tracking-tight md:text-2xl">
            Where they stand
          </h2>
          {only ? (
            <p className="text-sm text-muted-foreground" aria-live="polite">
              Showing {STATUS_LABEL[only]} only
              {total > 0 && (
                <>
                  {" · "}
                  <button type="button" onClick={() => setOnly(null)} className={cn("rounded font-semibold text-foreground underline underline-offset-2", focusRing)}>
                    Show all {total}
                  </button>
                </>
              )}
            </p>
          ) : (
            <p className="text-sm text-muted-foreground">Pick a stage to see only those</p>
          )}
        </div>
        <div role="group" aria-label="Filter by stage" className="flex gap-1.5">
          {APPLICATION_STAGES.map((s) => {
            const n = counts[s]
            const st = STATUS_STYLE[s]
            const on = only === s
            return (
              <button
                key={s}
                type="button"
                aria-pressed={on}
                onClick={() => setOnly(on ? null : s)}
                style={{ flexGrow: Math.max(n, 1) }}
                className={cn(
                  "flex min-w-26 basis-0 flex-col items-start justify-center gap-0.5 rounded-2xl px-3 py-3 text-left transition-all hover:brightness-95 sm:min-w-32 sm:px-4 dark:hover:brightness-110",
                  focusRing,
                  press,
                  st.soft,
                  on && cn("ring-2 ring-current", st.text),
                  only && !on && "opacity-50",
                )}
              >
                <span className={cn("text-3xl leading-none font-black tracking-tighter tabular-nums", st.text)}>{n}</span>
                <span className="text-xs font-bold sm:text-sm">{STATUS_LABEL[s]}</span>
              </button>
            )
          })}
        </div>
      </section>

      <section aria-labelledby="timeline" className="flex flex-col overflow-hidden rounded-3xl border bg-card">
        <header className="px-5 pt-5 md:px-6">
          <h2 id="timeline" className="text-xl font-black tracking-tight md:text-2xl">
            Timeline
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">One bar per application over the last 6 weeks, from the day you applied to today. Click one to open it.</p>
        </header>
        {nothingYet ? (
          // No applications at all: the empty state alone, without a date axis over nothing.
          <div className="mt-5 border-t">
            <Empty icon={ChartNoAxesGantt} title="No applications yet">
              When you mark a job as applied, it shows up here with its own bar.
            </Empty>
          </div>
        ) : (
          <TimelineFrame>
            {groups.map(({ stage: s, rows }) => {
              return (
                <div key={s} className="border-t">
                  <h3 className="flex items-center gap-2 bg-muted/40 px-5 py-2 text-sm font-bold md:px-6">
                    <span className={cn("size-2 rounded-full", STATUS_STYLE[s].fill)} aria-hidden />
                    {STATUS_LABEL[s]}
                    <span className="font-semibold text-muted-foreground tabular-nums">{rows.length}</span>
                  </h3>
                  {rows.length === 0 ? (
                    <p className="border-t px-5 py-4 text-sm text-muted-foreground md:px-6">None right now.</p>
                  ) : (
                    <ul className="flex flex-col divide-y border-t">
                      {rows.map((j) => (
                        <TimelineRow key={j.id} job={j} from="applications" filter={only} />
                      ))}
                    </ul>
                  )}
                </div>
              )
            })}
            {!only && lists.closed.length > 0 && (
              <div className="border-t">
                <button
                  type="button"
                  aria-expanded={showClosed}
                  aria-controls={closedId}
                  onClick={() => setClosedOpen(!showClosed)}
                  className={cn("flex w-full items-center gap-2 bg-muted/40 px-5 py-2 text-left text-sm font-bold md:px-6", focusRing, "focus-visible:ring-inset")}
                >
                  <span className={cn("size-2 rounded-full", STATUS_STYLE.closed.fill)} aria-hidden />
                  Closed
                  <span className="font-semibold text-muted-foreground tabular-nums">{lists.closed.length}</span>
                  <span className="hidden font-normal text-muted-foreground sm:inline">· rejected, withdrawn or posting gone</span>
                  <ChevronDown className={cn("ml-auto size-4 transition-transform motion-reduce:transition-none", showClosed && "rotate-180")} aria-hidden />
                </button>
                {showClosed && (
                  <ul id={closedId} className="flex flex-col divide-y border-t">
                    {lists.closed.map((j) => (
                      <TimelineRow key={j.id} job={j} from="closed" />
                    ))}
                  </ul>
                )}
              </div>
            )}
          </TimelineFrame>
        )}
      </section>
    </>
  )
}
