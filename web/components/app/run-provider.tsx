"use client"

/**
 * Refresh and the daily run, shared by the top bar and Settings.
 *
 * - Reads where the background run is from GET /api/run: on load, when the tab comes back, and every
 *   2s while a run is going (whoever started it: Refresh, the daily run, or the terminal).
 * - When a run it saw going ends, it reloads the page data and says how it went in a toast:
 *   "Refreshed · 12 new matches", counting jobs that weren't in the lists before and are now in
 *   New matches.
 * - Only one run at a time: starting while one is going says so instead ("Already refreshing").
 * - The daily switch turns the 7:00 run on or off (and says so).
 *
 * Without `writes` (the /styleguide sandbox, tests) nothing starts and nothing is polled.
 */
import { useRouter } from "next/navigation"
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react"

import type { DailyRunResult, RefreshResult } from "@/lib/actions"
import { buildLists } from "@/lib/lifecycle"
import { ROUTES } from "@/lib/routes"
import type { Job, RunState, Schedule } from "@/lib/types"

import { useLifecycle, type Notice } from "./lifecycle-provider"

export const POLL_MS = 2000
/** While nothing is going (and the tab is visible), so a daily or terminal run is still noticed. */
export const IDLE_POLL_MS = 30_000
/** If the page data hasn't come back this long after a run ends, report without waiting. */
const SETTLE_MS = 8000

export type RunWrites = {
  startRefresh: () => Promise<RefreshResult>
  setDailyRun: (on: boolean) => Promise<DailyRunResult>
}

type Ctx = {
  /** null until the first read. */
  state: RunState | null
  running: boolean
  /** True while the start request is on its way. */
  starting: boolean
  /** "Checking boards · 23 of 79"; null when no run is going. */
  progressText: string | null
  /** 0–100 while boards are being checked, else null (the other stages have no count). */
  percent: number | null
  start: () => void
  schedule: Schedule
  /** True while the daily switch is being changed. */
  scheduleBusy: boolean
  setDaily: (on: boolean) => void
}

const RunCtx = createContext<Ctx | null>(null)

export function useRun(): Ctx {
  const c = useContext(RunCtx)
  if (!c) throw new Error("useRun needs a RunProvider")
  return c
}

/** The "what happens next" line for an empty list: the daily check's time, or Refresh when it's off. */
export function useNextCheck(): string {
  const { schedule } = useRun()
  return schedule.on ? `The next daily check is at ${schedule.time}.` : "Use Refresh to check for more."
}

const readState = async (): Promise<RunState | null> => {
  try {
    const r = await fetch("/api/run", { cache: "no-store" })
    return r.ok ? ((await r.json()) as RunState) : null
  } catch {
    return null
  }
}

/** What a running run is doing, in plain words. */
export function describeRun(state: RunState | null): string | null {
  if (!state?.running) return null
  if (state.kind === "score-only") return "Re-scoring your matches"
  if (state.kind === "sync-resume") return "Updating from your resume"
  switch (state.stage) {
    case "boards":
      return state.total ? `Checking boards · ${Math.min(state.done ?? 0, state.total)} of ${state.total}` : "Checking boards"
    case "indeed":
      return "Searching Indeed"
    case "harvest":
      return "Adding boards found on Indeed"
    case "processing":
      return "Sorting and filtering"
    case "scoring":
      return "Scoring matches"
    default:
      return "Starting the check"
  }
}

export function percentOf(state: RunState | null): number | null {
  if (!state?.running || state.stage !== "boards" || !state.total) return null
  return Math.round((Math.min(state.done ?? 0, state.total) / state.total) * 100)
}

/** The toast for a run that just ended. `fresh` is how many new matches it added (null: unknown). */
export function finishedNotice(last: Extract<RunState, { running: false }>["last"], fresh: number | null, startedHere = true): Notice {
  const failed = !last || last.exitCode !== 0
  if (failed) {
    const stopped = last?.runError === "interrupted" || last?.exitCode === 143 || last?.exitCode === 130
    const where = stopped ? "the run was stopped before it finished" : last?.exitCode == null ? "the run stopped unexpectedly" : "the run hit an error"
    return {
      kind: "failed",
      headline: startedHere ? "Refresh didn't finish" : "The check didn't finish",
      where,
      detail: "What it found so far is in the lists · details in data/logs",
      link: null,
    }
  }
  const rescore = last.kind !== "collect"
  const matches = fresh === null ? "lists are up to date" : fresh === 0 ? "no new matches" : `${fresh} new ${fresh === 1 ? "match" : "matches"}`
  const detail =
    last.runStatus === "partial"
      ? "Some boards didn't answer · see Settings"
      : last.finishedTime
        ? `Finished at ${last.finishedTime}`
        : "Finished"
  return {
    kind: "refreshed",
    // A run started elsewhere (the daily check, the terminal) isn't "Refresh".
    headline: rescore ? "Re-scored" : startedHere ? "Refreshed" : "Check finished",
    where: rescore ? "lists are up to date" : matches,
    detail,
    link:
      !rescore && fresh
        ? { label: "Open New matches", href: ROUTES.newMatches }
        : last.runStatus === "partial"
          ? { label: "Open Settings", href: `${ROUTES.settings}#sources` }
          : null,
  }
}

export function RunProvider({
  children,
  schedule: initialSchedule,
  jobs: serverJobs,
  writes,
  read = readState,
}: {
  children: React.ReactNode
  schedule: Schedule
  /** The jobs exactly as the server sent them (the same array the lifecycle store starts from). */
  jobs: Job[]
  writes?: RunWrites
  /** How to read the run state (tests pass a fake). */
  read?: () => Promise<RunState | null>
}) {
  const router = useRouter()
  const { notify, aging, cutoff, today } = useLifecycle()
  const [state, setState] = useState<RunState | null>(null)
  const [starting, setStarting] = useState(false)
  const [schedule, setSchedule] = useState(initialSchedule)
  const [scheduleBusy, setScheduleBusy] = useState(false)

  // Fresh server data carries the schedule too (another tab may have changed it). Compared by
  // value: every refresh sends a new object.
  const [serverSchedule, setServerSchedule] = useState(initialSchedule)
  if (serverSchedule.on !== initialSchedule.on || serverSchedule.time !== initialSchedule.time || serverSchedule.timeZone !== initialSchedule.timeZone) {
    setServerSchedule(initialSchedule)
    setSchedule(initialSchedule)
  }

  const latestJobs = useRef(serverJobs)
  useEffect(() => {
    latestJobs.current = serverJobs
  }, [serverJobs])

  /** When the run we're watching started (null: none); when it ends we report it once. */
  const seenStart = useRef<string | null>(null)
  /** The last finished run we know about (undefined until the first read), to spot one we never saw going. */
  const knownLast = useRef<string | null | undefined>(undefined)
  /** True when this tab started the run we're watching ("Refreshed" rather than "Check finished"). */
  const startedHere = useRef(false)
  /** A finished run waiting for the page data to come back before its toast. */
  const settling = useRef<{ before: Set<string>; jobs: Job[]; last: Extract<RunState, { running: false }>["last"]; here: boolean; timer: ReturnType<typeof setTimeout> } | null>(null)

  const report = useCallback(
    (fresh: number | null) => {
      const s = settling.current
      if (!s) return
      clearTimeout(s.timer)
      settling.current = null
      notify(finishedNotice(s.last, fresh, s.here))
    },
    [notify],
  )

  const apply = useCallback(
    (next: RunState | null) => {
      if (!next) return
      setState(next)
      if (next.running) {
        // Follow whichever run holds the lock: if another one won the start, it's the one to report.
        seenStart.current = next.startedAt
        return
      }
      const lastStart = next.last?.startedAt ?? null
      const known = knownLast.current
      knownLast.current = lastStart
      let since = seenStart.current
      // A run that started and finished between two reads (the tab sat idle, or was hidden): report it too.
      if (since === null && known !== undefined && lastStart !== null && lastStart !== known) since = lastStart
      if (since === null) return
      seenStart.current = null
      const here = startedHere.current
      startedHere.current = false
      router.refresh() // whatever happened, show what's in the database now
      // The file still describes an earlier run: the one we saw starting died before Python began.
      if (!next.last || Date.parse(next.last.startedAt) < Date.parse(since)) {
        notify({ kind: "failed", headline: "Refresh didn't start", where: "the run stopped right away", detail: "Details in data/logs/last-refresh.log", link: null })
        return
      }
      if (next.last.exitCode !== 0) {
        notify(finishedNotice(next.last, null, here)) // nothing to count: say so now
        return
      }
      if (settling.current) clearTimeout(settling.current.timer)
      const jobsNow = latestJobs.current
      settling.current = {
        before: new Set(jobsNow.map((j) => j.id)),
        jobs: jobsNow,
        last: next.last,
        here,
        // Data slower than this: report without a count rather than guess.
        timer: setTimeout(() => report(null), SETTLE_MS),
      }
    },
    [report, router, notify],
  )

  // The new page data has arrived: count jobs that weren't there before and are in New matches now.
  // Counted on the server's jobs, so a Save or Skip meanwhile doesn't change the answer.
  useEffect(() => {
    const s = settling.current
    if (!s || s.jobs === serverJobs) return
    const fresh = buildLists(serverJobs, { aging, cutoff, today }).newMatches.filter((j) => !s.before.has(j.id)).length
    report(fresh)
  }, [serverJobs, aging, cutoff, today, report])

  useEffect(() => () => {
    if (settling.current) clearTimeout(settling.current.timer)
  }, [])

  const poll = !!writes
  const running = !!state?.running

  /** Bumped by every start: a read sent before it is out of date by the time it answers. */
  const epoch = useRef(0)
  const applyRef = useRef(apply)
  useEffect(() => {
    applyRef.current = apply
  }, [apply])
  const readNow = useCallback(() => {
    const sent = epoch.current
    void read().then((s) => {
      if (sent === epoch.current) applyRef.current(s)
    })
  }, [read])

  // Read on load and whenever the tab comes back.
  useEffect(() => {
    if (!poll) return
    const refresh = () => {
      if (document.visibilityState === "visible") readNow()
    }
    refresh()
    window.addEventListener("focus", refresh)
    document.addEventListener("visibilitychange", refresh)
    return () => {
      window.removeEventListener("focus", refresh)
      document.removeEventListener("visibilitychange", refresh)
    }
  }, [poll, readNow])

  // Every 2s while a run is going; every 30s otherwise, while the tab is visible.
  useEffect(() => {
    if (!poll) return
    const t = setInterval(() => {
      if (running || document.visibilityState === "visible") readNow()
    }, running ? POLL_MS : IDLE_POLL_MS)
    return () => clearInterval(t)
  }, [poll, running, readNow])

  const alreadyGoing = useCallback(
    (s: Extract<RunState, { running: true }>) =>
      notify({
        kind: "blocked",
        headline: "Already refreshing",
        where: s.startedTime ? `started at ${s.startedTime}` : "a check is going",
        detail: `${describeRun(s)} · the lists update when it's done`,
        link: null,
      }),
    [notify],
  )

  const start = useCallback(() => {
    if (state?.running) return alreadyGoing(state)
    if (starting) return
    if (!writes) return
    setStarting(true)
    epoch.current++
    void writes
      .startRefresh()
      .then((res) => {
        startedHere.current = res.ok
        if (res.ok) {
          apply(res.state)
        } else if (res.busy) {
          apply(res.state)
          if (res.state.running) alreadyGoing(res.state)
        } else {
          notify({ kind: "failed", headline: "Couldn't refresh", where: res.error, detail: "Nothing was changed", link: null })
        }
      })
      .catch(() => notify({ kind: "failed", headline: "Couldn't refresh", where: "the app didn't answer", detail: "Nothing was changed", link: null }))
      .finally(() => setStarting(false))
  }, [state, starting, writes, apply, alreadyGoing, notify])

  const setDaily = useCallback(
    (on: boolean) => {
      if (!writes || scheduleBusy) return
      setScheduleBusy(true)
      void writes
        .setDailyRun(on)
        .then((res) => {
          setSchedule(res.schedule)
          if (res.ok) {
            notify({
              kind: "refreshed",
              headline: res.schedule.on ? "Daily check on" : "Daily check off",
              where: res.schedule.on ? `every morning at ${res.schedule.time}` : "use Refresh to check",
              detail: res.warning ?? (res.schedule.on ? "On this Mac · if it's asleep at 7:00, it checks when it wakes" : "Nothing runs on its own now"),
              link: null,
            })
          } else {
            notify({ kind: "failed", headline: "Couldn't change the daily check", where: res.error, detail: `It's still ${res.schedule.on ? "on" : "off"}`, link: null })
          }
        })
        .catch(() => notify({ kind: "failed", headline: "Couldn't change the daily check", where: "the app didn't answer", detail: "Nothing was changed", link: null }))
        .finally(() => setScheduleBusy(false))
    },
    [writes, scheduleBusy, notify],
  )

  const value = useMemo<Ctx>(
    () => ({ state, running, starting, progressText: describeRun(state), percent: percentOf(state), start, schedule, scheduleBusy, setDaily }),
    [state, running, starting, start, schedule, scheduleBusy, setDaily],
  )
  return <RunCtx.Provider value={value}>{children}</RunCtx.Provider>
}
