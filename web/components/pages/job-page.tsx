"use client"

/**
 * A job's full page: step bar, title, status, progress, an action card for the current status,
 * Why it matched, Check this first, Tailored resume, Application questions, Reach out (To apply and further), Emails, About the job.
 */
import { AlertTriangle, ArrowRight, Bookmark, CalendarClock, Check, ChevronDown, GraduationCap, History, Undo2, X } from "lucide-react"
import Link from "next/link"
import { usePathname, useSearchParams } from "next/navigation"
import { useCallback, useEffect, useMemo, useRef } from "react"

import { ApplicationQuestions } from "@/components/app/application-questions"
import { OpenedReminder } from "@/components/app/check-in"
import { ClosedPostingChip, MarkAppliedButton, MoveChip, PostingButton, RepostChip, wouldHide } from "@/components/app/job-parts"
import { useLifecycle } from "@/components/app/lifecycle-provider"
import { usePreviousPage } from "@/components/app/nav-history"
import { useReturnSpot } from "@/components/app/settings-spot"
import { NotFoundView } from "@/components/app/not-found-view"
import { DoneState, StepBar, useKeys, useStepper, type Stepper } from "@/components/app/stepper"
import { LifecycleSteps, Score, StatusChip, TierChip } from "@/components/app/status"
import { AppliedFromEmail, EmailSuggestion, JobEmails } from "@/components/app/email-parts"
import { NeedsAnswersChip, TailoredSection } from "@/components/app/tailored-section"
import { MarkInterviewed, ReachOut } from "@/components/app/outreach-parts"
import { HereLine } from "@/components/app/overview-parts"
import { chip, focusRing, kicker, press, shell, typeScale } from "@/components/app/styles"
import { Button, buttonVariants } from "@/components/ui/button"
import { DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuLabel, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { Kbd } from "@/components/ui/kbd"
import type { Application } from "@/lib/answers-shared"
import { formatDate, salaryText } from "@/lib/format"
import { ADDED_PLACE, dateOf, isApplication, isFrom, isLockedRepost, MOVING_PLACE, placeOf, reopenTo, STATUS_LABEL, STATUS_MEANING, statusesOf } from "@/lib/lifecycle"
import { backTo, fromLink, HOME_BACK, homeOf, jobHref, readListFilter } from "@/lib/routes"
import type { EmailItem } from "@/lib/email-shared"
import { canMarkInterviewed, reachesOut, type Outreach } from "@/lib/outreach-shared"
import type { Person } from "@/lib/overview-shared"
import type { Tailored } from "@/lib/tailor-shared"
import type { Job, Status } from "@/lib/types"
import { cn } from "@/lib/utils"

/**
 * `about` is the posting's description and `tailored` its tailored resume, both loaded by the route
 * for this one job (lists don't carry them).
 */
export function JobPage({ id, about, tailored, emails = [], outreach, application, people = [] }: { id: string; about?: string; tailored?: Tailored; emails?: EmailItem[]; outreach?: Outreach; application?: Application; /** Who you've contacted at this company, or one with nearly its name. */ people?: Person[] }) {
  const params = useSearchParams()
  const L = useLifecycle()
  const job = L.get(id)
  const fromRaw = params.get("from")
  const from = isFrom(fromRaw) ? fromRaw : null
  const filter = readListFilter(from, params)
  const done = params.get("done") === "1"
  const stepper = useStepper(from, filter, job?.id ?? null, done)
  // No list to go back to: Home when it was opened from Home; otherwise the page you came from in
  // this tab (a typed URL or an old link has none: Home). Only the URL decides, so Tailor again,
  // toasts and refreshes never change it.
  const pathname = usePathname()
  const search = params.toString()
  const previous = usePreviousPage(search ? `${pathname}?${search}` : pathname)
  useReturnSpot()
  const back = fromRaw === "home" ? HOME_BACK : backTo(previous, (other) => (other === id ? null : L.get(other)?.title))

  if (done) return <DoneState stepper={stepper} />

  // The route already 404s for unknown ids; this covers a job the store doesn't have.
  if (!job) return <NotFoundView what="job" />

  const home = homeOf(job.status, !!job.moveFor, !!job.added)
  const movedAway = !!from && !statusesOf(from, filter).includes(job.status)
  // Moved to another stage while stepping through one: name the stage it's in now.
  const nowIn = !movedAway ? null : from === "applications" && isApplication(job.status) ? fromLink("applications", job.status) : home

  return (
    <main className={cn(shell, "flex-1 pt-6 pb-16 md:pt-8")}>
      <StepBar stepper={stepper} backFallback={back} nowIn={nowIn} />

      <div className="mt-4 grid grid-cols-1 items-start gap-6 md:gap-8 lg:grid-cols-12">
        <header className="flex flex-col gap-3 lg:col-span-8 lg:row-start-1">
          <div className="flex flex-wrap items-center gap-2">
            <StatusChip job={job} />
            {!job.unscored && <TierChip score={job.score} />}
            <ClosedPostingChip job={job} />
            {job.status === "new" && <RepostChip job={job} />}
            <MoveChip job={job} />
            <DegreeChip job={job} />
            <NeedsAnswersChip tailored={tailored} />
          </div>
          <JobTitle id={job.id} title={job.title} />
          <p className="text-lg text-muted-foreground">
            <span className="font-semibold text-foreground">{job.company}</span> · {job.location} · {salaryText(job.salary)}
          </p>
          <p className="text-sm text-muted-foreground">
            {job.status === "new" || job.added ? L.ageNote(job) : `Found ${L.relativeDay(job.foundOn)}`} · via {job.source}
          </p>
          {job.added && (job.status === "new" || job.status === "saved") && (job.added.hidden || !job.added.checkable) && (
            <p className="text-sm text-muted-foreground">
              {job.added.hidden && `${wouldHide(job.added.hidden)} It stays because you added it. `}
              {!job.added.checkable && `The tracker can't check if this posting is still open. ${job.status === "new" ? "Skip it" : "Choose Not interested"} when it's gone.`}
            </p>
          )}
          <HereLine job={job} people={people} />
          <OpenedReminder job={job} />
        </header>

        <aside className="flex flex-col gap-6 lg:sticky lg:top-20 lg:col-span-4 lg:col-start-9 lg:row-span-2 lg:row-start-1">
          <EmailSuggestion job={job} emails={emails} />
          <ActionPanel job={job} stepper={stepper} emails={emails} outreach={outreach} />
        </aside>

        <div className="flex flex-col gap-6 md:gap-8 lg:col-span-8 lg:row-start-2">
          <section aria-labelledby="progress" className="rounded-3xl border bg-card p-5 md:p-6">
            <h2 id="progress" className={kicker}>
              Progress
            </h2>
            <LifecycleSteps job={job} className="mt-3" />
          </section>

          <section aria-labelledby="why">
            <h2 id="why" className="text-2xl font-black tracking-tight">
              Why it matched
            </h2>
            {job.unscored && <p className="mt-2 text-sm text-muted-foreground">Not scored yet. It usually takes about 10 seconds; if not, the next morning check does it.</p>}
            <ol className="mt-3 grid gap-4 md:grid-cols-3">
              {job.reasons.map((r, i) => (
                <li key={r} className="flex flex-col gap-1 border-t-2 border-brand pt-3">
                  <span className="text-xl font-black text-brand">{i + 1}</span>
                  <span className="text-sm leading-snug">{r}</span>
                </li>
              ))}
            </ol>
            {job.moveFor && (
              <p className="mt-3 text-sm text-muted-foreground">No local or remote boost: it&apos;s outside your places and not remote.</p>
            )}
          </section>

          {job.flags.length > 0 && (
            <section id="check" aria-labelledby="check-title" className="flex scroll-mt-20 items-start gap-3 rounded-3xl bg-warning/10 p-5">
              <AlertTriangle className="mt-0.5 size-5 shrink-0 text-warning" aria-hidden />
              <div>
                <h2 id="check-title" className="font-bold text-warning">
                  Check this first
                </h2>
                <ul className="mt-1 flex flex-col gap-1 text-sm">
                  {job.flags.map((f) => (
                    <li key={f}>
                      {f}
                      {f === job.degree?.label && <span className="block text-muted-foreground wrap-anywhere">The posting says: &ldquo;{job.degree.sentence}&rdquo;</span>}
                    </li>
                  ))}
                </ul>
              </div>
            </section>
          )}

          <TailoredSection job={job} tailored={tailored} />

          {application && <ApplicationQuestions job={job} application={application} tailored={!!tailored?.latest?.present} />}

          {outreach && (reachesOut(job.status) || outreach.contacts.length > 0) && (
            <ReachOut job={job} outreach={outreach} resumePdf={tailored?.latest?.present ? `/api/tailor/pdf/${tailored.latest.id}` : null} />
          )}

          <JobEmails job={job} emails={emails} />

          <section aria-labelledby="about" className="rounded-3xl border bg-card p-5 md:p-6">
            <h2 id="about" className="text-2xl font-black tracking-tight">
              About the job
            </h2>
            <Paragraphs text={about ?? job.about} />
            {(job.does.length > 0 || job.wants.length > 0) && (
              <div className="mt-5 grid gap-6 md:grid-cols-2">
                {job.does.length > 0 && (
                  <div>
                    <h3 className={kicker}>What you&apos;d do</h3>
                    <ul className="mt-2 flex list-disc flex-col gap-1.5 pl-5 text-sm">
                      {job.does.map((d) => (
                        <li key={d}>{d}</li>
                      ))}
                    </ul>
                  </div>
                )}
                {job.wants.length > 0 && (
                  <div>
                    <h3 className={kicker}>What they want</h3>
                    <ul className="mt-2 flex list-disc flex-col gap-1.5 pl-5 text-sm">
                      {job.wants.map((d) => (
                        <li key={d}>{d}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}
          </section>
        </div>
      </div>
    </main>
  )
}

/** At the top of the page when the posting requires a degree above a bachelor's; it goes to the posting's own words. */
function DegreeChip({ job }: { job: Job }) {
  if (!job.degree) return null
  return (
    <a href="#check" className={cn(chip, "gap-1 bg-warning/10 text-warning transition-colors hover:bg-warning/12", focusRing)}>
      <GraduationCap className="size-3.5" aria-hidden />
      {job.degree.label}
    </a>
  )
}

/**
 * The description as plain paragraphs: blank lines split them and single line breaks are kept.
 * Text with no line breaks at all (every Indeed posting) is grouped into paragraphs of a few sentences.
 */
export function toParagraphs(text: string): string[] {
  const trimmed = text.trim()
  if (!trimmed) return []
  if (/\n/.test(trimmed))
    return trimmed
      .split(/\n\s*\n/)
      .map((p) => p.trim())
      .filter(Boolean)
  const sentences = toSentences(trimmed)
  const out: string[] = []
  for (let i = 0; i < sentences.length; i += SENTENCES_PER_PARAGRAPH) out.push(sentences.slice(i, i + SENTENCES_PER_PARAGRAPH).join(" ").trim())
  return out.filter(Boolean)
}

const SENTENCES_PER_PARAGRAPH = 3

/** Words whose full stop doesn't end a sentence ("e.g. React", "Acme Inc. is"), single initials ("J. Smith", "U.S.")
 * and list numbers ("What you'll do: 1. Design…", so each number stays with its item).
 * Not "etc.", which usually does end one ("Python, Java, etc. Benefits include…"). */
const ABBREVIATION = /(?:\b(?:e\.g|i\.e|vs|approx|incl|inc|ltd|co|corp|llc|jr|sr|dr|mr|mrs|ms|st|no|dept|est|min|max|yrs?)|\b[a-z](?:\.[a-z])*|(?:^|[\s:(])\d{1,2})\.$/i

/**
 * Run-on text split into sentences: at . ! or ? (and any closing quote or bracket) followed by a
 * space and a capital letter, a digit or an opening quote. So "Node.js", "$95,700.00" and "(e.g. React)"
 * stay whole.
 */
function toSentences(text: string): string[] {
  const parts = text.split(/(?<=[.!?]["')\]]*)\s+(?=["'(\[]?[A-Z0-9])/)
  const out: string[] = []
  // Only the piece just added is checked (not the whole merged sentence), so long text stays fast.
  parts.forEach((part, i) => {
    if (i > 0 && ABBREVIATION.test(parts[i - 1])) out[out.length - 1] += ` ${part}`
    else out.push(part)
  })
  return out
}

function Paragraphs({ text }: { text: string }) {
  const parts = toParagraphs(text)
  if (!parts.length) return <p className="mt-2 text-muted-foreground">No description is saved for this job. The posting itself may have one.</p>
  return (
    <div className="mt-2 flex flex-col gap-3 text-muted-foreground wrap-break-word">
      {parts.map((p, i) => (
        <p key={i} className="whitespace-pre-line">
          {p}
        </p>
      ))}
    </div>
  )
}

const NEXT_STAGE: Partial<Record<Status, Status>> = { applied: "interviewing", interviewing: "offer" }
const PREV_STAGE: Partial<Record<Status, Status>> = { applied: "saved", interviewing: "applied", offer: "interviewing" }

/** Score, what this status means, and the one main action for it. */
function ActionPanel({ job, stepper, emails = [], outreach }: { job: Job; stepper: Stepper | null; emails?: EmailItem[]; outreach?: Outreach }) {
  const { save, skip, moveTo, markApplied, today } = useLifecycle()
  const s = job.status
  const next = NEXT_STAGE[s]
  const prev = PREV_STAGE[s]
  const deciding = !!stepper && s === "new"
  const applying = !!stepper && stepper.from === "to-apply" && s === "saved"
  const locked = isLockedRepost(job)
  const goNext = stepper?.goNext
  const saveNext = useCallback(() => {
    if (save(job.id).kind !== "blocked") goNext?.()
  }, [save, job.id, goNext])
  const skipNext = useCallback(() => {
    if (skip(job.id).kind !== "blocked") goNext?.()
  }, [skip, job.id, goNext])
  const appliedNext = useCallback(() => {
    if (markApplied(job.id).kind !== "blocked") goNext?.()
  }, [markApplied, job.id, goNext])
  const keys = useMemo<Record<string, (() => void) | null | undefined>>(
    () => (applying ? { a: appliedNext } : { s: locked ? null : saveNext, x: skipNext }),
    [applying, appliedNext, locked, saveNext, skipNext],
  )
  useKeys(deciding || applying, keys)

  return (
    <div className="flex flex-col gap-5 rounded-3xl border bg-card p-5 md:p-6">
      <div className="flex items-end justify-between gap-4">
        <div>
          <p className={kicker}>Match score</p>
          <Score score={job.score} unscored={job.unscored} size="lg" />
        </div>
        {!job.unscored && <p className="text-right text-xs text-muted-foreground">out of 100, against your resume and filters</p>}
      </div>

      <div className="border-t pt-4">
        <p className={kicker}>Where it is</p>
        <p className="mt-1 font-bold">{s === "new" && job.added ? ADDED_PLACE : s === "new" && job.moveFor ? MOVING_PLACE : STATUS_LABEL[s]}</p>
        <p className="text-sm text-muted-foreground">
          {s === "closed" && job.closedReason
            ? `${job.closedReason} · closed ${formatDate(dateOf(job.history, "closed") ?? today)}`
            : s === "new" && job.moveFor
              ? `Needs a move. ${STATUS_MEANING.new}`
              : STATUS_MEANING[s]}
        </p>
        <AppliedFromEmail job={job} emails={emails} />
        {job.next && (
          <p className="mt-2 flex items-start gap-1.5 text-sm font-semibold">
            <CalendarClock className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
            {job.next}
          </p>
        )}
      </div>

      {locked && job.repostOf ? (
        <div className="flex flex-col gap-3">
          <p className="flex items-start gap-2 rounded-2xl bg-warning/10 p-3 text-sm">
            <History className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
            <span>
              <span className="font-bold text-warning">
                {job.repostOf.kind === "applied" ? `You already applied on ${formatDate(job.repostOf.on)}.` : `You already saved it on ${formatDate(job.repostOf.on)}.`}
              </span>{" "}
              {job.company} posted it again, so it can&apos;t be saved twice.
            </span>
          </p>
          <div className="flex flex-wrap gap-2">
            <Link
              href={job.repostOf.kind === "applied" ? jobHref(job.repostOf.jobId, "applications") : jobHref(job.repostOf.jobId, "to-apply")}
              className={cn(buttonVariants({ variant: "outline", size: "lg" }), press)}
            >
              {job.repostOf.kind === "applied" ? "See your application" : "See it in To apply"}
              <ArrowRight aria-hidden />
            </Link>
            <Button variant="ghost" size="lg" onClick={deciding ? skipNext : () => skip(job.id)} className={press} aria-keyshortcuts={deciding ? "X" : undefined}>
              <X aria-hidden />
              {deciding ? "Skip & next" : "Skip"}
              {deciding && <Kbd className="hidden md:inline-flex">X</Kbd>}
            </Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-col gap-2">
          {s === "new" && deciding && (
            <>
              <Button variant="brand" size="lg" onClick={saveNext} aria-keyshortcuts="S" className={cn("w-full", press)}>
                <Bookmark aria-hidden />
                Save &amp; next
                <Kbd className="ml-1 hidden bg-brand-foreground/20 text-brand-foreground md:inline-flex">S</Kbd>
              </Button>
              <Button variant="outline" size="lg" onClick={skipNext} aria-keyshortcuts="X" className={cn("w-full", press)}>
                <X aria-hidden />
                Skip &amp; next
                <Kbd className="ml-1 hidden md:inline-flex">X</Kbd>
              </Button>
              <PostingButton job={job} size="lg" className="w-full" />
              <p className="pt-1 text-xs text-muted-foreground">Save moves it to To apply, Skip hides it. Either way you go straight to the next job.</p>
            </>
          )}
          {s === "new" && !deciding && (
            <>
              <Button variant="brand" size="lg" onClick={() => save(job.id)} className={cn("w-full", press)}>
                <Bookmark aria-hidden />
                Save to To apply
              </Button>
              <div className="grid grid-cols-2 gap-2">
                <PostingButton job={job} size="lg" />
                <Button variant="outline" size="lg" onClick={() => skip(job.id)} className={press}>
                  <X aria-hidden />
                  Skip
                </Button>
              </div>
            </>
          )}
          {s === "saved" && (
            <>
              {applying ? (
                <Button variant="brand" size="lg" onClick={appliedNext} aria-keyshortcuts="A" className={cn("w-full", press)}>
                  <Check aria-hidden />
                  Mark as applied &amp; next
                  <Kbd className="ml-1 hidden bg-brand-foreground/20 text-brand-foreground md:inline-flex">A</Kbd>
                </Button>
              ) : (
                <MarkAppliedButton job={job} size="lg" className="w-full" />
              )}
              <PostingButton job={job} size="lg" label="Open posting to apply" className="w-full" />
              <p className="pt-1 text-xs text-muted-foreground">
                Applied on their site? Mark it, and it moves to Applications dated today.{applying ? " You go straight to the next job." : ""}
              </p>
              <div className="flex flex-wrap gap-1 pt-1">
                <Button variant="ghost" size="sm" onClick={() => moveTo(job.id, "new")} className={press}>
                  <Undo2 aria-hidden />
                  Move back to {placeOf("new", !!job.moveFor, !!job.added)}
                </Button>
                <Button variant="ghost" size="sm" onClick={() => skip(job.id)} className={press}>
                  <X aria-hidden />
                  Not interested
                </Button>
              </div>
            </>
          )}
          {isApplication(s) && (
            <>
              {next && (
                <Button variant="outline" size="lg" onClick={() => moveTo(job.id, next)} className={cn("w-full", press)}>
                  Move to {STATUS_LABEL[next]}
                  <ArrowRight aria-hidden />
                </Button>
              )}
              <div className="flex flex-wrap gap-2">
                <CloseMenu job={job} />
                {prev && (
                  <Button variant="ghost" size="lg" onClick={() => moveTo(job.id, prev)} className={press}>
                    <Undo2 aria-hidden />
                    Back to {STATUS_LABEL[prev]}
                  </Button>
                )}
              </div>
              {s === "applied" && <p className="pt-1 text-xs text-muted-foreground">Applied {formatDate(dateOf(job.history, "applied") ?? job.foundOn)}.</p>}
            </>
          )}
          {s === "closed" && (
            <Button variant="outline" size="lg" onClick={() => moveTo(job.id, reopenTo(job))} className={cn("w-full", press)}>
              <Undo2 aria-hidden />
              Reopen · back to {STATUS_LABEL[reopenTo(job)]}
            </Button>
          )}
          {s === "skipped" && (
            <Button variant="outline" size="lg" onClick={() => moveTo(job.id, "new")} className={cn("w-full", press)}>
              <Undo2 aria-hidden />
              Move back to {placeOf("new", !!job.moveFor, !!job.added)}
            </Button>
          )}
        </div>
      )}

      {outreach && canMarkInterviewed(s) && <MarkInterviewed job={job} interviews={outreach.interviews} />}
    </div>
  )
}

function CloseMenu({ job }: { job: Job }) {
  const { moveTo } = useLifecycle()
  const reasons = job.status === "offer" ? ["Accepted the offer", "Declined the offer", "Offer withdrawn"] : ["Rejected", "Withdrew", "Posting closed"]
  return (
    <DropdownMenu>
      <DropdownMenuTrigger render={<Button variant="outline" size="lg" className={press} />}>
        Close…
        <ChevronDown aria-hidden />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-auto min-w-56">
        <DropdownMenuGroup>
          <DropdownMenuLabel>Why is it closing?</DropdownMenuLabel>
          {reasons.map((r) => (
            <DropdownMenuItem key={r} onClick={() => moveTo(job.id, "closed", { reason: r })}>
              {r}
            </DropdownMenuItem>
          ))}
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

/** The job's title. After "& next" the clicked button is gone, so focus moves here instead of being lost. */
function JobTitle({ id, title }: { id: string; title: string }) {
  const ref = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    const active = document.activeElement
    if (!active || active === document.body) ref.current?.focus({ preventScroll: true })
  }, [id])
  return (
    <h1 ref={ref} tabIndex={-1} className={cn(typeScale.jobTitle, "outline-none")}>
      {title}
    </h1>
  )
}
