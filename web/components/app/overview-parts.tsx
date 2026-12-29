"use client"

/**
 * Companies you've applied to and people you've contacted (DESIGN.md, Applications): the page's view switch,
 * its Companies and People views, Add a person, and the job page's "You applied here" line. The rules are in
 * lib/overview-shared.ts. Nothing here sends anything, and only a person's own LinkedIn link opens LinkedIn.
 */
import { Command as CommandPrimitive } from "cmdk"
import { AlertTriangle, Building2, ChevronDown, ExternalLink, Search, UserPlus, UsersRound } from "lucide-react"
import Link from "next/link"
import { use, useEffect, useId, useMemo, useRef, useState } from "react"

import { Button } from "@/components/ui/button"
import { Command, CommandEmpty, CommandItem, CommandList } from "@/components/ui/command"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { formatDate, plural } from "@/lib/format"
import { isApplication, STATUS_LABEL } from "@/lib/lifecycle"
import { addDays, CONTACT_LABEL, NUDGE_AFTER_DAYS, reachesOut } from "@/lib/outreach-shared"
import {
  answered,
  appliedOn,
  appliedWords,
  atThisCompany,
  companyGroups,
  isWroteStatus,
  knownPeople,
  knownWords,
  lastThing,
  matches,
  nudgesDue,
  OLDEST_WROTE,
  personGroups,
  sentence,
  wroteDayOk,
  wroteWords,
  type CompanyGroup,
  type Overview,
  type Person,
  type PersonGroup,
  type WroteStatus,
} from "@/lib/overview-shared"
import { jobHref, VIEW_LABEL, viewHref, type AppView } from "@/lib/routes"
import type { Job } from "@/lib/types"
import { cn } from "@/lib/utils"

import { useLifecycle } from "./lifecycle-provider"
import { focusRestored, PersonMenu, STATUS_CHIP, usePersonWrites, useWrite } from "./outreach-parts"
import { useOutreachWrites } from "./outreach-provider"
import { Block, Empty } from "./page-parts"
import { useRefreshInPlace } from "./refresh-in-place"
import { chip, clickableRow, focusRing, press, STATUS_STYLE, stretchedLink, typeScale } from "./styles"

const PAGE = 10
const JOBS_SHOWN = 3
const textLink = cn("rounded-sm font-semibold text-foreground underline underline-offset-2 wrap-anywhere", focusRing)

/* ---------------- The view switch ---------------- */

const VIEWS: AppView[] = ["timeline", "companies", "people"]

/** Links, so each view has its own address; choosing one adds no extra Back step and never scrolls. */
export function ViewSwitch({ view }: { view: AppView }) {
  return (
    <nav aria-label="Applications views" className="flex h-9 w-full rounded-lg bg-muted p-0.5 sm:w-auto">
      {VIEWS.map((v) => (
        <Link
          key={v}
          href={viewHref(v)}
          replace
          scroll={false}
          aria-current={v === view ? "page" : undefined}
          className={cn(
            "flex flex-1 items-center justify-center rounded-md px-3 text-sm font-semibold transition-colors",
            focusRing,
            v === view ? "bg-card text-foreground shadow-xs dark:bg-input" : "text-muted-foreground hover:text-foreground",
          )}
        >
          {VIEW_LABEL[v]}
        </Link>
      ))}
    </nav>
  )
}

/* ---------------- Ten at a time, and Find ---------------- */

/** How many rows each view last showed, so Back from a job finds the list as long as you left it. */
const lastShown = new Map<AppView, number>()

/** Rows a page at a time. Showing more moves focus to the first new row, without scrolling. */
function usePaged<T>(all: T[], page = PAGE, view?: AppView) {
  const [n, setShown] = useState((view && lastShown.get(view)) ?? page)
  const setN = (to: number) => {
    setShown(to)
    if (view) lastShown.set(view, to)
  }
  const list = useRef<HTMLUListElement>(null)
  const more = (to = n + page) => {
    const first = Math.min(n, all.length)
    setN(to)
    requestAnimationFrame(() => list.current?.children[first]?.querySelector<HTMLElement>("a[href], button")?.focus({ preventScroll: true }))
  }
  return { visible: all.slice(0, n), left: Math.max(all.length - n, 0), more, list, reset: () => setN(page) }
}

function ShowMore({ left, onClick }: { left: number; onClick: () => void }) {
  if (!left) return null
  return (
    <div className="flex flex-wrap items-center justify-center gap-2 border-t px-5 py-4">
      <Button variant="outline" onClick={onClick} className={press}>
        <ChevronDown aria-hidden />
        Show {Math.min(PAGE, left)} more
      </Button>
      <span className="text-sm text-muted-foreground">{left} more below</span>
    </div>
  )
}

function Find({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  return (
    <div className="px-5 pb-4 md:px-6">
      <InputGroup className="sm:max-w-sm">
        <InputGroupAddon>
          <Search aria-hidden />
        </InputGroupAddon>
        <InputGroupInput type="search" aria-label={label} placeholder={label} value={value} onChange={(e) => onChange(e.target.value)} autoComplete="off" />
      </InputGroup>
    </div>
  )
}

/* ---------------- Companies ---------------- */

export function CompaniesView({ overview }: { overview: Promise<Overview> }) {
  const data = use(overview)
  const { jobs } = useLifecycle()
  const [query, setQuery] = useState("")
  const groups = useMemo(() => companyGroups(jobs, data), [jobs, data])
  const found = groups.filter((g) => matches(query, g.name, ...g.jobs.flatMap((j) => [j.company, j.title]), ...g.people.map((p) => p.name)))
  const { visible, left, more, list, reset } = usePaged(found, PAGE, "companies")
  return (
    <Block id="companies" title="Companies" note={groups.length ? `${plural(groups.length, "company", "companies")} you've applied to, latest news first` : undefined}>
      {(groups.length > PAGE || query) && <Find label="Find a company, job or person" value={query} onChange={(v) => (setQuery(v), reset())} />}
      {groups.length === 0 ? (
        <div className="border-t">
          <Empty icon={Building2} title="No applications yet">
            When you mark a job as applied, its company shows up here.
          </Empty>
        </div>
      ) : found.length === 0 ? (
        <NothingFound query={query} what="application" />
      ) : (
        <>
          <ul ref={list} className="flex flex-col divide-y border-t">
            {visible.map((g) => (
              <CompanyRow key={g.key} group={g} latest={data.latest} />
            ))}
          </ul>
          <ShowMore left={left} onClick={() => more()} />
        </>
      )}
    </Block>
  )
}

function NothingFound({ query, what }: { query: string; what: "application" | "person" }) {
  return (
    <p role="status" className="border-t px-5 py-4 text-sm text-muted-foreground wrap-anywhere md:px-6">
      Nothing in the tracker matches “{query.trim()}”. {what === "application" ? "An application" : "Someone"} you never added here won&apos;t show up.
    </p>
  )
}

function CompanyRow({ group, latest }: { group: CompanyGroup; latest: Overview["latest"] }) {
  const { visible, left, more, list } = usePaged(group.jobs, JOBS_SHOWN)
  const people = knownWords(knownPeople(group.people))
  return (
    <li className="py-2.5">
      <div className="flex flex-col gap-x-4 px-5 sm:flex-row sm:flex-wrap sm:items-baseline sm:justify-between md:px-6">
        <h3 className="text-base font-bold wrap-anywhere">{group.name}</h3>
        {people.length > 0 && <p className="text-sm text-muted-foreground wrap-anywhere">{people.join(" ")}</p>}
      </div>
      {group.similar.length > 0 && (
        <p className="px-5 text-sm text-muted-foreground wrap-anywhere md:px-6">
          Similar name: {sentence(group.similar.join(", "))} It may be another company.
        </p>
      )}
      <ul ref={list} className="flex flex-col">
        {visible.map((j) => (
          <CompanyJob key={j.id} job={j} shownAs={group.name} latest={latest} />
        ))}
      </ul>
      {left > 0 && (
        <Button variant="ghost" size="sm" onClick={() => more(group.jobs.length)} className={cn("mt-1 ml-2.5 md:ml-3.5", press)}>
          <ChevronDown aria-hidden />
          {left} more
          <span className="sr-only"> at {group.name}</span>
        </Button>
      )}
    </li>
  )
}

/** One application: its title opens the job, then its stage, the day you applied and the last thing that happened. */
function CompanyJob({ job, shownAs, latest }: { job: Job; shownAs: string; latest: Overview["latest"] }) {
  const st = STATUS_STYLE[job.status]
  const day = appliedOn(job.history)
  return (
    <li className={cn("flex flex-col gap-x-4 gap-y-0.5 px-5 py-1.5 md:px-6 lg:grid lg:grid-cols-12 lg:items-center", clickableRow)}>
      <div className="flex min-w-0 items-center justify-between gap-3 lg:contents">
        <span className="min-w-0 lg:col-span-5">
          <Link href={jobHref(job.id)} className={cn("rounded-sm text-sm font-medium wrap-anywhere", focusRing, stretchedLink)}>
            {job.title}
          </Link>
          {job.company !== shownAs && <span className="text-sm text-muted-foreground"> · {job.company}</span>}
        </span>
        <span className="lg:col-span-2">
          <span className={cn(chip, st.soft, st.text)}>
            <span className={cn("size-2 rounded-full", st.fill)} aria-hidden />
            {STATUS_LABEL[job.status]}
          </span>
        </span>
      </div>
      <p className="text-sm text-muted-foreground lg:contents">
        <span className="lg:col-span-2">{day ? `Applied ${formatDate(day)}` : "Applied date not recorded"}</span>
        <span className="lg:hidden"> · </span>
        <span className="wrap-anywhere lg:col-span-3">{lastThing(job, latest) ?? "Nothing since"}</span>
      </p>
    </li>
  )
}

/* ---------------- People ---------------- */

export function PeopleView({ overview }: { overview: Promise<Overview> }) {
  const { people } = use(overview)
  const { today } = useLifecycle()
  const [query, setQuery] = useState("")
  const w = usePersonWrites((jobId) => {
    const p = people.find((x) => x.jobId === jobId)
    return p ? `${p.title} at ${p.company}` : ""
  })
  /** The order when you last changed a status: that row stays where it is, with focus on it, until you leave the view. */
  const [order, setOrder] = useState<string[] | null>(null)
  useEffect(() => () => setOrder(null), [])
  const shown = people.filter((p) => !w.hidden.includes(p.id))
  const sorted = personGroups(shown, today)
  const groups = order ? [...sorted].sort((a, b) => order.indexOf(a.key) - order.indexOf(b.key)) : sorted
  const setStatus: typeof w.setStatus = (p, s) => {
    setOrder(groups.map((g) => g.key))
    w.setStatus(p, s)
  }
  const found = groups.filter((g) => matches(query, ...g.entries.flatMap((p) => [p.name, p.role, p.company, p.title])))
  const { visible, left, more, list, reset } = usePaged(found, PAGE, "people")
  const due = nudgesDue(shown, today)
  const note = [due > 0 && `${plural(due, "nudge")} due.`, shown.some(answered) && "The day of a reply isn't stored."].filter(Boolean).join(" ")
  return (
    <Block id="people" title="People" note={note || undefined} action={<AddContacted className={note ? "max-sm:mt-2" : undefined} />}>
      {(groups.length > PAGE || query) && <Find label="Find a person, company or job" value={query} onChange={(v) => (setQuery(v), reset())} />}
      {groups.length === 0 ? (
        <div className="border-t">
          <Empty icon={UsersRound} title="No one yet">
            People you add on a job page show up here, and anyone you add with the button above.
          </Empty>
        </div>
      ) : found.length === 0 ? (
        <NothingFound query={query} what="person" />
      ) : (
        <>
          <ul ref={list} className="flex flex-col divide-y border-t">
            {visible.map((g) => (
              <PersonRow key={g.key} group={g} today={today} writes={{ ...w, setStatus }} />
            ))}
          </ul>
          <ShowMore left={left} onClick={() => more()} />
        </>
      )}
    </Block>
  )
}

/** One person, with a line for each job you contacted them about. */
function PersonRow({ group, today, writes }: { group: PersonGroup; today: string; writes: ReturnType<typeof usePersonWrites> }) {
  const roles = [...new Set(group.entries.map((p) => p.role).filter(Boolean))]
  return (
    <li className="flex flex-col gap-x-4 gap-y-1 px-5 py-3 md:grid md:grid-cols-12 md:px-6">
      <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 md:col-span-4 md:block md:py-0.5">
        <h3 className="font-bold wrap-anywhere">
          {group.linkedinUrl ? (
            <a href={group.linkedinUrl} target="_blank" rel="noreferrer" className={cn("rounded-sm underline-offset-4 hover:underline", focusRing)}>
              {group.name}
              <ExternalLink className="ml-1 inline size-3.5 text-muted-foreground" aria-hidden />
              <span className="sr-only"> (opens LinkedIn in a new tab)</span>
            </a>
          ) : (
            group.name
          )}
        </h3>
        {roles.length > 0 && <p className="text-sm text-muted-foreground wrap-anywhere">{roles.join(", ")}</p>}
      </div>
      <ul className="flex min-w-0 flex-col gap-2 md:col-span-8">
        {group.entries.map((p) => (
          <li key={p.id} className="flex items-start gap-2 md:items-center">
            <div className="min-w-0 flex-1 md:grid md:grid-cols-8 md:gap-x-4 md:py-0.5">
              <div className="min-w-0 md:col-span-6">
                <p className="wrap-anywhere">
                  <span className="font-semibold">{p.company}</span>
                  <span className="text-muted-foreground"> · </span>
                  {p.open ? (
                    <Link href={jobHref(p.jobId)} data-outreach-focus={`person:${p.id}`} className={cn("rounded-sm underline-offset-4 hover:underline", focusRing)}>
                      {p.title}
                    </Link>
                  ) : (
                    <span tabIndex={-1} data-outreach-focus={`person:${p.id}`} className="outline-none">
                      {p.title}
                    </span>
                  )}
                </p>
                <p className={cn("text-sm", nudgesDue([p], today) ? "font-medium" : "text-muted-foreground")}>{wroteWords(p, today)}</p>
              </div>
              <span className={cn(chip, STATUS_CHIP[p.status], "mt-1 md:col-span-2 md:mt-0 md:self-center")}>{CONTACT_LABEL[p.status]}</span>
            </div>
            <PersonMenu
              contact={p}
              onStatus={(s) => writes.setStatus(p, s)}
              // Their last line takes the whole row with it: focus goes to the next person.
              onRemove={(line) => writes.remove(p, group.entries.length > 1 ? line : line?.parentElement?.closest("li"))}
              disabled={!writes.ready || writes.isBusy(p)}
            />
          </li>
        ))}
      </ul>
    </li>
  )
}

/* ---------------- Add a person ---------------- */

const WROTE_LABEL: Record<WroteStatus, string> = { asked: "Not yet", replied: "Yes", no_reply: "No, and I'm done" }
const PICK_ORDER = (j: Job) => (isApplication(j.status) ? 0 : j.status === "saved" ? 1 : 2)

/** Someone you wrote to outside the tracker: their name, the job and the day. The rest is optional. */
function AddContacted({ className }: { className?: string }) {
  const ready = !!useOutreachWrites()
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  return (
    // While it saves, it stays open: if that fails, the reason has somewhere to show.
    <Dialog open={open} onOpenChange={(o) => !busy && setOpen(o)}>
      <DialogTrigger disabled={!ready} data-outreach-focus="add-person" render={<Button variant="outline" size="lg" className={cn("self-center", press, className)} />}>
        <UserPlus aria-hidden />
        Add a person
      </DialogTrigger>
      <DialogContent className="max-h-dvh overflow-y-auto p-5 sm:max-w-lg md:p-6">
        <DialogHeader className="pr-8">
          <DialogTitle className={typeScale.sectionTitle}>Add a person</DialogTitle>
          <DialogDescription>Someone you already wrote to about a job. Nothing is sent.</DialogDescription>
        </DialogHeader>
        <AddForm busy={busy} setBusy={setBusy} onDone={() => setOpen(false)} />
      </DialogContent>
    </Dialog>
  )
}

type Problem = { field: "name" | "job" | "day" | "link" | null; message: string }

function AddForm({ busy, setBusy, onDone }: { busy: boolean; setBusy: (b: boolean) => void; onDone: () => void }) {
  const writes = useOutreachWrites()
  const L = useLifecycle()
  const run = useWrite()
  const { refresh } = useRefreshInPlace()
  const id = useId()
  const form = useRef<HTMLFormElement>(null)
  const [name, setName] = useState("")
  const [job, setJob] = useState<Job | null>(null)
  const [day, setDay] = useState(L.today)
  const [status, setStatus] = useState<WroteStatus>("asked")
  const [role, setRole] = useState("")
  const [link, setLink] = useState("")
  const [problem, setProblem] = useState<Problem | null>(null)
  /** Set at once, so the second of two quick clicks never adds them twice. */
  const sending = useRef(false)

  const dayOk = wroteDayOk(day, L.today)
  const due = status === "asked" && dayOk && job && reachesOut(job.status) ? addDays(day, NUDGE_AFTER_DAYS) : null

  const fail = (p: Problem) => {
    setProblem(p)
    requestAnimationFrame(() => {
      if (p.field) form.current?.querySelector<HTMLElement>(`[data-field="${p.field}"] input, [data-field="${p.field}"] button`)?.focus()
      // On a short screen the message can be below what the dialog shows.
      form.current?.querySelector("[role=alert]")?.scrollIntoView({ block: "nearest" })
    })
  }
  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!writes || sending.current) return
    if (!name.trim()) return fail({ field: "name", message: "Add their name." })
    if (!job) return fail({ field: "job", message: "Pick the job you wrote about." })
    if (!dayOk) return fail({ field: "day", message: day > L.today ? "That day hasn't come yet." : "Pick the day you wrote." })
    sending.current = true
    setBusy(true)
    setProblem(null)
    writes.addPerson({ jobId: job.id, name, role: role || undefined, linkedin: link || undefined, wrote: { day, status } }).then(
      (r) => {
        sending.current = false
        setBusy(false)
        if (!r.ok) return fail({ field: r.error.includes("LinkedIn") ? "link" : null, message: r.error[0].toUpperCase() + r.error.slice(1) + "." })
        const added = name.trim()
        const detail = `${job.title} at ${job.company}`
        onDone()
        L.notify({
          kind: "refreshed",
          headline: "Added",
          where: `${added} is in your people`,
          detail,
          link: null,
          onUndo: r.undo
            ? () => run(writes.restorePerson({ token: r.undo! }), "Couldn't undo", () => {
                  L.notify({ kind: "refreshed", headline: "Undone", where: `${added} is off your people`, detail, link: null })
                  focusRestored("add-person")
                })
            : undefined,
        })
        refresh()
      },
      () => {
        sending.current = false
        setBusy(false)
        fail({ field: null, message: "The app didn't answer. Try again." })
      },
    )
  }

  const errorId = `${id}-error`
  const bad = (field: Problem["field"]) => (problem?.field === field ? { "aria-invalid": true, "aria-describedby": errorId } : {})
  const edit = (set: () => void) => {
    set()
    setProblem(null)
  }
  return (
    <form ref={form} onSubmit={submit} noValidate className="flex min-w-0 flex-col gap-4">
      <div data-field="name" className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-name`}>Name</Label>
        <Input id={`${id}-name`} value={name} onChange={(e) => edit(() => setName(e.target.value))} maxLength={120} autoComplete="off" {...bad("name")} />
      </div>
      <div data-field="job" className="flex min-w-0 flex-col gap-1.5">
        <JobField job={job} onPick={(j) => edit(() => setJob(j))} describedBy={problem?.field === "job" ? errorId : undefined} />
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div data-field="day" className="flex flex-col gap-1.5">
          <Label htmlFor={`${id}-day`}>Day you wrote</Label>
          <Input id={`${id}-day`} type="date" value={day} min={OLDEST_WROTE} max={L.today} onChange={(e) => edit(() => setDay(e.target.value))} {...bad("day")} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label id={`${id}-status`}>Did they reply?</Label>
          <Select value={status} onValueChange={(v) => isWroteStatus(v) && setStatus(v)}>
            <SelectTrigger aria-labelledby={`${id}-status`} className="w-full">
              <SelectValue>{(v: unknown) => (isWroteStatus(v) ? WROTE_LABEL[v] : null)}</SelectValue>
            </SelectTrigger>
            <SelectContent>
              {(Object.keys(WROTE_LABEL) as WroteStatus[]).map((s) => (
                <SelectItem key={s} value={s}>
                  {WROTE_LABEL[s]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${id}-role`}>Role (optional)</Label>
          <Input id={`${id}-role`} value={role} onChange={(e) => edit(() => setRole(e.target.value))} maxLength={120} autoComplete="off" />
        </div>
        <div data-field="link" className="flex flex-col gap-1.5">
          <Label htmlFor={`${id}-link`}>LinkedIn link (optional)</Label>
          <Input id={`${id}-link`} value={link} onChange={(e) => edit(() => setLink(e.target.value))} inputMode="url" placeholder="linkedin.com/in/…" autoComplete="off" {...bad("link")} />
        </div>
      </div>
      {due && (
        <p className="text-sm text-muted-foreground" role="status">
          {due > L.today ? `A nudge is due ${formatDate(due)} if they don't reply.` : `A nudge ${due === L.today ? "is due today" : `was due ${formatDate(due)}`}, so this shows on Home right away.`}
        </p>
      )}
      {problem && (
        <p id={errorId} role="alert" className="flex items-start gap-2 text-sm font-semibold text-warning">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
          {problem.message}
        </p>
      )}
      <Button type="submit" variant="brand" aria-disabled={busy || undefined} className={cn("w-full sm:w-auto sm:self-end", press, "aria-disabled:cursor-not-allowed aria-disabled:opacity-50")}>
        {busy ? "Adding…" : "Add"}
      </Button>
    </form>
  )
}

/** Finds the job by title or company, applications first; once picked, it's one line with Change. */
function JobField({ job, onPick, describedBy }: { job: Job | null; onPick: (j: Job | null) => void; describedBy?: string }) {
  const L = useLifecycle()
  const [query, setQuery] = useState("")
  const box = useRef<HTMLDivElement>(null)
  const results = useMemo(() => (query.trim() ? L.jobs.filter((j) => matches(query, j.company, j.title)).sort((a, b) => PICK_ORDER(a) - PICK_ORDER(b)).slice(0, 20) : []), [L, query])
  const pick = (j: Job | null) => {
    onPick(j)
    requestAnimationFrame(() => box.current?.querySelector<HTMLElement>("button, input")?.focus({ preventScroll: true }))
  }
  return (
    <div ref={box} className="flex min-w-0 flex-col gap-1.5">
      <span className="text-sm leading-none font-medium" aria-hidden>
        Job
      </span>
      {job ? (
        <div className="flex min-h-9 items-center justify-between gap-3">
          <p className="min-w-0 text-sm wrap-anywhere">
            <span className="font-semibold">{job.title}</span> <span className="text-muted-foreground">at {job.company}</span>
          </p>
          <Button type="button" variant="outline" size="sm" onClick={() => pick(null)} className={press}>
            Change<span className="sr-only"> job</span>
          </Button>
        </div>
      ) : (
        <Command shouldFilter={false} label="Job" className="h-auto overflow-visible bg-transparent p-0">
          <InputGroup>
            <InputGroupAddon>
              <Search aria-hidden />
            </InputGroupAddon>
            <CommandPrimitive.Input asChild value={query} onValueChange={setQuery}>
              <InputGroupInput placeholder="Search your jobs by title or company…" aria-label="Job" aria-describedby={describedBy} aria-invalid={describedBy ? true : undefined} />
            </CommandPrimitive.Input>
          </InputGroup>
          {query.trim() && (
            <CommandList className="mt-2 max-h-48 rounded-lg border p-1">
              <CommandEmpty className="px-3 py-3 text-left text-muted-foreground">No job matches “{query.trim()}”. If it isn&apos;t in the tracker, use Add a job on To apply first.</CommandEmpty>
              {results.map((j) => (
                <CommandItem key={j.id} value={j.id} onSelect={() => pick(j)} className="flex items-center gap-3 py-1.5">
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="truncate font-semibold">{j.title}</span>
                    <span className="truncate text-xs text-muted-foreground">{j.company}</span>
                  </span>
                  <span className={cn(chip, STATUS_STYLE[j.status].soft, STATUS_STYLE[j.status].text)}>{STATUS_LABEL[j.status]}</span>
                </CommandItem>
              ))}
            </CommandList>
          )}
        </Command>
      )}
    </div>
  )
}

/* ---------------- The job page's line ---------------- */

const LINE_JOBS = 2

/**
 * Under the job's title, only when there's something to say: "You applied here: Data Analyst, Dec 3 ·
 * Interviewing. You know Priya Shah." A company with nearly the same name is a hint, never a match.
 */
export function HereLine({ job, people }: { job: Job; people: Person[] }) {
  const { jobs } = useLifecycle()
  const { applied, know, wrote, similar } = useMemo(() => atThisCompany(job, jobs, people), [job, jobs, people])
  const known = knownWords({ know, wrote })
  const link = (j: Job) => (
    <Link href={jobHref(j.id)} className={textLink}>
      {j.title}
    </Link>
  )
  if (!applied.length && !known.length) {
    if (!similar) return null
    const p = similar.person
    const day = similar.applied && appliedOn(similar.applied.history)
    return (
      <p className="text-sm text-muted-foreground wrap-anywhere">
        Similar name: you {similar.applied ? "applied to " : `wrote to ${p!.name} at `}
        {similar.applied ? (
          <Link href={jobHref(similar.applied.id)} className={textLink}>
            {similar.company}
          </Link>
        ) : (
          similar.company
        )}
        {similar.applied ? (day ? ` on ${formatDate(day)}` : ", date not recorded") : p && (p.askedOn ?? p.nudgedOn) ? ` on ${formatDate((p.askedOn ?? p.nudgedOn)!)}` : ""}. It may be another company.
      </p>
    )
  }
  const more = applied.length - LINE_JOBS
  return (
    <p className="flex items-start gap-2 text-sm">
      <Building2 className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
      <span className="min-w-0 wrap-anywhere">
        {applied.length > 0 && (
          <>
            You applied here:{" "}
            {applied.slice(0, LINE_JOBS).map((j, i) => (
              <span key={j.id}>
                {i > 0 && "; "}
                {link(j)}, {appliedWords(j)}
              </span>
            ))}
            {more > 0 && (
              <>
                {"; and "}
                <Link href={viewHref("companies")} className={textLink}>
                  {more} more
                </Link>
              </>
            )}
            .{" "}
          </>
        )}
        {known.join(" ")}
      </span>
    </p>
  )
}
