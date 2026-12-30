"use client"

/**
 * Settings: What to look for (filters + score cutoff), Untouched jobs (aging), Where jobs come
 * from, and Your resume. Each shows a live "Right now: …" count where it changes the lists.
 *
 * The cutoff and aging rule change the lists live and are saved to the database. The filters
 * (most years a job can require, places, remote) are saved too and read by every run: a change
 * re-applies them and re-scores without collecting (run_feed.py --score-only), and "Right now"
 * says how many untouched jobs pass, with the count from before the change. The source switches
 * decide what the next check reads. "Where jobs come from" shows how each source did on the last
 * check and the daily 7:00 switch. A check is started from Refresh in the top bar.
 */
import { CircleCheck, CircleDashed, CirclePause, Clock, FileText, Globe, LoaderCircle, MapPin, TriangleAlert, Upload, WandSparkles } from "lucide-react"
import { useCallback, useEffect, useId, useRef, useState } from "react"

import { useLifecycle } from "@/components/app/lifecycle-provider"
import { EmailSettings } from "@/components/app/email-settings"
import { PageHeader } from "@/components/app/page-parts"
import { useRun } from "@/components/app/run-provider"
import { useReturnSpot } from "@/components/app/settings-spot"
import { batchWhen } from "@/components/app/tailored-batch"
import { useTailor } from "@/components/app/tailor-provider"
import { WhereChip } from "@/components/app/where-chip"
import { busyButton, focusRing, press, shell, TIER_STYLE, typeScale } from "@/components/app/styles"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Slider } from "@/components/ui/slider"
import { Switch } from "@/components/ui/switch"
import type { WriteResult } from "@/lib/actions"
import { isFiltersInput, PLACE_KEYS, PLACE_LABEL, REMOTE_LABEL, sameFilters, withPlacesFrom, YEAR_LIMITS, yearLimitLabel } from "@/lib/filters"
import { forgetUnsent, rememberUnsent, takeUnsent } from "@/lib/unsent"
import { formatDate } from "@/lib/format"
import { BLOCKED_RUNS_TO_PAUSE } from "@/lib/limits"
import { MAX_AGING_DAYS, tierOf } from "@/lib/lifecycle"
import { BATCH_MAX, batchHeadline, batchStep, batchStopped, pauseByHand, pauseRest, type TailorBatchInfo } from "@/lib/tailor-shared"
import type { Filters, HiddenJob, PausedCompany, Resume, SourceInfo, SourceKey } from "@/lib/types"
import { cn } from "@/lib/utils"

/** The server actions Settings saves through (lib/actions.ts). Without them (the styleguide, tests) changes stay on the page. */
export type SettingsWrites = {
  saveFilters: (input: { filters: Filters }) => Promise<WriteResult>
  saveSource: (input: { source: SourceKey; on: boolean }) => Promise<WriteResult>
  resumeCompany?: (input: { id: number }) => Promise<WriteResult>
  saveTailorBatch?: (input: { on?: boolean; count?: number; draft?: boolean }) => Promise<WriteResult>
}

/** Filter changes are saved (and re-scored) once the controls have been still this long. */
const FILTERS_DEBOUNCE_MS = 1000

export function SettingsPage({
  filters,
  passing,
  movingPassing = 0,
  salesHidden = [],
  filtersPending = false,
  sources,
  resume,
  tailorBatch,
  writes,
}: {
  filters: Filters
  /** Untouched open jobs that pass the filters now. */
  passing: number
  /** Untouched open jobs that are Worth moving for now (not counted in `passing`). */
  movingPassing?: number
  /** Untouched jobs hidden only because their title is a sales role. */
  salesHidden?: HiddenJob[]
  /** The saved filters aren't the ones the lists follow yet (a re-score is due). */
  filtersPending?: boolean
  sources: SourceInfo[]
  resume: Resume
  /** Resume tailoring; without it (the styleguide) the card isn't shown. */
  tailorBatch?: TailorBatchInfo
  writes?: SettingsWrites
}) {
  const { cutoff, counts } = useLifecycle()
  const { rescoring } = useRun()
  const below = counts.belowCutoff + counts.movingBelow
  // A link from another page (Open Settings → #moving, Change cutoff → #cutoff) lands before this
  // renders, so the browser can't scroll to it then: do it once the section exists.
  useEffect(() => {
    const id = window.location.hash.slice(1)
    if (id) document.getElementById(id)?.scrollIntoView({ block: "start" })
  }, [])
  useReturnSpot()
  return (
    <main className={cn(shell, "flex-1 pt-6 pb-16 md:pt-10")}>
      <PageHeader title="Settings">
        What to look for, your resume, email, tailoring, where jobs come from and how long untouched jobs stay.
      </PageHeader>

      {/* grid-cols-1 (minmax(0, 1fr)): a long line inside can't widen the page on phones. */}
      <div className="grid grid-cols-1 items-start gap-6 md:gap-8 lg:grid-cols-2">
        <div className="flex flex-col gap-6 md:gap-8">
          <Card id="cutoff" title="What to look for" note="Every new job is checked against these before it reaches your lists.">
            <FiltersForm initial={filters} passing={passing} movingPassing={movingPassing} filtersPending={filtersPending} save={writes?.saveFilters} />
            <p className="mt-3 text-sm text-muted-foreground" aria-live="polite">
              {/* Mid re-score the lists are half done (filtered, not yet scored): don't show a count from that. */}
              {rescoring ? (
                "Right now: updating once the re-score is done."
              ) : (
                <>
                  {/* The cutoff applies to New matches and Worth moving for alike: count both. */}
                  Right now: <span className="font-semibold text-foreground">{below}</span> untouched {below === 1 ? "job scores" : "jobs score"} below {cutoff}{" "}
                  and {below === 1 ? "is" : "are"} kept out of the lists.
                </>
              )}
            </p>
            <SalesHidden jobs={salesHidden} updating={rescoring} stale={filtersPending} />
          </Card>
          <Card id="resume" title="Your resume" note="The score on every job comes from this.">
            <ResumePanel resume={resume} />
          </Card>
          <Card id="email" title="Email" note="Catches hiring emails in your Gmail, so you never miss an interview. Read-only: it never sends, deletes or changes mail.">
            <EmailSettings />
          </Card>
        </div>
        <div className="flex flex-col gap-6 md:gap-8">
          {tailorBatch && <Tailoring info={tailorBatch} save={writes?.saveTailorBatch} />}
          <Card id="sources" title="Where jobs come from" note="Companies likely to have a job for you are read in every check, the others about once or twice a week.">
            <SourcesList initial={sources} save={writes?.saveSource} resume={writes?.resumeCompany} />
          </Card>
          <Untouched />
        </div>
      </div>
    </main>
  )
}

/** How many matches the sales rule hides, and their titles, to check it isn't hiding a real engineering job. */
function SalesHidden({ jobs, updating, stale }: { jobs: HiddenJob[]; updating: boolean; stale: boolean }) {
  const [open, setOpen] = useState(false)
  const n = jobs.length
  const count = `${n === 0 ? "No" : n.toLocaleString("en-US")} ${n === 1 ? "sales role" : "sales roles"} hidden`
  return (
    <div id="sales" className="mt-6 flex scroll-mt-20 flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border bg-card px-4 py-3 sm:flex-nowrap">
      <div className="min-w-0 basis-full sm:basis-0 sm:flex-1" aria-live="polite">
        <p className="text-sm font-semibold">{updating ? "Sales roles hidden" : count}</p>
        <p className="text-sm text-muted-foreground">
          {updating
            ? "Right now: updating once the re-score is done."
            : stale
              ? "That count is from before the last change, which applies on the next check."
              : "Selling jobs, like Account Executive or Account Manager, that pass everything else. Sales engineers aren't hidden."}
        </p>
      </div>
      {n > 0 && (
        // Stays mounted through a re-score: an open list stays open and the button keeps focus.
        <Dialog open={open} onOpenChange={(next) => (!next || !updating) && setOpen(next)}>
          <DialogTrigger render={<Button variant="outline" aria-disabled={updating || undefined} className={cn("w-full shrink-0 sm:w-auto", press, busyButton)} />}>
            See titles
          </DialogTrigger>
          <DialogContent className="max-h-dvh grid-rows-[auto_minmax(0,1fr)] sm:max-w-lg">
            <DialogHeader>
              <DialogTitle className={cn(typeScale.sectionTitle, "pr-8")}>{count}</DialogTitle>
              <DialogDescription>Hidden by title only. Nothing is deleted. Jobs you saved, skipped or applied to stay where they are.</DialogDescription>
            </DialogHeader>
            {/* Focusable, so the arrow keys scroll it. */}
            <ul tabIndex={0} aria-label="Hidden titles" className={cn("max-h-96 min-h-0 divide-y overflow-y-auto overscroll-contain rounded-xl border", focusRing)}>
              {jobs.map((j) => (
                <li key={j.id} className="px-4 py-2 text-sm">
                  <p className="font-semibold wrap-anywhere">{j.title}</p>
                  <p className="text-muted-foreground wrap-anywhere">{j.company}</p>
                </li>
              ))}
            </ul>
          </DialogContent>
        </Dialog>
      )}
    </div>
  )
}

function Card({ id, title, note, children }: { id: string; title: string; note: string; children: React.ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-h`} className="scroll-mt-20 rounded-3xl border bg-card p-5 md:p-6">
      <h2 id={`${id}-h`} className={typeScale.blockTitle}>
        {title}
      </h2>
      <p className="mb-5 text-sm text-muted-foreground">{note}</p>
      {children}
    </section>
  )
}

/** The aging rule, in a sentence you can edit. Lists change live. */
function Untouched() {
  const { aging, setAging, counts } = useLifecycle()
  const { rescoring } = useRun()
  return (
    <Card id="untouched" title="Untouched jobs" note="A new job you haven't saved or skipped. Nothing is deleted; search always finds it.">
      <div className="flex flex-col gap-3">
        <DaysField
          label="Move to Older after"
          value={aging.olderAfterDays}
          min={1}
          max={MAX_DAYS - 1}
          onChange={(n) => setAging({ olderAfterDays: n })}
          hint={`It leaves New matches and waits in Older. Going past ${aging.hideAfterDays} days moves Hide after along with it.`}
        />
        <DaysField
          label="Hide after"
          value={aging.hideAfterDays}
          min={aging.olderAfterDays + 1}
          max={MAX_DAYS}
          onChange={(n) => setAging({ hideAfterDays: n })}
          hint="It leaves Older. Only search shows it."
        />
      </div>
      <p className="mt-4 text-sm text-muted-foreground" aria-live="polite">
        {rescoring ? (
          "Right now: updating once the re-score is done."
        ) : (
          <>
            {/* Hidden counts both lists, so New matches and Older do too. */}
            Right now: <span className="font-semibold text-foreground">{counts.newMatches + counts.moving}</span> in New matches
            {counts.moving + counts.movingOlder > 0 ? " and Worth moving for" : ""}, <span className="font-semibold text-foreground">{counts.older + counts.movingOlder}</span> in Older,{" "}
            <span className="font-semibold text-foreground">{counts.hidden}</span> hidden.
          </>
        )}
      </p>
    </Card>
  )
}

const MAX_DAYS = MAX_AGING_DAYS

/** Digits only: "1e1", " 5" or "0x10" aren't a number of days, even though Number() reads them. */
const parseDays = (s: string | null): number | null => (s !== null && /^\d+$/.test(s) ? Number(s) : null)

function DaysField({
  label,
  value,
  min,
  max,
  onChange,
  onBlur,
  hint,
  unit = "days",
}: {
  label: string
  value: number
  min: number
  max: number
  onChange: (n: number) => void
  onBlur?: () => void
  hint: string
  unit?: string
}) {
  const id = useId()
  const hintId = useId()
  const errorId = useId()
  const [draft, setDraft] = useState<string | null>(null)
  const n = parseDays(draft)
  const invalid = draft !== null && !(n !== null && n >= min && n <= max)
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-xl border px-4 py-3 sm:flex-nowrap">
      <div className="min-w-0 basis-full sm:basis-0 sm:flex-1">
        <label htmlFor={id} className="block text-sm font-semibold">
          {label}
        </label>
        <p id={hintId} className="text-sm text-muted-foreground">
          {hint}
        </p>
        {invalid && (
          <p id={errorId} className="text-sm font-semibold text-destructive">
            Pick a whole number from {min} to {max}. It stays at {value} until then.
          </p>
        )}
      </div>
      <div className="flex shrink-0 items-center gap-2">
        {/* Plain text with a number keypad, so there are no spinner arrows; ↑ / ↓ still step by 1. */}
        <Input
          id={id}
          type="text"
          inputMode="numeric"
          autoComplete="off"
          role="spinbutton"
          aria-valuemin={min}
          aria-valuemax={max}
          aria-valuenow={value}
          aria-valuetext={invalid ? `${draft || "empty"}, not saved; it stays at ${value}` : undefined}
          aria-describedby={invalid ? `${hintId} ${errorId}` : hintId}
          aria-invalid={invalid || undefined}
          value={draft ?? String(value)}
          onChange={(e) => {
            setDraft(e.target.value)
            const n = parseDays(e.target.value)
            if (n !== null && n >= min && n <= max) onChange(n)
          }}
          onKeyDown={(e) => {
            // Spinbutton keys: ↑ / ↓ step by 1, Home / End jump to the ends. Alt or ⌘ + arrow moves the caret on a Mac; leave those alone.
            if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(e.key) || e.altKey || e.metaKey) return
            e.preventDefault()
            const base = parseDays(draft) ?? value
            const step = e.key === "Home" ? min - base : e.key === "End" ? max - base : e.key === "ArrowUp" ? 1 : -1
            const next = Math.min(max, Math.max(min, base + step))
            setDraft(null)
            onChange(next)
          }}
          onBlur={() => {
            setDraft(null)
            onBlur?.()
          }}
          className="w-16 text-center font-semibold tabular-nums"
        />
        <span className="text-sm text-muted-foreground">{unit}</span>
      </div>
    </div>
  )
}

function FiltersForm({
  initial,
  passing,
  movingPassing,
  filtersPending,
  save,
}: {
  initial: Filters
  passing: number
  movingPassing: number
  filtersPending: boolean
  save?: SettingsWrites["saveFilters"]
}) {
  const { cutoff, setCutoff, notify } = useLifecycle()
  const { rescore, rescoring } = useRun()
  const t = TIER_STYLE[tierOf(cutoff)]
  const yearsId = useId()
  const movingId = useId()

  // What's on the page, and what the database has (the last value saved or sent by the server).
  const [filters, setFilters] = useState(initial)
  const saved = useRef(initial)
  /** A change waiting for the controls to be still (sent by `flush`). */
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const latest = useRef<Filters | null>(null)
  /** One save at a time: a change made while one is on its way waits here and goes next. */
  const inFlight = useRef(false)
  const queued = useRef<Filters | null>(null)
  /** A change waiting for the controls to be still, or on its way to the database. */
  const [pending, setPending] = useState(false)
  const [saving, setSaving] = useState(false)
  // Fresh server data (after a run, another tab): take it, unless a change here is still on its way.
  const [server, setServer] = useState(initial)
  if (server !== initial) {
    setServer(initial)
    if (!pending && !saving) setFilters(initial)
  }
  useEffect(() => {
    if (!pending && !saving) saved.current = initial
  }, [initial, pending, saving])

  // "Right now" with the count from before the change: `before` is the count when the first change
  // since the last settled count was made; `waiting` holds the line until the new count arrives.
  const [before, setBefore] = useState<number | null>(null)
  const [waiting, setWaiting] = useState(false)
  const [countFrom, setCountFrom] = useState(initial)
  // Worked out while rendering (not in an effect), so no frame shows the old count as final.
  const [wasRescoring, setWasRescoring] = useState(rescoring)
  if (wasRescoring !== rescoring) {
    setWasRescoring(rescoring)
    if (!rescoring) setWaiting(true) // done: wait for the page data that follows
  }
  if (countFrom !== initial) {
    setCountFrom(initial)
    if (waiting && !rescoring) setWaiting(false)
  }
  useEffect(() => {
    if (!waiting) return
    const t = setTimeout(() => setWaiting(false), 8000) // data slower than this: show what we have
    return () => clearTimeout(t)
  }, [waiting])

  const sendNow = useCallback(
    function send(next: Filters) {
      if (!save) return
      if (inFlight.current) {
        queued.current = next
        return
      }
      if (sameFilters(next, saved.current)) {
        setSaving(false)
        return
      }
      inFlight.current = true
      setSaving(true)
      // A newer change is waiting: this one's failure mustn't put the controls back over it.
      const newer = () => queued.current !== null || timer.current !== null
      const failed = (where: string) => {
        if (newer()) return
        setFilters(saved.current)
        notify({ kind: "failed", headline: "Couldn't save", where, detail: "Your filters are as they were", link: null })
      }
      void save({ filters: next })
        .then((res) => {
          if (res.ok) {
            saved.current = next
            if (!newer()) notify({ kind: "refreshed", headline: "Saved", where: "re-scoring your matches", detail: "The lists update when it's done", link: null })
            rescore()
          } else failed(res.error)
        })
        .catch(() => failed("the app didn't answer"))
        .finally(() => {
          inFlight.current = false
          const n = queued.current
          queued.current = null
          if (n) send(n)
          else setSaving(false)
        })
    },
    [save, notify, rescore],
  )

  /** Send the change that's waiting now, instead of after the pause. */
  const flush = useCallback(() => {
    if (!timer.current) return
    clearTimeout(timer.current)
    timer.current = null
    setPending(false)
    if (latest.current) sendNow(latest.current)
  }, [sendNow])
  // Leaving the page still saves the last change: going to another page in the app unmounts this
  // (a normal save); a reload, a closed tab or a typed address unloads it, which cancels a normal
  // request, so that one goes as a beacon (its re-score starts on the next visit: filtersPending).
  const flushRef = useRef(flush)
  useEffect(() => {
    flushRef.current = flush
  }, [flush])
  useEffect(() => {
    const onHide = () => {
      if (!timer.current || !latest.current || !save) return
      clearTimeout(timer.current)
      timer.current = null
      const body = JSON.stringify({ filters: latest.current })
      if (navigator.sendBeacon?.("/api/settings/filters", new Blob([body], { type: "text/plain" }))) rememberUnsent("filters", latest.current)
      else flushRef.current()
    }
    window.addEventListener("pagehide", onHide)
    return () => {
      window.removeEventListener("pagehide", onHide)
      flushRef.current()
    }
  }, [save])

  const change = (patch: Partial<Filters>) => {
    forgetUnsent("filters") // a change remembered from an earlier unload is older than this one
    const next = { ...filters, ...patch, places: { ...filters.places, ...patch.places } }
    setFilters(next)
    if (before === null || (!rescoring && !waiting && !pending && !saving)) setBefore(passing)
    setPending(true)
    latest.current = next
    if (timer.current) clearTimeout(timer.current)
    timer.current = setTimeout(flush, FILTERS_DEBOUNCE_MS)
  }

  // The page before this one sent a change as it unloaded, and this one may have rendered first:
  // show it and save it the normal way (lib/unsent).
  const changeRef = useRef(change)
  useEffect(() => {
    changeRef.current = change
  })
  useEffect(() => {
    const unsent = takeUnsent("filters")
    if (!save || !isFiltersInput(unsent)) return
    const full = withPlacesFrom(unsent, initial)
    if (!sameFilters(full, initial)) changeRef.current(full)
    // Once, on the first load only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const busy = rescoring || waiting || saving || pending
  const jobs = (n: number) => (n === 1 ? "job passes" : "jobs pass")
  // Worth moving for jobs can still pass with every place and Remote (US) off.
  const nothingCanPass = !filters.remote && !filters.worthMoving && PLACE_KEYS.every((k) => !filters.places[k])
  const years = filters.maxRequiredYears
  // A limit stored by hand ("Up to 2 years") stays a choice, so the menu shows what's in effect.
  const yearChoices: (number | null)[] = years === null || (YEAR_LIMITS as readonly (number | null)[]).includes(years) ? [...YEAR_LIMITS] : [...YEAR_LIMITS, years]

  return (
    <div>
      <div className="flex flex-col gap-6">
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-xl border bg-card px-4 py-3 sm:flex-nowrap">
          <div className="min-w-0 basis-full sm:basis-0 sm:flex-1">
            <p id={yearsId} className="text-sm font-semibold">
              Most years a job can require
            </p>
            <p className="text-sm text-muted-foreground">Only required years count. Years a job prefers just lower its score.</p>
          </div>
          <Select value={years === null ? "none" : String(years)} onValueChange={(v) => change({ maxRequiredYears: v === "none" || v === null ? null : Number(v) })}>
            <SelectTrigger aria-labelledby={yearsId} className={cn("min-w-36 shrink-0 bg-card", focusRing, press)}>
              <SelectValue>{(v: string | null) => yearLimitLabel(v === "none" || v === null ? null : Number(v))}</SelectValue>
            </SelectTrigger>
            <SelectContent align="end" alignItemWithTrigger={false} className="w-auto min-w-56">
              {yearChoices.map((n) => (
                <SelectItem key={n ?? "none"} value={n === null ? "none" : String(n)}>
                  {yearLimitLabel(n)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <fieldset>
          <legend className="mb-2 text-sm font-bold">Where</legend>
          <ul className="flex flex-wrap items-center gap-2">
            {PLACE_KEYS.map((k) => (
              <li key={k}>
                <WhereChip on={filters.places[k]} onChange={(p) => change({ places: { ...filters.places, [k]: p } })} icon={MapPin}>
                  {PLACE_LABEL[k]}
                </WhereChip>
              </li>
            ))}
            <li>
              <WhereChip on={filters.remote} onChange={(p) => change({ remote: p })} icon={Globe}>
                {REMOTE_LABEL}
              </WhereChip>
            </li>
          </ul>
          {nothingCanPass && (
            <p className="mt-2 text-sm text-warning">Nothing can pass these filters: turn on a place, Remote (US) or Worth moving for.</p>
          )}
        </fieldset>

        <div id="moving" className="flex scroll-mt-20 items-center gap-4 rounded-xl border bg-card px-4 py-3">
          <div className="min-w-0 flex-1">
            <p id={movingId} className="text-sm font-semibold">
              Worth moving for
            </p>
            <p className="text-sm text-muted-foreground">
              On-site and hybrid jobs elsewhere in the US that pass everything else get their own list. Jobs outside the US stay out.
            </p>
            <p className="text-sm text-muted-foreground" aria-live="polite">
              {!filters.worthMoving ? (
                "Off: these jobs are kept out, like jobs outside the US."
              ) : busy ? (
                "Right now: updating once the re-score is done."
              ) : (
                <>
                  {/* Like the line above: before the score cutoff and aging, so it's more than the list shows. */}
                  Right now: <span className="font-semibold text-foreground tabular-nums">{movingPassing.toLocaleString("en-US")}</span> untouched{" "}
                  {movingPassing === 1 ? "job would need a move" : "jobs would need a move"}.
                </>
              )}
            </p>
          </div>
          <Switch
            checked={filters.worthMoving}
            onCheckedChange={(v) => change({ worthMoving: v })}
            aria-labelledby={movingId}
            className="data-checked:bg-brand"
          />
        </div>
      </div>

      <p className="mt-3 flex items-start gap-1.5 text-sm text-muted-foreground" aria-live="polite">
        {busy && <LoaderCircle className="mt-0.5 size-4 shrink-0 motion-safe:animate-spin" aria-hidden />}
        <span>
          {busy ? (
            <>
              Re-scoring your matches…
              {before !== null && (
                <>
                  {" "}
                  Before the change, <span className="font-semibold text-foreground tabular-nums">{before.toLocaleString("en-US")}</span> untouched{" "}
                  {before === 1 ? "job passed" : "jobs passed"}.
                </>
              )}
            </>
          ) : (
            <>
              Right now: <span className="font-semibold text-foreground tabular-nums">{passing.toLocaleString("en-US")}</span> untouched {jobs(passing)} these filters
              {before !== null && before !== passing ? ` (was ${before.toLocaleString("en-US")})` : before !== null ? " (no change)" : ""}.
              {filtersPending && " That count is from before your last change, which applies on the next check."}
            </>
          )}
        </span>
      </p>

      <fieldset className="mt-6">
        <legend className="mb-1 text-sm font-bold">Score cutoff</legend>
        <p className="mb-3 text-sm text-muted-foreground">
          Untouched jobs scoring below this are kept out of the lists. They wait in Below your cutoff on New matches and Worth moving for, and search still finds them.
        </p>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-xl border bg-card px-4 py-3">
          <span className="text-sm whitespace-nowrap">
            Keep out jobs below <span className={cn("font-black tabular-nums", t.text)}>{cutoff}</span>
          </span>
          <div className="w-full sm:w-48">
            <Slider min={0} max={90} step={5} value={[cutoff]} onValueChange={(v) => setCutoff(Array.isArray(v) ? v[0] : v)} thumbLabel="Score cutoff" />
          </div>
        </div>
      </fieldset>
    </div>
  )
}

function SourcesList({ initial, save, resume }: { initial: SourceInfo[]; save?: SettingsWrites["saveSource"]; resume?: SettingsWrites["resumeCompany"] }) {
  const { lastRun, relativeDay, notify } = useLifecycle()
  const { schedule, scheduleBusy, setDaily } = useRun()
  const fromServer = (list: SourceInfo[]) => Object.fromEntries(list.map((s) => [s.key, s.enabled])) as Record<SourceKey, boolean>
  const [on, setOn] = useState(() => fromServer(initial))
  /** Switches whose change is on its way: fresh server data doesn't flip them back meanwhile. */
  const [busy, setBusy] = useState<Partial<Record<SourceKey, boolean>>>({})
  const [server, setServer] = useState(initial)
  if (server !== initial) {
    setServer(initial)
    const next = fromServer(initial)
    setOn((cur) => Object.fromEntries(Object.entries(next).map(([k, v]) => [k, busy[k as SourceKey] ? cur[k as SourceKey] : v])) as Record<SourceKey, boolean>)
  }
  const onCount = initial.filter((s) => on[s.key]).length
  const toggle = (s: SourceInfo, next: boolean) => {
    setOn((cur) => ({ ...cur, [s.key]: next }))
    if (!save) return
    setBusy((b) => ({ ...b, [s.key]: true }))
    const failed = (where: string) => {
      setOn((cur) => ({ ...cur, [s.key]: !next }))
      notify({ kind: "failed", headline: `Couldn't turn ${s.name} ${next ? "on" : "off"}`, where, detail: `It's still ${next ? "off" : "on"}`, link: null })
    }
    void save({ source: s.key, on: next })
      .then((res) => {
        if (res.ok)
          notify({
            kind: "refreshed",
            headline: `${s.name} ${next ? "on" : "off"}`,
            where: next ? "included in the next check" : "skipped from the next check",
            detail: next ? "Use Refresh to check it now" : "Jobs it already found stay in your lists",
            link: null,
          })
        else failed(res.error)
      })
      .catch(() => failed("the app didn't answer"))
      .finally(() => setBusy((b) => ({ ...b, [s.key]: false })))
  }
  // What the last check found, whatever is switched on now; the part from sources still on, if some are off.
  const total = initial.reduce((n, s) => n + s.found, 0)
  const fromOn = initial.filter((s) => on[s.key]).reduce((n, s) => n + s.found, 0)
  const someOff = initial.some((s) => !on[s.key])
  const onlyOne = initial.find((s) => on[s.key] && onCount === 1)
  const dailyId = useId()
  const lastOneId = useId()
  const never = lastRun.status === "none"
  // launchd follows the Mac's clock: only say Arizona time when the Mac is on it.
  const arizona = schedule.timeZone === "America/Phoenix"
  return (
    <div className="flex flex-col gap-4">
      {never ? (
        <p className="text-sm text-muted-foreground">Not checked yet. Use Refresh to find your first jobs.</p>
      ) : (
        <p className="text-sm text-muted-foreground">
          Last checked {relativeDay(lastRun.date)} at {lastRun.time}: <span className="font-semibold text-foreground tabular-nums">{total.toLocaleString("en-US")} postings</span> found
          {someOff ? ` (${fromOn.toLocaleString("en-US")} from the sources that are on)` : ""}.
          {lastRun.status === "failed" && (
            <span className="text-warning"> That check didn&apos;t finish{lastRun.error === "interrupted" ? " (it was stopped)" : ""}, so some sources may be missing.</span>
          )}
        </p>
      )}
      <ul className="flex flex-col divide-y rounded-2xl border bg-card">
        {initial.map((s) => {
          const enabled = on[s.key]
          const empty = s.boards === 0
          // The last source that's on stays on: a check has to read something.
          const lastOne = enabled && onCount === 1
          return (
            <li key={s.key} className="flex items-center gap-4 px-4 py-3">
              <div className="min-w-0 flex-1">
                <p className="font-semibold">{s.name}</p>
                <p className="text-sm text-pretty text-muted-foreground">{s.what}</p>
                {!enabled ? (
                  <p className="mt-0.5 text-sm text-muted-foreground">Off: not checked</p>
                ) : empty ? (
                  <p className="mt-0.5 text-sm text-muted-foreground">No boards yet: nothing to check</p>
                ) : (
                  <SourceResult source={s} />
                )}
                {!!s.paused?.length && <PausedCompanies companies={s.paused} sourceOn={enabled} resume={resume} />}
              </div>
              <Switch
                checked={enabled}
                disabled={lastOne}
                // Read-only, not disabled, while it saves: focus stays on it (DESIGN.md, Scroll and focus).
                readOnly={!!busy[s.key]}
                onCheckedChange={(v) => toggle(s, v)}
                aria-label={`Check ${s.name}`}
                aria-describedby={lastOne ? lastOneId : undefined}
                className="data-checked:bg-brand"
              />
            </li>
          )
        })}
      </ul>
      {onlyOne && (
        <p id={lastOneId} className="-mt-2 text-sm text-muted-foreground">
          {onlyOne.name} is the only source on, so it stays on.
        </p>
      )}

      <div id="daily" className="flex scroll-mt-20 items-center gap-4 rounded-2xl border bg-card px-4 py-3">
        <div className="min-w-0 flex-1">
          <p id={dailyId} className="font-semibold">
            Check every morning
          </p>
          <p className="text-sm text-muted-foreground">
            {schedule.on ? `On: at ${schedule.time} ${arizona ? "Arizona time" : "by this Mac's clock"}, on this Mac. If it's asleep then, it checks when it wakes.` : "Off: nothing checks on its own. Use Refresh to check."}
          </p>
          {!arizona && schedule.timeZone && (
            <p className="text-sm text-warning">This Mac is set to {schedule.timeZone}, not Arizona time, so 7:00 is {schedule.timeZone} time.</p>
          )}
        </div>
        <Switch
          checked={schedule.on}
          readOnly={scheduleBusy}
          onCheckedChange={(v) => setDaily(v)}
          aria-labelledby={dailyId}
          className="data-checked:bg-brand"
        />
      </div>
    </div>
  )
}

/** The tailor batch's count is saved once the box has been still this long (like the day boxes). */
const COUNT_DEBOUNCE_MS = 1000

/**
 * Resume tailoring (DESIGN.md, Settings: Resume tailoring): the switch (tailor jobs as you save
 * them, and catch up each morning), how many a morning catch-up takes, how many To apply jobs have
 * no resume, how the last run went, and "Tailor my To apply list now".
 */
function Tailoring({ info, save }: { info: TailorBatchInfo; save?: SettingsWrites["saveTailorBatch"] }) {
  const { notify, today } = useLifecycle()
  const { schedule } = useRun()
  const { state, startBatch, batchStarting, batchStartError } = useTailor()
  const switchId = useId()
  const reasonId = useId()
  const draftId = useId()
  const [on, setOn] = useState(info.settings.on)
  const [draft, setDraft] = useState(info.settings.draft)
  const [draftBusy, setDraftBusy] = useState(false)
  const [count, setCount] = useState(info.settings.count)
  const [switchBusy, setSwitchBusy] = useState(false)
  const savedCount = useRef(info.settings.count)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const pendingCount = useRef<number | null>(null)

  const saveCount = useCallback(() => {
    if (timer.current) clearTimeout(timer.current)
    timer.current = null
    const n = pendingCount.current
    pendingCount.current = null
    if (n === null || n === savedCount.current || !save) return
    save({ count: n }).then(
      (r) => {
        if (r.ok) savedCount.current = n
        else {
          setCount(savedCount.current)
          notify({ kind: "failed", headline: "Couldn't save the number", where: r.error, detail: `It's still ${savedCount.current}` })
        }
      },
      () => {
        setCount(savedCount.current)
        notify({ kind: "failed", headline: "Couldn't save the number", where: "the app didn't answer", detail: `It's still ${savedCount.current}` })
      },
    )
  }, [save, notify])

  // Leaving the page: another page in the app saves it normally; a reload or closed tab sends a beacon.
  useEffect(() => {
    const beacon = () => {
      const n = pendingCount.current
      if (n === null || n === savedCount.current) return
      navigator.sendBeacon("/api/settings/lists", new Blob([JSON.stringify({ tailor: { count: n } })], { type: "application/json" }))
      rememberUnsent("tailor", n) // the reload may render before the beacon lands
      pendingCount.current = null
    }
    window.addEventListener("pagehide", beacon)
    return () => {
      window.removeEventListener("pagehide", beacon)
      saveCount()
    }
  }, [saveCount])

  // A count sent as this tab reloaded: show it, and save it the normal way (the beacon may land after this page rendered).
  useEffect(() => {
    const n = takeUnsent("tailor")
    if (typeof n !== "number" || !Number.isInteger(n) || n < 0 || n > BATCH_MAX || n === savedCount.current) return
    setCount(n)
    pendingCount.current = n
    saveCount()
  }, [saveCount])

  const changeCount = (n: number) => {
    forgetUnsent("tailor")
    setCount(n)
    pendingCount.current = n
    if (timer.current) clearTimeout(timer.current)
    timer.current = setTimeout(saveCount, COUNT_DEBOUNCE_MS)
  }

  const toggle = (next: boolean) => {
    setOn(next)
    if (!save) return
    setSwitchBusy(true)
    save({ on: next })
      .then(
        (r) => {
          if (r.ok)
            notify({
              kind: "refreshed",
              headline: next ? "Resume tailoring on" : "Resume tailoring off",
              where: next ? "jobs you save to To apply are tailored" : "nothing is tailored on its own",
              detail: next ? "Saved jobs from now on, and a catch-up each morning" : "Tailor my To apply list now still works",
            })
          else {
            setOn(!next)
            notify({ kind: "failed", headline: `Couldn't turn resume tailoring ${next ? "on" : "off"}`, where: r.error, detail: `It's still ${next ? "off" : "on"}` })
          }
        },
        () => {
          setOn(!next)
          notify({ kind: "failed", headline: `Couldn't turn resume tailoring ${next ? "on" : "off"}`, where: "the app didn't answer", detail: `It's still ${next ? "off" : "on"}` })
        },
      )
      .finally(() => setSwitchBusy(false))
  }

  const toggleDraft = (next: boolean) => {
    setDraft(next)
    if (!save) return
    setDraftBusy(true)
    const failed = (why: string) => {
      setDraft(!next)
      notify({ kind: "failed", headline: `Couldn't turn drafting ${next ? "on" : "off"}`, where: why, detail: `It's still ${next ? "off" : "on"}` })
    }
    save({ draft: next })
      .then(
        (r) => {
          if (!r.ok) return failed(r.error)
          notify({
            kind: "refreshed",
            headline: next ? "Drafting answers on" : "Drafting answers off",
            where: next ? "written questions are drafted after each new resume" : "answers are drafted only when you ask",
            detail: next ? "Jobs tailored from now on" : "Draft answers on a job's page still works",
          })
        },
        () => failed("the app didn't answer"),
      )
      .finally(() => setDraftBusy(false))
  }

  // What a catch-up picks from (tailor/batch.py catch_up): To apply jobs with no resume that can be tailored.
  const waiting = info.untailored
  // A catch-up tailors every queued job plus up to "How many" more (tailor/batch.py catch_up).
  const takes = Math.min(waiting, info.queued + Math.min(count, Math.max(0, waiting - info.queued)))
  const live = state?.running && state.batch ? state.batch : null
  const tailoringOne = !!state?.running && !live
  const last = info.latest
  const pause = state?.pause
  const blockedBy = live
    ? null
    : tailoringOne
      ? "One at a time: wait for the resume being tailored now."
      : waiting === 0
        ? "No job in To apply is waiting for a resume."
        : takes === 0
          ? "Set how many above 0 first."
          : null
  const blocked = !!live || batchStarting || !!blockedBy

  return (
    <Card id="tailoring" title="Resume tailoring" note="A tailored resume for each job you save, waiting on To apply.">
      <div className="flex flex-col gap-3">
        <div className="flex items-center gap-4 rounded-xl border px-4 py-3">
          <div className="min-w-0 flex-1">
            <p id={switchId} className="text-sm font-semibold">
              Tailor jobs I save
            </p>
            <p className="text-sm text-muted-foreground">
              {on
                ? `On: a job you save to To apply is tailored in the background, one at a time. After the ${schedule.time} check, it catches up on any that still have no resume.`
                : "Off: nothing is tailored on its own. Saving a job doesn't tailor it."}
            </p>
            {on && !schedule.on && (
              <p className="mt-0.5 flex items-start gap-1.5 text-sm text-warning">
                <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
                <span>
                  Check every morning is off, so the morning catch-up waits until it&apos;s on.{" "}
                  <a href="#daily" className={cn("font-semibold text-brand underline-offset-4 hover:underline", focusRing, "rounded-sm")}>
                    Turn it on
                  </a>
                </span>
              </p>
            )}
          </div>
          <Switch checked={on} readOnly={switchBusy} onCheckedChange={toggle} aria-labelledby={switchId} className="data-checked:bg-brand" />
        </div>
        <div className="flex items-center gap-4 rounded-xl border px-4 py-3">
          <div className="min-w-0 flex-1">
            <p id={draftId} className="text-sm font-semibold">
              Draft answers after tailoring
            </p>
            <p className="text-sm text-muted-foreground">
              {draft ? "On: once a job you save has its first resume, its written questions are drafted for you to read. Your answers and drafts are never replaced." : "Off: answers are drafted only when you press Draft answers on a job's page."}
            </p>
          </div>
          <Switch checked={draft} readOnly={draftBusy} onCheckedChange={toggleDraft} aria-labelledby={draftId} className="data-checked:bg-brand" />
        </div>
        <DaysField
          label="Morning catch-up"
          value={count}
          min={0}
          max={BATCH_MAX}
          onChange={changeCount}
          onBlur={saveCount}
          unit={count === 1 ? "resume" : "resumes"}
          hint="To apply jobs with no resume yet, oldest saved first. About 2 minutes each on your Claude plan; if it hits the usage limit, the rest wait. Saving a job always queues it."
        />
      </div>
      <p className="mt-3 text-sm text-muted-foreground" aria-live="polite">
        Right now: <span className="font-semibold text-foreground">{waiting}</span> {waiting === 1 ? "job" : "jobs"} in To apply {waiting === 1 ? "has" : "have"} no resume yet
        {takes > 0
          ? `; ${on && schedule.on ? "the next catch-up" : "Tailor my To apply list now"} takes ${takes === waiting ? (waiting === 1 ? "it" : "all of them") : `${takes} of them`}.`
          : "."}
      </p>
      {last && last.total > 0 && !live && (
        <p className="mt-1 text-sm text-muted-foreground">
          Last run: {last.startedOn === today ? "today" : formatDate(last.startedOn)}, {batchWhen(last)}. {batchHeadline(last)}.{" "}
          {batchStopped(last) && <span className={cn(!pause && "text-warning")}>{batchStopped(last)}</span>}
        </p>
      )}
      {pause && !live && (
        <p className="mt-1 flex items-start gap-2 text-sm">
          <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
          <span>
            <span className="font-semibold text-warning">Paused: Claude&apos;s usage limit was reached.</span> {pauseRest(pause)}
          </span>
        </p>
      )}
      <div className="mt-5 flex flex-col gap-2">
        <div>
          <Button
            variant="outline"
            onClick={() => {
              if (!blocked) startBatch()
            }}
            aria-disabled={blocked || undefined}
            aria-describedby={blockedBy ? reasonId : undefined}
            className={cn("w-full sm:w-auto", press, busyButton)}
          >
            {live || batchStarting ? <LoaderCircle className="animate-spin motion-reduce:animate-none" aria-hidden /> : <WandSparkles aria-hidden />}
            Tailor my To apply list now
          </Button>
        </div>
        <div aria-live="polite" className="text-sm">
          {live ? (
            <p className="font-semibold">
              {batchStep(live)}
              {state?.running && state.title && state.company ? <span className="font-normal text-muted-foreground"> · {state.title} at {state.company}</span> : null}
            </p>
          ) : blockedBy ? (
            <p id={reasonId} className="text-muted-foreground">
              {blockedBy}
            </p>
          ) : (
            <p className="text-muted-foreground">
              Tailors {takes === 1 ? "1 job" : `${takes} jobs`} in To apply now, oldest saved first, the same way the morning catch-up does. To apply shows how each one goes.{pause ? ` ${pauseByHand(pause)}` : ""}
            </p>
          )}
          {batchStartError && !live && (
            <p className="mt-1 flex items-start gap-2 text-warning">
              <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
              Couldn&apos;t start: {batchStartError.replace(/\.+$/, "")}.
            </p>
          )}
        </div>
      </div>
    </Card>
  )
}

/** How one source did on the last check: worked, some boards didn't answer, or nothing answered. */
function SourceResult({ source: s }: { source: SourceInfo }) {
  const c = s.check
  const board = s.key === "workday" ? "site" : "board"
  const boards = (n: number) => `${n} ${board}${n === 1 ? "" : "s"}`
  const found = (
    <>
      <span className="font-semibold text-foreground tabular-nums">{s.found.toLocaleString("en-US")}</span> found
    </>
  )
  /** Not every board is read in every check: "all 57 boards answered", or "57 of 61 boards read, all answered". */
  const answered = (n: number) => {
    if (s.boards !== null && n < s.boards) return `${n} of ${boards(s.boards)} read, ${n === 1 ? "and it" : n === 2 ? "both" : "all"} answered`
    return n === 1 ? `the ${board} answered` : `all ${boards(n)} answered`
  }
  if (c.state === "unchecked")
    return (
      <>
        <p className="mt-0.5 text-sm text-muted-foreground">Not checked on the last run</p>
        <Waiting source={s} />
      </>
    )
  if (c.state === "ok")
    return (
      <>
        <p className="mt-0.5 flex items-start gap-1.5 text-sm text-muted-foreground">
          <CircleCheck className="mt-0.5 size-4 shrink-0 text-success" aria-hidden />
          <span>
            {found} · {s.name === "Indeed" ? "the search worked" : answered(c.checked)}
          </span>
        </p>
        <PartlyRead source={s} />
        <Waiting source={s} />
      </>
    )
  /** Not every board was due, so say what the count is of. */
  const tried = s.boards !== null && c.checked < s.boards ? "tried " : ""
  const more = c.more ?? c.failed - c.problems.length
  return (
    <div className="mt-0.5 text-sm">
      <p className="flex items-start gap-1.5 text-warning">
        <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
        <span>
          {c.state === "partial" && <span className="text-muted-foreground">{found} · </span>}
          {c.state === "failed"
            ? s.name === "Indeed"
              ? "The search didn't work"
              : c.checked === 1
                ? `The ${board} didn't answer`
                : `None of the ${boards(c.checked)} ${tried}answered`
            : `${c.failed} of ${tried && "the "}${boards(c.checked)} ${tried}didn't answer`}
        </span>
      </p>
      {/* Indented to the text, past the icon (size-4 + gap-1.5), so they read as its detail. */}
      <ul className="mt-0.5 flex flex-col pl-5.5 text-muted-foreground">
        {c.problems.map((p, i) => (
          <li key={i} className="wrap-break-word">
            {s.name === "Indeed" ? p.error : `${p.name}: ${p.error}`}
          </li>
        ))}
        {more > 0 && <li>and {more} more</li>}
      </ul>
      <PartlyRead source={s} />
      <Waiting source={s} />
    </div>
  )
}

/** Companies the last check didn't get to. Nothing is wrong with them, so no warning colour. */
function Waiting({ source: s }: { source: SourceInfo }) {
  if (!s.waiting) return null
  const { names, more } = s.waiting
  const list = more ? `${names.join(", ")} and ${more} more` : names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : names[0]
  return (
    <p className="mt-0.5 flex items-start gap-1.5 text-sm text-muted-foreground">
      <Clock className="mt-0.5 size-4 shrink-0" aria-hidden />
      <span className="min-w-0 wrap-break-word">
        First in line for the next check: {list}
      </span>
    </p>
  )
}

/** Boards that answered but weren't read to the end, so the count isn't taken for everything they have. */
function PartlyRead({ source: s }: { source: SourceInfo }) {
  if (!s.partly?.length) return null
  return (
    <ul className="mt-0.5 flex flex-col gap-0.5 text-sm text-muted-foreground">
      {s.partly.map((p) => (
        <li key={p.name} className="flex items-start gap-1.5">
          <CircleDashed className="mt-0.5 size-4 shrink-0" aria-hidden />
          <span>
            {p.name} was read only in part: {p.error}
          </span>
        </li>
      ))}
    </ul>
  )
}

/** Companies whose site kept blocking us: when each is tried again by itself, and a button to do it sooner. */
function PausedCompanies({ companies, sourceOn, resume }: { companies: PausedCompany[]; sourceOn: boolean; resume?: SettingsWrites["resumeCompany"] }) {
  const { notify, today } = useLifecycle()
  const [busy, setBusy] = useState<number | null>(null)
  const list = useRef<HTMLUListElement>(null)
  const turnOn = (c: PausedCompany) => {
    if (!resume || busy !== null) return
    // The button goes away with its row: hand the focus to the source's own switch first.
    const next = list.current?.closest("li")?.querySelector<HTMLElement>("[role=switch]")
    setBusy(c.id)
    const failed = (where: string) => notify({ kind: "failed", headline: `Couldn't turn ${c.name} back on`, where, detail: "It's still paused", link: null })
    void resume({ id: c.id })
      .then((res) => {
        if (!res.ok) return failed(res.error)
        next?.focus()
        notify({
          kind: "refreshed",
          headline: `${c.name} back on`,
          where: sourceOn ? "included in the next check" : "checked once its source is on",
          detail: `Paused again if blocked ${BLOCKED_RUNS_TO_PAUSE} days in a row`,
          link: null,
        })
      })
      .catch(() => failed("the app didn't answer"))
      .finally(() => setBusy(null))
  }
  return (
    <ul ref={list} className="mt-2 flex flex-col gap-2">
      {companies.map((c) => (
        <li key={c.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 text-sm sm:flex-nowrap">
          <span className="flex min-w-0 items-start gap-1.5 text-muted-foreground">
            <CirclePause className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
            <span className="min-w-0 wrap-break-word">
              <span className="font-semibold text-foreground">{c.name}</span> is paused: its site kept blocking us.
              {sourceOn && <> We&apos;ll try again {c.again <= today ? "in the next check" : `on ${formatDate(c.again)}`}.</>}
            </span>
          </span>
          <Button variant="outline" size="sm" className={cn("shrink-0 max-sm:ml-5.5", press, busyButton)} aria-disabled={busy !== null || undefined} aria-label={`Turn back on ${c.name}`} onClick={() => turnOn(c)}>
            Turn back on
          </Button>
        </li>
      ))}
    </ul>
  )
}

function ResumePanel({ resume }: { resume: Resume }) {
  const noteId = useId()
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <div className="flex items-center gap-4 rounded-2xl border bg-card p-4">
          <span className="grid size-12 shrink-0 place-items-center rounded-xl bg-brand/10 text-brand">
            <FileText className="size-6" aria-hidden />
          </span>
          <div className="min-w-0 flex-1">
            <p className="font-semibold">{resume.fileName}</p>
            <p className="text-sm text-muted-foreground">
              Updated {formatDate(resume.uploadedOn)}
              {resume.pages ? ` · ${resume.pages} ${resume.pages === 1 ? "page" : "pages"}` : ""} · used to score every job
            </p>
          </div>
          <Button variant="outline" disabled aria-describedby={noteId}>
            <Upload aria-hidden /> Replace
          </Button>
        </div>
        <p id={noteId} className="text-sm text-muted-foreground">
          Coming later: for now the resume is rebuilt from your LaTeX resume with <code className="font-mono whitespace-nowrap">run_feed.py --sync-resume</code>.
        </p>
      </div>
      <div>
        <p className="text-sm font-bold">Skills we found ({resume.skills.length})</p>
        <p className="text-sm text-muted-foreground">Every match is scored against these skills.</p>
        <ul className="mt-3 flex flex-wrap gap-2">
          {resume.skills.map((s) => (
            <li key={s} className="inline-flex h-7 items-center rounded-full bg-muted px-3 text-sm font-medium">
              {s}
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}
