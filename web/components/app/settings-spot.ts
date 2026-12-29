"use client"

/**
 * About you's way back: a link to it (in the top bar, or beside an answer on a job page) remembers the page and
 * where on the screen you were, and its back link puts you there again. Kept in this tab, so a reload in
 * between doesn't lose it.
 */
import { useLayoutEffect } from "react"

import { markGoingBack } from "./nav-history"

const KEY = "job-tracker:about-you-spot"
/** A click counts for this long, so one you didn't follow through can't move a later page. */
const CLICK_MS = 5000
/** The way back waits longer: a slow page still lands on its spot, and only the page the spot is on can use it. */
const RETURN_MS = 30_000
const recent = (at: number, ms = CLICK_MS) => at > 0 && Date.now() - at < ms

/** The back link was just used: only then does the page go to the spot. */
let returning = 0
/** About you was just opened by a link: only then does it start at the top. */
let opening = 0

/** `hold`: the row the link was in (its data-hold), and how far down the screen it was. */
type Spot = { url: string; hold: string | null; top: number; y: number }

const newTab = (e: React.MouseEvent) => e.metaKey || e.ctrlKey || e.shiftKey || e.altKey
const here = () => window.location.pathname + window.location.search

/** A link to About you was clicked. */
export function openAboutYou(e: React.MouseEvent) {
  if (newTab(e)) return
  opening = Date.now()
  const row = (e.currentTarget as HTMLElement).closest<HTMLElement>("[data-hold]")
  const spot: Spot = { url: here(), hold: row?.dataset.hold ?? null, top: row?.getBoundingClientRect().top ?? 0, y: window.scrollY }
  try {
    window.sessionStorage.setItem(KEY, JSON.stringify(spot))
  } catch {}
}

/**
 * On About you, before it's painted: the top. Next keeps recent pages (cacheComponents) and can bring one
 * back at the scroll position of the page you left.
 */
export function useOpenAtTop() {
  useLayoutEffect(() => {
    const go = recent(opening)
    opening = 0
    if (go) window.scrollTo({ top: 0, behavior: "instant" })
  }, [])
}

/** About you's back link was clicked. */
export function goBack(e: React.MouseEvent) {
  if (newTab(e)) return
  returning = Date.now()
  markGoingBack()
}

/** Kept after use: the browser's Back can bring you to About you again, and its back link still works. */
function readSpot(): Spot | null {
  try {
    const s = JSON.parse(window.sessionStorage.getItem(KEY) ?? "null") as Spot | null
    return s && s.url === here() && Number.isFinite(s.top) && Number.isFinite(s.y) ? s : null
  } catch {
    return null
  }
}

/**
 * On every page (the top bar links to About you), before it's painted: back to the spot (the row you left from at the same
 * height, since what you set there can change what's above it), with focus on the link, or its row's heading.
 * `ready` false: what shows while the page's own data loads. It goes to the spot too, and leaves it for the full page.
 */
export function useReturnSpot(ready = true) {
  useLayoutEffect(() => {
    const go = recent(returning, RETURN_MS)
    if (ready) returning = 0
    if (!go) return
    const spot = readSpot()
    const row = spot?.hold ? document.querySelector<HTMLElement>(`[data-hold="${CSS.escape(spot.hold)}"]`) : null
    window.scrollTo({ top: row ? window.scrollY + row.getBoundingClientRect().top - spot!.top : (spot?.y ?? 0), behavior: "instant" })
    if (spot) ((row ?? document).querySelector<HTMLElement>("a[data-about-you]") ?? row?.querySelector<HTMLElement>("h3"))?.focus({ preventScroll: true })
  }, [ready])
}
