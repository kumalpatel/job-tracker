"use client"

/**
 * The lifecycle store, mounted once in the app layout so every page shares it. It starts from what
 * lib/data.ts read from the database and keeps your actions.
 *
 * Every action returns an Action that says what happened AND where the job went ("Saved · moved
 * to To apply"). The latest one is the toast, and each moved job is flagged in `recent` for a few
 * seconds so its new home can highlight it.
 *
 * Also here: the "Did you apply?" check-in (markOpened → checkIn → answerCheckIn), and the aging
 * rule and score cutoff, editable live from Settings.
 *
 * Saving: a change shows at once, then goes to the database through `writes` (the server actions in
 * lib/actions.ts, passed in by the app layout). If a write fails, the job goes back to where it was
 * and the toast says so; the aging days and the cutoff go back too. That toast stays its full time: news that
 * comes in meanwhile (a run that just ended) waits behind it. Without `writes` (the /styleguide sandbox, tests) nothing is saved.
 * When the server sends fresh data (after a write, or a new daily run), jobs with no write still
 * on its way take the server's version.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react"

import type { WriteResult } from "@/lib/actions"
import { relativeDay as relativeDayOf } from "@/lib/format"
import {
  ageBucket,
  ageNote as ageNoteOf,
  applyBlocked,
  awaitsAnswer,
  buildLists,
  clampAging,
  clampCutoff,
  countsOf,
  isLockedRepost,
  placeOf,
  saveBlocked,
  searchJobs,
  STATUS_LABEL,
  wording,
  type AgeBucket,
  type Counts,
  type Lists,
} from "@/lib/lifecycle"
import type { AgingRule, Job, RunInfo, Status } from "@/lib/types"
import { forgetUnsent, rememberUnsent, takeUnsent } from "@/lib/unsent"

type JobState = Pick<Job, "status" | "history" | "closedReason">

export type ActionKind = "save" | "skip" | "markApplied" | "checkIn" | "move" | "undo" | "opened" | "notYet" | "blocked" | "failed" | "refreshed"

export type Action = {
  /** Unique per action; use as a React key so a new action restarts the toast. */
  id: number
  kind: ActionKind
  jobId: string
  from: Status
  to: Status
  /** What happened: "Saved", "Skipped", "Marked as applied", "Undone". */
  headline: string
  /** Where it went: "moved to To apply", "hidden from New matches", "back in New matches". */
  where: string
  /** Which job: "Data Analyst at Arroyo Health". */
  detail: string
  /** False for undo confirmations, "opened", "not yet", blocked and failed actions. */
  undoable: boolean
  /** A link of its own (run toasts: "Open New matches"); job actions get theirs from where the job went. */
  link?: { label: string; href: string } | null
  /** A notice's own Undo (the email watcher's Got it, Dismiss, a pick): the toast's Undo calls it. */
  onUndo?: () => void
}

/** A message that isn't about one job (Refresh, the daily run). Never undoable. */
export type Notice = Pick<Action, "headline" | "where" | "detail" | "link" | "onUndo"> & {
  kind: "refreshed" | "blocked" | "failed"
  /** Something that ended by itself (a run, an email check, tailoring, drafts), not the answer to a click. */
  news?: boolean
}

/**
 * The toast on screen, and the ones waiting for their turn (only ever behind one that's on screen).
 *
 * A save that waited 5 seconds for a run's lock fails at the moment that run ends, because the server answers
 * nothing while it waits: "Couldn't save" and the run's own toast arrive together. Whatever comes second must
 * not wipe out the failure. So behind a failure, news waits, and so does the answer to a click made before the
 * failure showed. The answer to a click made since (trying again) takes its place.
 */
type Toasts = {
  shown: Action | null
  waiting: Action[]
  /** When `shown` came on screen, in ms. */
  since: number
  /** You clicked something since then. */
  clicked: boolean
}

/** A failure you act over sooner than this comes back after: you were already going through a list. */
const READ_MS = 2000

const on = (shown: Action | null, waiting: Action[], since: number): Toasts => ({ shown, waiting, since, clicked: false })

/** What you did to a job just now: shown at once. A failure of that same job is out of date. */
const showNow = (a: Action, now: number) => (t: Toasts): Toasts => {
  const missed = t.shown?.kind === "failed" && now - t.since < READ_MS ? [t.shown, ...t.waiting] : t.waiting
  return on(a, missed.filter((w) => !(w.kind === "failed" && w.jobId && w.jobId === a.jobId)), now)
}

/** What came in later: a failure, news, or the answer to a click. */
const showInTurn = (a: Action, now: number, news = false) => (t: Toasts): Toasts =>
  t.shown?.kind === "failed" && (news || !t.clicked) ? { ...t, waiting: [...t.waiting, a] } : on(a, t.waiting, now)

const showNext = (now: number) => (t: Toasts): Toasts => on(t.waiting[0] ?? null, t.waiting.slice(1), now)

export type Opened = {
  /** ISO date the posting was opened. */
  date: string
  /** null until answered; "notYet" after "Not yet" (the reminder stays until applied or skipped). */
  answer: "notYet" | null
}

/** The server actions the store saves through (lib/actions.ts). */
export type LifecycleWrites = {
  saveStatus: (input: { jobId: string; from: Status; to: Status; actionId: string; reason?: string }) => Promise<WriteResult>
  undoActions: (input: { jobId: string; actionIds: string[]; expect: Status; restoreTo: Status; opened?: Opened }) => Promise<WriteResult>
  saveOpened: (input: { jobId: string }) => Promise<WriteResult>
  saveNotYet: (input: { jobId: string }) => Promise<WriteResult>
  saveSettings: (input: { aging?: AgingRule; cutoff?: number }) => Promise<WriteResult>
}

/**
 * `key` ties the action to the history row the database wrote for it, so Undo can remove it.
 * `openedBefore` is set only when the action removed the job's opened-posting entry, so Undo can put it back.
 */
type Snapshot = { action: Action; key: string; before: JobState; openedBefore: Opened | undefined; undone: boolean }

export type Lifecycle = {
  today: string
  lastRun: RunInfo
  jobs: Job[]
  get: (id: string | null | undefined) => Job | undefined
  lists: Lists
  counts: Counts

  save: (id: string) => Action
  skip: (id: string) => Action
  markApplied: (id: string) => Action
  /** Any move along the lifecycle, including back (e.g. Applied → To apply). */
  moveTo: (id: string, to: Status, opts?: { reason?: string }) => Action
  /** Undo one action (default: the latest undoable one). Returns the "Undone" action, or null. */
  undo: (actionId?: number) => Action | null
  toast: Action | null
  dismissToast: () => void
  /** Show a toast that isn't about a job (Refresh, the daily run). */
  notify: (n: Notice) => void
  /** Jobs that moved in the last few seconds, by job id. */
  recent: Record<string, Action>

  /** Call when the user opens a posting. The check-in appears when they come back. */
  markOpened: (id: string) => Action
  opened: (id: string) => Opened | undefined
  /** The job to ask "Did you apply?" about right now, or null. */
  checkIn: Job | null
  /** True when the question should take focus (you just came back from the posting, or asked for it). */
  checkInFocus: boolean
  /** Yes → Applied, dated today (undoable). No → stays where it is; the reminder stays. */
  answerCheckIn: (id: string, applied: boolean) => Action
  requestCheckIn: (id: string) => void
  dismissCheckIn: () => void

  aging: AgingRule
  setAging: (rule: Partial<AgingRule>) => void
  cutoff: number
  setCutoff: (score: number) => void
  bucketOf: (j: Pick<Job, "foundOn">) => AgeBucket
  /** "Found 5 days ago · moved to Older". */
  ageNote: (j: Pick<Job, "foundOn" | "added">) => string
  /** "today", "yesterday", "3 days ago", "Oct 6". */
  relativeDay: (iso: string) => string
  search: (query: string) => Job[]
}

const Ctx = createContext<Lifecycle | null>(null)

const RECENT_MS = 5000
/** Settings are saved once the slider or day field has been still this long. */
const SETTINGS_DEBOUNCE_MS = 500

const stateOf = (j: Job): JobState => ({ status: j.status, history: j.history, closedReason: j.closedReason })

/** Opened postings worth keeping: a job we know, still New or To apply, and not a locked repost. */
function validOpened(opened: Record<string, Opened>, jobs: Map<string, Job>, state: Record<string, JobState>) {
  return Object.fromEntries(
    Object.entries(opened).filter(([id]) => {
      const j = jobs.get(id)
      return !!j && !isLockedRepost({ status: state[id]?.status ?? j.status, repostOf: j.repostOf }) && awaitsAnswer(state[id]?.status)
    }),
  )
}

/** The most recently opened posting you haven't answered about, to ask on arrival. */
function firstUnanswered(opened: Record<string, Opened>): string | null {
  const unanswered = Object.entries(opened)
    .filter(([, o]) => o.answer === null)
    .sort(([, a], [, b]) => b.date.localeCompare(a.date))
  return unanswered[0]?.[0] ?? null
}

export function LifecycleProvider({
  children,
  jobs: initialJobs,
  today,
  lastRun,
  aging: initialAging,
  cutoff: initialCutoff,
  opened: initialOpened,
  writes,
}: {
  children: React.ReactNode
  jobs: Job[]
  today: string
  lastRun: RunInfo
  aging: AgingRule
  cutoff: number
  /** Postings opened before this visit, from the database. */
  opened?: Record<string, Opened>
  /** Where changes are saved. Leave out for sandboxes like /styleguide: nothing is saved. */
  writes?: LifecycleWrites
}) {
  const base = useMemo(() => new Map(initialJobs.map((j) => [j.id, j])), [initialJobs])
  // Where a job's New and Skipped are: Worth moving for jobs live on /moving. Read through a ref so
  // the actions below don't change identity when the jobs reload.
  const baseRef = useRef(base)
  useEffect(() => {
    baseRef.current = base
  }, [base])
  const placeFor = useCallback((id: string, status: Status) => placeOf(status, !!baseRef.current.get(id)?.moveFor, !!baseRef.current.get(id)?.added), [])
  const [state, setState] = useState<Record<string, JobState>>(() => Object.fromEntries(initialJobs.map((j) => [j.id, stateOf(j)])))
  const [log, setLog] = useState<Snapshot[]>([])
  const [toasts, setToasts] = useState<Toasts>({ shown: null, waiting: [], since: 0, clicked: false })
  const toast = toasts.shown
  // While a failure is on screen: a click anywhere else (Enter and Space on a button are clicks too) means what
  // answers it may take its place.
  const failure = toast?.kind === "failed" ? toast.id : null
  useEffect(() => {
    if (failure === null) return
    const onClick = (e: MouseEvent) => {
      if (e.target instanceof Element && e.target.closest('[role="status"]')) return
      setToasts((t) => (t.shown?.id === failure && !t.clicked ? { ...t, clicked: true } : t))
    }
    window.addEventListener("click", onClick, true)
    return () => window.removeEventListener("click", onClick, true)
  }, [failure])
  const [recent, setRecent] = useState<Record<string, Action>>({})
  const [openedMap, setOpenedMap] = useState<Record<string, Opened>>(() => validOpened(initialOpened ?? {}, base, state))
  /** The job to ask about, and whether to move focus to the question (only on returning to the tab). */
  const [checkInState, setCheckInState] = useState<{ id: string; focus: boolean } | null>(() => {
    const id = firstUnanswered(openedMap)
    return id ? { id, focus: false } : null
  })
  const checkInId = checkInState?.id ?? null
  const setCheckInId = useCallback((id: string | null, focus = false) => setCheckInState(id ? { id, focus } : null), [])
  const [aging, setAgingState] = useState<AgingRule>(initialAging)
  const [cutoff, setCutoffState] = useState(initialCutoff)

  const nextId = useRef(1)
  const timers = useRef<Map<string, ReturnType<typeof setTimeout>>>(new Map())
  /** The posting the user just left to look at; asked about when the window regains focus. */
  const awaiting = useRef<string | null>(null)
  // Mirrors of state, so the action callbacks can return their result synchronously.
  const stateRef = useRef(state)
  const logRef = useRef(log)
  const openedRef = useRef(openedMap)
  const settingsRef = useRef({ aging: initialAging, cutoff: initialCutoff })
  /** The settings the database has, to go back to when a save fails. */
  const savedSettings = useRef({ aging: initialAging, cutoff: initialCutoff })
  /** Writes still on their way, per job id ("settings" for Settings). Fresh server data skips these. */
  const pending = useRef(new Map<string, number>())
  const settingsTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  /** Actions whose write failed: the database never had them, so undoing them needs no write. */
  const failedKeys = useRef(new Set<string>())

  // Leaving: a settings change still waiting for its pause is sent now, not dropped. (Strict Mode in
  // dev runs this straight after mounting too, which matters when a remembered change was just queued.)
  const flushSettingsRef = useRef<() => void>(() => {})
  useEffect(() => {
    const t = timers.current
    return () => {
      t.forEach(clearTimeout)
      flushSettingsRef.current()
    }
  }, [])

  const writeOpened = useCallback((next: Record<string, Opened>) => {
    openedRef.current = next
    setOpenedMap(next)
  }, [])

  /** Puts a new state and log in place. Saving to the database happens in the caller. */
  const commit = useCallback((nextState: Record<string, JobState>, nextLog: Snapshot[]) => {
    stateRef.current = nextState
    logRef.current = nextLog
    setState(nextState)
    setLog(nextLog)
  }, [])

  // Fresh data from the server (after a write, or a new daily run): it's the truth, except for jobs
  // with a write still on its way, which keep what you just did.
  const firstJobs = useRef(initialJobs)
  useEffect(() => {
    if (firstJobs.current === initialJobs) return
    firstJobs.current = initialJobs
    const local = stateRef.current
    commit(Object.fromEntries(initialJobs.map((j) => [j.id, pending.current.get(j.id) ? (local[j.id] ?? stateOf(j)) : stateOf(j)])), logRef.current)
  }, [initialJobs, commit])
  // Compared by value: every refresh sends new objects, and an unchanged rule mustn't undo a local change.
  const firstSettings = useRef(JSON.stringify({ aging: initialAging, cutoff: initialCutoff }))
  useEffect(() => {
    const now = JSON.stringify({ aging: initialAging, cutoff: initialCutoff })
    if (firstSettings.current === now) return
    firstSettings.current = now
    savedSettings.current = { aging: initialAging, cutoff: initialCutoff }
    if (pending.current.get("settings")) return
    settingsRef.current = { aging: initialAging, cutoff: initialCutoff }
    setAgingState(initialAging)
    setCutoffState(initialCutoff)
  }, [initialAging, initialCutoff])

  // Coming back from the company's site: ask about the posting just opened.
  useEffect(() => {
    const onReturn = () => {
      if (document.visibilityState !== "visible" || !awaiting.current) return
      const id = awaiting.current
      awaiting.current = null
      if (awaitsAnswer(stateRef.current[id]?.status)) {
        // The "we'll ask when you come back" toast has done its job; don't show both at once.
        setToasts((t) => (t.shown?.kind === "opened" ? showNext(Date.now())(t) : t))
        setCheckInId(id, true)
      }
    }
    window.addEventListener("focus", onReturn)
    document.addEventListener("visibilitychange", onReturn)
    return () => {
      window.removeEventListener("focus", onReturn)
      document.removeEventListener("visibilitychange", onReturn)
    }
  }, [setCheckInId])

  const flagRecent = useCallback((a: Action) => {
    setRecent((r) => ({ ...r, [a.jobId]: a }))
    const old = timers.current.get(a.jobId)
    if (old) clearTimeout(old)
    timers.current.set(
      a.jobId,
      setTimeout(() => {
        setRecent((r) => {
          if (r[a.jobId]?.id !== a.id) return r
          const next = { ...r }
          delete next[a.jobId]
          return next
        })
        timers.current.delete(a.jobId)
      }, RECENT_MS),
    )
  }, [])

  const detailOf = useCallback(
    (id: string) => {
      const j = base.get(id)
      return j ? `${j.title} at ${j.company}` : id
    },
    [base],
  )

  /** An action that changes nothing (blocked, opened, not yet, failed): just a message. */
  const note = useCallback(
    (id: string, kind: ActionKind, headline: string, where: string): Action => {
      const status = stateRef.current[id]?.status ?? "new"
      const a: Action = { id: nextId.current++, kind, jobId: id, from: status, to: status, headline, where, detail: detailOf(id), undoable: false }
      setToasts(kind === "failed" ? showInTurn(a, Date.now()) : showNow(a, Date.now()))
      return a
    },
    [detailOf],
  )

  /** Sends one write; counts it as pending for `scope` until it's back. Calls `onFail` with the reason. */
  const send = useCallback((scope: string, run: () => Promise<WriteResult>, onFail: (error: string) => void) => {
    pending.current.set(scope, (pending.current.get(scope) ?? 0) + 1)
    run()
      .catch((): WriteResult => ({ ok: false, error: "the app couldn't reach the server" }))
      .then((r) => {
        const left = (pending.current.get(scope) ?? 1) - 1
        if (left > 0) pending.current.set(scope, left)
        else pending.current.delete(scope)
        if (!r.ok) onFail(r.error)
      })
  }, [])

  /** A status write failed: put the job back to before that action (and drop what came after it). */
  const revertAction = useCallback(
    (key: string, error: string) => {
      failedKeys.current.add(key)
      const entries = logRef.current
      const idx = entries.findIndex((e) => e.key === key)
      // Already undone, or reverted along with an earlier failed action on the same job.
      if (idx < 0 || entries[idx].undone) return
      const { action, before, openedBefore } = entries[idx]
      const nextLog = entries.map((e, i) => (i >= idx && e.action.jobId === action.jobId && !e.undone ? { ...e, undone: true } : e))
      if (openedBefore) writeOpened({ ...openedRef.current, [action.jobId]: openedBefore })
      commit({ ...stateRef.current, [action.jobId]: before }, nextLog)
      note(action.jobId, "failed", "Couldn't save", `${error} · it's back in ${placeFor(action.jobId, before.status)}`)
    },
    [commit, note, writeOpened, placeFor],
  )

  const apply = useCallback(
    (id: string, to: Status, kind: ActionKind, reason?: string): Action => {
      const before = stateRef.current[id]
      if (!before) return note(id, "blocked", "Not found", "this job isn't in the list")
      const from = before.status
      if (from === to) return note(id, "blocked", `Already ${STATUS_LABEL[to]}`, `it's in ${placeFor(id, to)}`)
      const { headline, where } = wording(to, from, !!baseRef.current.get(id)?.moveFor, !!baseRef.current.get(id)?.added)
      const a: Action = { id: nextId.current++, kind, jobId: id, from, to, headline, where, detail: detailOf(id), undoable: true }
      const closedReason = to === "closed" ? (reason ?? "Closed by you") : undefined
      const after: JobState = { status: to, history: [...before.history, { status: to, date: today }], closedReason }
      const existing = openedRef.current[id]
      // Applied, skipped or closed: nothing left to ask about.
      const openedBefore = existing && !awaitsAnswer(to) ? existing : undefined
      if (openedBefore) {
        const next = { ...openedRef.current }
        delete next[id]
        writeOpened(next)
        if (awaiting.current === id) awaiting.current = null
      }
      const key = crypto.randomUUID()
      commit({ ...stateRef.current, [id]: after }, [...logRef.current, { action: a, key, before, openedBefore, undone: false }])
      setCheckInState((c) => (c?.id === id ? null : c))
      setToasts(showNow(a, Date.now()))
      flagRecent(a)
      if (writes) send(id, () => writes.saveStatus({ jobId: id, from, to, actionId: key, reason: closedReason }), (error) => revertAction(key, error))
      return a
    },
    [note, detailOf, flagRecent, writeOpened, commit, today, writes, send, revertAction, placeFor],
  )

  const current = useCallback(
    (id: string) => {
      const j = base.get(id)
      const s = stateRef.current[id]
      return j && s ? { ...j, ...s } : undefined
    },
    [base],
  )

  const save = useCallback(
    (id: string) => {
      const j = current(id)
      const blocked = j && saveBlocked(j)
      return blocked ? note(id, "blocked", blocked.headline, blocked.where) : apply(id, "saved", "save")
    },
    [apply, current, note],
  )

  const skip = useCallback((id: string) => apply(id, "skipped", "skip"), [apply])

  const markApplied = useCallback(
    (id: string, kind: ActionKind = "markApplied") => {
      const j = current(id)
      const blocked = j && applyBlocked(j)
      return blocked ? note(id, "blocked", blocked.headline, blocked.where) : apply(id, "applied", kind)
    },
    [apply, current, note],
  )

  const moveTo = useCallback((id: string, to: Status, opts?: { reason?: string }) => apply(id, to, "move", opts?.reason), [apply])

  const undo = useCallback(
    (actionId?: number): Action | null => {
      const entries = logRef.current
      const idx = actionId === undefined ? entries.findLastIndex((e) => !e.undone) : entries.findIndex((e) => e.action.id === actionId && !e.undone)
      if (idx < 0) return null
      const target = entries[idx]
      const { jobId } = target.action
      const now = stateRef.current[jobId]
      // The job left the app (e.g. a new daily run closed its listing): nothing to put back.
      if (!now) return null
      // Undoing an action also undoes anything done to the same job after it.
      const later = (e: Snapshot, i: number) => i >= idx && e.action.jobId === jobId && !e.undone
      const undoneKeys = entries.filter(later).map((e) => e.key)
      const openedBefore = entries.find((e, i) => later(e, i) && e.openedBefore)?.openedBefore
      const nextLog = entries.map((e, i) => (later(e, i) ? { ...e, undone: true } : e))
      if (openedBefore) writeOpened({ ...openedRef.current, [jobId]: openedBefore })
      const restored = target.before
      const a: Action = {
        id: nextId.current++,
        kind: "undo",
        jobId,
        from: now.status,
        to: restored.status,
        headline: "Undone",
        where: `back in ${placeFor(jobId, restored.status)}`,
        detail: detailOf(jobId),
        undoable: false,
      }
      commit({ ...stateRef.current, [jobId]: restored }, nextLog)
      setToasts(showNow(a, Date.now()))
      flagRecent(a)
      if (writes)
        send(
          jobId,
          () => writes.undoActions({ jobId, actionIds: undoneKeys, expect: now.status, restoreTo: restored.status, opened: openedBefore }),
          (error) => {
            // The database never had those actions (their own writes failed): what's shown is right.
            if (undoneKeys.every((k) => failedKeys.current.has(k))) return
            // Put the undone actions back, if nothing else has happened to the job since.
            if (stateRef.current[jobId] !== restored) return
            const keys = new Set(undoneKeys)
            if (openedBefore) {
              const next = { ...openedRef.current }
              delete next[jobId]
              writeOpened(next)
            }
            commit(
              { ...stateRef.current, [jobId]: now },
              logRef.current.map((e) => (keys.has(e.key) ? { ...e, undone: false } : e)),
            )
            note(jobId, "failed", "Couldn't undo", `${error} · it's still in ${placeFor(jobId, now.status)}`)
          },
        )
      return a
    },
    [detailOf, flagRecent, writeOpened, commit, writes, send, note, placeFor],
  )

  const markOpened = useCallback(
    (id: string) => {
      const s = stateRef.current[id]
      const j = base.get(id)
      if (s && j && awaitsAnswer(s.status) && !isLockedRepost({ status: s.status, repostOf: j.repostOf })) {
        writeOpened({ ...openedRef.current, [id]: { date: today, answer: null } })
        awaiting.current = id
        if (writes) send(id, () => writes.saveOpened({ jobId: id }), (error) => note(id, "failed", "Couldn't save", `${error} · we won't ask about it after a reload`))
        return note(id, "opened", "Opened the posting", "when you come back, we'll ask if you applied")
      }
      return note(id, "opened", "Opened the posting", `it's in ${placeFor(id, s?.status ?? "new")}`)
    },
    [base, note, writeOpened, today, writes, send, placeFor],
  )

  const answerCheckIn = useCallback(
    (id: string, applied: boolean) => {
      setCheckInId(null)
      if (applied) return markApplied(id, "checkIn")
      const o = openedRef.current[id]
      const answered: Opened | null = o ? { ...o, answer: "notYet" } : null
      if (answered) writeOpened({ ...openedRef.current, [id]: answered })
      if (writes)
        send(id, () => writes.saveNotYet({ jobId: id }), (error) => {
          // Back to not answered, and asked again, unless the job or the question has moved on.
          if (o && openedRef.current[id] === answered && awaitsAnswer(stateRef.current[id]?.status)) {
            writeOpened({ ...openedRef.current, [id]: o })
            setCheckInState((c) => c ?? { id, focus: false })
          }
          note(id, "failed", "Couldn't save", `${error} · your answer wasn't saved`)
        })
      const status = stateRef.current[id]?.status ?? "new"
      return note(id, "notYet", "Not applied yet", `still in ${placeFor(id, status)}, marked “Opened, not marked applied”`)
    },
    [markApplied, note, writeOpened, setCheckInId, writes, send, placeFor],
  )

  /** Takes the settings change waiting for its pause, if there is one: stops the timer and drops
   * its pending count (whatever sends it next counts itself). */
  const takeQueuedSettings = useCallback(() => {
    if (!settingsTimer.current) return false
    clearTimeout(settingsTimer.current)
    settingsTimer.current = null
    const left = (pending.current.get("settings") ?? 1) - 1
    if (left > 0) pending.current.set("settings", left)
    else pending.current.delete("settings")
    return true
  }, [])

  /** Sends the settings now, if a change is waiting. */
  const flushSettings = useCallback(() => {
    if (!writes || !takeQueuedSettings()) return
    const sent = settingsRef.current
    send(
      "settings",
      async () => {
        const r = await writes.saveSettings(sent)
        if (r.ok) savedSettings.current = sent
        return r
      },
      (error) => {
        // A newer change is waiting or on its way: it decides what's shown.
        if (pending.current.get("settings")) return
        settingsRef.current = savedSettings.current
        setAgingState(savedSettings.current.aging)
        setCutoffState(savedSettings.current.cutoff)
        setToasts(showInTurn({ id: nextId.current++, kind: "failed", jobId: "", from: "new", to: "new", headline: "Couldn't save", where: error, detail: "Your settings are as they were", undoable: false }, Date.now()))
      },
    )
  }, [writes, send, takeQueuedSettings])
  useEffect(() => {
    flushSettingsRef.current = flushSettings
  }, [flushSettings])

  /** Saves the aging rule and cutoff once they've been still for a moment (a slider fires many times). */
  const queueSettings = useCallback(() => {
    if (!writes) return
    forgetUnsent("lists") // a change remembered from an earlier unload is older than this one
    if (settingsTimer.current) clearTimeout(settingsTimer.current)
    else pending.current.set("settings", (pending.current.get("settings") ?? 0) + 1)
    settingsTimer.current = setTimeout(flushSettings, SETTINGS_DEBOUNCE_MS)
  }, [writes, flushSettings])

  // Reloading or closing the tab right after a change: the page unloads, which cancels a server
  // action's request, so the change goes as a beacon (app/api/settings/lists) instead.
  useEffect(() => {
    const onHide = () => {
      if (!writes || !settingsTimer.current) return
      const body = JSON.stringify(settingsRef.current)
      if (!navigator.sendBeacon?.("/api/settings/lists", new Blob([body], { type: "text/plain" }))) return flushSettings()
      takeQueuedSettings()
      rememberUnsent("lists", settingsRef.current)
    }
    window.addEventListener("pagehide", onHide)
    return () => window.removeEventListener("pagehide", onHide)
  }, [writes, flushSettings, takeQueuedSettings])

  // The page before this one sent a change as it unloaded, and this one may have rendered first.
  useEffect(() => {
    const unsent = takeUnsent("lists") as { aging?: AgingRule; cutoff?: number } | undefined
    if (!unsent || !writes) return
    const { aging: a, cutoff: c } = settingsRef.current
    const agingOk = unsent.aging && Number.isFinite(unsent.aging.olderAfterDays) && Number.isFinite(unsent.aging.hideAfterDays)
    const cutoffOk = typeof unsent.cutoff === "number" && Number.isFinite(unsent.cutoff)
    const next = { aging: agingOk ? clampAging(unsent.aging!, a) : a, cutoff: cutoffOk ? clampCutoff(unsent.cutoff!) : c }
    if (JSON.stringify(next) === JSON.stringify({ aging: a, cutoff: c })) return // the beacon got there first
    settingsRef.current = next
    setAgingState(next.aging)
    setCutoffState(next.cutoff)
    queueSettings()
    // Once, on the first load only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const setAging = useCallback(
    (rule: Partial<AgingRule>) => {
      const next = clampAging(rule, settingsRef.current.aging)
      settingsRef.current = { ...settingsRef.current, aging: next }
      setAgingState(next)
      queueSettings()
    },
    [queueSettings],
  )
  const setCutoff = useCallback(
    (score: number) => {
      const next = clampCutoff(score)
      settingsRef.current = { ...settingsRef.current, cutoff: next }
      setCutoffState(next)
      queueSettings()
    },
    [queueSettings],
  )
  const dismissToast = useCallback(() => setToasts(showNext(Date.now())), [])
  const notify = useCallback(({ news, ...n }: Notice) => {
    setToasts(showInTurn({ id: nextId.current++, jobId: "", from: "new", to: "new", undoable: !!n.onUndo, ...n }, Date.now(), news))
  }, [])
  const requestCheckIn = useCallback((id: string) => setCheckInId(id, true), [setCheckInId])
  const dismissCheckIn = useCallback(() => setCheckInId(null), [setCheckInId])

  const value = useMemo<Lifecycle>(() => {
    // A job's "next step" belongs to the status it was written for; drop it once the job moves.
    const jobs: Job[] = initialJobs.map((j) => {
      const s = state[j.id] ?? stateOf(j)
      return { ...j, ...s, next: s.status === j.status ? j.next : undefined }
    })
    const byId = new Map(jobs.map((j) => [j.id, j]))
    const recency = new Map(log.flatMap((e, i) => (e.undone ? [] : [[e.action.jobId, i] as const])))
    const lists = buildLists(jobs, { aging, cutoff, today, opened: openedMap, recency })
    const checkIn = checkInId ? byId.get(checkInId) : undefined
    return {
      today,
      lastRun,
      jobs,
      get: (id) => (id ? byId.get(id) : undefined),
      lists,
      counts: countsOf(jobs, lists),
      save,
      skip,
      markApplied: (id) => markApplied(id),
      moveTo,
      undo,
      toast,
      dismissToast,
      notify,
      recent,
      markOpened,
      opened: (id) => openedMap[id],
      checkIn: checkIn && awaitsAnswer(checkIn.status) ? checkIn : null,
      checkInFocus: !!checkInState?.focus,
      answerCheckIn,
      requestCheckIn,
      dismissCheckIn,
      aging,
      setAging,
      cutoff,
      setCutoff,
      bucketOf: (j) => ageBucket(j.foundOn, aging, today),
      ageNote: (j) => (j.added ? `Added by you ${relativeDayOf(j.added.on, today)}` : ageNoteOf(j.foundOn, aging, today)),
      relativeDay: (iso) => relativeDayOf(iso, today),
      search: (query) => searchJobs(jobs, query),
    }
  }, [
    initialJobs, state, log, aging, cutoff, today, lastRun, openedMap, checkInId, checkInState, save, skip, markApplied, moveTo, undo, toast,
    dismissToast, notify, recent, markOpened, answerCheckIn, requestCheckIn, dismissCheckIn, setAging, setCutoff,
  ])

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useLifecycle(): Lifecycle {
  const v = useContext(Ctx)
  if (!v) throw new Error("useLifecycle must be used inside <LifecycleProvider> (mounted in app/(app)/layout.tsx)")
  return v
}
