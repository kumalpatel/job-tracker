/**
 * The email watcher's types and rules, shared by the server and the browser. Python writes the
 * emails (inbox/); the rules for what an email does to its job are inbox/actions.py's, ported here
 * so a suggestion follows the job's live status: once the job is there (moved from the suggestion,
 * by hand, or by Undo back), the suggestion hides or comes back by itself.
 */
import type { Status } from "./types"

export const EMAIL_KINDS = ["confirmation", "interview", "rejection", "offer"] as const
export type EmailKind = (typeof EMAIL_KINDS)[number]
export type EmailOutcome = "none" | "unmatched" | "not_tracked" | "applied" | "suggested" | "accepted" | "dismissed" | "undone"

export type EmailItem = {
  id: string
  kind: EmailKind
  /** "Acme Recruiting" (the From name, else the address). */
  sender: string
  subject: string
  summary: string
  company: string | null
  role: string | null
  /** UTC ISO. */
  receivedAt: string
  /** "Dec 20", "today"-free: the page words it. Local ISO day. */
  receivedDay: string
  /** "2:14 PM", local. */
  receivedTime: string
  gmailUrl: string
  jobId: string | null
  outcome: EmailOutcome
  /** Interview emails: flagged on Home until seen. */
  seen: boolean
  /** Thread id, to group a thread's emails into one flag. */
  thread: string
  /** When the row last changed: a change shown before the server confirmed it applies only to this version. */
  version: string
}

export type EmailCheckInfo = {
  id: number
  trigger: "hourly" | "daily" | "manual"
  state: "running" | "ok" | "failed"
  startedAt: string
  finishedAt: string | null
  /** "2:00 PM". */
  finishedTime: string | null
  /** Local ISO day it finished on. */
  finishedDay: string | null
  found: number
  failedPart: "gmail" | "claude" | "other" | null
  error: string | null
  /** What it found, for the toast and Settings. */
  interviews: number
  applied: number
  suggested: number
  unmatched: number
}

export type EmailState = {
  connected: boolean
  /** The signed-in Gmail address. */
  account: string | null
  /** The hourly check (and the one after the morning run) is on. */
  on: boolean
  running: boolean
  /** The latest check that has ended (ok or failed). */
  last: EmailCheckInfo | null
  /** When the last check that worked finished (local day and time). */
  lastOk: { day: string; time: string } | null
  /** While running: when the check started ("2:14 PM"). */
  startedTime?: string | null
  /** "3:00 PM": when the hourly check runs next (about an hour after the last one), or null when off. */
  nextTime: string | null
}

export type EmailInfo = EmailState & { items: EmailItem[] }

export const EMAIL_IDLE: EmailInfo = { connected: false, account: null, on: false, running: false, last: null, lastOk: null, nextTime: null, items: [] }

/** Where each kind would move its job. */
export const TARGET: Record<EmailKind, Status> = { confirmation: "applied", interview: "interviewing", offer: "offer", rejection: "closed" }
const RANK: Partial<Record<Status, number>> = { new: 0, saved: 1, applied: 2, interviewing: 3, offer: 4 }

/** inbox/actions.py decide(): "applied" (move it now), "suggested" or "none". */
export function decide(kind: EmailKind, status: Status, locked: boolean): "applied" | "suggested" | "none" {
  if (locked) return "none"
  if (kind === "rejection") return status === "closed" || status === "skipped" ? "none" : "suggested"
  const target = RANK[TARGET[kind]]!
  const rank = RANK[status]
  if (rank !== undefined && rank >= target) return "none"
  if (kind === "confirmation" && (status === "new" || status === "saved")) return "applied"
  return "suggested"
}

/** The move an email still suggests for its job's live status, or null when there's nothing left to suggest. */
export function suggestionOf(item: Pick<EmailItem, "kind" | "outcome" | "jobId">, status: Status | undefined): Status | null {
  if (item.outcome !== "suggested" || !item.jobId || !status) return null
  return decide(item.kind, status, false) === "none" ? null : TARGET[item.kind]
}

export const KIND_LABEL: Record<EmailKind, string> = { confirmation: "Application received", interview: "Interview", rejection: "Rejection", offer: "Offer" }

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

/** "1 interview invite, 2 moves to confirm, 1 email to match, 1 marked Applied" (DESIGN.md, Email toasts); "nothing new". */
export function checkSummary(c: Pick<EmailCheckInfo, "found" | "interviews" | "applied" | "suggested" | "unmatched">): string {
  const parts = [
    c.interviews && plural(c.interviews, "interview invite", "interview invites"),
    c.suggested && plural(c.suggested, "move to confirm", "moves to confirm"),
    c.unmatched && plural(c.unmatched, "email to match", "emails to match"),
    c.applied && `${c.applied} marked Applied`,
  ].filter(Boolean) as string[]
  return parts.length ? parts.join(", ") : "nothing new"
}

/** The one failure that doesn't fix itself by the next hour. */
export const signInExpired = (c: Pick<EmailCheckInfo, "state" | "failedPart" | "error"> | null) => !!c && c.state === "failed" && c.failedPart === "gmail" && /sign-in expired|revoked|isn't connected|can't be read|isn't read-only/i.test(c.error ?? "")

export const STAGE_WORD: Record<EmailKind, string> = { confirmation: "Applied", interview: "Interviewing", offer: "Offer", rejection: "Closed" }
