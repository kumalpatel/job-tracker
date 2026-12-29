"use client"

/**
 * New matches: 10 at a time, with a Role filter (one of the 15 role families) kept in the URL
 * (?family=ai_ml), so a job page opened from here steps through the same filtered list and Back
 * returns to it. Side column: Older, Below your cutoff and Skipped (collapsed, narrowed by the same
 * filter), each a header button with a count badge.
 *
 * Worth moving for (/moving) is the same page over the jobs that need a move (Job.moveFor), with
 * its own words and its own side column (DESIGN.md, Worth moving for).
 */
import { ChevronDown, Luggage, Settings as SettingsIcon, Sparkles } from "lucide-react"
import Link from "next/link"
import { usePathname, useRouter, useSearchParams } from "next/navigation"
import { useEffect, useId, useState, useSyncExternalStore } from "react"

import { DegreeNote, MatchRow, Meta, MoveBackMenu, MoveChip, TitleLink } from "@/components/app/job-parts"
import { useLifecycle } from "@/components/app/lifecycle-provider"
import { useNextCheck } from "@/components/app/run-provider"
import { Block, Empty, keepFocusAfter, PageHeader } from "@/components/app/page-parts"
import { useReturnSpot } from "@/components/app/settings-spot"
import { aboveRowLink, clickableRow, focusRing, press, shell, typeScale } from "@/components/app/styles"
import { Badge } from "@/components/ui/badge"
import { Button, buttonVariants } from "@/components/ui/button"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { plural } from "@/lib/format"
import { ADDED_PLACE, FAMILIES, FAMILY_LABEL, freshPhrase, isFamily, isLockedRepost, MOVING_PLACE, type From, type Lists } from "@/lib/lifecycle"
import { ROUTES } from "@/lib/routes"
import type { Family, Job } from "@/lib/types"
import { cn } from "@/lib/utils"

const PAGE = 10

type Kind = "new" | "moving"

/** What differs between New matches and Worth moving for: their lists, list keys and words. */
const KINDS: Record<
  Kind,
  {
    title: string
    route: string
    from: { main: From; older: From; below: From; skipped: From }
    lists: (l: Lists) => { fresh: Job[]; older: Job[]; below: Job[]; skipped: Job[] }
    icon: typeof Sparkles
    /** After "12 jobs (in AI & ML)": where they are. */
    where: string
    /** After "…that you haven't saved or skipped.": one job, then several. */
    needs: [string, string]
    emptyFamily: (family: string) => string
    emptyText: string
    belowNote: string
  }
> = {
  new: {
    title: "New matches",
    route: ROUTES.newMatches,
    from: { main: "new", older: "older", below: "below", skipped: "skipped" },
    lists: (l) => ({ fresh: l.newMatches, older: l.older, below: l.belowCutoff, skipped: l.skipped }),
    icon: Sparkles,
    where: "",
    needs: ["", ""],
    emptyFamily: (f) => `No new ${f} matches right now.`,
    emptyText: "Nothing new left to decide on.",
    belowNote: "",
  },
  moving: {
    title: MOVING_PLACE,
    route: ROUTES.moving,
    from: { main: "moving", older: "moving-older", below: "moving-below", skipped: "moving-skipped" },
    lists: (l) => ({ fresh: l.moving, older: l.movingOlder, below: l.movingBelow, skipped: l.movingSkipped }),
    icon: Luggage,
    where: " elsewhere in the US",
    needs: [" It needs a move.", " Each needs a move."],
    emptyFamily: (f) => `No ${f} jobs worth moving for right now.`,
    emptyText: "Nothing elsewhere in the US left to decide on.",
    belowNote: " These scores have no local or remote boost.",
  },
}

export function NewMatches() {
  return <MatchesPage kind="new" />
}

/** Worth moving for: the New matches page over jobs that need a move. A calm page while its switch is off. */
export function WorthMoving({ on }: { on: boolean }) {
  if (!on) return <MovingOff />
  return <MatchesPage kind="moving" />
}

function MovingOff() {
  useReturnSpot()
  return (
    <main className={cn(shell, "flex-1 pt-6 pb-16 md:pt-10")}>
      <PageHeader title={MOVING_PLACE} />
      <Empty icon={Luggage} title={`${MOVING_PLACE} is off`}>
        Turn it on in Settings to see jobs elsewhere in the US that would need a move.
        <Link href={`${ROUTES.settings}#moving`} className={cn(buttonVariants({ variant: "outline" }), "mt-3", press)}>
          <SettingsIcon aria-hidden />
          Open Settings
        </Link>
      </Empty>
    </main>
  )
}

function MatchesPage({ kind }: { kind: Kind }) {
  useReturnSpot()
  const K = KINDS[kind]
  const L = useLifecycle()
  const { aging, cutoff } = L
  const lists = K.lists(L.lists)
  const nextCheck = useNextCheck()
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
  const fresh = lists.fresh.filter(inFamily)
  const older = lists.older.filter(inFamily)
  const below = lists.below.filter(inFamily)
  const added = kind === "new" ? L.lists.added : []
  const visible = fresh.slice(0, count)
  const left = fresh.length - visible.length
  const filterNote = family ? ` ${FAMILY_LABEL[family]} roles only.` : ""

  return (
    <main className={cn(shell, "flex-1 pt-6 pb-16 md:pt-10")}>
      <PageHeader title={K.title} aside={<RoleSelect kind={kind} value={family} onChange={setFamily} />}>
        {plural(fresh.length, "job")}
        {family ? ` in ${FAMILY_LABEL[family]}` : ""}
        {K.where} {freshPhrase(aging)} that you haven&apos;t saved or skipped.{K.needs[fresh.length === 1 ? 0 : 1]} Best match first.
      </PageHeader>

      <div className="grid grid-cols-1 items-start gap-6 md:gap-8 lg:grid-cols-12">
        <div className="flex min-w-0 flex-col gap-6 md:gap-8 lg:col-span-8">
        <AddedByYou jobs={added} />
        <Block
          id="fresh"
          title={family ? `${FAMILY_LABEL[family]} roles, best match first` : "Best match first"}
          note={fresh.length ? `Showing ${visible.length} of ${fresh.length} · Save moves a job to To apply, Skip hides it` : undefined}
          className="min-w-0"
        >
          {fresh.length ? (
            <>
              <ol className="flex flex-col divide-y border-t">
                {visible.map((j) => (
                  <MatchRow key={j.id} job={j} from={K.from.main} family={family} />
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
            <Empty icon={K.icon} title={K.emptyFamily(FAMILY_LABEL[family])}>
              <Link href={K.route} replace scroll={false} className={cn(buttonVariants({ variant: "outline", size: "sm" }), "mt-2", press)}>
                Show all roles
              </Link>
            </Empty>
          ) : (
            <Empty icon={K.icon} title="You're caught up">
              {K.emptyText}
              {filterNote} {nextCheck}
            </Empty>
          )}
        </Block>
        </div>

        <div className="flex min-w-0 flex-col gap-6 lg:sticky lg:top-20 lg:col-span-4">
          <Collapsible
            id="older"
            title="Older"
            note={`Found ${aging.olderAfterDays}–${aging.hideAfterDays - 1} days ago and not decided. They stay here until day ${aging.hideAfterDays}.${filterNote}`}
            jobIds={older.map((j) => j.id)}
            emptyText="Nothing older is waiting."
          >
            <ol className="flex flex-col divide-y border-t">
              {older.map((j) => (
                <CompactRow key={j.id} job={j} from={K.from.older} family={family} />
              ))}
            </ol>
          </Collapsible>

          <Collapsible
            id="below"
            title="Below your cutoff"
            note={`Scored under ${cutoff}, so they're kept out of the list.${K.belowNote} Change the cutoff in Settings.${filterNote}`}
            jobIds={below.map((j) => j.id)}
            emptyText={`Nothing scored under ${cutoff}.`}
            extra={
              <Link href={`${ROUTES.settings}#cutoff`} className={cn(buttonVariants({ variant: "outline", size: "sm" }), press)}>
                Change cutoff
              </Link>
            }
          >
            <ol className="flex flex-col divide-y border-t">
              {below.map((j) => (
                <CompactRow key={j.id} job={j} from={K.from.below} family={family} />
              ))}
            </ol>
          </Collapsible>

          <Skipped jobs={lists.skipped} from={K.from.skipped} family={family} />
        </div>
      </div>
    </main>
  )
}

/** Jobs you added and kept for later (docs/ADD_JOB_PLAN.md). Only there while it has one. */
function AddedByYou({ jobs }: { jobs: Job[] }) {
  const [all, setAll] = useState(false)
  if (!jobs.length) return null
  const left = all ? 0 : jobs.length - ADDED_SHOWN
  return (
    <Block id="added" title={ADDED_PLACE} note="Kept for later. They stay until you save or skip them.">
      <ol className="flex flex-col divide-y border-t">
        {(left > 0 ? jobs.slice(0, ADDED_SHOWN) : jobs).map((j) => (
          <MatchRow key={j.id} job={j} from="added" />
        ))}
      </ol>
      {left > 0 && (
        <div className="flex justify-center border-t px-5 py-4">
          <Button variant="outline" onClick={() => setAll(true)} className={press}>
            <ChevronDown aria-hidden />
            Show {left} more
          </Button>
        </div>
      )}
    </Block>
  )
}

const ADDED_SHOWN = 5

/**
 * The Role filter: All roles plus the 15 families, each with its count of new matches. A family is
 * listed only when it has something in New matches or the side column (or it's the one chosen).
 */
function RoleSelect({ kind, value, onChange }: { kind: Kind; value: Family | null; onChange: (f: Family | null) => void }) {
  const lists = KINDS[kind].lists(useLifecycle().lists)
  const newCount = (f: Family | null) => lists.fresh.filter((j) => !f || j.family === f).length
  const present = new Set([...lists.fresh, ...lists.older, ...lists.below, ...lists.skipped].map((j) => j.family))
  const families = FAMILIES.filter((f) => f === value || present.has(f))
  const label = (v: string | null) => (isFamily(v) ? FAMILY_LABEL[v] : "All roles")
  return (
    <Select value={value ?? ALL} onValueChange={(v) => onChange(isFamily(v) ? v : null)}>
      <SelectTrigger aria-label="Role" className={cn("min-w-40 bg-card", focusRing, press)}>
        <SelectValue>{(v: string | null) => label(v)}</SelectValue>
      </SelectTrigger>
      <SelectContent align="end" alignItemWithTrigger={false} className="w-auto min-w-56">
        {[ALL, ...families].map((f) => (
          <SelectItem key={f} value={f} className="py-1.5">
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

/**
 * A side-column section that starts collapsed, unless the link pointed at it (Back to Older → #older).
 * The whole header is the toggle: title, count badge, chevron. The note and list show when open.
 */
function Collapsible({
  id,
  title,
  note,
  jobIds,
  emptyText,
  extra,
  children,
}: {
  id: string
  title: string
  note: string
  /** The jobs in it; the count, and how Undo finds this section while it's collapsed. */
  jobIds: string[]
  emptyText: string
  extra?: React.ReactNode
  children: React.ReactNode
}) {
  const count = jobIds.length
  const hash = useHash()
  const [toggled, setToggled] = useState<boolean | null>(null)
  const open = toggled ?? hash === `#${id}`
  const bodyId = useId()
  return (
    <section id={id} aria-labelledby={`${id}-h`} data-job-ids={jobIds.join(" ")} className="scroll-mt-20 overflow-hidden rounded-3xl border bg-card">
      <h2 id={`${id}-h`} className={typeScale.sectionTitle}>
        <button
          type="button"
          aria-expanded={open}
          aria-controls={bodyId}
          onClick={() => setToggled(!open)}
          className={cn("flex w-full items-center gap-3 px-5 py-4 text-left transition-colors hover:bg-muted/40", focusRing, "focus-visible:ring-inset")}
        >
          <span className="min-w-0 flex-1 truncate">{title}</span>
          <Badge variant="secondary" className="tabular-nums">
            {count}
            <span className="sr-only"> {count === 1 ? "job" : "jobs"}</span>
          </Badge>
          <ChevronDown className={cn("size-4 shrink-0 text-muted-foreground transition-transform motion-reduce:transition-none", open && "rotate-180")} aria-hidden />
        </button>
      </h2>
      {/* Always in the DOM so aria-controls points at something; its contents render only when open. */}
      <div id={bodyId} hidden={!open}>
        {open && (
          <>
          <div className="flex flex-col items-start gap-2 px-5 pb-4">
            <p className="text-sm text-muted-foreground">{note}</p>
            {count === 0 && <p className="text-sm font-semibold">{emptyText}</p>}
            {extra}
          </div>
            {count > 0 && <div className="max-h-96 overflow-y-auto">{children}</div>}
          </>
        )}
      </div>
    </section>
  )
}

/** For Older and below-cutoff jobs: one tight row, still with Save and the age note. */
function CompactRow({ job, from, family }: { job: Job; from: From; family: Family | null }) {
  const { save, skip, ageNote } = useLifecycle()
  return (
    <li className={cn("group/row flex flex-col gap-2 px-5 py-3", clickableRow)}>
      <div className="min-w-0">
        <p className="truncate text-sm leading-snug font-bold">
          <TitleLink job={job} from={from} filter={family} stretched />
        </p>
        <Meta job={job} className="text-xs" />
        <p className="text-xs text-muted-foreground">
          Score {job.score} · {ageNote(job)}
        </p>
        <DegreeNote job={job} className="mt-1" />
        <MoveChip job={job} className="mt-1.5" />
      </div>
      <div className="flex gap-2">
        {!isLockedRepost(job) && (
          <Button variant="outline" size="xs" onClick={(e) => (keepFocusAfter(e.currentTarget.closest("li")), save(job.id))} className={cn(aboveRowLink, press)}>
            Save
            <span className="sr-only"> {job.title}</span>
          </Button>
        )}
        <Button variant="ghost" size="xs" onClick={(e) => (keepFocusAfter(e.currentTarget.closest("li")), skip(job.id))} className={cn(aboveRowLink, press)}>
          Skip
          <span className="sr-only"> {job.title}</span>
        </Button>
      </div>
    </li>
  )
}

function Skipped({ jobs, from, family }: { jobs: Job[]; from: From; family: Family | null }) {
  const skipped = jobs.filter((j) => !family || j.family === family)
  return (
    <Collapsible
      id="skipped"
      title="Skipped"
      note={`Jobs you passed on. They won't come back as new.${family ? ` ${FAMILY_LABEL[family]} roles only.` : ""}`}
      jobIds={skipped.map((j) => j.id)}
      emptyText="Nothing skipped yet."
    >
      <ol className="flex flex-col divide-y border-t">
        {skipped.map((j) => (
          <li key={j.id} className={cn("group/row flex items-center gap-3 px-5 py-3", clickableRow)}>
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-bold">
                <TitleLink job={j} from={from} filter={family} stretched />
              </p>
              <p className="truncate text-xs text-muted-foreground">{j.company}</p>
              <DegreeNote job={j} className="mt-1" />
            </div>
            <MoveBackMenu job={j} className="-mr-2" />
          </li>
        ))}
      </ol>
    </Collapsible>
  )
}
