"use client"

/**
 * New matches: 10 at a time, with a Role filter (one of the 11 role families) kept in the URL
 * (?family=ai_ml), so a job page opened from here steps through the same filtered list and Back
 * returns to it. Side column: Older, Below your cutoff and Skipped (collapsed, narrowed by the same
 * filter), plus a line about hidden jobs.
 */
import { ChevronDown, EyeOff, Search, Sparkles, Undo2 } from "lucide-react"
import Link from "next/link"
import { usePathname, useRouter, useSearchParams } from "next/navigation"
import { useEffect, useId, useState, useSyncExternalStore } from "react"

import { MatchRow, Meta, TitleLink } from "@/components/app/job-parts"
import { useLifecycle } from "@/components/app/lifecycle-provider"
import { Block, Empty, keepFocusAfter, PageHeader } from "@/components/app/page-parts"
import { useSearch } from "@/components/app/search"
import { focusRing, press, shell, typeScale } from "@/components/app/styles"
import { Button, buttonVariants } from "@/components/ui/button"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { plural } from "@/lib/format"
import { FAMILIES, FAMILY_LABEL, freshPhrase, isFamily, isLockedRepost, type From } from "@/lib/lifecycle"
import { ROUTES } from "@/lib/routes"
import type { Family, Job } from "@/lib/types"
import { cn } from "@/lib/utils"

const PAGE = 10

export function NewMatches() {
  const L = useLifecycle()
  const { lists, aging, cutoff, lastRun } = L
  const params = useSearchParams()
  const router = useRouter()
  const pathname = usePathname()
  const raw = params.get("family")
  const family: Family | null = isFamily(raw) ? raw : null
  const [shown, setShown] = useState({ family, n: PAGE })
  // A new filter starts again at the first 10.
  const count = shown.family === family ? shown.n : PAGE
  // Choosing a role replaces the URL (no extra Back step) and keeps the #section you were looking at.
  const setFamily = (f: Family | null) =>
    router.replace(`${pathname}${f ? `?family=${f}` : ""}${window.location.hash}`, { scroll: false })

  // An unknown ?family= is treated as All roles, and dropped from the URL.
  const unknownFamily = raw !== null && !family
  useEffect(() => {
    if (unknownFamily) router.replace(`${pathname}${window.location.hash}`, { scroll: false })
  }, [unknownFamily, pathname, router])

  const inFamily = (j: Job) => !family || j.family === family
  const fresh = lists.newMatches.filter(inFamily)
  const older = lists.older.filter(inFamily)
  const below = lists.belowCutoff.filter(inFamily)
  const visible = fresh.slice(0, count)
  const left = fresh.length - visible.length
  const filterNote = family ? ` ${FAMILY_LABEL[family]} roles only.` : ""

  return (
    <main className={cn(shell, "flex-1 pt-6 pb-16 md:pt-10")}>
      <PageHeader title="New matches" aside={<RoleSelect value={family} onChange={setFamily} />}>
        {plural(fresh.length, "job")}
        {family ? ` in ${FAMILY_LABEL[family]}` : ""} {freshPhrase(aging)} that you haven&apos;t saved or skipped. Best match first.
      </PageHeader>

      <div className="grid grid-cols-1 items-start gap-6 md:gap-8 lg:grid-cols-12">
        <Block
          id="fresh"
          title={family ? `${FAMILY_LABEL[family]} roles, best match first` : "Best match first"}
          note={fresh.length ? `Showing ${visible.length} of ${fresh.length} · Save moves a job to To apply, Skip hides it` : undefined}
          className="min-w-0 lg:col-span-8"
        >
          {fresh.length ? (
            <>
              <ol className="flex flex-col divide-y border-t">
                {visible.map((j) => (
                  <MatchRow key={j.id} job={j} from="new" family={family} />
                ))}
              </ol>
              {left > 0 && (
                <div className="flex flex-wrap items-center justify-center gap-2 border-t px-5 py-4">
                  <Button variant="outline" onClick={() => setShown({ family, n: count + PAGE })} className={press}>
                    <ChevronDown aria-hidden />
                    Show {Math.min(PAGE, left)} more
                  </Button>
                  <span className="text-sm text-muted-foreground">{left} more below</span>
                </div>
              )}
            </>
          ) : family ? (
            <Empty icon={Sparkles} title={`No new ${FAMILY_LABEL[family]} matches right now.`}>
              <Link href={ROUTES.newMatches} replace scroll={false} className={cn(buttonVariants({ variant: "outline", size: "sm" }), "mt-2", press)}>
                Show all roles
              </Link>
            </Empty>
          ) : (
            <Empty icon={Sparkles} title="You're caught up">
              Nothing new left to decide on.{filterNote} The next check runs tomorrow at {lastRun.time}.
            </Empty>
          )}
        </Block>

        <div className="flex min-w-0 flex-col gap-6 lg:sticky lg:top-20 lg:col-span-4">
          <Collapsible
            id="older"
            title="Older"
            note={`Found ${aging.olderAfterDays}–${aging.hideAfterDays - 1} days ago and not decided. They stay here until day ${aging.hideAfterDays}.${filterNote}`}
            count={older.length}
            showLabel={`Show ${older.length} older ${older.length === 1 ? "job" : "jobs"}`}
            emptyText="Nothing older is waiting."
          >
            <ol className="flex flex-col divide-y border-t">
              {older.map((j) => (
                <CompactRow key={j.id} job={j} from="older" family={family} />
              ))}
            </ol>
          </Collapsible>

          <QuietLine icon={EyeOff}>
            <p>
              <span className="font-semibold text-foreground">{lists.hidden.length} hidden</span>
              {family ? " (all roles)" : ""} after {aging.hideAfterDays} days untouched. Search still finds them.
            </p>
            <SearchButton />
          </QuietLine>

          <Collapsible
            id="below"
            title="Below your cutoff"
            note={`Scored under ${cutoff}, so they're kept out of the list. Change the cutoff in Settings.${filterNote}`}
            count={below.length}
            showLabel={`Show ${below.length}`}
            emptyText={`Nothing scored under ${cutoff}.`}
            extra={
              <Link href={`${ROUTES.settings}#cutoff`} className={cn(buttonVariants({ variant: "ghost", size: "sm" }), press)}>
                Change cutoff
              </Link>
            }
          >
            <ol className="flex flex-col divide-y border-t">
              {below.map((j) => (
                <CompactRow key={j.id} job={j} from="below" family={family} />
              ))}
            </ol>
          </Collapsible>

          <Skipped family={family} />
        </div>
      </div>
    </main>
  )
}

/**
 * The Role filter: All roles plus the 11 families, each with its count of new matches. A family is
 * listed only when it has something in New matches or the side column (or it's the one chosen).
 */
function RoleSelect({ value, onChange }: { value: Family | null; onChange: (f: Family | null) => void }) {
  const { lists } = useLifecycle()
  const newCount = (f: Family | null) => lists.newMatches.filter((j) => !f || j.family === f).length
  const present = new Set([...lists.newMatches, ...lists.older, ...lists.belowCutoff, ...lists.skipped].map((j) => j.family))
  const families = FAMILIES.filter((f) => f === value || present.has(f))
  const label = (v: string | null) => (isFamily(v) ? FAMILY_LABEL[v] : "All roles")
  return (
    <Select value={value ?? ALL} onValueChange={(v) => onChange(isFamily(v) ? v : null)}>
      <SelectTrigger aria-label="Role" className={cn("min-w-40 bg-card", focusRing, press)}>
        <SelectValue>{(v: string | null) => label(v)}</SelectValue>
      </SelectTrigger>
      <SelectContent align="end" alignItemWithTrigger={false} className="min-w-56">
        {[ALL, ...families].map((f) => (
          <SelectItem key={f} value={f}>
            <span className="flex-1">{label(f)}</span>
            <span className="text-muted-foreground tabular-nums">{newCount(isFamily(f) ? f : null)}</span>
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

const ALL = "all"

const subscribeHash = (onChange: () => void) => {
  window.addEventListener("hashchange", onChange)
  return () => window.removeEventListener("hashchange", onChange)
}

/** The URL's #hash, read without a hydration mismatch (empty on the server). */
const useHash = () => useSyncExternalStore(subscribeHash, () => window.location.hash, () => "")

/** A side-column section that starts collapsed, unless the link pointed at it (Back to Older → #older). */
function Collapsible({
  id,
  title,
  note,
  count,
  showLabel,
  emptyText,
  extra,
  children,
}: {
  id: string
  title: string
  note: string
  count: number
  showLabel: string
  emptyText: string
  extra?: React.ReactNode
  children: React.ReactNode
}) {
  const hash = useHash()
  const [toggled, setToggled] = useState<boolean | null>(null)
  const open = toggled ?? hash === `#${id}`
  const listId = useId()
  return (
    <section id={id} aria-labelledby={`${id}-h`} className="scroll-mt-20 rounded-3xl border bg-card">
      <div className="flex flex-col gap-3 px-5 py-4">
        <div>
          <h2 id={`${id}-h`} className={typeScale.sectionTitle}>
            {title} <span className="font-semibold text-muted-foreground tabular-nums">{count}</span>
          </h2>
          <p className="text-sm text-muted-foreground">{note}</p>
        </div>
        {count > 0 ? (
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="outline" size="sm" aria-expanded={open} aria-controls={listId} onClick={() => setToggled(!open)} className={press}>
              <ChevronDown className={cn("transition-transform motion-reduce:transition-none", open && "rotate-180")} aria-hidden />
              {open ? "Hide" : showLabel}
            </Button>
            {extra}
          </div>
        ) : (
          <p className="text-sm font-semibold">{emptyText}</p>
        )}
      </div>
      {open && count > 0 && (
        <div id={listId} className="max-h-96 overflow-y-auto">
          {children}
        </div>
      )}
    </section>
  )
}

/** For Older and below-cutoff jobs: one tight row, still with Save and the age note. */
function CompactRow({ job, from, family }: { job: Job; from: From; family: Family | null }) {
  const { save, skip, ageNote } = useLifecycle()
  return (
    <li className="flex flex-col gap-2 px-5 py-3">
      <div className="min-w-0">
        <p className="truncate text-sm leading-snug font-bold">
          <TitleLink job={job} from={from} filter={family} />
        </p>
        <Meta job={job} className="text-xs" />
        <p className="text-xs text-muted-foreground">
          Score {job.score} · {ageNote(job)}
        </p>
      </div>
      <div className="flex gap-2">
        {!isLockedRepost(job) && (
          <Button variant="outline" size="xs" onClick={(e) => (keepFocusAfter(e.currentTarget.closest("li")), save(job.id))} className={press}>
            Save
            <span className="sr-only"> {job.title}</span>
          </Button>
        )}
        <Button variant="ghost" size="xs" onClick={(e) => (keepFocusAfter(e.currentTarget.closest("li")), skip(job.id))} className={press}>
          Skip
          <span className="sr-only"> {job.title}</span>
        </Button>
      </div>
    </li>
  )
}

function QuietLine({ icon: Icon, children }: { icon: React.ElementType; children: React.ReactNode }) {
  return (
    <div className="flex items-start gap-3 rounded-3xl border border-dashed px-5 py-4 text-sm text-muted-foreground">
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden />
      <div className="flex flex-col items-start gap-2">{children}</div>
    </div>
  )
}

function SearchButton() {
  const { open } = useSearch()
  return (
    <Button variant="outline" size="sm" onClick={open} className={press}>
      <Search aria-hidden />
      Search all jobs
    </Button>
  )
}

function Skipped({ family }: { family: Family | null }) {
  const { lists, moveTo } = useLifecycle()
  const skipped = lists.skipped.filter((j) => !family || j.family === family)
  const n = skipped.length
  return (
    <Collapsible
      id="skipped"
      title="Skipped"
      note={`Jobs you passed on. They won't come back as new.${family ? ` ${FAMILY_LABEL[family]} roles only.` : ""}`}
      count={n}
      showLabel={`Show ${n} skipped`}
      emptyText="Nothing skipped yet."
    >
      <ol className="flex flex-col divide-y border-t">
        {skipped.map((j) => (
          <li key={j.id} className="flex items-center gap-3 px-5 py-3">
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-bold">
                <TitleLink job={j} from="skipped" filter={family} />
              </p>
              <p className="truncate text-xs text-muted-foreground">{j.company}</p>
            </div>
            <Button variant="ghost" size="xs" onClick={(e) => (keepFocusAfter(e.currentTarget.closest("li")), moveTo(j.id, "new"))} className={press}>
              <Undo2 aria-hidden />
              Move back
              <span className="sr-only"> {j.title}</span>
            </Button>
          </li>
        ))}
      </ol>
    </Collapsible>
  )
}
