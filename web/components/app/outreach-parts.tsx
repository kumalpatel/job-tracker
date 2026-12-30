"use client"

/**
 * Networking's UI (DESIGN.md, Networking): the job page's Reach out section (the person the post
 * names, LinkedIn people searches, your people, the five drafts), its "Mark interviewed" button,
 * and Home's Follow-ups due block.
 *
 * Nothing here sends anything. Search buttons are links you open; drafts are text you copy. Every
 * write says what happened in a toast with Undo, and reloads in place (DESIGN.md, Scroll and focus).
 */
import {
  AlertTriangle,
  CalendarCheck,
  Check,
  ChevronDown,
  Copy,
  EllipsisVertical,
  ExternalLink,
  GraduationCap,
  LoaderCircle,
  PenLine,
  Pencil,
  Trash2,
  UserPlus,
  UserRound,
  UserSearch,
  UsersRound,
} from "lucide-react"
import Link from "next/link"
import { useCallback, useEffect, useId, useRef, useState } from "react"

import { Button, buttonVariants } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Textarea } from "@/components/ui/textarea"
import { formatDate } from "@/lib/format"
import {
  addDays,
  CONNECTION_LIMIT,
  CONTACT_LABEL,
  CONTACT_STATUSES,
  DRAFT_KINDS,
  DRAFT_LABEL,
  DRAFT_MAX,
  DRAFT_WHEN,
  draftForStage,
  dueWords,
  badPlaceholders,
  fill,
  firstName,
  isContactStatus,
  isDraftKind,
  NAMED_ROLE,
  noteLength,
  NO_REPLY_AFTER_DAYS,
  nudgeDue,
  NUDGE_AFTER_DAYS,
  peopleSearch,
  reachesOut,
  recipientFor,
  schoolShort,
  TEAM_SEARCH,
  type Contact,
  type ContactStatus,
  type Draft,
  type DraftKind,
  type DraftRun,
  type Followup,
  type Interview,
  type NamedPerson,
  type Outreach,
} from "@/lib/outreach-shared"
import { jobHref } from "@/lib/routes"
import type { Family, Job } from "@/lib/types"
import { cn } from "@/lib/utils"

import { useLifecycle } from "./lifecycle-provider"
import { useOutreachWrites } from "./outreach-provider"
import { Block, keepFocusAfter } from "./page-parts"
import { useRefreshInPlace } from "./refresh-in-place"
import { aboveRowLink, busyButton, chip, clickableRow, focusRing, kicker, press, stretchedLink, typeScale } from "./styles"

const POLL_MS = 2000
/** A run that hasn't shown up after this many polls didn't start (Python never wrote its row). */
const MAX_EMPTY_POLLS = 10
const SHOWN = 5
const linkClass = cn("rounded-sm font-semibold text-brand underline-offset-4 hover:underline", focusRing)

export const STATUS_CHIP: Record<ContactStatus, string> = {
  to_message: "bg-muted text-foreground",
  asked: "bg-stage-applied/10 text-stage-applied",
  replied: "bg-success/10 text-success",
  referred: "bg-success/10 text-success",
  no_reply: "bg-muted text-muted-foreground",
}

/* ---------------- shared helpers ---------------- */

type Done = { ok: true } | { ok: false; error: string }

/** Runs a write, then reloads in place; a failure gets a warning toast and `onFail`. */
export function useWrite() {
  const L = useLifecycle()
  const { refresh } = useRefreshInPlace()
  return useCallback(
    <T extends Done>(p: Promise<T> | undefined, headline: string, onOk: (r: T) => void, onFail?: () => void) => {
      if (!p) return
      p.then(
        (r) => {
          if (!r.ok) {
            onFail?.()
            L.notify({ kind: "failed", headline, where: r.error, detail: "Nothing was changed", link: null })
            return
          }
          onOk(r)
          refresh()
        },
        () => {
          onFail?.()
          L.notify({ kind: "failed", headline, where: "the app didn't answer", detail: "Nothing was changed", link: null })
        },
      )
    },
    [L, refresh],
  )
}

function useCopy() {
  const { notify } = useLifecycle()
  return useCallback(
    (text: string, what: string, where: string) => {
      const ok = () => notify({ kind: "refreshed", headline: "Copied", where: what, detail: where, link: null })
      const no = () => notify({ kind: "failed", headline: "Couldn't copy", where: "select the text and copy it yourself", detail: what, link: null })
      if (!navigator.clipboard) return no()
      navigator.clipboard.writeText(text).then(ok, no)
    },
    [notify],
  )
}

/** After Undo or an add, focus what came back (it appears once the page reloads), unless you moved focus. */
export function focusRestored(key: string) {
  const atUndo = document.activeElement
  let frames = 0
  const tick = () => {
    const a = document.activeElement
    const free = !a || a === document.body || !document.contains(a) || a === atUndo || !!a.closest("[data-sonner-toast]")
    if (!free) return
    const el = Array.from(document.querySelectorAll<HTMLElement>(`main [data-outreach-focus="${CSS.escape(key)}"]`)).find((x) => x.getClientRects().length > 0)
    if (el) el.focus({ preventScroll: true })
    else if (++frames < 600) requestAnimationFrame(tick) // up to about 10s: a slow reload still gets its focus
  }
  requestAnimationFrame(tick)
}

const sendHint = (k: DraftKind) => (k === "check_in" || k === "thank_you" ? "Paste it into your email" : "Paste it into LinkedIn")

/* ---------------- Job page: Mark interviewed ---------------- */

/** In the ActionPanel while the job is in Interviewing: a thank-you note is due the day you mark it, once a day. */
export function MarkInterviewed({ job, interviews }: { job: Job; interviews: Interview[] }) {
  const writes = useOutreachWrites()
  const L = useLifecycle()
  const run = useWrite()
  const [busy, setBusy] = useState(false)
  // Busy until the reload brings the new interviews, so a quick second click can't act on the old page.
  const [seen, setSeen] = useState(interviews.length)
  if (seen !== interviews.length) {
    setSeen(interviews.length)
    setBusy(false)
  }
  const markedToday = interviews.some((i) => i.day === L.today)
  const blocked = !writes || busy || markedToday

  const mark = () => {
    if (blocked) return
    setBusy(true)
    run(
      writes!.markInterviewedAction({ jobId: job.id }),
      "Couldn't save",
      (r) => {
        L.notify({
          kind: "refreshed",
          headline: "Marked interviewed",
          where: "a thank-you note is due today on Home",
          detail: `${job.title} at ${job.company}`,
          link: { label: "Open Home", href: "/#followups" },
          onUndo: () =>
            r.id &&
            run(writes!.undoInterviewedAction({ id: r.id, jobId: job.id }), "Couldn't undo", () =>
              L.notify({ kind: "refreshed", headline: "Undone", where: "no thank-you note due", detail: `${job.title} at ${job.company}`, link: null }),
            ),
        })
      },
      () => setBusy(false),
    )
  }

  const earlier = interviews.filter((i) => i.day !== L.today).map((i) => formatDate(i.day))
  return (
    <div className="flex flex-col gap-1.5 border-t pt-4">
      <Button variant="outline" size="lg" onClick={mark} aria-disabled={blocked || undefined} className={cn("w-full", press, busyButton)}>
        {markedToday ? <Check aria-hidden /> : <CalendarCheck aria-hidden />}
        {markedToday ? "Marked today" : "Mark interviewed"}
      </Button>
      <p className="text-xs text-muted-foreground">
        {markedToday
          ? "Interviewed today. Your thank-you note is below and on Home."
          : earlier.length
            ? `Interviewed ${earlier.join(", ")}. Mark each round; a thank-you note is due that day.`
            : "Had the interview? Mark it, and a thank-you note is due today on Home."}
      </p>
    </div>
  )
}

/* ---------------- Job page: Reach out ---------------- */

export function ReachOut({ job, outreach, resumePdf }: { job: Job; outreach: Outreach; resumePdf: string | null }) {
  const { contacts, named } = outreach
  const namedAdded = !!named && contacts.some((c) => c.fromPost || c.name === named.name)

  return (
    <section id="reach-out" aria-labelledby="reach-out-title" className="scroll-mt-20 rounded-3xl border bg-card p-5 md:p-6">
      <h2 id="reach-out-title" className="text-2xl font-black tracking-tight">
        Reach out
      </h2>
      <p className="mt-1 text-sm text-muted-foreground">Find someone at {job.company}, add them, and copy a note. Nothing is sent from here.</p>

      {named && <BestPerson job={job} named={named} added={namedAdded} />}

      <FindPeople company={job.company} school={outreach.school} family={job.family} />

      <People job={job} contacts={contacts} drafts={outreach.drafts} />

      <Drafts job={job} outreach={outreach} resumePdf={resumePdf} />
    </section>
  )
}

function BestPerson({ job, named, added }: { job: Job; named: NamedPerson; added: boolean }) {
  const writes = useOutreachWrites()
  const L = useLifecycle()
  const run = useWrite()
  const [busy, setBusy] = useState(false)
  const [seen, setSeen] = useState(added)
  if (seen !== added) {
    setSeen(added)
    setBusy(false)
  }
  const forJob = `${job.title} at ${job.company}`
  const add = () => {
    if (!writes || added || busy) return
    setBusy(true)
    run(
      writes.addPerson({ jobId: job.id, name: named.name, role: NAMED_ROLE[named.role], fromPost: true }),
      "Couldn't add them",
      (r) => {
        L.notify({
          kind: "refreshed",
          headline: "Added",
          where: `${named.name} is in your people`,
          detail: forJob,
          link: null,
          onUndo: () =>
            r.undo &&
            run(writes.restorePerson({ token: r.undo }), "Couldn't undo", () => {
              L.notify({ kind: "refreshed", headline: "Undone", where: `${named.name} is off your people`, detail: forJob, link: null })
              focusRestored("add-person")
            }),
        })
        if (r.id) focusRestored(`person:${r.id}`)
      },
      () => setBusy(false),
    )
  }

  return (
    <div className="mt-4 flex flex-col gap-3 rounded-2xl border p-4 sm:flex-row sm:items-center">
      <UserRound className="hidden size-5 shrink-0 text-muted-foreground sm:block" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className={kicker}>Best person to message</p>
        <p className="mt-0.5 font-bold wrap-anywhere">
          {named.name} <span className="font-normal text-muted-foreground">· {NAMED_ROLE[named.role]}</span>
        </p>
        <p className="text-sm text-muted-foreground">Named in the job post, so a note to them reaches the right desk.</p>
      </div>
      {added ? (
        <p className="flex items-center gap-1.5 text-sm font-semibold text-success">
          <Check className="size-4" aria-hidden />
          In your people
        </p>
      ) : (
        <Button variant="outline" onClick={add} aria-disabled={!writes || busy || undefined} className={cn("w-full sm:w-auto", press, busyButton)}>
          <UserPlus aria-hidden />
          Add to people
        </Button>
      )}
    </div>
  )
}

function FindPeople({ company, school, family }: { company: string; school: string | null; family: Family }) {
  const links = [
    ...(school ? [{ kind: "alumni" as const, icon: GraduationCap, label: `${schoolShort(school)} alumni` }] : []),
    { kind: "team" as const, icon: UsersRound, label: TEAM_SEARCH[family].label },
    { kind: "recruiters" as const, icon: UserSearch, label: "Recruiters" },
  ]
  return (
    <div className="mt-5">
      <h3 className={cn(kicker, "wrap-anywhere")}>Find people at {company} on LinkedIn</h3>
      <div className="mt-2 flex flex-col gap-2 sm:flex-row sm:flex-wrap">
        {links.map(({ kind, icon: Icon, label }) => (
          <a key={kind} href={peopleSearch(kind, company, school, family)} target="_blank" rel="noreferrer" className={cn(buttonVariants({ variant: "outline", size: "lg" }), "w-full sm:w-auto", press)}>
            <Icon aria-hidden />
            {label}
            <span className="sr-only"> at {company} on LinkedIn (opens in a new tab)</span>
          </a>
        ))}
      </div>
      <p className="mt-2 text-xs text-muted-foreground">
        {school ? "Opens a LinkedIn search in a new tab. Alumni answer most, so start there." : "Opens a LinkedIn search in a new tab. Add your school to your resume to search alumni too."}
      </p>
    </div>
  )
}

/* ---------------- People ---------------- */

function personLine(c: Contact, today: string): string {
  const day = (d: string) => (d === today ? "today" : formatDate(d))
  if (c.status === "no_reply" && c.stored === "asked" && c.nudgedOn) return `Asked ${day(c.askedOn ?? c.nudgedOn)}, nudged ${day(c.nudgedOn)} · no reminders now`
  if (c.status === "asked") {
    if (c.nudgedOn) return `Asked ${day(c.askedOn ?? c.nudgedOn)}, nudged ${day(c.nudgedOn)} · No reply on ${formatDate(addDays(c.nudgedOn, NO_REPLY_AFTER_DAYS))} if they don't answer`
    const due = nudgeDue(c)
    return `Asked ${day(c.askedOn!)}${due ? ` · nudge ${dueWords(due, today)}` : ""}`
  }
  if (c.status === "to_message") return c.fromPost ? "From the job post · copy the note, then mark them asked" : "Copy the note, then mark them asked"
  if (c.status === "replied") return "Replied · copy the yes reply when they agree to help"
  if (c.status === "referred") return "Referred you"
  return "No reply · no reminders now"
}

/**
 * What a person's ⋯ menu does, on the job page and in Applications' People: change their status or remove
 * them, with a toast and Undo. `forJob` names the job in the toast.
 */
export function usePersonWrites(forJob: (jobId: string) => string) {
  const writes = useOutreachWrites()
  const L = useLifecycle()
  const run = useWrite()
  const [hidden, setHidden] = useState<string[]>([])
  /** People with a write going: their buttons wait, so a double-click can't fail the second time. */
  const [pending, setPending] = useState<Record<string, string>>({})
  // A person is busy from the click until the reload brings their new version (or the write fails).
  const isBusy = (c: Contact) => pending[c.id] === c.version
  const done = (id: string) =>
    setPending((p) => Object.fromEntries(Object.entries(p).filter(([k]) => k !== id)))

  const restore = (c: Contact, token: string, where: string) =>
    writes &&
    run(writes.restorePerson({ token }), "Couldn't undo", () => {
      setHidden((h) => h.filter((x) => x !== c.id))
      L.notify({ kind: "refreshed", headline: "Undone", where, detail: forJob(c.jobId), link: null })
      focusRestored(`person:${c.id}`)
    })

  const setStatus = (c: Contact, status: ContactStatus) => {
    if (!writes || status === c.status || isBusy(c)) return
    setPending((p) => ({ ...p, [c.id]: c.version }))
    run(
      writes.setPersonStatus({ id: c.id, status, version: c.version }),
      "Couldn't save",
      (r) => {
        if (status === "asked" && c.status === "to_message") focusRestored(`person:${c.id}`)
        const where = status === "asked" ? `${c.name} is Asked · a nudge is due on ${formatDate(addDays(L.today, NUDGE_AFTER_DAYS))} if they don't reply` : `${c.name} is ${CONTACT_LABEL[status]}`
        L.notify({ kind: "refreshed", headline: "Saved", where, detail: forJob(c.jobId), link: null, onUndo: r.undo ? () => restore(c, r.undo!, `${c.name} is back as before`) : undefined })
      },
      () => done(c.id),
    )
  }

  const remove = (c: Contact, row: Element | null | undefined) => {
    if (!writes || isBusy(c)) return
    keepFocusAfter(row)
    setHidden((h) => [...h, c.id])
    run(
      writes.removePerson({ id: c.id }),
      "Couldn't remove them",
      (r) => L.notify({ kind: "refreshed", headline: "Removed", where: `${c.name} is off your people`, detail: forJob(c.jobId), link: null, onUndo: r.undo ? () => restore(c, r.undo!, `${c.name} is back in your people`) : undefined }),
      () => setHidden((h) => h.filter((x) => x !== c.id)),
    )
  }

  return { hidden, isBusy, setStatus, remove, ready: !!writes }
}

function People({ job, contacts, drafts }: { job: Job; contacts: Contact[]; drafts: Draft[] }) {
  const writes = useOutreachWrites()
  const L = useLifecycle()
  const copy = useCopy()
  const [adding, setAdding] = useState(false)
  const addButton = useRef<HTMLButtonElement>(null)
  const forJob = `${job.title} at ${job.company}`
  const { hidden, isBusy, setStatus, remove } = usePersonWrites(() => forJob)
  const shown = contacts.filter((c) => !hidden.includes(c.id))
  const draft = (k: DraftKind) => drafts.find((d) => d.kind === k)?.text ?? null

  return (
    <div className="mt-6">
      <h3 className={cn(typeScale.sectionTitle, "flex items-center gap-2")}>
        People
        {shown.length > 0 && <span className={cn(chip, "bg-muted text-foreground")}>{shown.length}</span>}
      </h3>
      {shown.length === 0 && !adding && <p className="mt-1 text-sm text-muted-foreground">No one yet. Search above, then add the person you&apos;ll message.</p>}
      {shown.length > 0 && (
        <ul className="mt-2 flex flex-col divide-y border-y">
          {shown.map((c) => {
            const due = nudgeDue(c)
            const kind: DraftKind | null = c.status === "to_message" ? "connection" : c.status === "replied" ? "yes_reply" : c.status === "asked" && due && due <= L.today ? "nudge" : null
            const note = kind ? draft(kind) : null
            const busy = isBusy(c)
            const onlyMenu = !(kind && note) && c.status !== "to_message"
            return (
              <li key={c.id} className={cn("flex gap-2 py-3", onlyMenu ? "items-start sm:items-center" : "flex-col sm:flex-row sm:items-center")}>
                <div className="min-w-0 flex-1">
                  <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                    {c.linkedinUrl ? (
                      <a href={c.linkedinUrl} target="_blank" rel="noreferrer" data-outreach-focus={`person:${c.id}`} className={cn("inline-flex min-w-0 items-center gap-1 rounded-sm font-bold underline-offset-4 hover:underline", focusRing)}>
                        <span className="truncate">{c.name}</span>
                        <ExternalLink className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
                        <span className="sr-only">(opens LinkedIn in a new tab)</span>
                      </a>
                    ) : (
                      <span tabIndex={-1} data-outreach-focus={`person:${c.id}`} className="truncate font-bold outline-none">
                        {c.name}
                      </span>
                    )}
                    {c.role && <span className="truncate text-sm text-muted-foreground">{c.role}</span>}
                    <span className={cn(chip, STATUS_CHIP[c.status])}>{CONTACT_LABEL[c.status]}</span>
                  </div>
                  <p className="text-sm text-muted-foreground">{personLine(c, L.today)}</p>
                </div>
                <div className="flex shrink-0 flex-wrap items-center gap-1">
                  {kind && note && (
                    <Button variant="outline" size="sm" className={press} onClick={() => copy(fill(note, { name: c.name, jobUrl: job.url }), `${DRAFT_LABEL[kind].toLowerCase()} for ${firstName(c.name)}`, sendHint(kind))}>
                      <Copy aria-hidden />
                      {kind === "connection" ? "Copy note" : kind === "yes_reply" ? "Copy reply" : "Copy nudge"}
                    </Button>
                  )}
                  {c.status === "to_message" && (
                    <Button variant="ghost" size="sm" className={cn(press, busyButton)} onClick={() => setStatus(c, "asked")} aria-disabled={!writes || busy || undefined}>
                      <Check aria-hidden />
                      Mark asked
                    </Button>
                  )}
                  <PersonMenu contact={c} onStatus={(s) => setStatus(c, s)} onRemove={(row) => remove(c, row)} disabled={!writes || busy} />
                </div>
              </li>
            )
          })}
        </ul>
      )}
      {adding ? (
        <AddPerson
          job={job}
          onClose={() => {
            setAdding(false)
            requestAnimationFrame(() => addButton.current?.focus({ preventScroll: true }))
          }}
          onAdded={() => setAdding(false)}
        />
      ) : (
        <Button ref={addButton} variant="outline" data-outreach-focus="add-person" className={cn("mt-3 w-full sm:w-auto", press)} onClick={() => setAdding(true)} disabled={!writes}>
          <UserPlus aria-hidden />
          Add a person
        </Button>
      )}
    </div>
  )
}

export function PersonMenu({ contact, onStatus, onRemove, disabled }: { contact: Contact; onStatus: (s: ContactStatus) => void; onRemove: (row: Element | null | undefined) => void; disabled: boolean }) {
  const trigger = useRef<HTMLButtonElement>(null)
  return (
    <DropdownMenu>
      <DropdownMenuTrigger ref={trigger} disabled={disabled} render={<Button variant="ghost" size="icon" className={cn("shrink-0", press)} aria-label={`More for ${contact.name}`} />}>
        <EllipsisVertical aria-hidden />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-auto min-w-56">
        <DropdownMenuGroup>
          <DropdownMenuLabel>Status</DropdownMenuLabel>
          <DropdownMenuRadioGroup value={contact.status} onValueChange={(v) => isContactStatus(v) && onStatus(v)}>
            {CONTACT_STATUSES.map((s) => (
              <DropdownMenuRadioItem key={s} value={s} closeOnClick>
                {CONTACT_LABEL[s]}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
        </DropdownMenuGroup>
        <DropdownMenuSeparator />
        <DropdownMenuGroup>
          <DropdownMenuItem onClick={() => onRemove(trigger.current?.closest("li"))}>
            <Trash2 aria-hidden />
            Remove {firstName(contact.name)}
          </DropdownMenuItem>
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

function AddPerson({ job, onClose, onAdded }: { job: Job; onClose: () => void; onAdded: () => void }) {
  const writes = useOutreachWrites()
  const L = useLifecycle()
  const run = useWrite()
  const { refresh } = useRefreshInPlace()
  const id = useId()
  const [name, setName] = useState("")
  const [role, setRole] = useState("")
  const [link, setLink] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const first = useRef<HTMLInputElement>(null)
  useEffect(() => first.current?.focus({ preventScroll: true }), [])
  const forJob = `${job.title} at ${job.company}`

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!writes || busy) return
    if (!name.trim()) return setError("Add their name.")
    setBusy(true)
    setError(null)
    writes.addPerson({ jobId: job.id, name, role: role || undefined, linkedin: link || undefined }).then(
      (r) => {
        setBusy(false)
        if (!r.ok) return setError(r.error[0].toUpperCase() + r.error.slice(1) + ".")
        const added = name.trim()
        onAdded()
        L.notify({
          kind: "refreshed",
          headline: "Added",
          where: `${added} is in your people`,
          detail: forJob,
          link: null,
          onUndo: () =>
            r.undo &&
            run(writes.restorePerson({ token: r.undo }), "Couldn't undo", () => {
              L.notify({ kind: "refreshed", headline: "Undone", where: `${added} is off your people`, detail: forJob, link: null })
              focusRestored("add-person")
            }),
        })
        if (r.id) focusRestored(`person:${r.id}`)
        refresh()
      },
      () => {
        setBusy(false)
        setError("The app didn't answer. Try again.")
      },
    )
  }

  return (
    <form onSubmit={submit} className="mt-3 flex flex-col gap-3 rounded-2xl border p-4" aria-label="Add a person">
      <div className="grid gap-3 sm:grid-cols-3">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${id}-name`}>Name</Label>
          <Input ref={first} id={`${id}-name`} value={name} onChange={(e) => setName(e.target.value)} maxLength={120} autoComplete="off" required />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${id}-role`}>Role (optional)</Label>
          <Input id={`${id}-role`} value={role} onChange={(e) => setRole(e.target.value)} maxLength={120} placeholder="Software Engineer" autoComplete="off" />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${id}-link`}>LinkedIn link (optional)</Label>
          <Input id={`${id}-link`} value={link} onChange={(e) => setLink(e.target.value)} inputMode="url" placeholder="linkedin.com/in/…" autoComplete="off" />
        </div>
      </div>
      {error && (
        <p className="flex items-start gap-2 text-sm text-warning" role="alert">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
          {error}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="outline" aria-disabled={busy || undefined} className={cn(press, busyButton)}>
          <UserPlus aria-hidden />
          Add
        </Button>
        <Button type="button" variant="ghost" onClick={onClose} className={press}>
          Cancel
        </Button>
      </div>
    </form>
  )
}

/* ---------------- Drafts ---------------- */

const NONE = "none"
const NAMED = "named"

function usePolledRun(jobId: string, initial: DraftRun | null) {
  const [run, setRun] = useState(initial)
  const [starting, setStarting] = useState(false)
  const [lost, setLost] = useState(false)
  const { refresh } = useRefreshInPlace()
  const L = useLifecycle()

  // The server's copy wins whenever it changes (a reload after the run ended, another tab).
  const key = initial ? `${initial.id}|${initial.running}` : ""
  const [seen, setSeen] = useState(key)
  if (seen !== key) {
    setSeen(key)
    setRun(initial)
  }

  const going = starting || !!run?.running
  useEffect(() => {
    if (!going) return
    let stop = false
    let empty = 0
    const tick = async () => {
      try {
        const r = await fetch(`/api/outreach?job=${encodeURIComponent(jobId)}`, { cache: "no-store" })
        const body = r.ok ? ((await r.json()) as { run: DraftRun | null }) : null
        if (stop) return
        if (!body || !body.run) {
          // Never showed up, or the app keeps refusing: it didn't start (a missing table, a process that died at once).
          if (++empty >= MAX_EMPTY_POLLS) {
            setStarting(false)
            setLost(true)
          }
          return
        }
        setRun(body.run)
        if (!body.run.running) {
          setStarting(false)
          const job = L.get(jobId)
          if (body.run.failure) L.notify({ kind: "failed", headline: "Drafts didn't finish", where: job?.company ?? "", detail: "See Reach out on this job", link: null, news: true })
          else L.notify({ kind: "refreshed", headline: "Drafts ready", where: `5 drafts for ${job?.company ?? "this job"}`, detail: "Copy one from Reach out", link: null, news: true })
          refresh()
        }
      } catch {
        // Try again on the next tick, but not forever.
        if (++empty >= MAX_EMPTY_POLLS) {
          setStarting(false)
          setLost(true)
        }
      }
    }
    const t = window.setInterval(tick, POLL_MS)
    return () => {
      stop = true
      window.clearInterval(t)
    }
  }, [going, jobId, L, refresh])

  return { run, going, lost, setStarting, setLost }
}

/** While another job's drafts are being written, watch that run, and reload in place once it ends (this job's button frees up). */
function useOtherRunEnds(jobId: string | null) {
  const { refresh } = useRefreshInPlace()
  useEffect(() => {
    if (!jobId) return
    let stop = false
    const t = window.setInterval(async () => {
      try {
        const r = await fetch(`/api/outreach?job=${encodeURIComponent(jobId)}`, { cache: "no-store" })
        const body = r.ok ? ((await r.json()) as { run: DraftRun | null }) : null
        if (!stop && body && !body.run?.running) {
          stop = true
          window.clearInterval(t)
          refresh()
        }
      } catch {
        // Try again on the next tick.
      }
    }, POLL_MS)
    return () => {
      stop = true
      window.clearInterval(t)
    }
  }, [jobId, refresh])
}

/** The draft named by the URL's hash (#draft-thank_you), kept up to date. */
function useHashDraft(): DraftKind | null {
  const [kind, setKind] = useState<DraftKind | null>(null)
  useEffect(() => {
    const read = () => {
      const k = window.location.hash.replace(/^#draft-/, "")
      setKind(isDraftKind(k) ? k : null)
    }
    read()
    window.addEventListener("hashchange", read)
    return () => window.removeEventListener("hashchange", read)
  }, [])
  return kind
}

function Drafts({ job, outreach, resumePdf }: { job: Job; outreach: Outreach; resumePdf: string | null }) {
  const writes = useOutreachWrites()
  const L = useLifecycle()
  const { contacts, drafts, named, busyWith } = outreach
  const { run, going, lost, setStarting, setLost } = usePolledRun(job.id, outreach.run)
  const [startError, setStartError] = useState<string | null>(null)
  const stage = draftForStage(job.status, contacts, L.today)
  // Who the open draft is for: the person whose nudge is due when the nudge opens first, else the next one to message.
  const nudgeFor = contacts.find((c) => c.status === "asked" && !!nudgeDue(c) && nudgeDue(c)! <= L.today)
  const defaultFor = (stage === "nudge" ? nudgeFor?.id : undefined) ?? contacts.find((c) => c.status === "to_message")?.id ?? contacts[0]?.id ?? (named ? NAMED : NONE)
  const [forId, setForId] = useState<string | null>(null)
  const chosen = forId ?? defaultFor
  const pick = chosen === NONE ? NONE : chosen === NAMED ? (named ? NAMED : NONE) : contacts.some((c) => c.id === chosen) ? chosen : defaultFor
  const picked = pick === NAMED ? named!.name : pick === NONE ? null : contacts.find((c) => c.id === pick)!.name
  const failure = run && !run.running ? run.failure : null
  const blocked = going || !!busyWith || !writes

  // The stage's draft first and open; the hash (from Home) opens its own.
  const hashed = useHashDraft()
  const order = [stage, ...DRAFT_KINDS.filter((k) => k !== stage)]
  const [open, setOpen] = useState<DraftKind[]>([stage])
  const [seenHash, setSeenHash] = useState<DraftKind | null>(null)
  if (hashed !== seenHash) {
    setSeenHash(hashed)
    if (hashed && !open.includes(hashed)) setOpen([...open, hashed])
  }
  useEffect(() => {
    if (!hashed) return
    // After the row has opened and Next has finished its own scroll for the navigation.
    const t = window.setTimeout(() => {
      const row = document.getElementById(`draft-${hashed}`)
      if (!row) return
      row.scrollIntoView({ block: "start" })
      row.querySelector<HTMLElement>("[aria-expanded]")?.focus({ preventScroll: true })
    }, 150)
    return () => window.clearTimeout(t)
  }, [hashed])
  const toggle = (k: DraftKind) => setOpen((o) => (o.includes(k) ? o.filter((x) => x !== k) : [...o, k]))

  useOtherRunEnds(going ? null : (busyWith?.jobId ?? null))

  const start = () => {
    if (blocked) return
    setStarting(true)
    setLost(false)
    setStartError(null)
    writes!.startDraftWriting(job.id).then(
      (r) => {
        if (!r.ok) {
          setStarting(false)
          setStartError(r.error)
        }
      },
      () => {
        setStarting(false)
        setStartError("the app didn't answer")
      },
    )
  }
  const options = [
    ...contacts.map((c) => ({ value: c.id, label: c.name })),
    ...(named && !contacts.some((c) => c.name === named.name) ? [{ value: NAMED, label: `${named.name} (from the post)` }] : []),
    { value: NONE, label: "No name (“Hi there”)" },
  ]
  const button = (
    <WriteButton label={going ? "Writing…" : drafts.length ? "Write again" : "Write drafts"} blocked={blocked} onClick={start} />
  )
  const status = (
    <div aria-live="polite">
      {going && (
        <div className="flex flex-col gap-1">
          <p className="flex items-center gap-2 font-bold">
            <LoaderCircle className="size-4 shrink-0 animate-spin text-muted-foreground motion-reduce:animate-none" aria-hidden />
            Writing and fact-checking your drafts
          </p>
          <p className="text-sm text-muted-foreground">{run?.running && run.startedTime ? `Started at ${run.startedTime}. ` : ""}You can leave this page; it keeps going.</p>
        </div>
      )}
      {!going && busyWith && (
        <p className="text-sm text-muted-foreground">
          One at a time: writing drafts for {busyWith.title} at {busyWith.company}.{" "}
          <Link href={`${jobHref(busyWith.jobId)}#reach-out`} className={linkClass}>
            Open that job
          </Link>
        </p>
      )}
      {(startError || lost) && (
        <p className="flex items-start gap-2 text-sm text-warning">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
          {startError ? `Couldn't start: ${startError.replace(/\.+$/, "")}.` : "It didn't start. Details may be in data/logs/last-outreach.log."}
        </p>
      )}
    </div>
  )

  return (
    <div className="mt-6 border-t pt-5">
      <h3 className={typeScale.sectionTitle}>Drafts</h3>
      {failure && <DraftFailureBlock run={run!} />}

      {drafts.length === 0 ? (
        <div className="mt-1 flex flex-col gap-3">
          <p className="text-sm text-muted-foreground">
            Writes a connection note, a reply for when they say yes, a nudge, a recruiter check-in and a thank-you note in about a minute, using only your library. Nothing is made up.
          </p>
          <div>{button}</div>
          {status}
        </div>
      ) : (
        <div className="mt-3 flex flex-col gap-3">
          <div className="flex flex-col gap-1.5 sm:flex-row sm:items-center sm:gap-3">
            <span className="text-sm font-semibold" id={`for-${job.id}`}>
              Writing to
            </span>
            <Select value={pick} onValueChange={(v) => v && setForId(v)}>
              <SelectTrigger aria-labelledby={`for-${job.id}`} className={cn("w-full bg-card sm:w-auto sm:min-w-56", focusRing, press)}>
                <SelectValue>{(v: string | null) => options.find((o) => o.value === v)?.label ?? ""}</SelectValue>
              </SelectTrigger>
              <SelectContent align="start" alignItemWithTrigger={false} className="w-auto min-w-56">
                {options.map((o) => (
                  <SelectItem key={o.value} value={o.value}>
                    {o.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <span className="text-xs text-muted-foreground">For the note, the yes reply and the nudge.</span>
          </div>
          <ul className="flex flex-col gap-2">
            {order.map((k) => {
              const d = drafts.find((x) => x.kind === k)
              if (!d) return null
              const to = recipientFor(k, picked, named, contacts)
              return (
                <DraftRow key={k} job={job} draft={d} to={to} named={named} resumePdf={resumePdf} open={open.includes(k)} onToggle={() => toggle(k)} />
              )
            })}
          </ul>
          <div className="mt-2 flex flex-col gap-3">
            <p className="text-sm text-muted-foreground">Writing again replaces all five drafts, your edits too.</p>
            <div>{button}</div>
            {status}
          </div>
        </div>
      )}
    </div>
  )
}

/** Always as wide as its widest label, so it never changes width. aria-disabled keeps focus while busy. */
function WriteButton({ label, blocked, onClick }: { label: string; blocked: boolean; onClick: () => void }) {
  return (
    <Button variant="outline" size="lg" onClick={onClick} aria-disabled={blocked || undefined} className={cn("w-full sm:w-auto", press, busyButton)}>
      <span className="grid place-items-center">
        {["Write drafts", "Write again", "Writing…"].map((l) => (
          <span key={l} className="invisible col-start-1 row-start-1 inline-flex items-center gap-2" aria-hidden>
            <PenLine />
            {l}
          </span>
        ))}
        <span className="col-start-1 row-start-1 inline-flex items-center gap-2">
          <PenLine aria-hidden />
          {label}
        </span>
      </span>
    </Button>
  )
}

function DraftFailureBlock({ run }: { run: DraftRun }) {
  const f = run.failure!
  const title = f.kind === "fact_check" ? "The fact check stopped it" : f.kind === "claude" ? `Couldn't write drafts: ${f.message.replace(/\.+$/, "")}` : f.kind === "crashed" ? "Writing drafts stopped unexpectedly" : "Drafts didn't finish"
  return (
    <div className="mt-2 flex items-start gap-2 rounded-2xl bg-warning/10 p-3 text-sm">
      <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="font-bold text-warning">{title}</p>
        {f.kind === "fact_check" && (
          <>
            <p className="mt-1">After 2 rewrites, these drafts still said something your library doesn&apos;t back:</p>
            <ul className="mt-1 flex flex-col gap-1">
              {f.failures.map((x) => (
                <li key={x.claimId}>
                  <span className="font-semibold">{isDraftKind(x.claimId) ? DRAFT_LABEL[x.claimId] : x.claimId}:</span> <span className="text-muted-foreground">{x.problem}</span>
                </li>
              ))}
            </ul>
            <p className="mt-1">Nothing was changed. Add the detail to your library if it&apos;s true, then write again.</p>
          </>
        )}
        {f.kind === "claude" && <p className="mt-1">Nothing was changed. Try again later.</p>}
        {f.kind === "error" && (
          <>
            {f.message && <p className="mt-1 font-mono text-xs wrap-anywhere">{f.message}</p>}
            <p className="mt-1 text-muted-foreground">Details in data/logs/last-outreach.log</p>
          </>
        )}
        {f.kind === "crashed" && <p className="mt-1">It ended before finishing, so nothing was changed. Try again.</p>}
      </div>
    </div>
  )
}

function toLine(kind: DraftKind, to: string | null, named: NamedPerson | null): string | null {
  if (kind === "check_in") return to ? `To ${to}${named?.name === to ? ", the recruiter named in the post" : ""}.` : "To the recruiter. No one's named, so it says “Hi there”."
  if (kind === "thank_you") return to ? `To ${to}, the hiring manager named in the post.` : "Says “Hi there”. Edit in your interviewer's name after you copy it."
  return null
}

function DraftRow({
  job,
  draft,
  to,
  named,
  resumePdf,
  open,
  onToggle,
}: {
  job: Job
  draft: Draft
  to: string | null
  named: NamedPerson | null
  resumePdf: string | null
  open: boolean
  onToggle: () => void
}) {
  const writes = useOutreachWrites()
  const L = useLifecycle()
  const run = useWrite()
  const copy = useCopy()
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(draft.text)
  const [busy, setBusy] = useState(false)
  /** The version a save went out from: Edit waits until the reload brings the new one. */
  const [savedFrom, setSavedFrom] = useState<string | null>(null)
  const waiting = savedFrom === draft.version
  const editButton = useRef<HTMLButtonElement>(null)
  const filled = fill(draft.text, { name: to, jobUrl: job.url })
  const length = draft.kind === "connection" ? noteLength(editing ? text : draft.text, to) : null
  const [editError, setEditError] = useState<string | null>(null)
  const bodyId = useId()
  const label = DRAFT_LABEL[draft.kind]
  const forJob = `${job.title} at ${job.company}`
  const line = toLine(draft.kind, to, named)

  const close = () => {
    setEditing(false)
    requestAnimationFrame(() => editButton.current?.focus({ preventScroll: true }))
  }
  const save = () => {
    if (!writes || busy) return
    const wrong = badPlaceholders(text, draft.kind)
    if (wrong) return setEditError(wrong)
    setEditError(null)
    const before = draft.text
    setBusy(true)
    run(
      writes.editDraft({ jobId: job.id, kind: draft.kind, text, version: draft.version }),
      "Couldn't save",
      (r) => {
        setBusy(false)
        setSavedFrom(draft.version)
        close()
        L.notify({
          kind: "refreshed",
          headline: "Saved",
          where: `your edit to the ${label.toLowerCase()}`,
          detail: forJob,
          link: null,
          onUndo: () =>
            run(writes.editDraft({ jobId: job.id, kind: draft.kind, text: before, version: r.version ?? "" }), "Couldn't undo", () =>
              L.notify({ kind: "refreshed", headline: "Undone", where: `the ${label.toLowerCase()} is as it was`, detail: forJob, link: null }),
            ),
        })
      },
      () => setBusy(false),
    )
  }

  return (
    <li id={`draft-${draft.kind}`} className="scroll-mt-20 rounded-2xl border">
      <div className="flex items-start gap-2 p-3 pl-4">
        <button type="button" onClick={onToggle} aria-expanded={open} aria-controls={bodyId} className={cn("flex min-w-0 flex-1 items-start gap-2 rounded-lg text-left", focusRing)}>
          <span className="min-w-0 flex-1">
            <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span className="font-bold">{label}</span>
              {length !== null && (
                <span className={cn("text-xs tabular-nums", length >= CONNECTION_LIMIT ? "font-semibold text-warning" : "text-muted-foreground")}>
                  {length} / {CONNECTION_LIMIT}
                </span>
              )}
              {draft.edited && <span className={cn(chip, "bg-muted text-foreground")}>Edited</span>}
            </span>
            <span className="block text-xs text-muted-foreground">{DRAFT_WHEN[draft.kind]}</span>
          </span>
          <ChevronDown className={cn("mt-1 size-4 shrink-0 text-muted-foreground transition-transform motion-reduce:transition-none", open && "rotate-180")} aria-hidden />
        </button>
        {!open && (
        <Button
          variant="outline"
          size="sm"
          className={cn("shrink-0", press)}
          onClick={() => copy(filled, `${label.toLowerCase()}${to ? ` for ${firstName(to)}` : ""}`, sendHint(draft.kind))}
          aria-label={`Copy the ${label.toLowerCase()}`}
        >
          <Copy aria-hidden />
          Copy
        </Button>
        )}
      </div>

      {open && (
        <div id={bodyId} className="border-t px-4 pt-3 pb-4">
          {line && <p className="mb-2 text-xs text-muted-foreground">{line}</p>}
          {editing ? (
            <div className="flex flex-col gap-2">
              <Textarea
                value={text}
                onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key !== "Escape") return
                  e.preventDefault()
                  setText(draft.text)
                  setEditError(null)
                  close()
                }}
                maxLength={DRAFT_MAX}
                aria-label={`Edit the ${label.toLowerCase()}`}
                aria-invalid={!!editError || undefined}
                autoFocus
              />
              {editError && (
                <p className="flex items-start gap-2 text-sm text-warning" role="alert">
                  <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
                  {editError}
                </p>
              )}
              <p className="text-xs text-muted-foreground">Keep {"{first_name}"} and {"{job_link}"} as they are: they&apos;re filled in when you copy. Empty puts back the text as written.</p>
              <div className="flex flex-wrap gap-2">
                <Button variant="outline" onClick={save} aria-disabled={busy || undefined} className={cn(press, busyButton)}>
                  <Check aria-hidden />
                  Save
                </Button>
                <Button variant="ghost" onClick={() => (setText(draft.text), setEditError(null), close())} className={press}>
                  Cancel
                </Button>
              </div>
            </div>
          ) : (
            <>
              <p className="text-sm whitespace-pre-wrap wrap-anywhere">{filled}</p>
              {length !== null && length >= CONNECTION_LIMIT && <p className="mt-2 text-xs text-warning">Over LinkedIn&apos;s {CONNECTION_LIMIT} characters with this name. Edit it shorter before you send it.</p>}
              {draft.kind === "yes_reply" &&
                (resumePdf ? (
                  <p className="mt-2 text-sm">
                    <a href={resumePdf} target="_blank" rel="noopener" className={linkClass}>
                      Open your tailored resume
                      <span className="sr-only"> (opens in a new tab)</span>
                    </a>{" "}
                    <span className="text-muted-foreground">to attach it.</span>
                  </p>
                ) : (
                  <p className="mt-2 text-sm text-muted-foreground">
                    No tailored resume yet.{" "}
                    <a href="#tailor" className={linkClass}>
                      Tailor one
                    </a>{" "}
                    to attach.
                  </p>
                ))}
              <div className="mt-3 flex flex-wrap gap-2">
                <Button variant="outline" className={press} onClick={() => copy(filled, `${label.toLowerCase()}${to ? ` for ${firstName(to)}` : ""}`, sendHint(draft.kind))}>
                  <Copy aria-hidden />
                  Copy
                </Button>
                <Button
                  ref={editButton}
                  variant="ghost"
                  className={cn(press, busyButton)}
                  onClick={() => !waiting && (setText(draft.text), setEditing(true))}
                  aria-disabled={waiting || undefined}
                  disabled={!writes}
                >
                  <Pencil aria-hidden />
                  Edit
                </Button>
              </div>
            </>
          )}
        </div>
      )}
    </li>
  )
}

/* ---------------- Home: Follow-ups due ---------------- */

const FOLLOWUP_TITLE = (f: Followup) =>
  f.kind === "nudge" ? `Nudge ${f.person ?? "them"}` : f.kind === "check_in" ? `Check in with ${f.person ?? "the recruiter"}` : `Thank ${f.person ?? "your interviewer"}`

/** A follow-up stays on Home only while its job is still at a stage it applies to (a job you just closed drops out at once). */
function stillDue(f: Followup, status: Job["status"] | undefined): boolean {
  if (!status) return true
  if (f.kind === "check_in") return status === "applied"
  if (f.kind === "thank_you") return status === "interviewing" || status === "offer"
  return reachesOut(status)
}

export function FollowupsDue({ items }: { items: Followup[] }) {
  const writes = useOutreachWrites()
  const L = useLifecycle()
  const run = useWrite()
  const copy = useCopy()
  const [hidden, setHidden] = useState<string[]>([])
  const [all, setAll] = useState(false)
  const rows = items.filter((f) => !hidden.includes(f.key) && stillDue(f, L.get(f.jobId)?.status))
  if (!rows.length) return null
  const shown = all ? rows : rows.slice(0, SHOWN)
  const counts = { nudge: 0, check_in: 0, thank_you: 0 }
  for (const r of rows) counts[r.kind]++
  const summary = [
    counts.thank_you && `${counts.thank_you} ${counts.thank_you === 1 ? "thank-you" : "thank-yous"}`,
    counts.nudge && `${counts.nudge} ${counts.nudge === 1 ? "nudge" : "nudges"}`,
    counts.check_in && `${counts.check_in} ${counts.check_in === 1 ? "check-in" : "check-ins"}`,
  ]
    .filter(Boolean)
    .join(", ")

  const settle = (f: Followup, how: "done" | "skipped", row: Element | null | undefined) => {
    if (!writes) return
    keepFocusAfter(row)
    setHidden((h) => [...h, f.key])
    const who = f.person ?? "they"
    const where =
      how === "done"
        ? f.kind === "nudge"
          ? `nudge sent · ${who} show${f.person ? "s" : ""} as No reply in ${NO_REPLY_AFTER_DAYS} days if nothing comes back`
          : f.kind === "check_in"
            ? "check-in sent · no more reminders for it"
            : "thank-you sent"
        : f.kind === "nudge"
          ? `${who} moved to No reply · no more reminders`
          : "no more reminders for it"
    const back = () => {
      setHidden((h) => h.filter((k) => k !== f.key))
      L.notify({ kind: "refreshed", headline: "Undone", where: "it's back in Follow-ups due", detail: `${f.title} at ${f.company}`, link: null })
      focusRestored(`followup:${f.key}`)
    }
    run(
      writes.settleFollowupAction({ kind: f.kind, refId: f.refId, how }),
      "Couldn't save",
      (r) =>
        L.notify({
          kind: "refreshed",
          headline: how === "done" ? "Done" : "Skipped",
          where,
          detail: `${f.title} at ${f.company}`,
          link: null,
          onUndo: () => {
            if (f.kind === "nudge") return r.undo && run(writes.restorePerson({ token: r.undo }), "Couldn't undo", back)
            run(writes.undoFollowupAction({ kind: f.kind, refId: f.refId }), "Couldn't undo", back)
          },
        }),
      () => setHidden((h) => h.filter((k) => k !== f.key)),
    )
  }

  return (
    <Block
      id="followups"
      title="Follow-ups due"
      note={
        <>
          <span className="font-semibold text-foreground">{summary}</span> · due today or earlier
        </>
      }
    >
      <ul className="flex flex-col">
        {shown.map((f) => (
          <li key={f.key} className={cn("flex flex-col gap-3 border-t px-5 py-3 sm:flex-row sm:items-center md:px-6", clickableRow)}>
            <div className="flex min-w-0 flex-1 flex-col gap-0.5">
              <Link href={`${jobHref(f.jobId, "home")}#draft-${f.kind}`} data-outreach-focus={`followup:${f.key}`} className={cn("truncate rounded-sm font-bold underline-offset-4 hover:underline", focusRing, stretchedLink)}>
                {FOLLOWUP_TITLE(f)}
              </Link>
              <p className="flex min-w-0 text-sm text-muted-foreground">
                <span className="truncate">
                  {f.title} · {f.company}
                </span>
                <span className="shrink-0 whitespace-pre"> · {dueWords(f.dueOn, L.today)}</span>
              </p>
            </div>
            <div className={cn("flex shrink-0 flex-wrap items-center gap-1", aboveRowLink)}>
              {f.draft ? (
                <Button
                  variant="outline"
                  size="sm"
                  className={press}
                  onClick={() => copy(fill(f.draft!, { name: f.person, jobUrl: f.jobUrl }), `${DRAFT_LABEL[f.kind].toLowerCase()}${f.person ? ` for ${firstName(f.person)}` : ""}`, sendHint(f.kind))}
                >
                  <Copy aria-hidden />
                  Copy {f.kind === "nudge" ? "nudge" : f.kind === "check_in" ? "email" : "note"}
                </Button>
              ) : (
                <Link href={`${jobHref(f.jobId, "home")}#reach-out`} className={cn(buttonVariants({ variant: "outline", size: "sm" }), press)}>
                  <PenLine aria-hidden />
                  Write drafts
                </Link>
              )}
              <Button variant="ghost" size="sm" className={press} onClick={(e) => settle(f, "done", e.currentTarget.closest("li"))} disabled={!writes}>
                <Check aria-hidden />
                Done
              </Button>
              <Button variant="ghost" size="sm" className={press} onClick={(e) => settle(f, "skipped", e.currentTarget.closest("li"))} disabled={!writes}>
                Skip
              </Button>
            </div>
          </li>
        ))}
      </ul>
      {rows.length > SHOWN && (
        <div className="flex justify-end border-t px-5 py-3 md:px-6">
          <Button variant="ghost" size="sm" onClick={() => setAll((v) => !v)} aria-expanded={all} className={press}>
            {all ? "Show fewer" : `Show ${rows.length - SHOWN} more`}
            <ChevronDown className={cn("transition-transform motion-reduce:transition-none", all && "rotate-180")} aria-hidden />
          </Button>
        </div>
      )}
    </Block>
  )
}
