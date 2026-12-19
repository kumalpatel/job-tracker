"use client"

/**
 * Settings: What to look for (filters + score cutoff), Untouched jobs (aging), Where jobs come
 * from, Your resume. Each shows a live "Right now: …" count where it changes the lists.
 *
 * The cutoff and aging rule change the lists live (they're in the lifecycle store). The other
 * controls are local to this page until settings are saved to the database.
 */
import { Check, FileText, MapPin, Plus, RefreshCw, Upload, X } from "lucide-react"
import { useId, useState } from "react"

import { useLifecycle } from "@/components/app/lifecycle-provider"
import { PageHeader } from "@/components/app/page-parts"
import { focusRing, press, shell, TIER_STYLE } from "@/components/app/styles"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Slider } from "@/components/ui/slider"
import { Switch } from "@/components/ui/switch"
import { formatDate } from "@/lib/format"
import { tierOf } from "@/lib/lifecycle"
import type { Family, Filters, Resume, SourceInfo } from "@/lib/types"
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

const MAX_DAYS = 60

function DaysField({ label, value, min, max, onChange, hint }: { label: string; value: number; min: number; max: number; onChange: (n: number) => void; hint: string }) {
  const id = useId()
  const hintId = useId()
  const errorId = useId()
  const [draft, setDraft] = useState<string | null>(null)
  const n = Number(draft)
  const invalid = draft !== null && !(draft !== "" && Number.isInteger(n) && n >= min && n <= max)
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
        <Input
          id={id}
          type="number"
          inputMode="numeric"
          min={min}
          max={max}
          aria-describedby={invalid ? `${hintId} ${errorId}` : hintId}
          aria-invalid={invalid || undefined}
          value={draft ?? String(value)}
          onChange={(e) => {
            setDraft(e.target.value)
            const n = Number(e.target.value)
            if (e.target.value !== "" && Number.isInteger(n) && n >= min && n <= max) onChange(n)
          }}
          onBlur={() => setDraft(null)}
          className="w-20 text-right tabular-nums"
        />
        <span className="text-sm text-muted-foreground">days</span>
      </div>
    </div>
  )
}

const ROLE_FAMILIES: { id: Family; label: string; hint: string }[] = [
  { id: "software", label: "Software engineering", hint: "Frontend, backend, full-stack, platform" },
  { id: "data", label: "Data", hint: "Analyst, analytics engineer, data engineer, BI" },
]

function FiltersForm({ initial }: { initial: Filters }) {
  const { cutoff, setCutoff } = useLifecycle()
  const [families, setFamilies] = useState<Family[]>(initial.families)
  const [levels, setLevels] = useState<string[]>(initial.levels)
  const [places, setPlaces] = useState(initial.places)
  const [remote, setRemote] = useState(initial.includeRemote)
  const t = TIER_STYLE[tierOf(cutoff)]

  return (
    <div className="flex flex-col gap-6">
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-2 text-sm font-bold">Kinds of role</legend>
        {ROLE_FAMILIES.map((f) => (
          <label key={f.id} className="flex cursor-pointer items-start gap-3 rounded-xl border bg-card px-4 py-3 transition-colors hover:bg-muted/60">
            <Checkbox
              checked={families.includes(f.id)}
              onCheckedChange={(v) => setFamilies((x) => (v ? [...x, f.id] : x.filter((y) => y !== f.id)))}
              className="mt-0.5"
            />
            <span>
              <span className="block text-sm font-semibold">{f.label}</span>
              <span className="block text-sm text-muted-foreground">{f.hint}</span>
            </span>
          </label>
        ))}
      </fieldset>

      <fieldset>
        <legend className="mb-2 text-sm font-bold">Experience asked for</legend>
        <div className="flex flex-wrap gap-2">
          {initial.levelOptions.map((l) => {
            const pressed = levels.includes(l)
            return (
              <button
                key={l}
                type="button"
                aria-pressed={pressed}
                onClick={() => setLevels((x) => (pressed ? x.filter((y) => y !== l) : [...x, l]))}
                className={cn(
                  "inline-flex h-8 items-center gap-1.5 rounded-full border px-3 text-sm font-medium transition-all",
                  focusRing,
                  press,
                  pressed ? "border-brand bg-brand/10 text-brand" : "bg-card text-muted-foreground hover:text-foreground",
                )}
              >
                {pressed && <Check className="size-3.5" aria-hidden />}
                {l}
              </button>
            )
          })}
        </div>
      </fieldset>

      <fieldset>
        <legend className="mb-2 text-sm font-bold">Where</legend>
        <div className="flex flex-wrap items-center gap-2">
          {places.map((p) => (
            <span key={p} className="inline-flex h-8 items-center gap-1.5 rounded-full border bg-card pr-1 pl-3 text-sm">
              <MapPin className="size-3.5 text-muted-foreground" aria-hidden />
              {p}
              <Button variant="ghost" size="icon-xs" aria-label={`Remove ${p}`} onClick={() => setPlaces((x) => x.filter((y) => y !== p))} className={cn("rounded-full", press)}>
                <X aria-hidden />
              </Button>
            </span>
          ))}
          <Button variant="ghost" size="sm" className={cn("rounded-full", press)}>
            <Plus aria-hidden /> Add a place
          </Button>
        </div>
        <label className="mt-3 flex items-center justify-between gap-4 rounded-xl border bg-card px-4 py-3">
          <span>
            <span className="block text-sm font-semibold">Include remote jobs (US)</span>
            <span className="block text-sm text-muted-foreground">{initial.remoteNote}</span>
          </span>
          <Switch checked={remote} onCheckedChange={setRemote} className="data-checked:bg-brand" />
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
  const [on, setOn] = useState<Record<string, boolean>>(() => Object.fromEntries(initial.map((s) => [s.name, s.enabled])))
  const total = initial.filter((s) => on[s.name]).reduce((n, s) => n + s.found, 0)
  return (
    <div className="flex flex-col gap-4">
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
              <Switch
                checked={enabled}
                onCheckedChange={(v) => setOn((o) => ({ ...o, [s.name]: v }))}
                aria-label={`Check ${s.name} every morning`}
                className="data-checked:bg-brand"
              />
            </li>
          )
        })}
      </ul>
      <Button variant="outline" className={cn("self-start", press)}>
        <RefreshCw aria-hidden /> Check all sources now
      </Button>
    </div>
  )
}

function ResumePanel({ resume }: { resume: Resume }) {
  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center gap-4 rounded-2xl border bg-card p-4">
        <span className="grid size-12 shrink-0 place-items-center rounded-xl bg-brand/10 text-brand">
          <FileText className="size-6" aria-hidden />
        </span>
        <div className="min-w-0 flex-1">
          <p className="font-semibold">{resume.fileName}</p>
          <p className="text-sm text-muted-foreground">
            Uploaded {formatDate(resume.uploadedOn)} · {resume.pages} {resume.pages === 1 ? "page" : "pages"} · used to score every job
          </p>
        </div>
        <Button variant="outline" className={press}>
          <Upload aria-hidden /> Replace
        </Button>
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
