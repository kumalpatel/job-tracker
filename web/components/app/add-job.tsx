"use client"

/**
 * Add a job (docs/ADD_JOB_PLAN.md): the button in To apply's header and its one dialog. Paste a link
 * (or the posting's text), see what was read, fix it if needed, then Add to To apply or Keep for later.
 *
 * Adding saves the job as New in Added by you. Add to To apply is then the ordinary Save, so the
 * toast, Undo and tailoring work as for any job. What you typed stays until the job is added, even if
 * something fails or the dialog closes.
 */
import { AlertTriangle, Pencil, Plus } from "lucide-react"
import { usePathname, useRouter } from "next/navigation"
import { useCallback, useEffect, useId, useRef, useState } from "react"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { CANT, NEEDS_TEXT, type AddAnswer, type AddField, type AddFields, type AddRequest, type Found } from "@/lib/add-job-shared"
import { formatDate } from "@/lib/format"
import { ADDED_PLACE, dateOf, STATUS_LABEL } from "@/lib/lifecycle"
import { fromLink, jobHref } from "@/lib/routes"
import type { Job } from "@/lib/types"
import { cn } from "@/lib/utils"

import { wouldHide } from "./job-parts"
import { useLifecycle } from "./lifecycle-provider"
import { useRefreshInPlace } from "./refresh-in-place"
import { busyButton, press, typeScale } from "./styles"

/**
 * What's being added right now, kept where leaving or reloading the page can't lose it: the job is then
 * still moved to To apply (FinishAdding). `before`: the jobs you'd added until then, so the new one is known.
 */
type Adding = { before: string[]; keep: boolean; at: number }
const ADDING = "add-job:adding"
const ADDING_MS = 60_000
/** The dialog is on the page and finishes it itself. */
let dialogHas = false
function adding(next?: Adding | null): Adding | null {
  try {
    if (next === null) sessionStorage.removeItem(ADDING)
    else if (next) sessionStorage.setItem(ADDING, JSON.stringify(next))
    const now = JSON.parse(sessionStorage.getItem(ADDING) ?? "null") as Adding | null
    return now && Date.now() - now.at < ADDING_MS ? now : null
  } catch {
    return null
  }
}

async function ask(request: AddRequest): Promise<AddAnswer> {
  try {
    const r = await fetch("/api/add-job", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(request) })
    return (await r.json()) as AddAnswer
  } catch {
    return { state: "error" }
  }
}

type Step = "link" | "text" | "found"
/** `field`: the box to fix. None: it's about the link or the site, not what's typed below it. */
type Problem = { field?: AddField | "link" | "text"; message: string }

const FIELDS: { key: Exclude<AddField, "description">; label: string; hint?: string }[] = [
  { key: "title", label: "Title" },
  { key: "company", label: "Company" },
  { key: "location", label: "Location", hint: "Tempe, AZ; Remote" },
  { key: "pay", label: "Pay", hint: "$85k–$105k or $40/hour" },
]
/** How long to wait for the added job to show up in the lists before saying so anyway. */
const ARRIVES_MS = 15_000

/** "in Skipped since Dec 3". */
function whereIsIt(job: Job | undefined): string {
  if (!job) return "open it to see where"
  if (job.status === "new") return "you haven't saved or skipped it yet"
  const on = dateOf(job.history, job.status)
  return `in ${STATUS_LABEL[job.status]}${on ? ` since ${formatDate(on)}` : ""}`
}

export function AddJob() {
  const L = useLifecycle()
  const router = useRouter()
  const { refresh } = useRefreshInPlace()
  const id = useId()
  const [open, setOpen] = useState(false)
  const [step, setStep] = useState<Step>("link")
  const [link, setLink] = useState("")
  const [text, setText] = useState("")
  const [found, setFound] = useState<Found | null>(null)
  const [fields, setFields] = useState<AddFields | null>(null)
  const [editing, setEditing] = useState(false)
  /** What the posting didn't say and has to be filled in: only these get a box until you press Edit. */
  const [missing, setMissing] = useState<AddField[]>([])
  const [busy, setBusy] = useState<"look" | "save" | "keep" | null>(null)
  const [problem, setProblem] = useState<Problem | null>(null)
  const [arriving, setArriving] = useState<{ id: string; keep: boolean } | null>(null)
  const isOpen = useRef(false)
  /** The look-up being waited for. Typing or changing the step drops its answer, so it never replaces your text. */
  const looking = useRef(0)
  /** What the last answer was for: the same again just goes back to it, with your changes. */
  const [readFrom, setReadFrom] = useState("")
  const heading = useRef<HTMLHeadingElement>(null)
  const onPage = useRef(false)
  useEffect(() => {
    onPage.current = true
    return () => {
      onPage.current = dialogHas = false
    }
  }, [])
  const box = useRef<HTMLDivElement>(null)

  const show = (next: boolean) => {
    if (!next && (busy === "save" || busy === "keep")) return // it's being saved: a second or two
    isOpen.current = next
    setOpen(next)
  }
  const reset = useCallback(() => {
    setStep("link")
    setLink("")
    setText("")
    setFound(null)
    setFields(null)
    setEditing(false)
    setMissing([])
    setProblem(null)
    setBusy(null)
    setArriving(null)
    setReadFrom("")
    looking.current++
  }, [])
  const dropLook = () => {
    looking.current++
    setBusy((b) => (b === "look" ? null : b))
  }
  /** Changes what the dialog shows, and moves the keyboard to the first box or the heading, so it's never lost. */
  const go = (next: Step) => {
    setStep(next)
    requestAnimationFrame(() => (box.current?.querySelector<HTMLElement>("input, textarea") ?? heading.current)?.focus({ preventScroll: true }))
  }

  const have = (jobId: number) => {
    const job = L.get(String(jobId))
    isOpen.current = false
    setOpen(false)
    reset()
    L.notify({ kind: "refreshed", headline: "You already have this", where: job ? whereIsIt(job) : "here it is", detail: job ? `${job.title} at ${job.company}` : "", link: null })
    if (!job) refresh() // stored since this page loaded
    router.push(jobHref(String(jobId)))
  }

  const look = async () => {
    if (busy) return
    const pasted = step === "text"
    if (!(pasted ? text : link).trim()) return setProblem({ field: pasted ? "text" : "link", message: pasted ? "Paste the job's text first." : "Paste the job's link first." })
    const from = JSON.stringify([link.trim(), pasted ? text : null])
    setProblem(null)
    if (found && from === readFrom) return go("found")
    setBusy("look")
    const turn = ++looking.current
    const a = await ask({ do: "look", link: link.trim(), ...(pasted && { text }) })
    if (turn !== looking.current) return
    setBusy(null)
    if (a.state === "have") {
      if (isOpen.current) have(a.id)
    } else if (a.state === "found") {
      setFound(a)
      setReadFrom(from)
      setFields(a.fields)
      setEditing(false)
      setMissing((["title", "company"] as const).filter((k) => !a.fields[k]))
      go("found")
    } else if (a.state === "cant") {
      const typed = a.why === "too_short" ? "text" : a.why === "not_a_link" || a.why === "whole_board" ? "link" : undefined
      setProblem({ field: typed, message: CANT[a.why] })
      if (!pasted && NEEDS_TEXT.includes(a.why)) go("text")
    } else setProblem({ message: "Couldn't look it up. Try again." })
  }

  const add = async (keep: boolean) => {
    if (busy || !found || !fields) return
    setBusy(keep ? "keep" : "save")
    setProblem(null)
    dialogHas = true
    const at = Date.now()
    adding({ before: L.jobs.filter((j) => j.added).map((j) => j.id), keep, at })
    const a = await ask({ do: "add", draft: found.draft, fields, ...(found.similar && { anyway: found.similar }) })
    if (a.state === "added") {
      setArriving({ id: String(a.id), keep })
      refresh()
      return
    }
    if (a.state === "error") {
      // Reloading cancels the request, which looks the same as a failure: only a page that's still here a
      // moment later knows it failed.
      setTimeout(() => adding()?.at === at && adding(null), 1000)
    } else adding(null)
    if (!onPage.current) return
    dialogHas = false
    setBusy(null)
    if (a.state === "have") return have(a.id)
    if (a.state === "similar") {
      setFound({ ...found, similar: a.id })
      setEditing(false)
      go("found")
    } else if (a.state === "invalid" && a.field !== "link") {
      const field = a.field
      setProblem({ field, message: a.message })
      if (!missing.includes(field)) setEditing(true)
      requestAnimationFrame(() => document.getElementById(`${id}-${field}`)?.focus())
    } else setProblem({ message: a.state === "busy" ? "Couldn't save: the database is busy with a run. Try again in a moment." : "Couldn't save. Try again." })
  }

  // The added job is in the lists now: save it to To apply (or say where it's kept), and close.
  const latest = useRef(L)
  useEffect(() => {
    latest.current = L
  })
  const here = !!arriving && !!L.get(arriving.id)
  useEffect(() => {
    if (!arriving) return
    // After the store has taken the new job in (its own effect runs after this one).
    const t = setTimeout(
      () => {
        const job = latest.current.get(arriving.id)
        adding(null)
        dialogHas = false
        isOpen.current = false
        setOpen(false)
        reset()
        if (job && !arriving.keep) latest.current.save(job.id)
        else
          latest.current.notify({
            kind: "refreshed",
            headline: arriving.keep ? "Kept for later" : "Added",
            where: `it's in ${ADDED_PLACE}`,
            detail: job ? `${job.title} at ${job.company}` : "",
            link: { label: "Open New matches", href: fromLink("added").href },
          })
      },
      here ? 0 : ARRIVES_MS,
    )
    return () => clearTimeout(t)
  }, [arriving, here, reset])

  const errorId = `${id}-error`
  const error = problem && (
    <p id={errorId} role="alert" className="flex items-start gap-2 text-sm font-semibold text-warning">
      <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
      {problem.message}
    </p>
  )
  const described = (field: Problem["field"]) => (problem?.field === field ? { "aria-invalid": true, "aria-describedby": errorId } : {})
  const editBox = (f: (typeof FIELDS)[number]) =>
    fields && (
      <div key={f.key} className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-${f.key}`}>{f.label}</Label>
        <Input id={`${id}-${f.key}`} value={fields[f.key]} placeholder={f.hint} autoComplete="off" readOnly={!!busy} onChange={(e) => set(f.key, e.target.value)} {...described(f.key)} />
      </div>
    )
  /** From the boxes to what was read, with your changes; from there to the link or the text. */
  const back = () => {
    if (busy) return
    setProblem(null)
    if (editing) {
      setEditing(false)
      go("found")
    } else go(text.trim() ? "text" : "link")
  }
  const set = (key: AddField, value: string) => setFields((f) => f && { ...f, [key]: value })
  const wide = cn("w-full sm:w-auto", press)
  const waiting = "aria-disabled:cursor-not-allowed aria-disabled:opacity-50"

  return (
    <Dialog open={open} onOpenChange={show}>
      <DialogTrigger render={<Button variant="outline" size="lg" className={press} />}>
        <Plus aria-hidden />
        Add a job
      </DialogTrigger>
      <DialogContent className="max-h-dvh overflow-y-auto p-5 sm:max-w-lg md:p-6">
        <DialogHeader className="pr-8">
          <DialogTitle ref={heading} tabIndex={-1} className={cn(typeScale.sectionTitle, "outline-none")}>
            Add a job
          </DialogTitle>
          <DialogDescription>
            {step === "link" ? "Paste the link to one job someone sent you." : step === "text" ? "Paste only the posting, not the message it came in." : "Check what was read, then add it."}
          </DialogDescription>
        </DialogHeader>

        {step !== "found" ? (
          <form
            noValidate
            onSubmit={(e) => {
              e.preventDefault()
              void look()
            }}
            className="flex min-w-0 flex-col gap-4"
          >
            <div ref={box} className="flex min-w-0 flex-col gap-4">
              {step === "text" && !problem?.field && error}
              {step === "text" && (
                <div className="flex flex-col gap-2">
                  <Label htmlFor={`${id}-text`}>The job&apos;s text</Label>
                  <Textarea id={`${id}-text`} value={text} onChange={(e) => (dropLook(), setText(e.target.value))} rows={8} className="max-h-72 min-h-40" {...(problem && !problem.field ? { "aria-describedby": errorId } : described("text"))} />
                </div>
              )}
              <div className="flex flex-col gap-2">
                <Label htmlFor={`${id}-link`}>{step === "text" ? "Its link (optional)" : "The job's link"}</Label>
                <Input
                  id={`${id}-link`}
                  inputMode="url"
                  autoComplete="off"
                  spellCheck={false}
                  placeholder="https://"
                  value={link}
                  onChange={(e) => (dropLook(), setLink(e.target.value))}
                  {...described("link")}
                />
              </div>
            </div>
            {(step === "link" || problem?.field) && error}
            <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-between">
              <Button type="button" variant="ghost" onClick={() => (dropLook(), setProblem(null), go(step === "link" ? "text" : "link"))} className={cn(wide, "sm:-ml-3")}>
                {step === "link" ? "Paste the text instead" : "Back"}
              </Button>
              <Button type="submit" variant="brand" aria-disabled={!!busy} className={cn(wide, waiting)}>
                {busy ? "Looking…" : step === "link" ? "Look up" : "Read it"}
              </Button>
            </div>
          </form>
        ) : (
          found &&
          fields && (
            <div className="flex min-w-0 flex-col gap-4">
              {editing ? (
                <div ref={box} className="flex min-w-0 flex-col gap-3">
                  {FIELDS.map(editBox)}
                  <div className="flex flex-col gap-1.5">
                    <Label htmlFor={`${id}-description`}>The posting</Label>
                    <Textarea id={`${id}-description`} value={fields.description} rows={6} readOnly={!!busy} className="max-h-48" onChange={(e) => set("description", e.target.value)} {...described("description")} />
                  </div>
                </div>
              ) : (
                <div ref={box} className="flex min-w-0 flex-col gap-1">
                  <div className="flex items-start justify-between gap-3">
                    <h3 className="min-w-0 text-base leading-snug font-bold wrap-anywhere">{missing.includes("title") ? "The posting didn't say everything" : fields.title}</h3>
                    <Button variant="ghost" size="sm" onClick={() => (setEditing(true), go("found"))} className={cn("-mt-1", press)}>
                      <Pencil aria-hidden />
                      Edit
                    </Button>
                  </div>
                  <p className="text-muted-foreground wrap-anywhere">
                    {!missing.includes("company") && <span className="font-semibold text-foreground">{fields.company} · </span>}
                    {fields.location || "Location not listed"} · {fields.pay || "No salary listed"}
                  </p>
                  {missing.length > 0 && <div className="mt-3 flex flex-col gap-3">{FIELDS.filter((f) => missing.includes(f.key)).map(editBox)}</div>}
                </div>
              )}
              {!editing && found.similar && (
                <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between sm:gap-3">
                  <p className="flex min-w-0 items-start gap-2 font-semibold text-warning">
                    <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
                    This looks like a job you have, {whereIsIt(L.get(String(found.similar)))}.
                  </p>
                  <Button variant="ghost" size="sm" aria-disabled={!!busy} onClick={() => !busy && have(found.similar!)} className={cn("ml-3.5 self-start sm:ml-0", press)}>
                    Open it
                  </Button>
                </div>
              )}
              {!editing && <Notes found={found} />}
              {error}
              <div className="flex flex-col-reverse gap-2 sm:flex-row sm:items-center">
                <Button variant="ghost" aria-disabled={!!busy} onClick={back} className={cn(wide, waiting, "sm:mr-auto sm:-ml-3")}>
                  Back
                </Button>
                <Button variant="outline" aria-disabled={!!busy} onClick={() => void add(true)} className={cn(wide, busyButton)}>
                  {busy === "keep" ? "Saving…" : "Keep for later"}
                </Button>
                <Button variant="brand" aria-disabled={!!busy} onClick={() => void add(false)} className={cn(wide, waiting)}>
                  {busy === "save" ? "Adding…" : "Add to To apply"}
                </Button>
              </div>
            </div>
          )
        )}
      </DialogContent>
    </Dialog>
  )
}

/** Its flags, and what's worth knowing before adding it. Nothing when there's nothing to say. */
function Notes({ found }: { found: Found }) {
  const flags = found.flags.filter((f) => f !== "No salary listed").map((f) => f.replace(/: “[^]*”$/, ""))
  const notes = [
    found.hidden && `${wouldHide(found.hidden.replace(/^level: /, ""))} It stays visible because you're adding it.`,
    found.repost && "You skipped or closed an earlier posting of this job.",
    found.guessed.includes("company") && "The company's name was worked out, so check it.",
  ].filter((n) => typeof n === "string")
  if (!flags.length && !notes.length) return null
  return (
    <ul className="flex flex-col gap-1.5">
      {flags.map((f) => (
        <li key={f} className="flex items-start gap-2 font-semibold text-warning">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
          {f}
        </li>
      ))}
      {notes.map((n) => (
        <li key={n} className="text-muted-foreground">
          {n}
        </li>
      ))}
    </ul>
  )
}

/**
 * Scores an added job that has no score yet, wherever you are in the app, then reloads in place. Once per
 * job and page load; if it fails, the next daily run scores it.
 */
export function ScoreAdded() {
  useFinishAdding()
  const { jobs } = useLifecycle()
  const { refresh } = useRefreshInPlace()
  const asked = useRef(new Set<string>())
  useEffect(() => {
    for (const j of jobs) {
      if (!j.added || !j.unscored || asked.current.has(j.id)) continue
      asked.current.add(j.id)
      void ask({ do: "score", id: Number(j.id) }).then((a) => {
        if (a.state === "scored") refresh()
      })
    }
  }, [jobs, refresh])
  return null
}

/** You pressed Add to To apply and left or reloaded before it was done: it still goes there, with the usual toast. */
function useFinishAdding() {
  const L = useLifecycle()
  const { refresh } = useRefreshInPlace()
  const path = usePathname()
  const latest = useRef({ L, refresh })
  useEffect(() => {
    latest.current = { L, refresh }
  })
  useEffect(() => {
    if (!adding()) return
    const t = setInterval(() => {
      const now = adding()
      if (!now) return clearInterval(t)
      if (dialogHas) return
      const job = latest.current.L.jobs.find((j) => j.added && j.status === "new" && !now.before.includes(j.id))
      const { L: lists, refresh: reload } = latest.current
      if (!job) return reload()
      adding(null)
      clearInterval(t)
      if (!now.keep) lists.save(job.id)
    }, 1500)
    return () => clearInterval(t)
  }, [path])
}
