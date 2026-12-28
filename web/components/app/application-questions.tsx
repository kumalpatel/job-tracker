"use client"

/**
 * The job page's Application questions (DESIGN.md, Job page: Application questions): what the posting asks
 * and what you pasted from its form, each with an answer to write, edit and copy. The one place for
 * questions. About you fills in facts, Draft answers writes the rest (answer-drafts.tsx), and legal and
 * personal questions are always yours. Nothing is sent to an employer.
 */
import { ClipboardPaste, Copy, Lock, Pencil, Trash2 } from "lucide-react"
import Link from "next/link"
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react"

import { Button } from "@/components/ui/button"
import { Switch } from "@/components/ui/switch"
import { Textarea } from "@/components/ui/textarea"
import { ANSWER_MAX, answerFromFacts, askOf, canDraft, factDef, parsePasted, PASTE_MAX, QUESTION_MAX, type Application, type AppQuestion, type FactKey, type Facts } from "@/lib/answers-shared"
import { formatDate } from "@/lib/format"
import { reachesOut } from "@/lib/outreach-shared"
import { ROUTES } from "@/lib/routes"
import type { Job } from "@/lib/types"
import { cn } from "@/lib/utils"

import { useSaveFact } from "./about-you"
import { CompanyFacts, DraftBar, DraftView } from "./answer-drafts"
import { focusBack, useAnswerSave, useRowFocus } from "./answers-client"
import { FactControl } from "./fact-control"
import { useLifecycle } from "./lifecycle-provider"
import { keepFocusAfter } from "./page-parts"
import { openAboutYou } from "./settings-spot"
import { busyButton, chip, focusRing, press } from "./styles"

const linkClass = cn("rounded-sm font-semibold text-brand underline-offset-4 hover:underline", focusRing)
const forJob = (job: Job) => `${job.title} at ${job.company}`

export function ApplicationQuestions({ job, application, tailored }: { job: Job; application: Application; /** Its resume is tailored, so the posting has been read for questions. */ tailored: boolean }) {
  const { facts, drafting } = application
  const L = useLifecycle()
  /** Taken off just now: gone at once, before the reload says so. */
  const [hidden, setHidden] = useState<string[]>([])
  // Once the page has caught up, a question that comes back (pasted in another tab, say) shows again.
  const caughtUp = hidden.filter((k) => application.questions.some((q) => q.key === k))
  if (caughtUp.length < hidden.length) setHidden(caughtUp)
  /** Being answered: these stay on the page even if tailoring again words the question differently meanwhile. */
  const [open, setOpen] = useState<AppQuestion[]>([])
  useEffect(() => {
    // Text typed before a reload, for a question that's since been worded differently.
    const frame = requestAnimationFrame(() => setOpen(typing.all(job.id)))
    return () => cancelAnimationFrame(frame)
  }, [job.id])
  const listed = application.questions
  const orphans = open.filter((o) => !listed.some((q) => q.key === o.key)).map((o) => ({ ...o, removable: false, answer: null }))
  const questions = [...listed, ...orphans].filter((q) => !hidden.includes(q.key))
  const answered = questions.filter((q) => q.answer || answerFromFacts(askOf(q.text).facts, facts, q.required, L.today).text).length
  // Yours to draft: written questions with no answer of yours, that sorting didn't leave to you.
  const draftable = listed.filter((q) => !hidden.includes(q.key) && !q.answer && canDraft(q.text) && !(q.draft?.kind === "none" && (q.draft.why === "personal" || q.draft.why === "fact")))
  const drafted = draftable.filter((q) => q.draft && q.draft.kind !== "none").length
  if (!questions.length && !reachesOut(job.status)) return null
  return (
    <section id="questions" aria-labelledby="questions-title" className="scroll-mt-20 rounded-3xl border bg-card p-5 md:p-6">
      <h2 id="questions-title" tabIndex={-1} className="flex items-center gap-2 text-2xl font-black tracking-tight outline-none">
        Application questions
        {questions.length > 0 && <span className={cn(chip, "bg-muted text-foreground tabular-nums")}>{questions.length}</span>}
      </h2>
      <p className="mt-1 text-sm text-muted-foreground">
        {questions.length
          ? "What the posting asks, and what you paste from the form. Copy each answer into the form yourself."
          : tailored
            ? "The posting asks nothing directly. Paste questions from the application form to keep your answers here."
            : "Questions in the posting show here once its resume is tailored. You can paste the form's questions now."}
      </p>
      {questions.length > 0 && (
        <p className="mt-1 text-sm text-muted-foreground">
          <span className="font-semibold text-foreground tabular-nums">{answered}</span> of {questions.length} {questions.length === 1 ? "has" : "have"} an answer.{drafted > 0 && !drafting?.rule ? ` ${drafted} ${drafted === 1 ? "draft" : "drafts"} to read and make yours.` : ""}
        </p>
      )}
      <PasteQuestions job={job} onAdded={() => setHidden([])} />
      {drafting && (
        <div className="mt-4 empty:hidden">
          <DraftBar job={job} drafting={drafting} toDraft={draftable.length - drafted} drafted={drafted} />
        </div>
      )}
      {drafting && <CompanyFacts job={job} company={drafting.company} asked={draftable.some((q) => q.draft?.kind === "none" && q.draft.why === "no_site")} />}
      {questions.length > 0 && (
        <ul className="mt-5 flex flex-col divide-y border-t">
          {questions.map((q) => (
            <Question
              key={q.key}
              job={job}
              q={q}
              facts={facts}
              onOpen={(on) => setOpen((o) => (on ? [...o.filter((x) => x.key !== q.key), q] : o.filter((x) => x.key !== q.key)))}
              onHide={(on) => setHidden((h) => (on ? [...h, q.key] : h.filter((k) => k !== q.key)))}
            />
          ))}
        </ul>
      )}
    </section>
  )
}

function PasteQuestions({ job, onAdded }: { job: Job; onAdded: () => void }) {
  const L = useLifecycle()
  const save = useAnswerSave()
  const [open, setOpen] = useState(false)
  const [text, setText] = useState("")
  const [busy, setBusy] = useState(false)
  const button = useRef<HTMLButtonElement>(null)
  const id = useId()
  const items = parsePasted(text)
  const tooMany = items.length > PASTE_MAX
  const cut = text.length > QUESTION_MAX && text.split("\n").some((l) => l.trim().length > QUESTION_MAX)
  const blocked = busy || !items.length || tooMany

  const close = () => {
    setOpen(false)
    button.current?.focus({ preventScroll: true })
  }
  const add = async () => {
    if (blocked) return
    setBusy(true)
    const ok = await save({ do: "add", jobId: job.id, items }, "Couldn't add them", (r) => {
      const n = r.added ?? 0
      const already = r.already ? `${r.already} ${r.already === 1 ? "was" : "were"} already here` : ""
      L.notify({ kind: "refreshed", headline: n ? "Added" : "Nothing new", where: [n ? `${n} ${n === 1 ? "question" : "questions"}` : "", already].filter(Boolean).join(", "), detail: forJob(job), link: null })
    })
    setBusy(false)
    if (!ok) return
    onAdded()
    setText("")
    close()
  }
  return (
    <div className="mt-3">
      <Button ref={button} variant="outline" size="lg" onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-controls={id} className={cn("w-full sm:w-auto", press)}>
        <ClipboardPaste aria-hidden />
        Paste questions
      </Button>
      <div id={id} hidden={!open} className="mt-3">
        {open && (
          <div className="flex flex-col gap-2 rounded-2xl border p-4">
            <label htmlFor={`${id}-t`} className="text-sm font-semibold">
              Questions from the form, one on each line
            </label>
            <Textarea
              id={`${id}-t`}
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Escape" && !text) close()
              }}
              aria-describedby={`${id}-n`}
              className="min-h-28"
              maxLength={PASTE_CHARS}
              ref={focusStill}
            />
            <p id={`${id}-n`} aria-live="polite" className={cn("text-sm", tooMany ? "font-semibold text-destructive" : "text-muted-foreground")}>
              {tooMany
                ? `That's ${items.length} questions. Paste up to ${PASTE_MAX} at a time.`
                : items.length
                  ? `${items.length} ${items.length === 1 ? "question" : "questions"} found. A * at the end means the form requires it.${cut ? ` Only the first ${QUESTION_MAX.toLocaleString("en-US")} characters of a line are kept.` : ""}`
                  : "Select the questions on the form, copy them, and paste them here."}
            </p>
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" onClick={add} aria-disabled={blocked || undefined} className={cn(press, busyButton)}>
                Add questions
              </Button>
              <Button variant="ghost" onClick={close} className={press}>
                Cancel
              </Button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

const PASTE_CHARS = 60_000
/** Focus without scrolling, for a box that opens when you click (never one that opens by itself). */
const focusStill = (el: HTMLTextAreaElement | null) => el?.focus({ preventScroll: true })

/** An answer being typed: the text, and the version of the saved answer it started from. */
type Typed = { text: string; from: string | null }
/** Kept in this tab, so a reload doesn't lose it. Saving or cancelling forgets it. */
const typing = {
  prefix: (jobId: string) => `job-tracker:answer:${jobId}:`,
  read: (k: string): (Typed & { q: AppQuestion }) | null => {
    try {
      const v = JSON.parse(sessionStorage.getItem(k) ?? "null") as (Typed & { q: AppQuestion }) | null
      return v && typeof v.text === "string" && typeof v.q?.text === "string" ? v : null
    } catch {
      return null
    }
  },
  all: (jobId: string): AppQuestion[] => {
    try {
      return Object.keys(sessionStorage)
        .filter((k) => k.startsWith(typing.prefix(jobId)))
        .map((k) => typing.read(k)?.q)
        .filter((q): q is AppQuestion => !!q)
    } catch {
      return []
    }
  },
  write: (k: string, v: (Typed & { q: AppQuestion }) | null) => {
    try {
      if (v === null) sessionStorage.removeItem(k)
      else sessionStorage.setItem(k, JSON.stringify(v))
    } catch {
      // Storage off or full: it's only the safety net.
    }
  },
}

function Question({ job, q, facts, onOpen, onHide }: { job: Job; q: AppQuestion; facts: Facts; onOpen: (open: boolean) => void; onHide: (hidden: boolean) => void }) {
  const L = useLifecycle()
  const save = useAnswerSave()
  const saveFact = useSaveFact()
  const { home, arm, settle } = useRowFocus()
  const [editing, setEditing] = useState<Typed | null>(null)
  /** You opened the box (a restored one never takes focus). */
  const [clicked, setClicked] = useState(false)
  const [busy, setBusy] = useState(false)
  /** What was just saved, shown until the page catches up: `past` is the versions it replaced. */
  const [fresh, setFresh] = useState<{ past: (string | null)[]; answer: AppQuestion["answer"] } | null>(null)
  const id = useId()
  const row = useRef<HTMLLIElement>(null)
  const kept = typing.prefix(job.id) + q.key
  useLayoutEffect(settle)
  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      const v = typing.read(kept)
      if (v) setEditing({ text: v.text, from: v.from })
    })
    return () => cancelAnimationFrame(frame)
  }, [kept])

  const onPage = q.answer?.version ?? null
  const behind = !!fresh && fresh.past.includes(onPage)
  if (fresh && !behind) setFresh(null)
  const mine = behind ? fresh.answer : q.answer
  const showNow = (now: AppQuestion["answer"]) =>
    setFresh((f) => ({ past: [...(f?.past ?? []), f ? (f.answer?.version ?? null) : onPage].filter((v) => v !== (now?.version ?? null)), answer: now }))
  const type = (v: Typed) => {
    setEditing(v)
    typing.write(kept, { ...v, q: { ...q, answer: null } })
  }
  /** The answer was saved in another tab after this edit started. */
  const newer = editing && editing.from !== (mine?.version ?? null) ? { text: mine?.text ?? "", version: mine?.version ?? null } : null
  const ask = askOf(q.text)
  const filled = answerFromFacts(ask.facts, facts, q.required, L.today)
  const answer = mine?.text ?? filled.text
  /** Drafted and not yet yours. Notes (an employer with an AI rule) are never put in the box or copied. */
  const draft = answer ? null : (q.draft ?? null)
  const written = answer ?? (draft?.kind === "draft" ? draft.text : null)
  const detail = forJob(job)
  const about = { jobId: job.id, question: q.text, source: q.source }

  const run = async (fn: () => Promise<boolean>) => {
    if (busy) return false
    setBusy(true)
    arm()
    const ok = await fn()
    setBusy(false)
    return ok
  }
  const startEditing = () => {
    setClicked(true)
    setEditing({ text: written ?? "", from: mine?.version ?? null })
    onOpen(true)
  }
  const stopEditing = () => {
    typing.write(kept, null)
    arm()
    setClicked(false)
    setEditing(null)
    onOpen(false)
  }
  const saveText = ({ text, from }: Typed) =>
    run(() => {
      const before = mine?.text ?? ""
      const show = (t: string, version: string | undefined) => showNow(t.trim() && version ? { text: t.trim(), version, on: L.today } : null)
      return save({ do: "answer", ...about, text, version: from }, "Couldn't save", (r) => {
        const gone = !text.trim()
        show(text, r.version)
        // Closed in the same step, or what was just saved would flash as someone else's.
        stopEditing()
        L.notify({
          kind: "refreshed",
          headline: gone ? "Cleared" : "Saved",
          where: gone ? "your answer is gone" : "your answer",
          detail,
          link: null,
          onUndo: () =>
            void save({ do: "answer", ...about, text: before, version: r.version ?? null }, "Couldn't undo", (u) => {
              show(before, u.version)
              L.notify({ kind: "refreshed", headline: "Undone", where: "your answer is as it was", detail, link: null })
            }),
        })
      },
      // Shows the other one above the box, to choose between them.
      (r) => r.current !== undefined && showNow(r.current))
    })
  const setRequired = (required: boolean) => run(() => save({ do: "required", ...about, required }, "Couldn't save", () => {}))
  const remove = () => {
    if (busy) return
    // Focus moves on as the row goes, not when the save comes back.
    keepFocusAfter(row.current)
    onHide(true)
    void save({ do: "remove", ...about, removed: true }, "Couldn't remove it", () =>
      L.notify({
        kind: "refreshed",
        headline: "Removed",
        where: "the question and its answer",
        detail,
        link: null,
        onUndo: () =>
          void save({ do: "remove", ...about, removed: false }, "Couldn't undo", () => {
            onHide(false)
            focusBack(q.key)
            L.notify({ kind: "refreshed", headline: "Undone", where: "the question is back", detail, link: null })
          }),
      }),
    ).then((ok) => {
      if (!ok) onHide(false)
    })
  }
  const copy = () => {
    const no = () => L.notify({ kind: "failed", headline: "Couldn't copy", where: "select the text and copy it yourself", detail, link: null })
    if (!written || !navigator.clipboard) return no()
    navigator.clipboard.writeText(written).then(() => L.notify({ kind: "refreshed", headline: "Copied", where: "paste it into the form", detail, link: null }), no)
  }

  /** Still the draft it opened with: Escape closes it, and saving makes it yours. */
  const untouched = editing !== null && !newer && !mine && editing.text === written
  // A draft that says to change something first leads with Edit.
  const changeFirst = draft?.kind === "draft" && !!draft.tryFirst
  const copyButton = written && (
    <Button variant={changeFirst ? "ghost" : "outline"} onClick={copy} aria-describedby={id} className={press}>
      <Copy aria-hidden />
      Copy
    </Button>
  )
  const unchanged = editing !== null && !newer && editing.text.trim() === (mine?.text ?? "")
  return (
    <li ref={row} data-hold={`question:${q.key}`} className="flex flex-col gap-2 py-4">
      <div className="flex flex-wrap items-center gap-1.5">
        <h3 ref={home} id={id} tabIndex={-1} className="w-full font-bold wrap-anywhere outline-none">
          {q.text}
        </h3>
        <span className="text-xs text-muted-foreground">{q.source === "posting" ? "From the posting" : "Pasted by you"}</span>
        {q.required && <span className={cn(chip, "bg-muted text-foreground")}>Required</span>}
        {ask.kind === "mine" && (
          <span className={cn(chip, "gap-1 bg-muted text-foreground")}>
            <Lock className="size-3.5" aria-hidden />
            Yours to answer
          </span>
        )}
        {draft?.kind === "draft" && <span className={cn(chip, "bg-muted text-foreground")}>Draft</span>}
        {draft?.kind === "points" && <span className={cn(chip, "bg-muted text-foreground")}>Facts and points</span>}
        {ask.kind === "resume" && <span className={cn(chip, "bg-warning/10 text-warning")}>Could change your resume</span>}
      </div>

      {editing !== null ? (
        <div className="flex flex-col gap-2">
          {newer && (
            <div role="alert" className="rounded-xl bg-warning/10 px-4 py-3 text-sm">
              <p className="font-semibold text-warning">{newer.text ? "A different answer was saved since you started this one:" : "The saved answer was taken off since you started this one."}</p>
              {newer.text && <p className="mt-1 whitespace-pre-line wrap-anywhere">{newer.text}</p>}
            </div>
          )}
          {draft && draft.kind !== "none" && <DraftView draft={draft} writing />}
          <Textarea
            ref={clicked ? focusStill : undefined}
            value={editing.text}
            onChange={(e) => type({ text: e.target.value, from: editing.from })}
            onKeyDown={(e) => {
              if (e.key !== "Escape" || !(unchanged || untouched)) return
              e.preventDefault()
              stopEditing()
            }}
            readOnly={busy}
            maxLength={ANSWER_MAX}
            aria-labelledby={id}
          />
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" onClick={() => (unchanged ? stopEditing() : void saveText(newer ? { text: editing.text, from: newer.version } : editing))} aria-disabled={busy || undefined} className={cn(press, busyButton)}>
              {newer ? "Use this one instead" : "Save answer"}
            </Button>
            <Button variant="ghost" onClick={stopEditing} className={press}>
              {newer?.text ? "Keep the saved one" : "Cancel"}
            </Button>
          </div>
        </div>
      ) : (
        <>
          {answer && (
            <div>
              <p className="text-sm whitespace-pre-line wrap-anywhere">{answer}</p>
              <p className="mt-1 text-xs text-muted-foreground">{mine ? `Your answer, saved ${formatDate(mine.on)}` : <FromAboutYou used={filled.used} facts={facts} />}</p>
            </div>
          )}
          {draft && <DraftView draft={draft} />}
          {!mine && ask.kind === "mine" && <p className="text-sm text-muted-foreground">Legal and personal questions are never filled in for you.</p>}
          {!mine && ask.kind === "resume" && <p className="text-sm text-muted-foreground">If you have this, add it to your library, then tailor again.</p>}
          {!mine && filled.salaryHeld && <p className="text-sm text-muted-foreground">Leave salary blank unless the form requires it.</p>}
          {!mine &&
            filled.missing.map((k) => (
              <MissingFact key={k} factKey={k} value={facts[k]?.value ?? null} busy={busy} onSave={(v) => void run(() => saveFact(k, v, "Used for every job"))} />
            ))}
          <div className="flex flex-wrap items-center gap-2">
            {!changeFirst && copyButton}
            <Button variant={(written && !changeFirst) || filled.missing.length ? "ghost" : "outline"} onClick={startEditing} aria-describedby={id} aria-disabled={busy || undefined} className={cn(press, busyButton)}>
              <Pencil aria-hidden />
              {written ? "Edit" : filled.missing.length ? "Write my own instead" : "Write an answer"}
            </Button>
            {changeFirst && copyButton}
            {q.removable && (
              <Button variant="ghost" onClick={remove} aria-describedby={id} aria-disabled={busy || undefined} className={cn("text-muted-foreground", press, busyButton)}>
                <Trash2 aria-hidden />
                Remove
              </Button>
            )}
            {!mine && ask.facts.includes("salary") && (
              <label className="flex min-h-9 items-center gap-2 text-sm">
                <Switch checked={q.required} onCheckedChange={(on) => void setRequired(on)} />
                The form requires it
              </label>
            )}
          </div>
        </>
      )}
    </li>
  )
}

function FromAboutYou({ used, facts }: { used: FactKey[]; facts: Facts }) {
  const days = [...new Set(used.map((k) => facts[k]?.setOn).filter((d): d is string => !!d))].sort()
  return (
    <>
      From{" "}
      <Link href={ROUTES.aboutYou} onClick={openAboutYou} className={linkClass}>
        About you
      </Link>
      , set {days.map((d) => formatDate(d)).join(" and ")}
    </>
  )
}

/** A fact this question needs and you haven't given (or whose day has passed): answer it here, and it's saved for every job. */
function MissingFact({ factKey, value, busy, onSave }: { factKey: FactKey; value: string | null; busy: boolean; onSave: (value: string) => void }) {
  const L = useLifecycle()
  const id = useId()
  const def = factDef(factKey)
  return (
    <div className="flex flex-col gap-2 rounded-xl border px-4 py-3 sm:flex-row sm:items-start sm:gap-6">
      <div className="min-w-0 flex-1">
        <p id={id} className="text-sm font-semibold">
          {def.question}
        </p>
        <p className="text-sm text-muted-foreground">{value ? "The day you set has passed. " : ""}{def.options ? "Your choice" : "What you enter"} is saved to About you, for every job.</p>
      </div>
      <div className="w-full sm:w-64 sm:shrink-0">
        <FactControl factKey={factKey} value={value} today={L.today} busy={busy} onSave={onSave} labelledBy={id} />
      </div>
    </div>
  )
}
