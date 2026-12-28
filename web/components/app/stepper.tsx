"use client"

/**
 * Work through a list without going Back. The job page remembers the list it was opened from
 * (?from=new, plus &family=data or &stage=interviewing when you were viewing a filter), in the order it had when you
 * arrived, so after Save, Skip or Mark as applied "next" is still the job that came after this one.
 * ← / → or K / J step. On a new job, S and X are Save & next and Skip & next; stepping through
 * To apply, A is Mark as applied & next.
 */
import { ArrowLeft, ArrowRight, CheckCheck, ChevronLeft, ChevronRight } from "lucide-react"
import Link from "next/link"
import { useRouter } from "next/navigation"
import { useCallback, useEffect, useMemo } from "react"

import { Button, buttonVariants } from "@/components/ui/button"
import { Kbd } from "@/components/ui/kbd"
import { filterFor, listFor, type From, type ListFilter } from "@/lib/lifecycle"
import { fromLink, jobHref, ROUTES } from "@/lib/routes"
import type { Job } from "@/lib/types"
import { cn } from "@/lib/utils"

import { shortcutBlocked } from "./keys"
import { markGoingBack } from "./nav-history"
import { useLifecycle } from "./lifecycle-provider"
import { useStepMemory, type StepSnapshot } from "./step-memory"
import { focusRing, press, shell } from "./styles"

export type Stepper = {
  from: From
  filter: ListFilter | null
  index: number
  total: number
  prevId: string | null
  nextId: string | null
  goPrev: () => void
  goNext: () => void
  /** Re-read the list and start at its first job (from the "That's all" screen). */
  restart: () => void
  ids: string[]
}

export function useStepper(from: From | null, filterRaw: ListFilter | null, id: string | null, done: boolean): Stepper | null {
  const { lists } = useLifecycle()
  const { visit, snap: stored, setSnap } = useStepMemory()
  const router = useRouter()
  const filter = from ? filterFor(from, filterRaw) : null
  const key = `${from}:${filter ?? ""}`
  const fresh = useCallback(() => (from ? listFor(from, lists, filter).map((j) => j.id) : []), [from, lists, filter])

  // Keep the stored order while you step. Re-read the list when you arrive from a list page, switch
  // to another list, or land on a job the snapshot doesn't know.
  const valid = !!stored && stored.key === key && stored.visit === visit && (done || !id || stored.ids.includes(id) || stored.forId === id)
  const snap: StepSnapshot = useMemo(
    () => (valid && stored ? stored : { key, ids: fresh(), forId: id, visit }),
    [valid, stored, key, fresh, id, visit],
  )
  useEffect(() => {
    if (!valid) setSnap(snap)
  }, [valid, snap, setSnap])

  const index = id ? snap.ids.indexOf(id) : -1
  const lastId = snap.ids[snap.ids.length - 1] ?? null
  const prevId = done ? lastId : index > 0 ? snap.ids[index - 1] : null
  const nextId = !done && index >= 0 && index < snap.ids.length - 1 ? snap.ids[index + 1] : null

  const goPrev = useCallback(() => {
    if (from && prevId) router.push(jobHref(prevId, from, filter), { scroll: true })
  }, [from, filter, prevId, router])
  const goNext = useCallback(() => {
    if (!from || !id) return
    router.push(nextId ? jobHref(nextId, from, filter) : jobHref(id, from, filter, { done: true }), { scroll: true })
  }, [from, filter, id, nextId, router])

  const restart = useCallback(() => {
    if (!from) return
    const ids = fresh()
    if (!ids.length) return
    setSnap({ key, ids, forId: ids[0], visit })
    router.push(jobHref(ids[0], from, filter), { scroll: true })
  }, [from, filter, key, fresh, router, visit, setSnap])

  useEffect(() => {
    if (!from) return
    const onKey = (e: KeyboardEvent) => {
      if (shortcutBlocked(e)) return
      const k = e.key.toLowerCase()
      if (k === "arrowleft" || k === "k") {
        e.preventDefault()
        goPrev()
      } else if ((k === "arrowright" || k === "j") && !done) {
        e.preventDefault()
        goNext()
      }
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [from, goPrev, goNext, done])

  if (!from || (index < 0 && !done)) return null
  return { from, filter, index, total: snap.ids.length, prevId, nextId, goPrev, goNext, restart, ids: snap.ids }
}

/** Single-key shortcuts for the "& next" buttons. Only bound while those buttons are shown. */
export function useKeys(enabled: boolean, keys: Record<string, (() => void) | null | undefined>) {
  useEffect(() => {
    if (!enabled) return
    const onKey = (e: KeyboardEvent) => {
      if (shortcutBlocked(e)) return
      const run = keys[e.key.toLowerCase()]
      if (!run) return
      e.preventDefault()
      run()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [enabled, keys])
}

/** Back link on the left; Previous, "3 of 53 in New matches" and Next on the right. */
export function StepBar({
  stepper,
  backFallback,
  nowIn,
}: {
  stepper: Stepper | null
  backFallback: { label: string; href: string }
  /** Where the job lives now, when it's left the list you're stepping through. */
  nowIn?: { label: string; href: string } | null
}) {
  const list = stepper ? fromLink(stepper.from, stepper.filter) : null
  const back = list ?? backFallback
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
      <Link href={back.href} onClick={markGoingBack} className={cn("inline-flex items-center gap-1.5 rounded-md text-sm font-semibold text-muted-foreground hover:text-foreground", focusRing)}>
        <ArrowLeft className="size-4 shrink-0" aria-hidden />
        Back to {back.label}
      </Link>
      {stepper && list && stepper.index >= 0 && (
        <nav aria-label={`Jobs in ${list.label}`} className="flex w-full items-center justify-between gap-2 sm:w-auto">
          <Button variant="outline" onClick={stepper.goPrev} disabled={!stepper.prevId} className={press} aria-keyshortcuts="ArrowLeft K">
            <ChevronLeft aria-hidden />
            Previous
            <Kbd className="hidden md:inline-flex">←</Kbd>
          </Button>
          <span className="px-1 text-center text-sm text-muted-foreground tabular-nums" aria-live="polite">
            <span className="font-bold text-foreground">{stepper.index + 1}</span> of {stepper.total}
            <span className="block text-xs lg:inline lg:text-sm"> in {list.label}</span>
            {nowIn && (
              <span className="block text-xs sm:inline sm:text-sm">
                {" "}
                · now in{" "}
                <Link href={nowIn.href} className={cn("rounded font-semibold text-brand hover:underline", focusRing)}>
                  {nowIn.label}
                </Link>
              </span>
            )}
          </span>
          <Button variant="outline" onClick={stepper.goNext} className={press} aria-keyshortcuts="ArrowRight J">
            {stepper.nextId ? "Next" : "Finish"}
            <Kbd className="hidden md:inline-flex">→</Kbd>
            <ChevronRight aria-hidden />
          </Button>
        </nav>
      )}
    </div>
  )
}

const DECIDING: From[] = ["new", "older", "below", "moving", "moving-older", "moving-below"]

/** "That's all 53": the calm end of a pass through a list. */
export function DoneState({ stepper }: { stepper: Stepper | null }) {
  const L = useLifecycle()
  if (!stepper) {
    return (
      <main className={cn(shell, "flex-1 pt-10 pb-16")}>
        <Link href={ROUTES.home} className={cn(buttonVariants({ variant: "outline" }), press)}>
          Back to Home
        </Link>
      </main>
    )
  }
  const where = fromLink(stepper.from, stepper.filter)
  const jobs = stepper.ids.map((id) => L.get(id)).filter((j): j is Job => !!j)
  const count = (s: Job["status"]) => jobs.filter((j) => j.status === s).length
  const left = listFor(stepper.from, L.lists, stepper.filter)
  const deciding = DECIDING.includes(stepper.from)
  const applying = stepper.from === "to-apply"
  const applied = jobs.filter((j) => j.status === "applied").length
  // Nothing done yet in this pass (e.g. the end page was opened directly): no tally to report.
  const acted = deciding ? count("saved") + count("skipped") > 0 : applying ? applied > 0 : true
  const tally = !acted
    ? ""
    : deciding
      ? ` ${count("saved")} saved to To apply, ${count("skipped")} skipped, ${left.length} still undecided.`
      : applying
        ? ` ${applied} marked as applied, ${left.length} still to apply.`
        : ""
  return (
    <main className={cn(shell, "flex flex-1 flex-col items-center justify-center gap-5 py-16 text-center")}>
      <span className="grid size-14 place-items-center rounded-3xl bg-success/15 text-success">
        <CheckCheck className="size-7" aria-hidden />
      </span>
      <div>
        <h1 className="text-4xl font-black tracking-tighter md:text-5xl dark:text-brand">That&apos;s all {stepper.total}</h1>
        <p className="mt-2 max-w-md text-muted-foreground">
          {acted ? `You've been through every job in ${where.label}.` : `You're at the end of ${where.label}.`}
          {tally}
        </p>
      </div>
      <div className="flex flex-wrap justify-center gap-2">
        <Link href={where.href} className={cn(buttonVariants({ variant: "outline", size: "lg" }), "h-auto min-h-9 max-w-full py-1.5 whitespace-normal", press)}>
          <ArrowLeft aria-hidden />
          Back to {where.label}
        </Link>
        {left.length > 0 && (
          <Button size="lg" variant="outline" onClick={stepper.restart} className={press}>
            {acted && (deciding || applying) ? `Go through the ${left.length} left` : "Start from the top"}
            <ArrowRight aria-hidden />
          </Button>
        )}
        {deciding && count("saved") > 0 && (
          <Link href={ROUTES.toApply} className={cn(buttonVariants({ variant: "brand", size: "lg" }), press)}>
            Go to To apply
          </Link>
        )}
        {applying && applied > 0 && (
          <Link href={ROUTES.applications} className={cn(buttonVariants({ variant: "brand", size: "lg" }), press)}>
            Go to Applications
          </Link>
        )}
      </div>
    </main>
  )
}
