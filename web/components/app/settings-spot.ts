"use client"

/**
 * About you is opened from a row in Settings, and its "Back to Settings" link brings that row back to where
 * it was on screen (kept in this tab, so a reload in between doesn't lose it).
 */
import { useLayoutEffect } from "react"

import { markGoingBack } from "./nav-history"

const KEY = "job-tracker:settings-spot"
const ROW = "about-you"
/** A click counts for this long, so one you didn't follow through can't move a later page. */
const CLICK_MS = 5000
const recent = (at: number) => at > 0 && Date.now() - at < CLICK_MS

/** "Back to Settings" was just used: only then does Settings go to the row. */
let returning = 0
/** About you was just opened by a link: only then does it start at the top. */
let opening = 0

const newTab = (e: React.MouseEvent) => e.metaKey || e.ctrlKey || e.shiftKey || e.altKey

function forgetSpot() {
  try {
    window.sessionStorage.removeItem(KEY)
  } catch {}
}

/** A link to About you was clicked. */
export function openAboutYou(e: React.MouseEvent) {
  if (newTab(e)) return
  opening = Date.now()
  forgetSpot()
}

/**
 * On About you, before it's painted: the top. Next keeps recent pages (cacheComponents) and can bring one
 * back at the scroll position of the page you left.
 */
export function useOpenAtTop() {
  useLayoutEffect(() => {
    const go = recent(opening)
    opening = 0
    if (!go) return
    window.scrollTo({ top: 0, behavior: "instant" })
  }, [])
}

/** Edit was clicked: remembers how far down the screen the row is. */
export function leaveSettings(e: React.MouseEvent) {
  if (newTab(e)) return
  openAboutYou(e)
  const row = document.getElementById(ROW)
  try {
    if (row) window.sessionStorage.setItem(KEY, String(Math.round(row.getBoundingClientRect().top)))
  } catch {}
}

export function backToSettings(e: React.MouseEvent) {
  if (newTab(e)) return
  returning = Date.now()
  markGoingBack()
}

/** In Settings, before it's painted: back to the spot (or, opened some other way, with the row mid-screen), with focus on the row's button. */
export function useSettingsSpot() {
  useLayoutEffect(() => {
    const go = recent(returning)
    returning = 0
    if (!go) return
    const row = document.getElementById(ROW)
    if (!row) return
    let was: string | null = null
    try {
      was = window.sessionStorage.getItem(KEY)
    } catch {}
    forgetSpot()
    const at = row.getBoundingClientRect()
    const want = was !== null && /^-?\d+$/.test(was) ? Math.min(Number(was), window.innerHeight - at.height) : (window.innerHeight - at.height) / 2
    window.scrollTo({ top: window.scrollY + at.top - want, behavior: "instant" })
    row.querySelector("a")?.focus({ preventScroll: true })
  }, [])
}
