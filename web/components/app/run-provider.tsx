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
 * - After a filter change in Settings, `rescore()` re-applies the filters and re-scores
 *   (run_feed.py --score-only). If a run is going, it waits and starts once that run ends; several
 *   changes meanwhile still make one re-score. The server also says when one is due
 *   (`filtersPending`: saved filters the lists don't follow yet, e.g. the tab that saved them closed
 *   while its re-score waited), and this starts it once nothing is running.
 * - Two contexts, so a poll redraws only what shows the progress: `useRun()` (running or not, the
 *   schedule; changes rarely) for pages and Settings, `useRunProgress()` (stage and count; changes
 *   on every poll) for the top bar's label and tooltip. A poll that brings nothing new changes
 *   nothing at all.
 * - When the lists reload after a run, the page stays where you were scrolled.
 *
 * Without `writes` (the /styleguide sandbox, tests) nothing starts and nothing is polled.
 */
import { useRouter } from "next/navigation"
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react"

import type { DailyRunResult, RefreshResult } from "@/lib/actions"
import { buildLists } from "@/lib/lifecycle"
import { ROUTES } from "@/lib/routes"
import type { Job, RunKind, RunState, Schedule } from "@/lib/types"

import { holdScroll, type ScrollHold } from "./keep-scroll"
import { useLifecycle, type Notice } from "./lifecycle-provider"

export const POLL_MS = 2000
/** How long a "re-score due" from the server waits for this tab's own re-score to start first. */
const PENDING_GRACE_MS = 1500
/** While nothing is going (and the tab is visible), so a daily or terminal run is still noticed. */
export const IDLE_POLL_MS = 30_000
/** If the page data hasn't come back this long after a run ends, report without waiting. */
const SETTLE_MS = 8000

export type RunWrites = {
  startRefresh: () => Promise<RefreshResult>
  /** Optional: without it (older tests) rescore() does nothing. */
  startRescore?: () => Promise<RefreshResult>
  setDailyRun: (on: boolean) => Promise<DailyRunResult>
}

type Ctx = {
  running: boolean
  /** True while the start request is on its way. */
  starting: boolean
  start: () => void
  schedule: Schedule
  /** True while the daily switch is being changed. */
  scheduleBusy: boolean
  setDaily: (on: boolean) => void
  /** Re-apply the filters and re-score now, or as soon as the run that's going ends. */
  rescore: () => void
  /** A re-score is waiting, starting or going: the filter count is about to change. */
  rescoring: boolean
}

/** Where a run is: changes on every poll during a run, so only what shows it should read it. */
type ProgressCtx = {
  /** null until the first read. */
  state: RunState | null
  /** "Checking boards · 23 of 79"; null when no run is going. */
  progressText: string | null
}

const RunCtx = createContext<Ctx | null>(null)
const RunProgressCtx = createContext<ProgressCtx | null>(null)

/** Running or not, Refresh and the schedule. Doesn't change while a run counts boards. */
export function useRun(): Ctx {
  const c = useContext(RunCtx)
  if (!c) throw new Error("useRun needs a RunProvider")
  return c
}

/** The run's stage and count. Changes on every poll during a run: read it only where it's shown. */
export function useRunProgress(): ProgressCtx {
  const c = useContext(RunProgressCtx)
  if (!c) throw new Error("useRunProgress needs a RunProvider")
  return c
}

/** Two run states that say the same thing (a poll with nothing new). */
const sameState = (a: RunState | null, b: RunState) => a !== null && JSON.stringify(a) === JSON.stringify(b)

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

/** The toast for a run that just ended. `fresh` is how many new matches it added (null: unknown). */
export function finishedNotice(last: Extract<RunState, { running: false }>["last"], fresh: number | null, startedHere = true): Notice {
  const failed = !last || last.exitCode !== 0
  if (failed) {
    const stopped = last?.runError === "interrupted" || last?.exitCode === 143 || last?.exitCode === 130
    const where = stopped ? "the run was stopped before it finished" : last?.exitCode == null ? "the run stopped unexpectedly" : "the run hit an error"
    if (last && last.kind !== "collect")
      return { kind: "failed", headline: "Re-scoring didn't finish", where, detail: "The lists are as they were · details in data/logs", link: null }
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
  filtersPending = false,
}: {
  children: React.ReactNode
  /** The saved filters aren't the ones the lists follow yet: re-score once nothing is running. */
  filtersPending?: boolean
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
  const stateRef = useRef<RunState | null>(null)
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
  /** The kind of run we're watching, for the "didn't start" toast. */
  const seenKind = useRef<RunKind>("collect")
  /** True when this tab started the run we're watching ("Refreshed" rather than "Check finished"). */
  const startedHere = useRef(false)
  /** Keeps the page where it was while the lists reload; `jobs` is the data from before. */
  const scrollHold = useRef<{ hold: ScrollHold; jobs: Job[] } | null>(null)
  /** A finished run waiting for the page data to come back before its toast. */
  const settling = useRef<{ before: Set<string>; jobs: Job[]; last: Extract<RunState, { running: false }>["last"]; here: boolean; timer: ReturnType<typeof setTimeout> } | null>(null)

  /** A re-score asked for while it couldn't start (a run was going): starts once nothing runs. */
  const [rescoreQueued, setRescoreQueued] = useState(false)
  const queuedRef = useRef(false)
  const [rescoreStarting, setRescoreStarting] = useState(false)
  const rescoreRef = useRef<() => void>(() => {})
  const queueRescore = useCallback((on: boolean) => {
    queuedRef.current = on
    setRescoreQueued(on)
  }, [])
  /** A re-score already covers the filters the server says are pending (see the effect below). */
  const pendingTried = useRef(false)
  /** Timers to clear when the provider goes away. */
  const timersRef = useRef(new Set<ReturnType<typeof setTimeout>>())
  const later = useCallback((fn: () => void, ms: number) => {
    const t = setTimeout(() => {
      timersRef.current.delete(t)
      fn()
    }, ms)
    timersRef.current.add(t)
  }, [])
  useEffect(() => {
    const timers = timersRef.current
    return () => timers.forEach(clearTimeout)
  }, [])
  /** Nothing is running and a re-score waits: start it (outside the render that noticed). */
  const kickRescore = useCallback(() => {
    if (!queuedRef.current || stateRef.current?.running) return
    later(() => {
      if (queuedRef.current && !stateRef.current?.running) rescoreRef.current()
    }, 0)
  }, [later])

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
      // Nothing new: keep the same object, so nothing re-renders.
      if (!sameState(stateRef.current, next)) {
        stateRef.current = next
        setState(next)
      }
      if (next.running) {
        // Follow whichever run holds the lock: if another one won the start, it's the one to report.
        seenStart.current = next.startedAt
        seenKind.current = next.kind
        return
      }
      kickRescore()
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
      // Whatever happened, show what's in the database now, without moving the page.
      scrollHold.current?.hold.stop()
      scrollHold.current = { hold: holdScroll(), jobs: latestJobs.current }
      router.refresh()
      // The file still describes an earlier run: the one we saw starting died before Python began.
      if (!next.last || Date.parse(next.last.startedAt) < Date.parse(since)) {
        const rescore = seenKind.current === "score-only"
        notify({
          kind: "failed",
          headline: rescore ? "Re-scoring didn't start" : "Refresh didn't start",
          where: "the run stopped right away",
          detail: `Details in data/logs/${rescore ? "last-rescore.log" : "last-refresh.log"}`,
          link: null,
        })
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
    [report, router, notify, kickRescore],
  )

  // The new page data has arrived: count jobs that weren't there before and are in New matches now.
  // Counted on the server's jobs, so a Save or Skip meanwhile doesn't change the answer.
  useEffect(() => {
    const h = scrollHold.current
    if (h && h.jobs !== serverJobs) {
      scrollHold.current = null
      h.hold.settle()
    }
    const s = settling.current
    if (!s || s.jobs === serverJobs) return
    const fresh = buildLists(serverJobs, { aging, cutoff, today }).newMatches.filter((j) => !s.before.has(j.id)).length
    report(fresh)
  }, [serverJobs, aging, cutoff, today, report])

  useEffect(() => () => {
    if (settling.current) clearTimeout(settling.current.timer)
    scrollHold.current?.hold.stop()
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

  // Reads the state through a ref, so Refresh doesn't change (and redraw its readers) on every poll.
  const start = useCallback(() => {
    const state = stateRef.current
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
      .finally(() => {
        setStarting(false)
        kickRescore() // a re-score that waited for this start, if no run came of it
      })
  }, [starting, writes, apply, alreadyGoing, notify, kickRescore])

  const startRescoreNow = useCallback(() => {
    const go = writes?.startRescore
    if (!go) return
    queueRescore(false)
    setRescoreStarting(true)
    pendingTried.current = true // it reads the saved filters, so it covers what's pending now
    epoch.current++
    void go()
      .then((res) => {
        startedHere.current = res.ok
        if (res.ok) {
          apply(res.state)
        } else if (res.busy) {
          // Another run won the start: wait for it, then re-score.
          // Wait for the run that won: queued after apply, so a state that already shows nothing
          // running doesn't retry at once; the next read starts it once it's clear.
          apply(res.state)
          queueRescore(true)
          if (!res.state.running) later(readNow, POLL_MS)
        } else {
          notify({ kind: "failed", headline: "Couldn't re-score your matches", where: res.error, detail: "Your change is saved · the next check uses it", link: null })
        }
      })
      .catch(() =>
        notify({ kind: "failed", headline: "Couldn't re-score your matches", where: "the app didn't answer", detail: "Your change is saved · the next check uses it", link: null }),
      )
      .finally(() => setRescoreStarting(false))
  }, [writes, apply, notify, readNow, queueRescore, later])
  useEffect(() => {
    rescoreRef.current = startRescoreNow
  }, [startRescoreNow])

  const rescore = useCallback(() => {
    if (!writes?.startRescore) return
    // A run is going, or a start is on its way: one re-score once it's over.
    if (stateRef.current?.running || starting || rescoreStarting) {
      queueRescore(true)
      return
    }
    startRescoreNow()
  }, [writes, starting, rescoreStarting, startRescoreNow, queueRescore])

  // Saved filters the lists don't follow yet (from this tab or one that closed): re-score once,
  // when nothing is running. Once per stretch of "pending", so a re-score that keeps failing (no
  // resume, say) isn't retried on every reload of the page data.
  const pendingRef = useRef(filtersPending)
  useEffect(() => {
    pendingRef.current = filtersPending
    if (!filtersPending) {
      pendingTried.current = false
      return
    }
    if (!poll || pendingTried.current || state === null || running || rescoreQueued || rescoreStarting) return
    // Not at once: a save in this tab brings filtersPending a moment before its own rescore()
    // call. Whichever re-score starts first marks it covered, so only one runs.
    later(() => {
      // Read again when it fires: a run that just ended reloads the page data, which may say
      // nothing is pending any more (settling: that data hasn't arrived yet; this runs again when it does).
      if (!pendingRef.current || pendingTried.current || queuedRef.current || stateRef.current?.running || settling.current || scrollHold.current) return
      pendingTried.current = true
      rescore()
    }, PENDING_GRACE_MS)
  }, [filtersPending, poll, state, running, rescoreQueued, rescoreStarting, rescore, later, serverJobs])

  const rescoring = rescoreQueued || rescoreStarting || (state?.running === true && state.kind === "score-only")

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
    () => ({ running, starting, start, schedule, scheduleBusy, setDaily, rescore, rescoring }),
    [running, starting, start, schedule, scheduleBusy, setDaily, rescore, rescoring],
  )
  const progress = useMemo<ProgressCtx>(() => ({ state, progressText: describeRun(state) }), [state])
  return (
    <RunCtx.Provider value={value}>
      <RunProgressCtx.Provider value={progress}>{children}</RunProgressCtx.Provider>
    </RunCtx.Provider>
  )
}
