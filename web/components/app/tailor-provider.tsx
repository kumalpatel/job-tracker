"use client"

/**
 * The tailor run, shared by every page, so a run started on a job page keeps being followed when
 * you leave it.
 *
 * - Reads where the run is from GET /api/tailor: on load, when the tab comes back, every minute, and
 *   every 2s while a run is going (whoever started it: the Tailor button or the terminal).
 * - When a run it saw going ends: on that job's page, the page data reloads and the Tailored resume
 *   section updates in place; anywhere else, a toast says how it went with an "Open job" link.
 * - One run at a time: the server refuses a second start and says which run is going.
 * - A run of the tailor queue (started by a save, the morning catch-up or "Tailor my To apply list
 *   now") tailors one job after another: as it moves on, the page of the job it finished (or Home,
 *   or To apply) reloads in place, with no toast; when the whole run ends, one toast says how it
 *   went ("Tailored · Globex's resume is ready", "Tailored your To apply list · 4 resumes ready").
 * - A save starts the queue's worker on the server without telling this tab, so a job arriving in
 *   To apply makes it look again a few times, to see the run start.
 * - A queue run that waited for a job page's run takes over the moment it ends; the progress file
 *   keeps how that run ended ("previous"), so its page still updates and its toast still shows.
 *
 * - After Claude's usage limit stopped a run, the queue is paused until it resets. The app looks again
 *   once that time comes (or when you next open it) and starts the queue if jobs still wait.
 *
 * Without `start` (the /styleguide sandbox, tests) nothing starts and nothing is polled.
 */
import { usePathname } from "next/navigation"
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react"

import type { StartTailorResult } from "@/lib/tailor"
import { batchHeadline, batchStopped, type TailorRunState } from "@/lib/tailor-shared"
import { jobHref, ROUTES } from "@/lib/routes"

import { useLifecycle } from "./lifecycle-provider"
import { useRefreshInPlace } from "./refresh-in-place"

const POLL_MS = 2000
/** Otherwise, and in a hidden tab: often enough to notice a run or a pause that started elsewhere, and a pause that's over. */
const SLOW_POLL_MS = 60_000

type Ctx = {
  /** null until the first read. */
  state: TailorRunState | null
  /** The job whose start request is on its way. */
  startingId: string | null
  /** Why the last start didn't happen (not busy: busy shows as the run that's going). */
  startError: { jobId: string; error: string } | null
  start: (jobId: string) => void
  /** Settings' "Tailor my To apply list now". */
  startBatch: () => void
  batchStarting: boolean
  /** Why the last batch start didn't happen. */
  batchStartError: string | null
}

/** Outside a provider (tests, /styleguide): nothing is going and nothing starts. */
const IDLE: Ctx = { state: null, startingId: null, startError: null, start: () => {}, startBatch: () => {}, batchStarting: false, batchStartError: null }
const TailorCtx = createContext<Ctx>(IDLE)

export const useTailor = (): Ctx => useContext(TailorCtx)

const readState = async (): Promise<TailorRunState | null> => {
  try {
    const r = await fetch("/api/tailor", { cache: "no-store" })
    return r.ok ? ((await r.json()) as TailorRunState) : null
  } catch {
    return null
  }
}

const same = (a: TailorRunState | null, b: TailorRunState) => a !== null && JSON.stringify(a) === JSON.stringify(b)

export function TailorProvider({
  children,
  start: startAction,
  startBatch: startBatchAction,
  restart: restartAction,
  read = readState,
}: {
  children: React.ReactNode
  start?: (jobId: string) => Promise<StartTailorResult>
  startBatch?: () => Promise<StartTailorResult>
  /** Starts the queue again once a usage-limit pause is over. */
  restart?: () => Promise<void>
  read?: () => Promise<TailorRunState | null>
}) {
  const { refresh } = useRefreshInPlace()
  const pathname = usePathname()
  const { notify, get, lists } = useLifecycle()
  const [state, setState] = useState<TailorRunState | null>(null)
  const stateRef = useRef<TailorRunState | null>(null)
  const [startingId, setStartingId] = useState<string | null>(null)
  const [startError, setStartError] = useState<Ctx["startError"]>(null)
  const where = useRef({ pathname, get })
  useEffect(() => {
    where.current = { pathname, get }
  }, [pathname, get])

  /** A single job's run ended: its page reloads in place; anywhere else, a toast. */
  const singleEnded = useCallback(
    (jobId: string, ended: { exitCode: number | null; company: string | null; title: string | null; finishedTime: string | null }) => {
      if (where.current.pathname === `/job/${jobId}`) {
        refresh()
        return
      }
      const job = where.current.get(jobId)
      const company = ended.company ?? job?.company ?? "this job"
      const ok = ended.exitCode === 0
      notify({
        kind: ok ? "refreshed" : "failed",
        headline: ok ? "Tailored" : "Tailoring didn't finish",
        where: ok ? `${company}'s resume is ready` : company,
        detail: ended.title ?? job?.title ?? (ended.finishedTime ? `Finished at ${ended.finishedTime}` : "Details in data/logs/last-tailor.log"),
        link: { label: "Open job", href: `${jobHref(jobId)}#tailor` },
        news: true,
      })
      refresh() // the job's "Needs answers" chip and the section read fresh data next time
    },
    [notify, refresh],
  )

  const handledPrevious = useRef<string | null>(null)
  const apply = useCallback(
    (next: TailorRunState) => {
      const before = stateRef.current
      if (same(before, next)) return
      stateRef.current = next
      setState(next)
      if (!before?.running) return
      // A queue run took over straight from a single job's run (or a poll landed in the moment
      // between them): that run has ended, and the file keeps how as "previous". Told once.
      const prev = next.previous
      if (!before.batch && prev?.jobId && prev.startedAt && handledPrevious.current !== prev.startedAt && (before.jobId === null || before.jobId === prev.jobId)) {
        handledPrevious.current = prev.startedAt
        singleEnded(prev.jobId, { exitCode: prev.exitCode, company: prev.company ?? before.company, title: prev.title ?? before.title, finishedTime: null })
        if (next.running) return
      }
      if (next.running) {
        // A queue run moved on from a job: its page (or Home and To apply, which list it) reads fresh data.
        if (before.batch && before.jobId && before.jobId !== next.jobId) {
          const path = where.current.pathname
          if (path === `/job/${before.jobId}` || path === ROUTES.home || path === ROUTES.toApply) refresh()
        }
        return
      }
      // A run this tab saw going has ended.
      const last = next.last
      if (before.batch || last?.batch) {
        const b = last?.batch
        const elsewhere = where.current.pathname !== ROUTES.toApply
        const openToApply = elsewhere ? { label: "Open To apply", href: ROUTES.toApply } : undefined
        if (!b) {
          // It ended before it began (another run held the lock).
          notify({ kind: "failed", headline: "Tailoring didn't start", where: last?.failure?.message || "see data/logs/last-tailor-batch.log", detail: "Your To apply list", news: true })
        } else if (b.total === 0) {
          notify({ kind: "refreshed", headline: "Nothing to tailor", where: "every job in To apply has a resume", detail: `Finished at ${b.finishedTime ?? ""}`.trim(), news: true })
        } else {
          const stopped = batchStopped(b)
          const one = !stopped && b.jobs.length === 1 && b.jobs[0].outcome === "ready" ? b.jobs[0] : null
          // Nothing came of it: every job it tried couldn't be tailored. The headline says so, so only the count follows.
          const none = !stopped && b.jobs.length > 0 && b.jobs.every((j) => j.outcome === "failed")
          notify({
            kind: stopped || none ? "failed" : "refreshed",
            headline: stopped ? "Tailoring stopped" : none ? "Couldn't tailor" : one ? "Tailored" : "Tailored your To apply list",
            where: one ? `${one.company || "the job"}'s resume is ready` : none ? `${b.failed} ${b.failed === 1 ? "job" : "jobs"}` : batchHeadline(b),
            detail: stopped ?? (one ? one.title : b.finishedTime ? `Finished at ${b.finishedTime}` : "Your To apply list"),
            link: openToApply,
            news: true,
          })
        }
        refresh()
        return
      }
      const jobId = last?.jobId ?? before.jobId
      if (!jobId) return
      singleEnded(jobId, { exitCode: last?.exitCode ?? null, company: last?.company ?? before.company, title: last?.title ?? before.title, finishedTime: last?.finishedTime ?? null })
    },
    [notify, refresh, singleEnded],
  )

  const poll = useCallback(async () => {
    const next = await read()
    if (next) apply(next)
    return next
  }, [read, apply])

  // A write's response can hand this provider new copies of its actions (and so a new poll), so
  // timers call the latest one and depend only on there being any: a save must not cancel them.
  const enabled = !!startAction
  const latest = useRef({ poll, restart: restartAction })
  useEffect(() => {
    latest.current = { poll, restart: restartAction }
  }, [poll, restartAction])
  const looks = useRef(new Set<ReturnType<typeof setTimeout>>())
  useEffect(() => {
    const timers = looks.current
    return () => timers.forEach(clearTimeout)
  }, [])
  const lookAgain = useCallback((delays: number[]) => {
    for (const ms of delays) {
      const t = setTimeout(() => {
        looks.current.delete(t)
        void latest.current.poll()
      }, ms)
      looks.current.add(t)
    }
  }, [])

  // First read, again whenever the tab comes back, and every minute (hidden or not).
  useEffect(() => {
    if (!enabled) return
    void latest.current.poll()
    const onVisible = () => {
      if (document.visibilityState === "visible") void latest.current.poll()
    }
    document.addEventListener("visibilitychange", onVisible)
    const t = setInterval(() => void latest.current.poll(), SLOW_POLL_MS)
    return () => {
      document.removeEventListener("visibilitychange", onVisible)
      clearInterval(t)
    }
  }, [enabled])

  // A job just arrived in To apply: its save may have started the queue's worker, which holds a
  // just-saved job for 15 s (tailor/batch.py GRACE_SECONDS, room for Undo) before it starts. Look a
  // few times past that; once it's seen going, the 2s polling below takes over.
  const toApplyIds = lists.toApply.map((j) => j.id).join(",")
  const seenToApply = useRef<Set<string> | null>(null)
  useEffect(() => {
    const ids = new Set(toApplyIds ? toApplyIds.split(",") : [])
    const before = seenToApply.current
    seenToApply.current = ids
    if (enabled && before && [...ids].some((id) => !before.has(id))) lookAgain([1500, 16_500, 19_000, 25_000, 40_000])
  }, [enabled, toApplyIds, lookAgain])

  // Every 2s while a run is going (and the tab is visible).
  const running = !!state?.running
  useEffect(() => {
    if (!enabled || !running) return
    const t = setInterval(() => {
      if (document.visibilityState === "visible") void latest.current.poll()
    }, POLL_MS)
    return () => clearInterval(t)
  }, [enabled, running])

  // The pause is over and jobs still wait: start the queue, then look a few times to see it going.
  const restart = !!state?.restart
  useEffect(() => {
    const go = latest.current.restart
    if (!enabled || !restart || !go) return
    go()
      .catch(() => {}) // the next save or morning starts it
      .finally(() => lookAgain([1500, 4000, 8000, 16_000]))
  }, [enabled, restart, lookAgain])

  const start = useCallback(
    (jobId: string) => {
      if (!startAction || startingId) return
      setStartingId(jobId)
      setStartError(null)
      startAction(jobId)
        .then((r) => {
          if (r.ok || r.busy) apply(r.state)
          else setStartError({ jobId, error: r.error })
        })
        .catch(() => setStartError({ jobId, error: "tailoring didn't start" }))
        .finally(() => setStartingId(null))
    },
    [startAction, startingId, apply],
  )

  const [batchStarting, setBatchStarting] = useState(false)
  const [batchStartError, setBatchStartError] = useState<string | null>(null)
  const startBatch = useCallback(() => {
    if (!startBatchAction || batchStarting) return
    setBatchStarting(true)
    setBatchStartError(null)
    startBatchAction()
      .then((r) => {
        if (r.ok || r.busy) apply(r.state)
        else setBatchStartError(r.error)
      })
      .catch(() => setBatchStartError("tailoring didn't start"))
      .finally(() => setBatchStarting(false))
  }, [startBatchAction, batchStarting, apply])

  const value = useMemo<Ctx>(
    () => ({ state, startingId, startError, start, startBatch, batchStarting, batchStartError }),
    [state, startingId, startError, start, startBatch, batchStarting, batchStartError],
  )
  return <TailorCtx.Provider value={value}>{children}</TailorCtx.Provider>
}
