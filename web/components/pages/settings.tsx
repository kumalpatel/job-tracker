"use client"

/**
 * Settings: What to look for (filters + score cutoff), Untouched jobs (aging), Where jobs come
 * from, Your resume. Each shows a live "Right now: …" count where it changes the lists.
 *
 * The cutoff and aging rule change the lists live and are saved to the database. Experience,
 * places, remote and the source switches are shown read-only: the daily run doesn't read them yet.
 */
import { Check, FileText, Info, MapPin, RefreshCw, Upload } from "lucide-react"
import { useId, useState } from "react"

import { useLifecycle } from "@/components/app/lifecycle-provider"
import { PageHeader } from "@/components/app/page-parts"
import { shell, TIER_STYLE } from "@/components/app/styles"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Slider } from "@/components/ui/slider"
import { Switch } from "@/components/ui/switch"
import { formatDate } from "@/lib/format"
import { MAX_AGING_DAYS, tierOf } from "@/lib/lifecycle"
import type { Filters, Resume, SourceInfo } from "@/lib/types"
import { cn } from "@/lib/utils"

export function SettingsPage({ filters, sources, resume }: { filters: Filters; sources: SourceInfo[]; resume: Resume }) {
  const { cutoff, counts } = useLifecycle()
  return (
    <main className={cn(shell, "flex-1 pt-6 pb-16 md:pt-10")}>
      <PageHeader title="Settings">What to look for, how long untouched jobs stay, where jobs come from, and your resume.</PageHeader>

      <div className="grid items-start gap-6 md:gap-8 lg:grid-cols-2">
        <div className="flex flex-col gap-6 md:gap-8">
          <Card id="cutoff" title="What to look for" note="Every new job is checked against these before it reaches New matches.">
            <FiltersForm initial={filters} />
            <p className="mt-3 text-sm text-muted-foreground" aria-live="polite">
              Right now: <span className="font-semibold text-foreground">{counts.belowCutoff}</span> untouched{" "}
              {counts.belowCutoff === 1 ? "job scores" : "jobs score"} below {cutoff} and {counts.belowCutoff === 1 ? "is" : "are"} kept out of the list.
            </p>
          </Card>
          <Card id="resume" title="Your resume" note="The score on every job comes from this.">
            <ResumePanel resume={resume} />
          </Card>
        </div>
        <div className="flex flex-col gap-6 md:gap-8">
          <Untouched />
          <Card id="sources" title="Where jobs come from" note="The daily check reads these job boards.">
            <SourcesList initial={sources} />
          </Card>
        </div>
      </div>
    </main>
  )
}

function Card({ id, title, note, children }: { id: string; title: string; note: string; children: React.ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-h`} className="scroll-mt-20 rounded-3xl border bg-card p-5 md:p-6">
      <h2 id={`${id}-h`} className="text-2xl font-black tracking-tight">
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
        Right now: <span className="font-semibold text-foreground">{counts.newMatches}</span> in New matches,{" "}
        <span className="font-semibold text-foreground">{counts.older}</span> in Older, <span className="font-semibold text-foreground">{counts.hidden}</span> hidden.
      </p>
    </Card>
  )
}

const MAX_DAYS = MAX_AGING_DAYS

/** Digits only: "1e1", " 5" or "0x10" aren't a number of days, even though Number() reads them. */
const parseDays = (s: string | null): number | null => (s !== null && /^\d+$/.test(s) ? Number(s) : null)

function DaysField({ label, value, min, max, onChange, hint }: { label: string; value: number; min: number; max: number; onChange: (n: number) => void; hint: string }) {
  const id = useId()
  const hintId = useId()
  const errorId = useId()
  const [draft, setDraft] = useState<string | null>(null)
  const n = parseDays(draft)
  const invalid = draft !== null && !(n !== null && n >= min && n <= max)
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-xl border px-4 py-3">
      <div className="min-w-0">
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
      <div className="flex items-center gap-2">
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
          onBlur={() => setDraft(null)}
          className="w-16 text-center font-semibold tabular-nums"
        />
        <span className="text-sm text-muted-foreground">days</span>
      </div>
    </div>
  )
}

function FiltersForm({ initial }: { initial: Filters }) {
  const { cutoff, setCutoff } = useLifecycle()
  const t = TIER_STYLE[tierOf(cutoff)]

  return (
    <div className="flex flex-col gap-6">
      <NotUsedYet>Not used yet: the daily run doesn&apos;t read experience, places or remote.</NotUsedYet>

      <fieldset disabled>
        <legend className="mb-2 text-sm font-bold">Experience asked for</legend>
        <ul className="flex flex-wrap gap-2">
          {initial.levelOptions.map((l) => {
            const on = initial.levels.includes(l)
            return (
              <li
                key={l}
                className={cn(
                  "inline-flex h-8 items-center gap-1.5 rounded-full border bg-card px-3 text-sm font-medium",
                  on ? "text-foreground" : "text-muted-foreground",
                )}
              >
                {on && <Check className="size-3.5" aria-hidden />}
                {l}
                <span className="sr-only">{on ? " (included)" : " (not included)"}</span>
              </li>
            )
          })}
        </ul>
      </fieldset>

      <fieldset disabled>
        <legend className="mb-2 text-sm font-bold">Where</legend>
        <ul className="flex flex-wrap items-center gap-2">
          {initial.places.map((p) => (
            <li key={p} className="inline-flex h-8 items-center gap-1.5 rounded-full border bg-card px-3 text-sm">
              <MapPin className="size-3.5 text-muted-foreground" aria-hidden />
              {p}
            </li>
          ))}
        </ul>
        <label className="mt-3 flex items-center justify-between gap-4 rounded-xl border bg-card px-4 py-3">
          <span>
            <span className="block text-sm font-semibold">Include remote jobs (US)</span>
            <span className="block text-sm text-muted-foreground">{initial.remoteNote}</span>
          </span>
          <Switch checked={initial.includeRemote} disabled className="data-checked:bg-brand" />
        </label>
      </fieldset>

      <fieldset>
        <legend className="mb-1 text-sm font-bold">Score cutoff</legend>
        <p className="mb-3 text-sm text-muted-foreground">
          Untouched jobs scoring below this are kept out of the lists. They wait in Below your cutoff on New matches, and search still finds them.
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

function SourcesList({ initial }: { initial: SourceInfo[] }) {
  const { lastRun, relativeDay } = useLifecycle()
  const on = Object.fromEntries(initial.map((s) => [s.name, s.enabled]))
  const total = initial.filter((s) => on[s.name]).reduce((n, s) => n + s.found, 0)
  const noteId = useId()
  return (
    <div className="flex flex-col gap-4">
      <NotUsedYet>Not used yet: turning a source off doesn&apos;t change the run.</NotUsedYet>
      <p className="text-sm text-muted-foreground">
        Last checked {relativeDay(lastRun.date)} at {lastRun.time}: <span className="font-semibold text-foreground">{total} postings</span> found across the sources that are on.
      </p>
      <ul className="flex flex-col divide-y rounded-2xl border bg-card">
        {initial.map((s) => {
          const enabled = on[s.name]
          return (
            <li key={s.name} className="flex items-center gap-4 px-4 py-3">
              <div className="min-w-0 flex-1">
                <p className="font-semibold">{s.name}</p>
                <p className="text-sm text-muted-foreground">{s.what}</p>
                <p className="mt-0.5 text-sm">
                  {!enabled ? (
                    <span className="text-muted-foreground">Off: not checked</span>
                  ) : s.health === "slow" ? (
                    <span className="text-warning">{s.found} found today · slow to respond</span>
                  ) : (
                    <span className="text-muted-foreground">
                      <span className="font-semibold text-foreground tabular-nums">{s.found}</span> found today
                    </span>
                  )}
                </p>
              </div>
              <Switch checked={enabled} disabled aria-label={`Check ${s.name} every morning`} className="data-checked:bg-brand" />
            </li>
          )
        })}
      </ul>
      <div className="flex flex-col items-start gap-1">
        <Button variant="outline" disabled aria-describedby={noteId}>
          <RefreshCw aria-hidden /> Check all sources now
        </Button>
        <p id={noteId} className="text-sm text-muted-foreground">
          Coming later: checking from here arrives with Refresh.
        </p>
      </div>
    </div>
  )
}

/** A quiet line saying the controls below are shown but don't do anything yet. */
function NotUsedYet({ children }: { children: React.ReactNode }) {
  return (
    <p className="flex items-start gap-2 rounded-xl bg-muted px-3 py-2 text-sm text-muted-foreground">
      <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
      <span>{children}</span>
    </p>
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
      <div className="rounded-2xl border border-dashed p-4">
        <p className="text-sm font-semibold">Tailored resume and cover letter</p>
        <p className="text-sm text-muted-foreground">Coming later: a version of your resume and a cover letter written for each saved job.</p>
      </div>
    </div>
  )
}
