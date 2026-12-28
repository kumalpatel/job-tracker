"use client"

/**
 * One bar per application, from the day you applied to Today, over the last 6 weeks. Past stages
 * are faded, only the current stage is solid. Every bar names its current stage: inside the bar,
 * growing leftwards over the faded past when the word doesn't fit, never past Today. Older bars are
 * clipped at the left edge and say "Applied since Oct 6". The whole row opens the job page.
 */
import { ChevronLeft, X } from "lucide-react"
import Link from "next/link"
import { createContext, useContext, useEffect, useRef, useState } from "react"

import { dayNumber, formatDate, isoFromDay, monthName } from "@/lib/format"
import { isExit, STATUS_LABEL, type From, type ListFilter } from "@/lib/lifecycle"
import { jobHref } from "@/lib/routes"
import type { Job, Status } from "@/lib/types"
import { cn } from "@/lib/utils"

import { DegreeNote } from "./job-parts"
import { useLifecycle } from "./lifecycle-provider"
import { JustMoved } from "./status"
import { focusRing, STATUS_STYLE } from "./styles"

/** How far back the timeline reaches. Fixed for now (no zoom). */
export const TIMELINE_DAYS = 42

/** Rough width of a label at text-xs semibold, plus padding. Good enough to choose inside vs before. */
const need = (s: string) => s.length * 6.6 + 18

type Seg = { status: Status; from: number; to: number }

/** A job's application history as day ranges, starting at the first Applied. */
export function segmentsOf(j: Pick<Job, "history">, today: string): { segs: Seg[]; closedOn?: number } {
  const all = j.history.filter((e) => e.status !== "new")
  const firstApplied = all.findIndex((e) => e.status === "applied")
  const events = firstApplied > 0 ? all.slice(firstApplied) : all
  const end = dayNumber(today)
  const segs: Seg[] = []
  let closedOn: number | undefined
  events.forEach((e, i) => {
    const from = dayNumber(e.date)
    if (isExit(e.status)) {
      closedOn = from
      return
    }
    const next = events[i + 1]
    const to = next ? dayNumber(next.date) : end
    segs.push({ status: e.status, from, to: Math.min(Math.max(to, from), end) })
  })
  return { segs, closedOn }
}

export type Range = { start: number; end: number }

/** The last 6 weeks, ending today. */
export const rangeFor = (today: string): Range => ({ start: dayNumber(today) - TIMELINE_DAYS, end: dayNumber(today) })

const Ctx = createContext<{ range: Range; width: number; today: number }>({ range: { start: 0, end: 1 }, width: 0, today: 1 })

const LABEL_COL = "md:w-64 md:shrink-0 xl:w-72"

/** Axis + rows share one measured bar width, so labels go inside a bar only when they fit. */
export function TimelineFrame({ children }: { children: React.ReactNode }) {
  const { today: todayIso } = useLifecycle()
  const range = rangeFor(todayIso)
  const today = range.end
  const ref = useRef<HTMLSpanElement>(null)
  const [width, setWidth] = useState(0)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  const span = range.end - range.start
  const pct = (d: number) => ((d - range.start) / span) * 100
  const months: { day: number; label: string }[] = []
  const [y0, m0] = isoFromDay(range.start).split("-").map(Number)
  for (let k = 1; k < 12; k++) {
    const m = (m0 - 1 + k) % 12
    const y = y0 + Math.floor((m0 - 1 + k) / 12)
    const day = dayNumber(`${y}-${String(m + 1).padStart(2, "0")}-01`)
    if (day >= range.end) break
    months.push({ day, label: monthName(m) })
  }
  return (
    <Ctx.Provider value={{ range, width, today }}>
      {/* Every label sits on one centre line, with the same space above and below it. */}
      <div className="flex items-center gap-4 border-b px-5 py-2 md:px-6" aria-hidden>
        <span className={cn(LABEL_COL, "hidden text-xs font-bold text-muted-foreground md:block")}>Job and where it stands</span>
        <span ref={ref} className="relative h-6 w-full md:flex-1">
          <span className="absolute inset-y-0 left-0 flex items-center text-xs font-semibold text-muted-foreground">{formatDate(isoFromDay(range.start))}</span>
          {months
            .filter((m) => pct(m.day) > 12 && pct(m.day) < 82)
            .map((m) => (
              <span
                key={m.day}
                className="absolute inset-y-0 flex items-center border-l pl-1.5 text-xs font-semibold text-muted-foreground"
                style={{ left: `${pct(m.day)}%` }}
              >
                {m.label}
              </span>
            ))}
          <span className="absolute inset-y-0 right-0 flex items-center">
            <span className="rounded-full bg-brand px-2 py-0.5 text-xs font-bold text-brand-foreground">Today</span>
          </span>
        </span>
      </div>
      {children}
    </Ctx.Provider>
  )
}

/** Plain-words "where it stands": "Interviewing since Dec 8 · Tech screen Mon". */
function Stands({ job }: { job: Job }) {
  const exited = isExit(job.status)
  const since = job.history[job.history.length - 1].date
  return (
    <span className="truncate text-xs" title={job.next}>
      <span className={cn("font-bold", STATUS_STYLE[job.status].text)}>{exited ? (job.closedReason ?? STATUS_LABEL[job.status]) : STATUS_LABEL[job.status]}</span>
      <span className="text-muted-foreground">
        {" "}
        {exited ? formatDate(since) : `since ${formatDate(since)}`}
        {job.next ? ` · ${job.next}` : ""}
      </span>
    </span>
  )
}

export function TimelineRow({ job, from, filter }: { job: Job; from: From; filter?: ListFilter | null }) {
  const { range, width, today } = useContext(Ctx)
  const { recent, today: todayIso } = useLifecycle()
  const r = recent[job.id]
  const just = r && r.kind !== "undo" ? (r.to === "applied" ? "Just applied" : "Just moved") : null
  const span = range.end - range.start
  const pct = (d: number) => ((Math.max(d, range.start) - range.start) / span) * 100
  const px = (days: number) => (days / span) * width
  const { segs, closedOn } = segmentsOf(job, todayIso)
  const shown = segs.filter((s) => s.to > range.start)
  const exited = isExit(job.status)
  const summary = segs.map((s) => `${STATUS_LABEL[s.status]} from ${formatDate(isoFromDay(s.from))}`).join(", ")

  // The current stage is one solid pill that ends at Today (or the day it closed) and always holds
  // its word: if the stage is too short for the word, the pill grows leftwards over the faded past.
  const lastSeg = shown[shown.length - 1]
  const endDay = exited ? (closedOn ?? today) : today
  const anchorWord = exited
    ? (job.closedReason ?? "Closed")
    : lastSeg
      ? lastSeg.from < range.start
        ? `${STATUS_LABEL[lastSeg.status]} since ${formatDate(isoFromDay(lastSeg.from))}`
        : STATUS_LABEL[lastSeg.status]
      : ""
  const anchorStatus: Status = exited ? "closed" : (lastSeg?.status ?? "applied")
  const naturalStart = exited ? endDay : lastSeg ? Math.max(lastSeg.from, range.start) : endDay
  const needDays = width > 0 ? ((need(anchorWord) + (exited ? 16 : 0)) / width) * span : 0
  // A closed bar near the left edge may grow rightwards to fit its reason, but never past Today.
  const pillEnd = exited ? Math.min(today, Math.max(endDay, range.start + needDays)) : today
  const pillStart = Math.max(range.start, Math.min(naturalStart, pillEnd - needDays))
  const past = exited ? shown : shown.slice(0, -1)
  const showPill = !!anchorWord && (shown.length > 0 || !exited) && endDay >= range.start

  return (
    <li>
      <Link
        href={jobHref(job.id, from, filter)}
        aria-label={`${job.title} at ${job.company}. ${exited ? (job.closedReason ?? "Closed") : STATUS_LABEL[job.status]}. ${summary}. ${job.next ?? ""}${job.degree ? ` ${job.degree.label}.` : ""}`}
        className={cn(
          "group flex w-full flex-col gap-2 px-5 py-3 transition-colors hover:bg-muted/40 md:flex-row md:items-center md:gap-4 md:px-6",
          focusRing,
          "focus-visible:ring-inset",
          just && "bg-brand/5",
        )}
      >
        <span className={cn(LABEL_COL, "flex min-w-0 flex-col gap-0.5")}>
          <span
            className={cn("truncate font-bold decoration-brand decoration-2 underline-offset-4 group-hover:underline", exited && "text-muted-foreground")}
            title={job.title}
          >
            {job.title}
          </span>
          <span className="truncate text-sm text-muted-foreground" title={job.company}>
            {job.company}
          </span>
          <span className="flex min-w-0 items-center gap-2">
            <Stands job={job} />
            {just && <JustMoved label={just} className="h-5 shrink-0" />}
          </span>
          <DegreeNote job={job} />
        </span>

        <span className="relative block h-7 w-full md:flex-1" aria-hidden>
          <span className="absolute -inset-y-1 right-0 border-r-2 border-brand/60" />
          {past.map((s, i) => {
            const st = STATUS_STYLE[s.status]
            const clipped = s.from < range.start
            const start = Math.max(s.from, range.start)
            const end = Math.min(s.to, showPill ? pillStart : endDay)
            if (end <= start) return null
            // Clipped bars say when they started, in the longest form that fits.
            const since = formatDate(isoFromDay(s.from))
            const words = clipped ? [`${STATUS_LABEL[s.status]} since ${since}`, `since ${since}`, since] : [STATUS_LABEL[s.status]]
            const word = width > 0 ? words.find((w) => px(end - start) >= need(w)) : undefined
            return (
              <span
                key={`${s.status}-${s.from}`}
                title={`${STATUS_LABEL[s.status]} · ${formatDate(isoFromDay(s.from))} to ${formatDate(isoFromDay(Math.round(s.to)))}`}
                className={cn(
                  "absolute inset-y-0.5 flex items-center overflow-hidden px-2 text-xs font-semibold whitespace-nowrap",
                  st.soft,
                  st.text,
                  i === 0 && !clipped && "rounded-l-full",
                  i > 0 && "border-l-2 border-card",
                  !showPill && i === past.length - 1 && "rounded-r-full",
                )}
                style={{ left: `${pct(start)}%`, width: `${pct(end) - pct(start)}%` }}
              >
                {clipped && <ChevronLeft className="-ml-1 size-3 shrink-0" aria-hidden />}
                {word}
              </span>
            )
          })}
          {showPill && (
            <span
              title={`${anchorWord} · ${exited ? formatDate(isoFromDay(endDay)) : `since ${formatDate(isoFromDay(Math.round(naturalStart)))}`}`}
              className={cn(
                "absolute inset-y-0.5 flex items-center justify-end gap-1 overflow-hidden rounded-r-full px-2 text-xs font-semibold whitespace-nowrap text-background",
                STATUS_STYLE[anchorStatus].fill,
                past.length === 0 && !(lastSeg && lastSeg.from < range.start) && "rounded-l-full",
                past.length > 0 && "border-l-2 border-card",
              )}
              style={{ left: `${pct(pillStart)}%`, width: `${pct(pillEnd) - pct(pillStart)}%` }}
            >
              {exited && <X className="size-3 shrink-0" strokeWidth={3} aria-hidden />}
              {anchorWord}
            </span>
          )}
          {shown.length === 0 && exited && (
            <span className="absolute inset-y-0 left-0 flex items-center gap-1 text-xs font-semibold text-muted-foreground">
              <ChevronLeft className="size-3" aria-hidden />
              Ended before {formatDate(isoFromDay(range.start))}
            </span>
          )}
        </span>
      </Link>
    </li>
  )
}

/** Axis plus a flat list of rows (the home block). */
export function Timeline({ jobs, from }: { jobs: Job[]; from: From }) {
  return (
    <TimelineFrame>
      <ul className="flex flex-col divide-y">
        {jobs.map((j) => (
          <TimelineRow key={j.id} job={j} from={from} />
        ))}
      </ul>
    </TimelineFrame>
  )
}
