"use client"

/**
 * The one way the app reloads page data where you are (DESIGN.md, Scroll and focus): after a run,
 * an email check or tailoring ends, and after an email action. A bare `router.refresh()` is refused
 * by the lint rule in eslint.config.mjs, so every reload goes through here.
 *
 * - The reload runs in a transition, so the page on screen stays until the new data is ready.
 * - From the call until a moment after the new data has rendered, the page is held where you are
 *   (keep-scroll.ts): a frame where it collapses and comes back can't move you. Scrolling, touching,
 *   clicking or typing yourself ends the hold at once.
 * - One hold at a time for the whole app: a second reload restarts it from where you are then.
 * - A real navigation ends the hold (a link, Back or Forward), so it never pulls the new page back.
 */
import { usePathname, useRouter } from "next/navigation"
import { useCallback, useEffect, useRef, useTransition } from "react"

import { holdScroll, type ScrollHold } from "./keep-scroll"

let current: ScrollHold | null = null

/** Back or Forward: another page (or another place on this one) is coming; let it scroll. */
if (typeof window !== "undefined") window.addEventListener("popstate", () => current?.stop())

export function useRefreshInPlace(): { refresh: () => void; refreshing: boolean } {
  const router = useRouter()
  const pathname = usePathname()
  const [refreshing, startTransition] = useTransition()
  /** The hold this hook started, until its data is on screen. */
  const mine = useRef<ScrollHold | null>(null)

  const refresh = useCallback(() => {
    current?.stop()
    current = mine.current = holdScroll()
    startTransition(() => router.refresh())
  }, [router])

  // The transition is over: the new data has rendered. Hold a moment longer, then let go.
  useEffect(() => {
    if (refreshing || !mine.current) return
    mine.current.settle()
    mine.current = null
  }, [refreshing])

  // A navigation to another page: the hold was for the page we left.
  const shown = useRef(pathname)
  useEffect(() => {
    if (shown.current === pathname) return
    shown.current = pathname
    current?.stop()
  }, [pathname])

  useEffect(
    () => () => {
      mine.current?.stop()
    },
    [],
  )

  return { refresh, refreshing }
}
