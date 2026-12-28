"use client"

/**
 * The job page's Tailored resume section (DESIGN.md, Job page: Tailored resume): the Tailor button,
 * the step while it runs, the resume it made (PDF, keyword match, questions), what tailoring again
 * does, and what stopped it when it fails. Plus the header's "Needs answers" chip.
 */
import { AlertTriangle, Check, ChevronDown, FileText, LoaderCircle, MessageCircleQuestion, WandSparkles } from "lucide-react"
import Link from "next/link"
import { useState } from "react"

import { Button, buttonVariants } from "@/components/ui/button"
import { formatDate } from "@/lib/format"
import { jobHref } from "@/lib/routes"
import {
  askedQuestions,
  isBlocking,
  MISSING_LABEL,
  MISSING_ORDER,
  pauseByHand,
  shortStep,
  stepText,
  type QuestionSection,
  type Tailored,
  type TailoredResume,
  type TailorFailure,
  type TailorPlan,
} from "@/lib/tailor-shared"
import type { Job } from "@/lib/types"
import { cn } from "@/lib/utils"

import { busyButton, chip, focusRing, kicker, press, typeScale } from "./styles"
import { useTailor } from "./tailor-provider"

/** A keyword chip that wraps a long term onto more lines instead of cutting it (390px). */
const wrapChip = "h-auto min-h-6 max-w-full py-0.5 whitespace-normal"

/** A line under a suggestion heading that needs one. */
const SECTION_NOTE: Record<string, string> = {
  "Claims the fact check couldn't back": "Already rewritten or left out, so they're not in this resume.",
  "Library additions to consider": "Only add these if they're true. The tailor step never writes to the library.",
}

const pdfHref = (r: TailoredResume) => `/api/tailor/pdf/${r.id}`
const linkClass = cn("font-semibold text-brand underline-offset-4 hover:underline", focusRing, "rounded-sm")

export function NeedsAnswersChip({ tailored }: { tailored?: Tailored }) {
  const latest = tailored?.latest
  if (!latest?.present || !latest.needsAnswers) return null
  return (
    <a href="#tailor-questions" className={cn(chip, "gap-1 bg-warning/10 text-warning transition-colors hover:bg-warning/12", focusRing)}>
      <MessageCircleQuestion className="size-3.5" aria-hidden />
      Needs answers
    </a>
  )
}

export function TailoredSection({ job, tailored }: { job: Job; tailored?: Tailored }) {
  const { state, startingId, startError, start } = useTailor()
  const latest = tailored?.latest ?? null
  const plan: TailorPlan = tailored?.plan ?? { kind: "first" }
  const runningHere = !!state?.running && state.jobId === job.id
  const runningOther = state?.running && state.jobId !== job.id ? state : null
  // This job's own run, or the run a queue run took over from straight after it ended.
  const previousHere = state?.previous?.jobId === job.id && state.previous.startedAt ? state.previous : null
  const lastHere =
    (state && !state.running && state.last?.jobId === job.id ? state.last : null) ??
    (previousHere ? { startedAt: previousHere.startedAt!, failure: previousHere.failure } : null)
  // A batch that couldn't tailor it counts unless a run here since then says otherwise.
  const fromBatch = tailored?.batchFailure ?? null
  const batchNewer = !!fromBatch && (!lastHere || Date.parse(fromBatch.at) > Date.parse(lastHere.startedAt))
  const failure = runningHere ? null : batchNewer ? fromBatch!.failure : (lastHere?.failure ?? null)
  const startingHere = startingId === job.id
  const busy = runningHere || startingHere
  const label = busy ? "Tailoring…" : latest ? "Tailor again" : "Tailor resume"
  const blocked = busy || !!runningOther || !!startingId

  return (
    <section id="tailor" aria-labelledby="tailor-title" className="scroll-mt-20 rounded-3xl border bg-card p-5 md:p-6">
      <h2 id="tailor-title" className="text-2xl font-black tracking-tight">
        Tailored resume
      </h2>

      {failure && <FailureBlock failure={failure} fromBatch={batchNewer ? { retried: fromBatch!.retried } : null} />}

      <div className="mt-3 flex flex-col gap-3">
        {/* Shown while it runs too, so the button never moves. */}
        <p className="text-sm text-muted-foreground">{intro(latest, plan)}</p>
        <div>
          <Button
            variant="outline"
            size="lg"
            // aria-disabled, not disabled: a disabled button drops keyboard focus to the page when a run starts.
            onClick={() => {
              if (!blocked) start(job.id)
            }}
            aria-disabled={blocked || undefined}
            className={cn("w-full sm:w-auto", press, busyButton)}
          >
            {/* Always as wide as the widest label, so it keeps its width when it changes. */}
            <span className="grid place-items-center">
              {["Tailor resume", "Tailor again", "Tailoring…"].map((l) => (
                <span key={l} className="invisible col-start-1 row-start-1 inline-flex items-center gap-2" aria-hidden>
                  <WandSparkles />
                  {l}
                </span>
              ))}
              <span className="col-start-1 row-start-1 inline-flex items-center gap-2">
                <WandSparkles aria-hidden />
                {label}
              </span>
            </span>
          </Button>
        </div>
        <div aria-live="polite">
          {runningHere && state?.running && (
            <div className="flex flex-col gap-1">
              <p className="flex items-center gap-2 font-bold">
                <LoaderCircle className="size-4 shrink-0 animate-spin text-muted-foreground motion-reduce:animate-none" aria-hidden />
                {stepText(state.step, state.rewrite)}
              </p>
              <p className="text-sm text-muted-foreground">
                {state.startedTime ? `Started at ${state.startedTime}${state.batch ? (state.batch.total > 1 ? `, ${state.batch.index} of ${state.batch.total} in your To apply list` : "") : ""}. ` : ""}You can leave this page; it keeps going.
              </p>
            </div>
          )}
          {startingHere && !runningHere && (
            <p className="flex items-center gap-2 font-bold">
              <LoaderCircle className="size-4 shrink-0 animate-spin text-muted-foreground motion-reduce:animate-none" aria-hidden />
              Starting
            </p>
          )}
          {runningOther && (
            <p className="text-sm text-muted-foreground">
              One at a time: tailoring{" "}
              {runningOther.title && runningOther.company ? `${runningOther.title} at ${runningOther.company}` : (runningOther.company ?? (runningOther.batch ? "your To apply list" : "another job"))}
              {runningOther.batch ? (runningOther.batch.total > 1 ? ` · ${runningOther.batch.index} of ${runningOther.batch.total} in your To apply list` : "") : ` · ${shortStep(runningOther.step)}`}.{" "}
              {runningOther.jobId && (
                <Link href={`${jobHref(runningOther.jobId)}#tailor`} className={linkClass}>
                  Open that job
                </Link>
              )}
            </p>
          )}
          {state?.pause && !blocked && <p className="text-sm text-muted-foreground">{pauseByHand(state.pause)}</p>}
          {startError?.jobId === job.id && (
            <p className="flex items-start gap-2 text-sm text-warning">
              <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
              Couldn&apos;t start: {startError.error.replace(/\.+$/, "")}.
            </p>
          )}
        </div>
      </div>

      {latest && (
        <div className="mt-6 border-t pt-5">
          {failure && <p className="mb-3 text-sm text-muted-foreground">Your last resume, from {formatDate(latest.madeOn)}</p>}
          <Result resume={latest} sent={tailored?.sent ?? null} />
        </div>
      )}
    </section>
  )
}

function intro(latest: TailoredResume | null, plan: TailorPlan): string {
  if (!latest) return "Makes a one-page resume for this job in about 2 minutes, using only your library. Nothing is made up."
  switch (plan.kind) {
    case "new-copy":
      return plan.appliedOn
        ? `You applied on ${formatDate(plan.appliedOn)}, so this makes a new copy. The one you sent stays as it was.`
        : "You've sent this resume, so this makes a new copy. The one you sent stays as it was."
    case "replace-copy":
      return "Tailoring again replaces the copy made after you applied. The one you sent stays as it was."
    default:
      return "Tailoring again replaces this resume."
  }
}

function Result({ resume, sent }: { resume: TailoredResume; sent: TailoredResume | null }) {
  if (!resume.present) {
    return (
      <p className="text-sm text-muted-foreground">
        Its folder isn&apos;t there any more (<span className="font-mono text-xs wrap-anywhere">applications/{resume.folder}</span>), so there&apos;s nothing to open. Tailor again to make a new one.
      </p>
    )
  }
  const toAnswer = askedQuestions(resume.questions, "resume")
  const forApplication = [
    { heading: "Answer in your own words", items: askedQuestions(resume.questions, "written") },
    { heading: "Conditions and form questions", items: askedQuestions(resume.questions, "condition") },
  ].filter((s) => s.items.length > 0)
  const suggestions = resume.questions.filter((s) => !isBlocking(s))
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-2">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:gap-4">
          <a href={pdfHref(resume)} target="_blank" rel="noopener" className={cn(buttonVariants({ variant: "outline", size: "lg" }), "w-full sm:w-auto", press)}>
            <FileText aria-hidden />
            Open resume PDF
            <span className="sr-only">(opens in a new tab)</span>
          </a>
          {sent?.present && (
            <a href={pdfHref(sent)} target="_blank" rel="noopener" className={cn(linkClass, "text-sm")}>
              Open the one you sent
              <span className="sr-only">(opens in a new tab)</span>
            </a>
          )}
        </div>
        <p className="text-sm text-muted-foreground">Made {formatDate(resume.madeOn)} at {resume.madeTime}</p>
        <p className="font-mono text-xs text-muted-foreground wrap-anywhere">{resume.folder}</p>
      </div>

      {resume.keywords && <Keywords k={resume.keywords} />}

      <div id="tailor-questions" className="scroll-mt-20">
        <h3 className={cn(typeScale.sectionTitle, "flex items-center gap-2")}>
          Questions to answer
          {toAnswer.length > 0 && <span className={cn(chip, "bg-muted text-foreground tabular-nums")}>{toAnswer.length}</span>}
        </h3>
        {toAnswer.length === 0 ? (
          <p className="mt-1 text-sm text-muted-foreground">{forApplication.length ? "None that would change your resume. It's ready." : "No questions. This resume is ready."}</p>
        ) : (
          <>
            <QuestionLists sections={[{ heading: "Questions the job asks", items: toAnswer }]} className="mt-3" />
            <p className="mt-3 text-sm text-muted-foreground">To answer one, add it to your library, then tailor again.</p>
          </>
        )}
        {suggestions.length > 0 && <Suggestions key={resume.id} sections={suggestions} />}
        {forApplication.length > 0 && (
          <div className="mt-6">
            <h3 className={typeScale.sectionTitle}>For your application</h3>
            <p className="mt-1 text-sm text-muted-foreground">These don&apos;t change your resume. Have your answers ready when you apply.</p>
            <QuestionLists sections={forApplication} className="mt-3" />
          </div>
        )}
      </div>
    </div>
  )
}

function QuestionLists({ sections, className }: { sections: QuestionSection[]; className?: string }) {
  return (
    <div className={cn("flex flex-col gap-4", className)}>
      {sections.map((s) => (
        <div key={s.heading}>
          <h4 className={kicker}>{s.heading}</h4>
          {SECTION_NOTE[s.heading] && <p className="mt-1 text-sm text-muted-foreground">{SECTION_NOTE[s.heading]}</p>}
          <ul className="mt-1.5 flex list-disc flex-col gap-1.5 pl-5 text-sm wrap-anywhere">
            {s.items.map((q, i) => (
              <li key={i}>{q}</li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  )
}

/** What could make a later resume better. Closed until asked for, and never a warning: the resume is ready without it. */
function Suggestions({ sections }: { sections: QuestionSection[] }) {
  const [open, setOpen] = useState(false)
  const n = sections.reduce((sum, s) => sum + s.items.length, 0)
  return (
    <div className="mt-4 text-muted-foreground">
      <Button variant="ghost" size="sm" onClick={() => setOpen((v) => !v)} aria-expanded={open} aria-controls="tailor-suggestions" className={cn("-ml-2.5", press)}>
        Suggestions ({n})
        <ChevronDown className={cn("transition-transform motion-reduce:transition-none", open && "rotate-180")} aria-hidden />
      </Button>
      <div id="tailor-suggestions" hidden={!open}>
        <p className="mt-1 text-sm">Optional. If one is true, add it to your library and the next resume can use it.</p>
        <QuestionLists sections={sections} className="mt-3" />
      </div>
    </div>
  )
}

function Keywords({ k }: { k: NonNullable<TailoredResume["keywords"]> }) {
  const groups = MISSING_ORDER.map((status) => ({ status, terms: k.missing.filter((m) => m.status === status).map((m) => m.term) })).filter((g) => g.terms.length)
  return (
    <div>
      <h3 className={kicker}>Keyword match</h3>
      <p className="mt-1 text-2xl font-black tabular-nums">
        <span className="text-base font-semibold text-muted-foreground">Base resume</span> {k.base} <span aria-hidden>→</span>
        <span className="sr-only">, then</span> <span className="text-base font-semibold text-muted-foreground">This resume</span> {k.tailored}
      </p>
      {k.base === k.tailored && <p className="text-sm text-muted-foreground">Same as your base resume.</p>}

      <div className="mt-3 flex flex-col gap-3">
        <div>
          <p className="text-sm font-semibold">Gained</p>
          {k.gained.length ? (
            <ul className="mt-1 flex flex-wrap gap-1.5">
              {k.gained.map((t) => (
                <li key={t} className={cn(chip, wrapChip, "gap-1 bg-success/10 text-success")}>
                  <Check className="size-3.5 shrink-0" aria-hidden />
                  <span className="min-w-0 wrap-anywhere">{t}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted-foreground">No keywords gained.</p>
          )}
        </div>
        <div>
          <p className="text-sm font-semibold">Still missing</p>
          {groups.length === 0 && <p className="text-sm text-muted-foreground">Nothing missing.</p>}
          <div className="flex flex-col gap-2">
            {groups.map((g) => (
              <div key={g.status} className="mt-1">
                <p className="text-xs text-muted-foreground">{MISSING_LABEL[g.status]}</p>
                <ul className="mt-1 flex flex-wrap gap-1.5">
                  {g.terms.map((t) => (
                    <li key={t} className={cn(chip, wrapChip, "bg-muted text-foreground")}>
                      <span className="min-w-0 wrap-anywhere">{t}</span>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}

/** "a tailor run is already going (for Globex); wait…" → "It was tailoring Globex." */
function busyLine(message: string): string {
  const what = /\(for (.+)\); wait/.exec(message)?.[1]
  return what ? `It was tailoring ${what}.` : "Nothing was done for this job."
}

const FAILURE_TITLE: Record<TailorFailure["kind"], string> = {
  fact_check: "The fact check stopped it",
  too_long: "It won't fit on one page",
  busy: "Another tailor run is already going",
  error: "Tailoring didn't finish",
  crashed: "Tailoring stopped unexpectedly",
}

function FailureBlock({ failure, fromBatch = null }: { failure: TailorFailure; fromBatch?: { retried: boolean } | null }) {
  return (
    <div role="alert" className="mt-3 flex items-start gap-3 rounded-2xl bg-warning/10 p-3">
      <AlertTriangle className="mt-0.5 size-5 shrink-0 text-warning" aria-hidden />
      <div className="flex min-w-0 flex-col gap-2 text-sm">
        <p className="font-bold text-warning">{FAILURE_TITLE[failure.kind]}</p>
        {failure.kind === "fact_check" && (
          <>
            <p>After 2 rewrites, these claims still weren&apos;t backed by your library:</p>
            <ul className="flex list-disc flex-col gap-1.5 pl-5 wrap-anywhere">
              {failure.failures.map((f, i) => (
                <li key={i}>
                  &ldquo;{f.text || f.claimId}&rdquo;
                  {f.problem && <span className="block text-muted-foreground">{f.problem}</span>}
                </li>
              ))}
            </ul>
            {failure.questions.length > 0 && (
              <>
                <p>The fact check asks:</p>
                <ul className="flex list-disc flex-col gap-1.5 pl-5 wrap-anywhere">
                  {failure.questions.map((q, i) => (
                    <li key={i}>{q}</li>
                  ))}
                </ul>
              </>
            )}
            <p>Nothing was written. Answer these in your library, then tailor again.</p>
          </>
        )}
        {failure.kind === "too_long" && (
          <>
            {failure.dropped.length > 0 && (
              <>
                <p>Already dropped to make it fit:</p>
                <ul className="flex list-disc flex-col gap-1 pl-5 font-mono text-xs wrap-anywhere">
                  {failure.dropped.map((d) => (
                    <li key={d}>{d}</li>
                  ))}
                </ul>
              </>
            )}
            <p>Nothing was written. Make room: take a project off, or shorten the summary, then tailor again.</p>
          </>
        )}
        {failure.kind === "busy" && <p>{busyLine(failure.message)} Tailor this one once it finishes.</p>}
        {failure.kind === "error" && (
          <>
            {failure.message && <p className="font-mono text-xs wrap-anywhere">{failure.message}</p>}
            <p className="text-muted-foreground">
              {fromBatch ? "Details in data/logs/tailor-queue.log (daily.log for the morning catch-up, last-tailor-batch.log for one started from Settings)" : "Details in data/logs/last-tailor.log"}
            </p>
          </>
        )}
        {fromBatch && (
          <p className="text-muted-foreground">
            {fromBatch.retried
              ? "Tailoring your To apply list tried this one and moved on. The next morning catch-up tries it again, or tailor it here."
              : "Tailoring your To apply list tried this one and moved on. It isn't tried again on its own; tailor it here when you're ready."}
          </p>
        )}
        {failure.kind === "crashed" && (
          <p>It ended before finishing, so nothing was written. Try again. Details may be in data/logs/last-tailor.log.</p>
        )}
      </div>
    </div>
  )
}
