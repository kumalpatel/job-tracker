"use client"

/**
 * The pages you've been through in this tab, so a job page opened without ?from= (a search result,
 * a toast's link, a link from another job, a typed URL) can go back to where you were.
 *
 * A stack of in-app URLs (path and ?query, never the #hash), kept in sessionStorage so a reload
 * keeps it. Going back (the browser's Back, or a Back to link) to the page just below the top takes
 * the top off; anything else goes on top. Refreshes, toasts and Tailor again don't change the URL,
 * so they never move it.
 */
import { usePathname, useSearchParams } from "next/navigation"
import { Suspense, useEffect, useSyncExternalStore } from "react"

const KEY = "job-tracker:history"
const MAX = 50

let stack: string[] | null = null
/** The next visit is a step back: the browser's Back or Forward, or a "Back to" link was used. */
let goingBack = false
/** When the last page was noted. */
let noted = 0
const listeners = new Set<() => void>()

function load(): string[] {
  if (stack) return stack
  try {
    const raw: unknown = JSON.parse(window.sessionStorage.getItem(KEY) ?? "[]")
    stack = Array.isArray(raw) ? raw.filter((u): u is string => typeof u === "string") : []
  } catch {
    stack = []
  }
  return stack
}

/** A "Back to" link was clicked: the visit it leads to is a step back, not a new page. */
export function markGoingBack() {
  goingBack = true
}

/** The browser's Back or Forward. It can say so just after the page it leads to was noted: that visit is then put right. */
export function noteBrowserBack(url: string) {
  const s = load()
  if (s[s.length - 1] !== url) return markGoingBack()
  if (Date.now() - noted < 1000 && s[s.length - 3] === url) keep(s.slice(0, -2))
}

function keep(next: string[]) {
  stack = next
  try {
    window.sessionStorage.setItem(KEY, JSON.stringify(stack))
  } catch {}
  listeners.forEach((l) => l())
}

/** Records arriving at `url`. */
export function noteVisit(url: string) {
  const s = load()
  const back = goingBack
  goingBack = false
  if (s[s.length - 1] === url) return
  noted = Date.now()
  keep(back && s[s.length - 2] === url ? s.slice(0, -1) : [...s, url].slice(-MAX))
}

/** For tests: forget every page. */
export function resetHistory() {
  stack = null
  goingBack = false
  try {
    window.sessionStorage.removeItem(KEY)
  } catch {}
  listeners.forEach((l) => l())
}

const subscribe = (l: () => void) => {
  listeners.add(l)
  return () => listeners.delete(l)
}

/**
 * The in-app page you came to `current` from, or null (this tab started here). Before `current` is
 * recorded (the first render on arrival), it's the top of the stack, or the one below it on a step back.
 */
export function usePreviousPage(current: string): string | null {
  return useSyncExternalStore(
    subscribe,
    () => {
      const s = load()
      const top = s.length - 1
      if (s[top] === current) return s[top - 1] ?? null
      if (goingBack && s[top - 1] === current) return s[top - 2] ?? null
      return s[top] ?? null
    },
    () => null,
  )
}

/** Notes every page you land on. Sits once in the shell. */
export function HistoryTracker() {
  return (
    // The URL is only known at request time, so its read sits in its own Suspense boundary.
    <Suspense>
      <Track />
    </Suspense>
  )
}

function Track() {
  const pathname = usePathname()
  const search = useSearchParams().toString()
  const url = search ? `${pathname}?${search}` : pathname
  useEffect(() => {
    const onPop = () => noteBrowserBack(window.location.pathname + window.location.search)
    window.addEventListener("popstate", onPop)
    return () => window.removeEventListener("popstate", onPop)
  }, [])
  useEffect(() => noteVisit(url), [url])
  return null
}
