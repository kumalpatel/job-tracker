"use client"

/**
 * The confirmation for every lifecycle action: what happened, where the job went, and Undo.
 *
 * - Announced politely (role="status"); the live region is always in the DOM.
 * - Undo is a real button, and ⌘Z / Ctrl+Z also undoes while an undoable toast is showing.
 * - Dismisses itself after 6s; the timer pauses while hovered or while focus is inside. A failure's also
 *   pauses while you're in another tab (you opened the posting), so it's still there when you come back.
 * - Escape dismisses when focus is inside.
 * - After Undo, focus moves to the job's title, back in its list (the Undo button itself goes away).
 * - Closed from inside (Dismiss, Escape), focus goes back to where it was before you moved into the
 *   toast, without scrolling, instead of falling to the top of the page (DESIGN.md, Scroll and focus).
 */
import { AlertTriangle, Check, Info, Undo2, X } from "lucide-react"
import Link from "next/link"
import { useEffect, useRef, useState } from "react"

import { Button, buttonVariants } from "@/components/ui/button"
import { cn } from "@/lib/utils"

import { isTypingTarget } from "./keys"
import { useLifecycle, type Action } from "./lifecycle-provider"
import { focusRestoredJob } from "./page-parts"
import { press } from "./styles"

const DURATION_MS = 6000

export function ActionToast({
  className,
  link,
}: {
  /** Position overrides, e.g. to clear the phone tab bar. */
  className?: string
  /** Optional link to where the job went ("Open To apply"). */
  link?: (a: Action) => { label: string; href: string } | null
}) {
  const { toast, dismissToast, undo } = useLifecycle()
  const region = useRef<HTMLDivElement>(null)
  /** Where focus was before it moved into the toast. */
  const cameFrom = useRef<HTMLElement | null>(null)
  // The toast went (or a new one replaced it) and took focus with it: put focus back where it was.
  const shownId = toast?.id ?? null
  useEffect(() => {
    const back = cameFrom.current
    if (!back) return
    requestAnimationFrame(() => {
      const active = document.activeElement
      if ((!active || active === document.body) && back.isConnected) back.focus({ preventScroll: true })
    })
    cameFrom.current = null
  }, [shownId])
  // fromToast: the Undo button was used (a click doesn't focus a button in Safari, so it's passed in).
  const onUndo = (id: number, fromToast: boolean) => {
    // Undo says where focus goes itself (the job's title, or the email): don't send it back too.
    cameFrom.current = null
    if (toast?.onUndo) {
      // A notice with its own Undo (the email watcher): it puts the email back and says so itself.
      toast.onUndo()
      return
    }
    const done = undo(id)
    if (done) focusRestoredJob(done.jobId, fromToast || region.current?.contains(document.activeElement) ? region.current : null)
  }
  return (
    <div
      ref={region}
      onFocus={(e) => {
        const from = e.relatedTarget
        if (from instanceof HTMLElement && !region.current?.contains(from)) cameFrom.current = from
      }}
      role="status"
      aria-live="polite"
      aria-atomic="true"
      className={cn("pointer-events-none fixed inset-x-0 bottom-6 z-50 flex justify-center px-4", className)}
    >
      {toast && <TimedToast key={toast.id} action={toast} onDismiss={dismissToast} onUndo={(fromToast) => onUndo(toast.id, fromToast)} link={link?.(toast) ?? null} />}
    </div>
  )
}

function TimedToast({ action, onDismiss, onUndo, link }: { action: Action; onDismiss: () => void; onUndo: (fromToast: boolean) => void; link: { label: string; href: string } | null }) {
  const [paused, setPaused] = useState({ hover: false, focus: false })
  const remaining = useRef(DURATION_MS)
  const [away, setAway] = useState(() => document.visibilityState === "hidden")
  useEffect(() => {
    const onChange = () => setAway(document.visibilityState === "hidden")
    document.addEventListener("visibilitychange", onChange)
    return () => document.removeEventListener("visibilitychange", onChange)
  }, [])
  const isPaused = paused.hover || paused.focus || (away && action.kind === "failed")

  useEffect(() => {
    if (isPaused) return
    const started = Date.now()
    const t = setTimeout(onDismiss, remaining.current)
    return () => {
      clearTimeout(t)
      remaining.current = Math.max(1500, remaining.current - (Date.now() - started))
    }
  }, [isPaused, onDismiss])

  useEffect(() => {
    if (!action.undoable) return
    const onKey = (e: KeyboardEvent) => {
      if (isTypingTarget(e.target)) return
      if ((e.metaKey || e.ctrlKey) && !e.shiftKey && e.key.toLowerCase() === "z") {
        e.preventDefault()
        onUndo(false)
      }
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [action.undoable, onUndo])

  return (
    <ToastCard
      action={action}
      link={link}
      onDismiss={onDismiss}
      onUndo={() => onUndo(true)}
      onMouseEnter={() => setPaused((p) => ({ ...p, hover: true }))}
      onMouseLeave={() => setPaused((p) => ({ ...p, hover: false }))}
      onFocus={() => setPaused((p) => ({ ...p, focus: true }))}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setPaused((p) => ({ ...p, focus: false }))
      }}
    />
  )
}

/** The card itself, without timers (also shown on /styleguide). */
export function ToastCard({
  action,
  link,
  onDismiss,
  onUndo,
  className,
  ...events
}: {
  action: Pick<Action, "kind" | "headline" | "where" | "detail" | "undoable">
  link?: { label: string; href: string } | null
  onDismiss?: () => void
  onUndo?: () => void
  className?: string
} & Pick<React.HTMLAttributes<HTMLDivElement>, "onMouseEnter" | "onMouseLeave" | "onFocus" | "onBlur">) {
  const failed = action.kind === "failed"
  const ok = !failed && action.kind !== "blocked" && action.kind !== "notYet" && action.kind !== "opened"
  const Icon = failed ? AlertTriangle : ok ? Check : Info
  return (
    <div
      className={cn(
        "pointer-events-auto flex w-full max-w-lg animate-in flex-wrap items-center gap-x-3 gap-y-2 rounded-2xl border bg-raised p-3 pl-4 text-raised-foreground shadow-lg fade-in slide-in-from-bottom-2 motion-reduce:animate-none",
        className,
      )}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation()
          onDismiss?.()
        }
      }}
      {...events}
    >
      <span className={cn("grid size-6 shrink-0 place-items-center rounded-full", failed ? "bg-warning/15 text-warning" : ok ? "bg-success/15 text-success" : "bg-muted text-muted-foreground")} aria-hidden>
        <Icon className="size-3.5" strokeWidth={2.5} />
      </span>
      <div className="min-w-0 flex-1 basis-48">
        <p className="text-sm break-words">
          <span className="font-bold">{action.headline}</span>
          <span className="text-muted-foreground"> · {action.where}</span>
        </p>
        {/* A failure's detail can say why, so it wraps; elsewhere it's a job title or a time, kept to one line. */}
        <p className={cn("text-xs text-muted-foreground", failed ? "break-words" : "truncate")}>{action.detail}</p>
      </div>
      <div className="ml-auto flex shrink-0 items-center gap-1">
        {link && (
          <Link href={link.href} className={cn(buttonVariants({ variant: "ghost", size: "sm" }), press)} onClick={onDismiss}>
            {link.label}
          </Link>
        )}
        {action.undoable && (
          <Button variant="outline" size="sm" onClick={onUndo} aria-keyshortcuts="Control+Z Meta+Z" className={press}>
            <Undo2 aria-hidden />
            Undo
          </Button>
        )}
        <Button variant="ghost" size="icon-sm" onClick={onDismiss} aria-label="Dismiss" className={press}>
          <X aria-hidden />
        </Button>
      </div>
    </div>
  )
}
