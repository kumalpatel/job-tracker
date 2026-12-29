"use client"

/**
 * The email watcher's UI (DESIGN.md, Email watcher): Home's interview flag and From your email
 * block, the Pick the job dialog, and the job page's suggestion card, Emails section and the
 * "Marked Applied from an email" line.
 *
 * A suggestion follows the job's live status (lib/email-shared.ts suggestionOf): accepting it is an
 * ordinary lifecycle move (toast, Undo), and once the job is there it leaves by itself; Undo of the
 * move brings it back. Put-aways (Got it, Dismiss, Not in my tracker) and a pick show at once, are
 * saved through the email provider's writes, and say so in a toast with their own Undo.
 */
import { AlertTriangle, CalendarClock, ChevronDown, ExternalLink, Mail, Undo2 } from "lucide-react"
import Link from "next/link"
import { useCallback, useMemo, useRef, useState } from "react"

import { Button, buttonVariants } from "@/components/ui/button"
import { Command, CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command"
import { KIND_LABEL, signInExpired, STAGE_WORD, suggestionOf, TARGET, type EmailItem, type EmailKind } from "@/lib/email-shared"
import { formatDate, relativeDay as relativeDayOf } from "@/lib/format"
import { isApplication, placeOf, STATUS_LABEL } from "@/lib/lifecycle"
import { jobHref, ROUTES } from "@/lib/routes"
import type { Job, Status } from "@/lib/types"
import { cn } from "@/lib/utils"

import { useEmail, type PutAway } from "./email-provider"
import { useLifecycle } from "./lifecycle-provider"
import { Block, blockAfter, keepFocusAfter } from "./page-parts"
import { StatusChip } from "./status"
import { aboveRowLink, chip, clickableRow, focusRing, kicker, press, stretchedLink, typeScale } from "./styles"
import { useRefreshInPlace } from "./refresh-in-place"

const SHOWN = 5

const KIND_STYLE: Record<EmailKind, string> = {
  interview: "bg-stage-interviewing/10 text-stage-interviewing",
  offer: "bg-stage-offer/10 text-stage-offer",
  rejection: "bg-stage-closed/10 text-stage-closed",
  confirmation: "bg-stage-applied/10 text-stage-applied",
}
const KIND_WORD: Record<EmailKind, string> = { interview: "Interview", offer: "Offer", rejection: "Rejected", confirmation: "Confirmation" }

export function KindChip({ kind }: { kind: EmailKind }) {
  return <span className={cn(chip, KIND_STYLE[kind])}>{KIND_WORD[kind]}</span>
}

export function GmailLink({ item, className }: { item: Pick<EmailItem, "gmailUrl">; className?: string }) {
  return (
    <a href={item.gmailUrl} target="_blank" rel="noreferrer" className={cn("rounded-sm font-semibold whitespace-nowrap text-brand underline-offset-4 hover:underline", focusRing, aboveRowLink, className)}>
      Open in Gmail<span className="sr-only"> (opens in a new tab)</span>
    </a>
  )
}

/** "today at 9:14 AM", "yesterday at …", "Dec 18". */
function useWhen() {
  const { today } = useLifecycle()
  return useCallback(
    (e: Pick<EmailItem, "receivedDay" | "receivedTime">) => {
      const day = relativeDayOf(e.receivedDay, today)
      return day === "today" || day === "yesterday" ? `${day} at ${e.receivedTime}` : formatDate(e.receivedDay)
    },
    [today],
  )
}

/** The address an email came from: the From line's name is often "no-reply"; show what was stored. */
const fromLine = (e: EmailItem) => e.sender

/** Items with the provider's not-yet-confirmed changes applied. */
function useItems(items: EmailItem[]): EmailItem[] {
  const { patches } = useEmail()
  return useMemo(() => items.map((e) => (patches[e.id]?.version === e.version ? { ...e, ...patches[e.id].change } : e)), [items, patches])
}

/** A flagged interview: unseen, not put away, and (when it was a suggestion) the job isn't there yet. */
function flagged(e: EmailItem, status: Status | undefined) {
  if (e.kind !== "interview" || e.seen || ["dismissed", "not_tracked", "accepted", "undone"].includes(e.outcome)) return false
  return e.outcome !== "suggested" || suggestionOf(e, status) !== null
}

const titleOf = (job: Job | undefined, e: EmailItem) => (job ? job.title : e.role || "this job")

/* ---------------- Actions ---------------- */

/** Where focus goes once an email's row or invite leaves: the next one, the block heading, the next block's heading, or the page heading. */
function leaving(): () => void {
  const at = document.activeElement
  const row = at instanceof HTMLElement ? at.closest("li") : null
  const neighbour = blockAfter(at instanceof HTMLElement ? at.closest("section") : null)
  return () => {
    if (row) return keepFocusAfter(row)
    requestAnimationFrame(() => {
      const active = document.activeElement
      if (!active || active === document.body || !document.contains(active)) (neighbour() ?? document.querySelector<HTMLElement>("main h1"))?.focus({ preventScroll: true })
    })
  }
}

/** After Undo, the email comes back once the page reloads: focus its title (or invite heading), unless you moved focus. */
function focusRestoredEmail(id: string) {
  const atUndo = document.activeElement
  let frames = 0
  const tick = () => {
    const active = document.activeElement
    const free = !active || active === document.body || !document.contains(active) || active === atUndo || !!active.closest("[data-sonner-toast]")
    if (!free) return
    const el = Array.from(document.querySelectorAll<HTMLElement>(`main [data-email-focus="${CSS.escape(id)}"]`)).find((x) => x.getClientRects().length > 0)
    if (el) el.focus({ preventScroll: true })
    else if (++frames < 60) requestAnimationFrame(tick)
  }
  requestAnimationFrame(tick)
}

function useEmailActions() {
  const { writes, patch } = useEmail()
  const L = useLifecycle()
  const { refresh } = useRefreshInPlace()

  const failed = useCallback(
    (headline: string, error: string) => L.notify({ kind: "failed", headline, where: error, detail: "Nothing was changed", link: null }),
    [L],
  )

  const revert = useCallback(
    (e: EmailItem, how: PutAway, others: string[] = []) => {
      patch(e, null)
      for (const o of others) patch({ id: o, version: "" }, null)
      writes?.revertEmailAction?.({ emailId: e.id, how, others }).then(
        (r) => {
          if (!r.ok) failed("Couldn't undo", r.error)
          else {
            L.notify({ kind: "refreshed", headline: "Undone", where: "the email is back", detail: e.subject || e.summary, link: null })
            focusRestoredEmail(e.id)
          }
          refresh()
        },
        () => failed("Couldn't undo", "the app didn't answer"),
      )
    },
    [writes, patch, failed, L, refresh],
  )

  /** Got it / Dismiss / Not in my tracker. */
  const putAway = useCallback(
    (e: EmailItem, how: "seen" | "dismiss" | "not_tracked", group: EmailItem[], toast: { headline: string; where: string }) => {
      if (!writes?.putAwayEmail) return
      const all = [e, ...group.filter((g) => g.id !== e.id)]
      const refocus = leaving()
      for (const g of all) patch(g, how === "seen" ? { seen: true } : { seen: true, outcome: how === "dismiss" ? "dismissed" : "not_tracked" })
      refocus()
      writes.putAwayEmail({ emailId: e.id, how, others: all.slice(1).map((g) => g.id) }).then(
        (r) => {
          if (!r.ok) {
            for (const g of all) patch(g, null)
            failed("Couldn't save", r.error)
            return
          }
          const others = (r.marked ?? []).filter((id) => id !== e.id)
          L.notify({ kind: "refreshed", ...toast, detail: e.subject || e.summary, link: null, onUndo: () => revert(e, how, others) })
          refresh()
        },
        () => {
          for (const g of all) patch(g, null)
          failed("Couldn't save", "the app didn't answer")
        },
      )
    },
    [writes, patch, failed, L, revert, refresh],
  )

  const gotIt = useCallback(
    (e: EmailItem, group: EmailItem[]) => putAway(e, "seen", group, { headline: "Got it", where: e.jobId ? "the invite stays on the job page" : "the invite stays in From your email" }),
    [putAway],
  )
  const dismiss = useCallback(
    (e: EmailItem) => {
      const job = L.get(e.jobId)
      putAway(e, "dismiss", [], { headline: "Dismissed", where: `${titleOf(job, e)} stays in ${job ? placeOf(job.status, !!job.moveFor, !!job.added) : "its list"}` })
    },
    [putAway, L],
  )
  const notTracked = useCallback((e: EmailItem) => putAway(e, "not_tracked", [], { headline: "Dismissed", where: "not one of your jobs" }), [putAway])

  const accept = useCallback(
    (e: EmailItem) => {
      if (!e.jobId) return
      const to = TARGET[e.kind]
      const refocus = leaving()
      L.moveTo(e.jobId, to, to === "closed" ? { reason: "Rejected" } : undefined)
      refocus()
    },
    [L],
  )

  const pick = useCallback(
    (e: EmailItem, job: Job) => {
      if (!writes?.pickEmailJob) return
      patch(e, { jobId: job.id, outcome: "none" })
      writes.pickEmailJob({ emailId: e.id, jobId: job.id }).then(
        (r) => {
          if (!r.ok) {
            patch(e, null)
            failed("Couldn't match it", r.error)
            focusRestoredEmail(e.id) // the dialog closed: back to the email, not the top of the page
            return
          }
          patch(e, { outcome: r.outcome ?? "none" })
          focusRestoredEmail(e.id)
          const detail =
            r.outcome === "applied" ? "Marked as applied" : r.outcome === "suggested" ? `Move to ${STAGE_WORD[e.kind]}? is waiting on the job` : "Nothing to change"
          L.notify({
            kind: "refreshed",
            headline: "Matched",
            where: `${job.title} at ${job.company}`,
            detail,
            link: null,
            onUndo: () => revert(e, "pick"),
          })
          refresh()
        },
        () => {
          patch(e, null)
          failed("Couldn't match it", "the app didn't answer")
          focusRestoredEmail(e.id)
        },
      )
    },
    [writes, patch, failed, L, revert, refresh],
  )

  const undoApplied = useCallback(
    (e: EmailItem) => {
      if (!writes?.undoEmailApplied) return
      const refocus = leaving()
      patch(e, { outcome: "undone" })
      refocus()
      writes.undoEmailApplied({ emailId: e.id }).then(
        (r) => {
          if (!r.ok) {
            patch(e, null)
            failed("Couldn't undo", r.error)
            return
          }
          const job = L.get(e.jobId)
          L.notify({ kind: "refreshed", headline: "Moved back", where: `now in ${r.status ? placeOf(r.status, !!job?.moveFor, !!job?.added) : "its list"}`, detail: job ? `${job.title} at ${job.company}` : e.subject, link: null })
          refresh()
        },
        () => {
          patch(e, null)
          failed("Couldn't undo", "the app didn't answer")
        },
      )
    },
    [writes, patch, failed, L, refresh],
  )

  return { gotIt, dismiss, notTracked, accept, pick, undoApplied, canWrite: !!writes }
}

/* ---------------- Pick the job ---------------- */

const PICK_ORDER = (s: Status) => (isApplication(s) ? 0 : s === "saved" ? 1 : 2)

function PickDialog({ email, onClose, onPick }: { email: EmailItem | null; onClose: () => void; onPick: (job: Job) => void }) {
  const L = useLifecycle()
  const when = useWhen()
  const [query, setQuery] = useState("")
  const [forId, setForId] = useState<string | null>(null)
  // A new email opens with its company in the field.
  if (email && forId !== email.id) {
    setForId(email.id)
    setQuery(email.company ?? "")
  }
  const results = useMemo(() => {
    const found = query.trim() ? L.search(query) : []
    return [...found].sort((a, b) => PICK_ORDER(a.status) - PICK_ORDER(b.status)).slice(0, 40)
  }, [L, query])
  const selectAll = useCallback((el: HTMLInputElement | null) => {
    if (el) requestAnimationFrame(() => el.select())
  }, [])
  return (
    <CommandDialog
      open={!!email}
      onOpenChange={(o) => {
        if (!o) onClose()
      }}
      title="Which job is this email about?"
      description={email ? [email.company, email.role, when(email), email.subject && `“${email.subject}”`].filter(Boolean).join(" · ") : ""}
      className="sm:max-w-2xl"
    >
      <Command shouldFilter={false}>
        {email && (
          <div aria-hidden className="flex flex-col gap-0.5 border-b px-4 pt-4 pb-3">
            <p className="font-bold">Which job is this email about?</p>
            <p className="text-sm wrap-anywhere text-muted-foreground">
              {[email.company, email.role, when(email), email.subject && `“${email.subject}”`].filter(Boolean).join(" · ")}
            </p>
          </div>
        )}
        <CommandInput ref={selectAll} value={query} onValueChange={setQuery} placeholder="Search your jobs by title or company…" />
        <CommandList className="max-h-96">
          <CommandEmpty>
            {query.trim() ? `No jobs match “${query}”. Try the company's name or a word from the title.` : "Type a title or company."}
          </CommandEmpty>
          {results.length > 0 && (
            <CommandGroup heading={`${results.length} ${results.length === 1 ? "job" : "jobs"}, applications first`}>
              {results.map((j) => (
                <CommandItem key={j.id} value={j.id} onSelect={() => onPick(j)} className="flex items-center gap-3 py-2">
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="truncate font-semibold">{j.title}</span>
                    <span className="truncate text-xs text-muted-foreground">{j.company}</span>
                  </span>
                  <StatusChip job={j} />
                </CommandItem>
              ))}
            </CommandGroup>
          )}
        </CommandList>
      </Command>
    </CommandDialog>
  )
}

/** The Pick the job dialog and its opener, with focus back on the button after Esc. */
function usePicker(onPick: (e: EmailItem, job: Job) => void) {
  const [email, setEmail] = useState<EmailItem | null>(null)
  const opener = useRef<HTMLElement | null>(null)
  const open = (e: EmailItem, el: HTMLElement | null) => {
    opener.current = el
    setEmail(e)
  }
  const dialog = (
    <PickDialog
      email={email}
      onClose={() => {
        setEmail(null)
        requestAnimationFrame(() => opener.current?.focus({ preventScroll: true }))
      }}
      onPick={(job) => {
        if (email) onPick(email, job)
        setEmail(null)
      }}
    />
  )
  return { open, dialog }
}

/* ---------------- Home: the interview flag ---------------- */

export function InterviewFlag({ items: raw }: { items: EmailItem[] }) {
  const L = useLifecycle()
  const items = useItems(raw)
  const when = useWhen()
  const act = useEmailActions()
  const picker = usePicker(act.pick)
  // One flag per job (or per thread while unmatched), newest email first.
  const groups = useMemo(() => {
    const by = new Map<string, EmailItem[]>()
    for (const e of items) {
      if (!flagged(e, L.get(e.jobId)?.status)) continue
      const key = e.jobId ? `job:${e.jobId}` : `thread:${e.thread}`
      by.set(key, [...(by.get(key) ?? []), e])
    }
    return [...by.values()]
  }, [items, L])
  if (!groups.length) return null

  const several = groups.length > 1
  return (
    <section id="interview" aria-labelledby="interview-h" className="scroll-mt-20 rounded-3xl bg-stage-interviewing/10 p-5 md:p-6">
      {several && (
        <p id="interview-h" className="flex items-center gap-2 text-sm font-bold text-stage-interviewing">
          <CalendarClock className="size-4" aria-hidden />
          {groups.length} interview invites
        </p>
      )}
      <ul className={cn("flex flex-col", several && "mt-3")}>
        {groups.map((group, i) => {
          const e = group[0]
          const job = L.get(e.jobId)
          const status = job?.status
          const headingId = several ? `interview-${e.id}` : "interview-h"
          return (
            <li key={e.id} className={cn("flex flex-col gap-2", i > 0 && "mt-4 border-t border-stage-interviewing/20 pt-4")}>
              {!several && (
                <p className="flex items-center gap-2 text-sm font-bold text-stage-interviewing">
                  <CalendarClock className="size-4" aria-hidden />
                  Interview invite · {when(e)}
                </p>
              )}
              <h2 id={headingId} tabIndex={-1} data-email-focus={e.id} className={cn(typeScale.sectionTitle, "outline-none")}>
                {job ? (
                  <Link href={`${jobHref(job.id, "home")}#emails`} className={cn("rounded-sm underline-offset-4 hover:underline", focusRing)}>
                    {job.title} at {job.company}
                  </Link>
                ) : (
                  <>Interview invite from {e.company ?? e.sender}</>
                )}
              </h2>
              {several && <p className="-mt-1 text-sm font-semibold text-stage-interviewing">{when(e)}</p>}
              {!job && <p className="-mt-1 text-sm text-muted-foreground">{e.role ? `${e.role} · not matched to a job yet` : "Not matched to a job yet"}</p>}
              <p className="text-base">{e.summary}</p>
              <p className="text-sm wrap-anywhere text-muted-foreground">
                {group.length > 1 ? `${group.length} emails · latest from ` : "From "}
                {fromLine(e)}
                {e.subject ? ` · “${e.subject}”` : ""}
              </p>
              <div className="mt-1 flex flex-wrap gap-2">
                {!job ? (
                  <Button variant="brand" className={cn("w-full sm:w-auto", press)} onClick={(ev) => picker.open(e, ev.currentTarget)} disabled={!act.canWrite}>
                    Pick the job
                  </Button>
                ) : status && suggestionOf({ ...e, outcome: "suggested" }, status) ? (
                  <Button variant="brand" className={cn("w-full sm:w-auto", press)} onClick={() => act.accept(e)}>
                    Move to Interviewing
                  </Button>
                ) : (
                  <Link href={`${jobHref(job.id, "home")}#emails`} className={cn(buttonVariants({ variant: "outline" }), "w-full sm:w-auto", press)}>
                    Open job
                  </Link>
                )}
                <a
                  href={e.gmailUrl}
                  target="_blank"
                  rel="noreferrer"
                  className={cn(buttonVariants({ variant: "outline" }), "w-full sm:w-auto", press)}
                >
                  <ExternalLink aria-hidden />
                  Open in Gmail<span className="sr-only"> (opens in a new tab)</span>
                </a>
                <Button variant="ghost" className={cn("w-full sm:w-auto", press)} onClick={() => act.gotIt(e, group)} disabled={!act.canWrite}>
                  Got it
                </Button>
              </div>
            </li>
          )
        })}
      </ul>
      {picker.dialog}
    </section>
  )
}

/* ---------------- Home: From your email ---------------- */

export function FromYourEmail({ items: raw }: { items: EmailItem[] }) {
  const L = useLifecycle()
  const { state } = useEmail()
  const items = useItems(raw)
  const when = useWhen()
  const act = useEmailActions()
  const picker = usePicker(act.pick)
  const [all, setAll] = useState(false)

  const statusOf = useCallback((e: EmailItem) => L.get(e.jobId)?.status, [L])
  const waiting = items.filter((e) => !flagged(e, statusOf(e)) && ((e.outcome === "suggested" && suggestionOf(e, statusOf(e))) || (e.outcome === "unmatched" && !e.jobId)))
  const applied = items.filter((e) => e.outcome === "applied")
  const rows = [...waiting, ...applied]
  const stopped = state.on && signInExpired(state.last)
  if (!rows.length && !stopped) return null

  const moves = waiting.filter((e) => e.outcome === "suggested").length
  const toMatch = waiting.length - moves
  const result = [
    moves && `${moves} ${moves === 1 ? "move" : "moves"} to confirm`,
    toMatch && `${toMatch} ${toMatch === 1 ? "email" : "emails"} to match`,
    applied.length && `${applied.length} marked Applied`,
  ]
    .filter(Boolean)
    .join(", ")
  const checkedDay = state.lastOk ? relativeDayOf(state.lastOk.day, L.today) : null
  const checkedOn = checkedDay === "today" ? "" : checkedDay === "yesterday" ? "yesterday " : state.lastOk ? `on ${formatDate(state.lastOk.day)} ` : ""
  const checked = state.lastOk ? ` · checked ${checkedOn}at ${state.lastOk.time}` : ""
  const shown = all ? rows : rows.slice(0, SHOWN)

  return (
    <Block
      id="email"
      title="From your email"
      note={
        result ? (
          <>
            <span className="font-semibold text-foreground">{result}</span>
            {checked}
          </>
        ) : undefined
      }
      className="scroll-mt-20"
    >
      {stopped && (
        <p className="mx-5 mb-3 flex items-start gap-2 rounded-2xl bg-warning/10 p-3 text-sm md:mx-6">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
          <span>
            <span className="font-bold text-warning">Email checks stopped: Gmail&apos;s sign-in expired.</span> Connect again so interview emails keep reaching you.{" "}
            <Link href={`${ROUTES.settings}#email`} className={cn("rounded-sm font-semibold text-brand underline-offset-4 hover:underline", focusRing)}>
              Open Settings
            </Link>
          </span>
        </p>
      )}
      {shown.length > 0 && (
        <ul className="flex flex-col">
          {shown.map((e) => {
            const job = L.get(e.jobId)
            const unmatched = e.outcome === "unmatched"
            const isApplied = e.outcome === "applied"
            const canUndo = isApplied && job?.status === "applied"
            return (
              <li key={e.id} className={cn("flex flex-col gap-3 border-t px-5 py-3 sm:flex-row sm:items-center md:px-6", job && !unmatched && clickableRow)}>
                <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <div className="flex min-w-0 items-center gap-2">
                    <KindChip kind={e.kind} />
                    {job && !unmatched ? (
                      <Link href={`${jobHref(job.id, "home")}#emails`} data-email-focus={e.id} className={cn("truncate rounded-sm font-bold underline-offset-4 hover:underline", focusRing, stretchedLink)}>
                        {job.title}
                      </Link>
                    ) : (
                      <span tabIndex={-1} data-email-focus={e.id} className="truncate font-bold outline-none">
                        {e.company ?? e.sender}
                        {e.role ? ` · ${e.role}` : ""}
                      </span>
                    )}
                  </div>
                  <p className="text-sm text-muted-foreground">
                    {unmatched
                      ? `Not matched to a job · ${when(e)}`
                      : isApplied
                        ? `${job?.company ?? e.company ?? ""} · marked Applied from this email on ${formatDate(e.receivedDay)}`
                        : `${job?.company ?? e.company ?? ""} · ${when(e)}`}{" "}
                    · <GmailLink item={e} />
                  </p>
                  <p className="line-clamp-2 text-sm">{e.summary}</p>
                </div>
                <div className={cn("flex shrink-0 flex-wrap items-center gap-1", aboveRowLink)}>
                  {unmatched ? (
                    <>
                      <Button variant="outline" size="sm" className={press} onClick={(ev) => picker.open(e, ev.currentTarget)} disabled={!act.canWrite}>
                        Pick the job
                      </Button>
                      <Button variant="ghost" size="sm" className={press} onClick={() => act.notTracked(e)} disabled={!act.canWrite}>
                        Not in my tracker
                      </Button>
                    </>
                  ) : isApplied ? (
                    canUndo && (
                      <Button variant="ghost" size="sm" className={press} onClick={() => act.undoApplied(e)} disabled={!act.canWrite}>
                        <Undo2 aria-hidden />
                        Undo
                      </Button>
                    )
                  ) : (
                    <>
                      <Button variant="outline" size="sm" className={press} onClick={() => act.accept(e)}>
                        Move to {STAGE_WORD[e.kind]}
                      </Button>
                      <Button variant="ghost" size="sm" className={press} onClick={() => act.dismiss(e)} disabled={!act.canWrite}>
                        Dismiss
                      </Button>
                    </>
                  )}
                </div>
              </li>
            )
          })}
        </ul>
      )}
      {rows.length > SHOWN && (
        <div className="flex justify-end border-t px-5 py-3 md:px-6">
          <Button variant="ghost" size="sm" onClick={() => setAll((v) => !v)} aria-expanded={all} className={press}>
            {all ? "Show fewer" : `Show ${rows.length - SHOWN} more`}
            <ChevronDown className={cn("transition-transform motion-reduce:transition-none", all && "rotate-180")} aria-hidden />
          </Button>
        </div>
      )}
      {picker.dialog}
    </Block>
  )
}

/* ---------------- Job page ---------------- */

/** The aside's card: the newest move an email suggests for this job. */
export function EmailSuggestion({ job, emails: raw }: { job: Job; emails: EmailItem[] }) {
  const emails = useItems(raw)
  const when = useWhen()
  const act = useEmailActions()
  const waiting = emails.filter((e) => suggestionOf(e, job.status))
  const e = waiting[0]
  if (!e) return null
  return (
    <section aria-labelledby="email-suggestion" className="flex flex-col gap-3 rounded-3xl border bg-card p-5 md:p-6">
      <p className={cn(kicker, "flex items-center gap-1.5")}>
        <Mail className="size-3.5" aria-hidden />
        From your email
      </p>
      <p className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
        <KindChip kind={e.kind} /> {when(e)}
      </p>
      <h2 id="email-suggestion" tabIndex={-1} data-email-focus={e.id} className="font-bold outline-none">
        Move to {STAGE_WORD[e.kind]}?
      </h2>
      <p className="text-sm">{e.summary}</p>
      <p className="text-sm wrap-anywhere text-muted-foreground">
        From {fromLine(e)} · <GmailLink item={e} />
      </p>
      <div className="grid grid-cols-2 gap-2">
        <Button variant="outline" className={press} onClick={() => act.accept(e)}>
          Move to {STAGE_WORD[e.kind]}
        </Button>
        <Button variant="ghost" className={press} onClick={() => act.dismiss(e)} disabled={!act.canWrite}>
          Dismiss
        </Button>
      </div>
      {waiting.length > 1 && (
        <a href="#emails" className={cn("rounded-sm text-sm font-semibold text-brand underline-offset-4 hover:underline", focusRing)}>
          {waiting.length - 1} more in Emails below
        </a>
      )}
    </section>
  )
}

/** Under "Where it is": the job is in Applied because an email said so, with its Undo. */
export function AppliedFromEmail({ job, emails: raw }: { job: Job; emails: EmailItem[] }) {
  const emails = useItems(raw)
  const act = useEmailActions()
  const e = job.status === "applied" ? emails.find((x) => x.outcome === "applied") : undefined
  if (!e) return null
  return (
    <p className="mt-2 text-sm text-muted-foreground">
      Marked Applied from an email on {formatDate(e.receivedDay)} ·{" "}
      <button type="button" onClick={() => act.undoApplied(e)} disabled={!act.canWrite} className={cn("rounded-sm font-semibold text-brand underline-offset-4 hover:underline", focusRing)}>
        Undo
      </button>
    </p>
  )
}

const OUTCOME_WORDS: Partial<Record<EmailItem["outcome"], string>> = { applied: "Marked Applied", dismissed: "Dismissed", undone: "Undone" }

/** The job's emails, newest first, with what was done about each. */
export function JobEmails({ job, emails: raw }: { job: Job; emails: EmailItem[] }) {
  const emails = useItems(raw)
  if (!emails.length) return null
  const outcome = (e: EmailItem) => {
    if (OUTCOME_WORDS[e.outcome]) return OUTCOME_WORDS[e.outcome]
    // Settled: accepted, or the job got there while the suggestion waited.
    if (e.outcome === "accepted" || (e.outcome === "suggested" && !suggestionOf(e, job.status))) return `You moved it to ${STATUS_LABEL[TARGET[e.kind]]}`
    return null
  }
  return (
    <section id="emails" aria-labelledby="emails-h" className="scroll-mt-20 rounded-3xl border bg-card p-5 md:p-6">
      <h2 id="emails-h" className="flex items-center gap-2 text-2xl font-black tracking-tight">
        Emails <span className={cn(chip, "bg-muted text-foreground")}>{emails.length}</span>
      </h2>
      <p className="text-sm text-muted-foreground">Hiring emails about this job, newest first. Only a summary is kept; the full email is in Gmail.</p>
      <ul className="mt-3 flex flex-col divide-y">
        {emails.map((e) => (
          <li key={e.id} className="flex flex-col gap-1 py-3">
            <p className="flex flex-wrap items-center gap-2">
              <KindChip kind={e.kind} />
              <span className="font-bold wrap-anywhere">{e.subject || KIND_LABEL[e.kind]}</span>
            </p>
            <p className="text-sm">{e.summary}</p>
            <p className="text-xs wrap-anywhere text-muted-foreground">
              {fromLine(e)} · {formatDate(e.receivedDay)}, {e.receivedTime} · <GmailLink item={e} />
            </p>
            {outcome(e) && <p className="text-xs text-muted-foreground">{outcome(e)}</p>}
          </li>
        ))}
      </ul>
    </section>
  )
}
