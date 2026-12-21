"use client"

/**
 * The tailor run, shared by every page, so a run started on a job page keeps being followed when
 * you leave it.
 *
 * - Reads where the run is from GET /api/tailor: on load, when the tab comes back, and every 2s
 *   while a run is going (whoever started it: the Tailor button or the terminal).
 * - When a run it saw going ends: on that job's page, the page data reloads and the Tailored resume
 *   section updates in place; anywhere else, a toast says how it went with an "Open job" link.
 * - One run at a time: the server refuses a second start and says which run is going.
 * - An overnight batch tailors one job after another: as it moves on, the page of the job it
 *   finished (or Home) reloads in place, with no toast; when the whole batch ends, one toast says
 *   how it went ("Tailored top matches · 4 resumes ready, 1 needs a look").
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

type Ctx = {
  /** null until the first read. */
  state: TailorRunState | null
  /** The job whose start request is on its way. */
  startingId: string | null
  /** Why the last start didn't happen (not busy: busy shows as the run that's going). */
  startError: { jobId: string; error: string } | null
  start: (jobId: string) => void
  /** Settings' "Tailor top matches now". */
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
  read = readState,
}: {
  children: React.ReactNode
  start?: (jobId: string) => Promise<StartTailorResult>
  startBatch?: () => Promise<StartTailorResult>
  read?: () => Promise<TailorRunState | null>
}) {
  const { refresh } = useRefreshInPlace()
  const pathname = usePathname()
  const { notify, get } = useLifecycle()
  const [state, setState] = useState<TailorRunState | null>(null)
  const stateRef = useRef<TailorRunState | null>(null)
  const [startingId, setStartingId] = useState<string | null>(null)
  const [startError, setStartError] = useState<Ctx["startError"]>(null)
  const where = useRef({ pathname, get })
  useEffect(() => {
    where.current = { pathname, get }
  }, [pathname, get])

  const apply = useCallback(
    (next: TailorRunState) => {
      const before = stateRef.current
      if (same(before, next)) return
      stateRef.current = next
      setState(next)
      if (!before?.running) return
      if (next.running) {
        // A batch moved on from a job: its page (or Home, which lists the batch) reads fresh data.
        if (before.batch && before.jobId && before.jobId !== next.jobId) {
          const path = where.current.pathname
          if (path === `/job/${before.jobId}` || path === ROUTES.home) refresh()
        }
        return
      }
      // A run this tab saw going has ended.
      const last = next.last
      if (before.batch || last?.batch) {
        const b = last?.batch
        if (!b) {
          // It ended before it began (another run held the lock, a check was going).
          notify({ kind: "failed", headline: "Tailoring didn't start", where: last?.failure?.message || "see data/logs/last-tailor-batch.log", detail: "Top matches" })
        } else if (b.total === 0) {
          notify({ kind: "refreshed", headline: "Nothing to tailor", where: "every new match is tailored, saved or skipped", detail: `Finished at ${b.finishedTime ?? ""}`.trim() })
        } else {
          const stopped = batchStopped(b)
          notify({
            kind: stopped ? "failed" : "refreshed",
            headline: stopped ? "Tailoring stopped" : "Tailored top matches",
            where: batchHeadline(b),
            detail: stopped ?? (b.finishedTime ? `Finished at ${b.finishedTime}` : "Top matches"),
            link: where.current.pathname === ROUTES.home ? undefined : { label: "Open Home", href: `${ROUTES.home}#tailored` },
          })
        }
        refresh()
        return
      }
      const jobId = last?.jobId ?? before.jobId
      if (!jobId) return
      const onItsPage = where.current.pathname === `/job/${jobId}`
      if (onItsPage) {
        refresh()
        return
      }
      const job = where.current.get(jobId)
      const company = last?.company ?? before.company ?? job?.company ?? "this job"
      const ok = last?.exitCode === 0
      notify({
        kind: ok ? "refreshed" : "failed",
        headline: ok ? "Tailored" : "Tailoring didn't finish",
        where: ok ? `${company}'s resume is ready` : company,
        detail: last?.title ?? before.title ?? job?.title ?? (last?.finishedTime ? `Finished at ${last.finishedTime}` : "Details in data/logs/last-tailor.log"),
        link: { label: "Open job", href: `${jobHref(jobId)}#tailor` },
      })
      refresh() // the job's "Needs answers" chip and the section read fresh data next time
    },
    [notify, refresh],
  )

  const poll = useCallback(async () => {
    const next = await read()
    if (next) apply(next)
    return next
  }, [read, apply])

  // First read, and again whenever the tab comes back.
  useEffect(() => {
    if (!startAction) return
    void poll()
    const onVisible = () => {
      if (document.visibilityState === "visible") void poll()
    }
    document.addEventListener("visibilitychange", onVisible)
    return () => document.removeEventListener("visibilitychange", onVisible)
  }, [startAction, poll])

  // Every 2s while a run is going (and the tab is visible).
  const running = !!state?.running
  useEffect(() => {
    if (!startAction || !running) return
    const t = setInterval(() => {
      if (document.visibilityState === "visible") void poll()
    }, POLL_MS)
    return () => clearInterval(t)
  }, [startAction, running, poll])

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
