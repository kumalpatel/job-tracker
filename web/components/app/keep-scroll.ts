/**
 * Holds the page where you are while the lists reload after a run. From the moment the reload
 * starts until a moment after the new data has rendered, a frame where the page has jumped without
 * you (content briefly collapsing, then coming back) is put back to where you were.
 *
 * The row you just used (marked `data-hold`: a question, a fact) stays put, if it's on screen. Otherwise
 * "where you were" is the jobs you were looking at: the first job row on screen stays at the same
 * height on screen, even when new matches land above it. If that job has left the list, it's the
 * same scroll position instead.
 *
 * It never fights you: it stops for good when you scroll, touch, click or press a key, and when the
 * page moves a little with no change in its height (dragging the scrollbar, which sends no events).
 *
 * Timed in drawn frames, not the clock: a hidden tab draws none, so a run that ends while you're on
 * another tab is still held when you come back.
 */

/** Frames to keep holding after the new data has rendered (about 1s; the lists settle in one or two). */
export const HOLD_AFTER_FRAMES = 60
/** Never hold longer than this many drawn frames (about 10s), even if the data never comes back. */
export const HOLD_MAX_FRAMES = 600

const INPUTS = ["wheel", "touchstart", "pointerdown", "keydown"] as const

export type ScrollHold = {
  /** The new data is in: keep holding a moment longer, then stop. */
  settle: () => void
  /** Stop now. */
  stop: () => void
}

type Anchor = { mark: "hold" | "job-link"; id: string; top: number }

/** The row in use (`data-hold`), else the first job row on screen (its title link, `data-job-link`), and how far down the screen it is. */
function anchorOf(win: Window): Anchor | null {
  const used = win.document.activeElement?.closest<HTMLElement>("main [data-hold]")
  const at = used?.getBoundingClientRect()
  if (used && at && at.height > 0 && at.bottom > 0 && at.top < win.innerHeight) return { mark: "hold", id: used.dataset.hold ?? "", top: at.top }
  for (const el of Array.from(win.document.querySelectorAll<HTMLElement>("main [data-job-link]"))) {
    const r = el.getBoundingClientRect()
    if (r.height > 0 && r.bottom > 0 && r.top < win.innerHeight) return { mark: "job-link", id: el.dataset.jobLink ?? "", top: r.top }
  }
  return null
}

/** Where the page should be now to keep the anchor job where it was on screen; null if it's gone. */
function anchorTarget(win: Window, a: Anchor): number | null {
  const el = Array.from(win.document.querySelectorAll<HTMLElement>(`main [data-${a.mark}="${CSS.escape(a.id)}"]`)).find((e) => e.getClientRects().length > 0)
  return el ? win.scrollY + el.getBoundingClientRect().top - a.top : null
}

export function holdScroll(win: Window = window): ScrollHold {
  const y = win.scrollY
  const anchor = y > 0 ? anchorOf(win) : null
  const heightNow = () => win.document.documentElement.scrollHeight
  let frame = 0
  let left = HOLD_MAX_FRAMES
  let stopped = false
  // Where the page was, and how tall, at the end of the last frame.
  let lastY = y
  let lastHeight = heightNow()

  const stop = () => {
    if (stopped) return
    stopped = true
    win.cancelAnimationFrame(frame)
    for (const e of INPUTS) win.removeEventListener(e, stop, true)
  }

  const tick = () => {
    if (stopped) return
    const height = heightNow()
    const moved = win.scrollY - lastY
    // A move smaller than a screen with the page the same height is you (the scrollbar), not a jump.
    if (moved !== 0 && height === lastHeight && Math.abs(moved) < win.innerHeight) return stop()
    // Back to the jobs you were looking at (or the same position), as close as the page's height allows.
    const want = (anchor && anchorTarget(win, anchor)) ?? y
    const target = Math.min(Math.max(0, want), Math.max(0, height - win.innerHeight))
    if (Math.abs(win.scrollY - target) > 1) win.scrollTo({ top: target, behavior: "instant" })
    lastY = win.scrollY
    lastHeight = height
    if (--left <= 0) return stop()
    frame = win.requestAnimationFrame(tick)
  }

  for (const e of INPUTS) win.addEventListener(e, stop, { capture: true, passive: true })
  // Was at the top: nothing to hold.
  if (y > 0) frame = win.requestAnimationFrame(tick)
  else stop()

  return {
    settle: () => {
      left = Math.min(left, HOLD_AFTER_FRAMES)
    },
    stop,
  }
}
