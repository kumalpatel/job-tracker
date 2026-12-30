"use client"

/**
 * Drafting on the job page's Application questions (DESIGN.md, Job page: Application questions): the Draft
 * answers button with its progress and what's in its way, an employer's rule about AI, the company's facts and
 * site, and a question's draft with where it came from. Nothing is sent to an employer.
 */
import { AlertTriangle, Building2, ChevronDown, ExternalLink, LoaderCircle, PenLine, ScrollText } from "lucide-react"
import Link from "next/link"
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import type { AiRule } from "@/lib/ai-rule"
import type { FormRead } from "@/lib/answers-shared"
import type { StartResult } from "@/lib/drafting"
import { ERROR_WORDS, hostOf, siteLine, stepWords, type Company, type Draft, type Drafting, type DraftingState, type NoDraft, type Source } from "@/lib/drafting-shared"
import { formatDate } from "@/lib/format"
import { jobHref } from "@/lib/routes"
import type { Job } from "@/lib/types"
import { cn } from "@/lib/utils"

import { useLifecycle } from "./lifecycle-provider"
import { useRefreshInPlace } from "./refresh-in-place"
import { busyButton, focusRing, press } from "./styles"

const POLL_MS = 2000
/** How often it looks whether a usage-limit pause is over. */
const PAUSE_POLL_MS = 20_000
/** After this many polls in a row with no answer, stop asking. */
const MAX_LOST = 10
const linkClass = cn("rounded-sm font-semibold text-brand underline-offset-4 hover:underline", focusRing)
const sentence = (s: string) => `${s[0].toUpperCase()}${s.slice(1).replace(/\.+$/, "")}.`

async function post(body: Record<string, unknown>): Promise<StartResult> {
  try {
    const r = await fetch("/api/drafting", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) })
    return (await r.json()) as StartResult
  } catch {
    return { ok: false, error: "the app didn't answer" }
  }
}

const IDLE: Drafting = { running: null, last: null, other: null, tailoring: null, pause: null, rule: null, company: null }

/** Follows this job's drafting while it goes (or while something else is in its way), says how it ended, and reloads in place. */
export function useDrafting(job: Job, given: Drafting | null) {
  const initial = given ?? IDLE
  const L = useLifecycle()
  const { refresh } = useRefreshInPlace()
  const [state, setState] = useState<DraftingState>(initial)
  // "asking" until the app has answered: what it reads before that is still the run before this one.
  const [starting, setStarting] = useState<"asking" | "started" | null>(null)
  const [error, setError] = useState<string | null>(null)
  // The server's copy wins whenever the page reloads.
  const [seen, setSeen] = useState(initial)
  if (seen !== initial) {
    setSeen(initial)
    setState(initial)
  }
  const asking = starting === "asking"
  const going = starting !== null || !!state.running
  const waiting = !going && (state.other !== null || state.tailoring !== null || (!!state.waiting && state.pause === null))
  const inLine = !!state.waiting
  const paused = !going && !waiting && state.pause !== null
  useEffect(() => {
    if (asking || (!going && !waiting && !paused)) return
    let stop = false
    let lost = 0
    const tick = async () => {
      let next: DraftingState | null = null
      try {
        const r = await fetch(`/api/drafting?job=${encodeURIComponent(job.id)}`, { cache: "no-store" })
        if (r.ok) next = (await r.json()) as DraftingState
      } catch {
        // Try again on the next tick.
      }
      if (stop) return
      if (!next) {
        if (++lost < MAX_LOST) return
        stop = true
        window.clearInterval(timer)
        setStarting(null)
        setState((s) => ({ ...s, running: null }))
        setError("The app stopped answering. Reload the page to see where it is.")
        return
      }
      lost = 0
      setState(next)
      // Its turn came and went between two looks, or there was nothing left to draft.
      if (!going && inLine && !next.waiting && !next.running) return refresh()
      if (!going || next.running) return
      if (next.waiting) return setStarting(null)
      setStarting(null)
      const { last } = next
      const where = `${job.title} at ${job.company}`
      if (!last || last.error) L.notify({ kind: "failed", headline: "Drafting didn't finish", where: job.company, detail: last?.made ? "What was finished is kept" : "What was there is kept", link: null, news: true })
      else if (!last.made) L.notify({ kind: "refreshed", headline: "No new drafts", where: "each question says why", detail: where, link: null, news: true })
      else L.notify({ kind: "refreshed", headline: "Ready to read", where: `${last.made} ${last.made === 1 ? "question" : "questions"}${last.none ? `, ${last.none} without a draft` : ""}`, detail: where, link: null, news: true })
      refresh()
    }
    const timer = window.setInterval(tick, paused ? PAUSE_POLL_MS : POLL_MS)
    return () => {
      stop = true
      window.clearInterval(timer)
    }
  }, [asking, going, waiting, paused, inLine, job.id, job.title, job.company, L, refresh])

  const start = useCallback(async () => {
    setStarting("asking")
    setError(null)
    const r = await post({ do: "start", jobId: job.id })
    if (r.ok) return setStarting("started")
    // Something else may have started since the page loaded, in another tab say: follow that instead.
    try {
      const now = await fetch(`/api/drafting?job=${encodeURIComponent(job.id)}`, { cache: "no-store" })
      if (now.ok) {
        const next = (await now.json()) as DraftingState
        setState(next)
        if (next.running || next.other || next.tailoring !== null || next.pause) return setStarting(null)
      }
    } catch {
      // The reason below says it.
    }
    setStarting(null)
    setError(`Couldn't start: ${r.error.replace(/\.+$/, "")}.`)
  }, [job.id])
  return { state, going, error, start }
}

export type Drafts = ReturnType<typeof useDrafting> & { rule: Drafting["rule"]; /** Questions without a draft, and with one. */ toDraft: number; drafted: number }
/** Notes instead of a first draft: the employer's rule covers applying, or doesn't say. */
export const pointsOnly = (rule: AiRule | null | undefined) => !!rule && !rule.interviewsOnly

export function DraftButton({ d, className }: { d: Drafts; className?: string }) {
  const { state, going, start, toDraft } = d
  const points = pointsOnly(d.rule)
  const wrap = useRef<HTMLDivElement>(null)
  // Focus on the button goes to the card's title when the button goes.
  useLayoutEffect(() => {
    const el = wrap.current
    return () => {
      if (el?.contains(document.activeElement)) requestAnimationFrame(() => document.getElementById("questions-title")?.focus({ preventScroll: true }))
    }
  }, [])
  const blocked = going || !!state.other || state.tailoring !== null || !!state.pause
  const labels = points ? ["Get points", "Get points again"] : ["Draft answers", "Draft again"]
  return (
    <div ref={wrap} className={cn("flex", className)}>
      <Button variant="outline" size="lg" onClick={() => !blocked && void start()} aria-disabled={blocked || undefined} className={cn("flex-1", press, busyButton)}>
        {/* Always as wide as the label it changes to, so it keeps its width. */}
        <span className="grid place-items-center">
          {[labels[toDraft ? 0 : 1], "Working…"].map((l) => (
            <span key={l} className="invisible col-start-1 row-start-1 inline-flex items-center gap-2" aria-hidden>
              <PenLine />
              {l}
            </span>
          ))}
          <span className="col-start-1 row-start-1 inline-flex items-center gap-2">
            <PenLine aria-hidden />
            {going ? "Working…" : labels[toDraft ? 0 : 1]}
          </span>
        </span>
      </Button>
    </div>
  )
}

/** What the button does, its progress, how the last run ended, and what's in its way. */
export function DraftStatus({ job, d }: { job: Job; d: Drafts }) {
  const { state, going, error, toDraft } = d
  const { running, last, other, tailoring, pause } = state
  const points = pointsOnly(d.rule)
  const failed = !going && !state.waiting && last?.error ? last.error : null
  const kept = last?.made ? "What it finished is below." : "Nothing below was changed."
  return (
    <div className="flex flex-col gap-2">
      <p className="text-sm text-muted-foreground">
        {toDraft
          ? `${points ? "Points" : "Drafts"} for ${toDraft} ${toDraft === 1 ? "question" : "questions"}, from your library and the company's website, fact-checked. Usually under a minute.`
          : `${points ? "Gets" : "Writes"} them all again. Answers you've saved stay as they are.`}
      </p>
      <div aria-live="polite" className={cn("flex flex-col gap-1 empty:hidden", state.waiting && !going && "min-h-17 sm:min-h-12")}>
        {/* In line, it's already as tall as when it starts, so the questions don't move by themselves. */}
        {going && (
          <>
            <p className="flex items-center gap-2 font-bold">
              <LoaderCircle className="size-4 shrink-0 animate-spin text-muted-foreground motion-reduce:animate-none" aria-hidden />
              {stepWords(running?.step ?? "starting", running?.rewrite ?? 0, points)}
            </p>
            <p className="text-sm text-muted-foreground">{running?.startedTime ? `Started at ${running.startedTime}. ` : ""}You can leave this page; it keeps going.</p>
          </>
        )}
        {!going && other && (
          <p className="text-sm wrap-anywhere text-muted-foreground">
            One at a time: drafting answers for {other.title} at {other.company}.{" "}
            <Link href={`${jobHref(other.jobId)}#questions`} className={linkClass}>
              Open that job
            </Link>
          </p>
        )}
        {!going && tailoring !== null && <p className="text-sm wrap-anywhere text-muted-foreground">One at a time: tailoring a resume{tailoring ? ` for ${tailoring}` : ""}. You can draft once it&apos;s done.</p>}
        {!going && state.waiting && (
          <p className="text-sm text-muted-foreground">
            {pause ? `In line to be drafted by itself. Claude's usage limit was reached, so it goes on after ${pause.at}.` : other || tailoring !== null ? "This job is in line to be drafted by itself after that." : "In line to be drafted by itself. You can also start it now."}
          </p>
        )}
        {!going && pause && !state.waiting && <p className="text-sm text-muted-foreground">Claude&apos;s usage limit was reached. You can draft again after {pause.at}.</p>}
        {!going && !state.waiting && last?.left && toDraft > 0 && job.status !== "saved" && <p className="text-sm text-muted-foreground">Drafting stopped when you moved this job out of To apply. {kept}</p>}
        {error && <Warning>{error}</Warning>}
      </div>
      {failed && !error && !(failed === "limit" && !pause) && (
        <div className="rounded-2xl bg-warning/10 p-3 text-sm">
          <p className="flex items-start gap-2 font-bold text-warning">
            <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
            Drafting didn&apos;t finish
          </p>
          <p className="mt-1">
            {ERROR_WORDS[failed]} {kept}
          </p>
        </div>
      )}
    </div>
  )
}

/** A saved Greenhouse job's form: when it was read, and reading it again. */
export function FormLine({ job, form }: { job: Job; form: FormRead }) {
  const L = useLifecycle()
  const { refresh } = useRefreshInPlace()
  const [busy, setBusy] = useState(false)
  const read = async () => {
    if (busy) return
    setBusy(true)
    const r = await post({ do: "form", jobId: job.id })
    setBusy(false)
    if (r.ok) L.notify({ kind: "refreshed", headline: "Form read", where: "its questions are up to date", detail: `${job.title} at ${job.company}`, link: null })
    else L.notify({ kind: "failed", headline: "Couldn't read the form", where: r.error, detail: "Nothing was changed", link: null })
    refresh()
  }
  const trouble = form.state === "gone" ? "The posting is no longer on Greenhouse." : form.state === "failed" ? "The Greenhouse form couldn't be read." : null
  return (
    <div className="flex flex-wrap items-center gap-x-2 text-sm text-muted-foreground">
      {trouble && (
        <p className="flex items-center gap-2 font-semibold text-warning">
          <AlertTriangle className="size-4 shrink-0" aria-hidden />
          {trouble}
        </p>
      )}
      <p>{form.state === "read" ? `Greenhouse form read ${formatDate(form.on!)}.` : form.state === "unread" ? "Its Greenhouse form hasn't been read yet." : form.on ? `The questions are from ${formatDate(form.on)}.` : "Paste its questions instead."}</p>
      <button type="button" onClick={() => void read()} aria-disabled={busy || undefined} className={cn(linkClass, busyButton, "inline-flex min-h-9 items-center")}>
        {busy ? "Reading…" : form.state === "unread" ? "Read it now" : "Check again"}
      </button>
    </div>
  )
}

function Warning({ children }: { children: React.ReactNode }) {
  return (
    <p className="flex items-start gap-2 text-sm text-warning">
      <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
      <span>{children}</span>
    </p>
  )
}

function Out({ href, quiet = false, children }: { href: string; quiet?: boolean; children: React.ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className={cn(quiet ? cn("rounded-sm text-xs text-muted-foreground underline-offset-4 hover:underline", focusRing) : linkClass, "inline-flex items-center gap-1 wrap-anywhere")}>
      {children}
      <ExternalLink className="size-3.5 shrink-0" aria-hidden />
      <span className="sr-only">(opens in a new tab)</span>
    </a>
  )
}

export function RuleNote({ company, rule }: { company: string; rule: AiRule }) {
  return (
    <div className="mt-4 rounded-2xl border p-4">
      <h3 className="flex items-center gap-2 font-bold">
        <ScrollText className="size-4 shrink-0 text-muted-foreground" aria-hidden />
        {company} has a rule about using AI
      </h3>
      <blockquote className="mt-1 text-sm wrap-anywhere">“{rule.quote}”</blockquote>
      <p className="mt-1 text-sm text-muted-foreground">
        {rule.interviewsOnly ? "It covers interviews, not your application, so drafts are fine here." : "So you get facts and points here, not a first draft."} {rule.url && <Out href={rule.url}>{rule.link}</Out>}
      </p>
    </div>
  )
}

/** What the company's own site says, when it was read, and a way to give its link. `asked`: a question needs one. */
export function CompanyFacts({ job, company, asked }: { job: Job; company: Company | null; asked: boolean }) {
  const L = useLifecycle()
  const { refresh } = useRefreshInPlace()
  const id = useId()
  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const change = useRef<HTMLButtonElement>(null)
  const title = useRef<HTMLHeadingElement>(null)
  if (!company && !asked) return null
  const form = editing || !company
  const close = () => {
    setEditing(false)
    setError(null)
    // Back to the button once it's there again.
    requestAnimationFrame(() => (change.current ?? title.current)?.focus({ preventScroll: true }))
  }
  const save = async (e: React.FormEvent) => {
    e.preventDefault()
    if (busy) return
    if (!text.trim()) return setError("Paste the company's web address.")
    setBusy(true)
    const r = await post({ do: "site", jobId: job.id, url: text })
    setBusy(false)
    if (!r.ok) return setError(sentence(r.error))
    L.notify({ kind: "refreshed", headline: "Saved", where: `${job.company}'s website`, detail: "It's read the next time you draft", link: null })
    setText("")
    close()
    refresh()
  }
  return (
    <div className="mt-4 rounded-2xl border p-4" data-hold="company-facts">
      <h3 ref={title} tabIndex={-1} className="flex items-center gap-2 font-bold outline-none">
        <Building2 className="size-4 shrink-0 text-muted-foreground" aria-hidden />
        About {job.company}
      </h3>
      <p className="mt-1 text-sm text-muted-foreground">
        {company ? (
          <>
            {siteLine(company)} {company.readOn ? `Read ${formatDate(company.readOn)}.` : company.triedOn ? `Tried ${formatDate(company.triedOn)}.` : ""}
          </>
        ) : (
          "The posting doesn't name its website, and nothing is guessed. Add the link to draft questions about the company."
        )}
      </p>
      {form ? (
        <form onSubmit={save} className="mt-3 flex flex-col gap-2">
          <Label htmlFor={`${id}-u`}>{job.company}&apos;s own website</Label>
          <div className="flex flex-col gap-2 sm:flex-row">
            <Input
              id={`${id}-u`}
              ref={editing ? focusStill : undefined}
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Escape" && company) close()
              }}
              inputMode="url"
              autoComplete="off"
              placeholder="example.com"
              aria-invalid={!!error || undefined}
              aria-describedby={error ? `${id}-e` : undefined}
              className="sm:max-w-80"
            />
            <div className="flex gap-2">
              <Button type="submit" variant="outline" aria-disabled={busy || undefined} className={cn(press, busyButton)}>
                Save link
              </Button>
              {company && (
                <Button type="button" variant="ghost" onClick={close} className={press}>
                  Cancel
                </Button>
              )}
            </div>
          </div>
          {error && (
            <div id={`${id}-e`} role="alert">
              <Warning>{error}</Warning>
            </div>
          )}
        </form>
      ) : (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          {company.facts.length > 0 && (
            <Button variant="outline" onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-controls={`${id}-f`} className={press}>
              {open ? "Hide facts" : "Show facts"}
              <ChevronDown className={cn("transition-transform motion-reduce:transition-none", open && "rotate-180")} aria-hidden />
            </Button>
          )}
          <Button
            ref={change}
            variant="ghost"
            onClick={() => {
              setText(pathOf(company.url))
              setEditing(true)
            }}
            className={press}
          >
            Change link
          </Button>
        </div>
      )}
      <ul id={`${id}-f`} hidden={!open || form} className="mt-3 flex flex-col gap-3 text-sm">
        {grouped(company?.facts ?? [], (f) => f.about).map(([about, facts]) => (
          <li key={about}>
            <span className="font-semibold">{about}</span>
            <ul className="mt-1 flex list-disc flex-col gap-1 pl-5">
              {facts.map((f) => (
                <li key={`${f.url}|${f.sentence}`} className="wrap-anywhere">
                  {f.sentence} <Page url={f.url} />
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
    </div>
  )
}

const focusStill = (el: HTMLInputElement | null) => el?.focus({ preventScroll: true })
/** "acme.com/about" */
const pathOf = (url: string) => {
  const path = new URL(url).pathname.replace(/\/$/, "")
  return `${hostOf(url)}${path}`
}

/** In the order each heading first comes up. */
function grouped<T>(items: T[], heading: (item: T) => string): [string, T[]][] {
  const groups = new Map<string, T[]>()
  for (const item of items) groups.set(heading(item), [...(groups.get(heading(item)) ?? []), item])
  return [...groups]
}

/** The page a sentence is on: quiet, since many show at once. */
const Page = ({ url }: { url: string }) => (
  <Out href={url} quiet>
    {pathOf(url)}
  </Out>
)

const WHY: Record<Exclude<NoDraft, "fact_check">, string> = {
  personal: "No draft: this looks legal or personal, so it's yours to answer.",
  fact: "No draft: only you know this one.",
  no_site: "No draft yet: it needs the company's website. Add the link above and try again.",
  no_facts: "No draft: the company's website gave nothing to go on, and nothing is guessed. A different link may help.",
}

/**
 * A question's draft (or notes, or why there's none) and where it came from. `writing`: over the answer box,
 * which holds a draft's text itself, so only what helps you change it shows.
 */
export function DraftView({ draft, writing = false }: { draft: Draft; writing?: boolean }) {
  if (draft.kind === "none")
    return draft.why === "fact_check" ? (
      <div className="text-sm text-muted-foreground">
        <p>No draft: after two rewrites it still said something your library or the company&apos;s website doesn&apos;t back up.</p>
        {draft.problems.length > 0 && (
          <ul className="mt-1 list-disc pl-5">
            {draft.problems.map((p) => (
              <li key={p} className="wrap-anywhere">
                {sentence(p)}
              </li>
            ))}
          </ul>
        )}
      </div>
    ) : (
      <p className="text-sm text-muted-foreground">{WHY[draft.why]}</p>
    )
  return (
    <div className="flex flex-col gap-2">
      {draft.kind === "points" ? (
        <ul className="list-disc pl-5 text-sm">
          {draft.text.split("\n").map((p) => (
            <li key={p} className="wrap-anywhere">
              {p}
            </li>
          ))}
        </ul>
      ) : (
        !writing && <p className="text-sm whitespace-pre-line wrap-anywhere">{draft.text}</p>
      )}
      {draft.tryFirst && (
        <p className="rounded-xl bg-muted px-4 py-3 text-sm wrap-anywhere">
          <span className="font-semibold">Before you send it: </span>
          {draft.tryFirst}
        </p>
      )}
      <Sources draft={draft} />
    </div>
  )
}

/** Always says where from; the sentences themselves open under it. */
function Sources({ draft }: { draft: Extract<Draft, { sources: Source[] }> }) {
  const [open, setOpen] = useState(false)
  const id = useId()
  const names = [...new Set(draft.sources.map((s) => (s.kind === "company" ? hostOf(s.url) : s.label)))]
  return (
    <div>
      <p className="text-xs text-muted-foreground wrap-anywhere">
        {draft.kind === "points" ? "Points" : "Draft"} from {formatDate(draft.on)}, fact-checked. From: {names.join(" · ")}
      </p>
      <Button variant="ghost" size="sm" onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-controls={id} className={cn("mt-1 -ml-2.5 text-muted-foreground", press)}>
        {open ? "Hide sources" : `Show ${draft.sources.length} ${draft.sources.length === 1 ? "source" : "sources"}`}
        <ChevronDown className={cn("transition-transform motion-reduce:transition-none", open && "rotate-180")} aria-hidden />
      </Button>
      <ul id={id} hidden={!open} className="my-2 flex flex-col gap-3 border-l pl-4 text-sm">
        {grouped(draft.sources, (s) => (s.kind === "library" ? `Your library: ${s.label}` : s.label)).map(([from, sources]) => (
          <li key={from}>
            <span className="font-semibold">{from}</span>
            <ul className="mt-1 flex list-disc flex-col gap-1 pl-5">
              {sources.map((s, i) => (
                <li key={i} className="wrap-anywhere">
                  {s.text}{" "}
                  {s.kind === "company" && (
                    <span className="text-xs text-muted-foreground">
                      <Page url={s.url} />, read {formatDate(s.on)}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
    </div>
  )
}
