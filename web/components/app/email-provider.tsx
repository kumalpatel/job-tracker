"use client"

/**
 * The email watcher, shared by every page: Settings' switch and "Check email now", and the toast
 * when a check ends.
 *
 * - Reads where the check is from GET /api/email: on load, when the tab comes back, every 2s while a
 *   check is going and every 30s otherwise (while the tab is visible), so the hourly check is
 *   noticed too.
 * - When a check ends: one started from this tab always gets a toast ("Email checked · 1 interview
 *   invite [Open Home]", or a warning one if it failed); a check started elsewhere (hourly, the
 *   morning run) only when it found something to act on. Either way the page data reloads, so Home
 *   and the job page show the new emails.
 *
 * Without `writes` (the /styleguide sandbox, tests) nothing starts and nothing is polled.
 */
import { usePathname } from "next/navigation"
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react"

import { checkSummary, type EmailItem, type EmailOutcome, type EmailState } from "@/lib/email-shared"
import type { Status } from "@/lib/types"
import { ROUTES } from "@/lib/routes"

import { useLifecycle } from "./lifecycle-provider"
import { useRefreshInPlace } from "./refresh-in-place"

const POLL_MS = 2000
const IDLE_POLL_MS = 30_000

type StartResult = { ok: true; state: EmailState } | { ok: false; busy: boolean; state: EmailState; error?: string }
type SwitchResult = { ok: true; state: EmailState; warning: string | null } | { ok: false; state: EmailState; error: string }

type Done = { ok: true } | { ok: false; error: string }
export type PutAway = "seen" | "dismiss" | "not_tracked" | "pick"
/** A change shown before the server confirms it, for one version of the email: once the server's
 * row has changed (confirmed, or changed in another tab or by a check), the server's copy wins. */
export type Patch = { version: string; change: Partial<EmailItem> }

export type EmailWrites = {
  startEmail: () => Promise<StartResult>
  setEmailOn: (on: boolean) => Promise<SwitchResult>
  pickEmailJob?: (input: { emailId: string; jobId: string }) => Promise<Done & { outcome?: EmailOutcome }>
  putAwayEmail?: (input: { emailId: string; how: "not_tracked" | "dismiss" | "seen"; others?: string[] }) => Promise<Done & { marked?: string[] }>
  undoEmailApplied?: (input: { emailId: string }) => Promise<Done & { status?: Status; jobId?: string }>
  revertEmailAction?: (input: { emailId: string; how: PutAway; others?: string[] }) => Promise<Done>
}

type Ctx = {
  writes: EmailWrites | null
  /** Changes shown before the server confirms them (an email put away, matched…), by email id. */
  patches: Record<string, Patch>
  /** Show `p` on `e` until the server's copy of it changes; null drops it. */
  patch: (e: Pick<EmailItem, "id" | "version">, p: Partial<EmailItem> | null) => void
  state: EmailState
  starting: boolean
  startError: string | null
  start: () => void
  switching: boolean
  setOn: (on: boolean) => void
}

const OFF: EmailState = { connected: false, account: null, on: false, running: false, last: null, lastOk: null, nextTime: null }
const EmailCtx = createContext<Ctx>({ writes: null, patches: {}, patch: () => {}, state: OFF, starting: false, startError: null, start: () => {}, switching: false, setOn: () => {} })

export const useEmail = (): Ctx => useContext(EmailCtx)

const readState = async (): Promise<EmailState | null> => {
  try {
    const r = await fetch("/api/email", { cache: "no-store" })
    return r.ok ? ((await r.json()) as EmailState) : null
  } catch {
    return null
  }
}

export function EmailProvider({ children, initial, writes, read = readState }: { children: React.ReactNode; initial: EmailState; writes?: EmailWrites; read?: () => Promise<EmailState | null> }) {
  const { refresh } = useRefreshInPlace()
  const pathname = usePathname()
  const { notify } = useLifecycle()
  const [state, setState] = useState<EmailState>(initial)
  const stateRef = useRef(initial)
  /** The check this tab started (its start time), so its end gets a toast whatever it found. */
  const mine = useRef<string | null>(null)
  const where = useRef(pathname)
  useEffect(() => {
    where.current = pathname
  }, [pathname])

  const apply = useCallback(
    (next: EmailState) => {
      const before = stateRef.current
      if (JSON.stringify(before) === JSON.stringify(next)) return
      stateRef.current = next
      setState(next)
      const ended = next.last && next.last.id !== before.last?.id && !next.running
      if (!ended || !next.last) return
      const c = next.last
      const startedHere = mine.current !== null && Date.parse(c.startedAt) >= Date.parse(mine.current) - 5000
      const found = c.interviews + c.applied + c.suggested + c.unmatched
      refresh()
      // A failure from a check started elsewhere only the first time after one that worked, so a
      // broken sign-in doesn't toast every hour.
      const firstFailure = c.state === "failed" && before.last?.state !== "failed"
      if (!startedHere && !found && !(c.state === "failed" && firstFailure)) return
      if (startedHere) mine.current = null
      const onHome = where.current === ROUTES.home
      const homeLink = onHome ? null : { label: "Open Home", href: `${ROUTES.home}#${c.interviews ? "interview" : "email"}` }
      if (c.state === "failed") {
        notify({
          kind: "failed",
          headline: "Email check didn't finish",
          where: c.error ?? "see Settings",
          detail: found ? `Found ${checkSummary(c)}` : "Settings says what to do",
          link: found ? homeLink : where.current === ROUTES.settings ? null : { label: "Open Settings", href: `${ROUTES.settings}#email` },
          news: true,
        })
        return
      }
      notify({ kind: "refreshed", headline: "Email checked", where: checkSummary(c), detail: c.finishedTime ? `Finished at ${c.finishedTime}` : "Email", link: found ? homeLink : null, news: true })
    },
    [notify, refresh],
  )

  const poll = useCallback(async () => {
    const next = await read()
    if (next) apply(next)
  }, [read, apply])

  useEffect(() => {
    if (!writes) return
    const onVisible = () => {
      if (document.visibilityState === "visible") void poll()
    }
    document.addEventListener("visibilitychange", onVisible)
    return () => document.removeEventListener("visibilitychange", onVisible)
  }, [writes, poll])

  const running = state.running
  useEffect(() => {
    if (!writes) return
    const t = setInterval(() => {
      if (document.visibilityState === "visible") void poll()
    }, running ? POLL_MS : IDLE_POLL_MS)
    return () => clearInterval(t)
  }, [writes, running, poll])

  const [starting, setStarting] = useState(false)
  const [startError, setStartError] = useState<string | null>(null)
  const start = useCallback(() => {
    if (!writes || starting) return
    setStarting(true)
    setStartError(null)
    mine.current = new Date().toISOString()
    writes
      .startEmail()
      .then((r) => {
        apply(r.state)
        if (!r.ok && !r.busy) {
          mine.current = null
          setStartError(r.error ?? "the check didn't start")
        }
      })
      .catch(() => {
        mine.current = null
        setStartError("the app didn't answer")
      })
      .finally(() => setStarting(false))
  }, [writes, starting, apply])

  const [switching, setSwitching] = useState(false)
  const setOn = useCallback(
    (on: boolean) => {
      if (!writes || switching) return
      setSwitching(true)
      writes
        .setEmailOn(on)
        .then((r) => {
          apply(r.state)
          if (r.ok) {
            notify(
              r.state.on
                ? { kind: "refreshed", headline: "Email checks on", where: "every hour, and after the morning check", detail: r.warning ?? "On this Mac · read-only", link: null }
                : { kind: "refreshed", headline: "Email checks off", where: "Check email now still works", detail: "Nothing reads your email on its own", link: null },
            )
          } else {
            notify({ kind: "failed", headline: "Couldn't change the email check", where: r.error, detail: `It's still ${r.state.on ? "on" : "off"}`, link: null })
          }
        })
        .catch(() => notify({ kind: "failed", headline: "Couldn't change the email check", where: "the app didn't answer", detail: "Nothing was changed", link: null }))
        .finally(() => setSwitching(false))
    },
    [writes, switching, apply, notify],
  )

  const [patches, setPatches] = useState<Record<string, Patch>>({})
  const patch = useCallback((e: Pick<EmailItem, "id" | "version">, p: Partial<EmailItem> | null) => {
    setPatches((all) => {
      const next = { ...all }
      if (p) next[e.id] = { version: e.version, change: { ...(all[e.id]?.version === e.version ? all[e.id].change : {}), ...p } }
      else delete next[e.id]
      return next
    })
  }, [])

  const value = useMemo<Ctx>(
    () => ({ writes: writes ?? null, patches, patch, state, starting, startError, start, switching, setOn }),
    [writes, patches, patch, state, starting, startError, start, switching, setOn],
  )
  return <EmailCtx.Provider value={value}>{children}</EmailCtx.Provider>
}
