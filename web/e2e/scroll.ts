/**
 * The DESIGN.md rule under test: actions, toasts and background refreshes never move the scroll
 * position, and focus never falls back to the top of the page.
 *
 * "Never moves" is about what you see: the content on screen stays where it was. So the watch
 * follows an anchor (the control you used, or else the first heading, line or row at the top of
 * the screen, never one in a sticky or fixed bar, which can't move) and checks, every drawn frame,
 * that it stays at the same height on screen. The raw scroll offset may change without anything
 * moving: when a line above you changes height, Chrome's scroll anchoring moves the offset to keep
 * the content still. It also fails if the page ever ends up UP_PX or more above where it started,
 * which catches a jump to the top even when the anchor went away. Every test starts at least
 * MIN_START_PX down, so a jump to the top is always bigger than that.
 */
import { expect, type Locator, type Page } from "@playwright/test"

/** A row leaving above you moves the offset by its height (under 100px here); a jump is more. */
export const UP_PX = 150
/** Deeper than UP_PX, so a jump to the top always fails the check. */
export const MIN_START_PX = 200

type Sample = { start: number; frames: number; drift: number; lost: boolean; minY: number; bodyFocus: number; anchor: string }

/**
 * Scrolls so `target` is near the bottom of the screen, with the page scrolled down from the top
 * and room left below: at the very bottom, content that gets shorter has to pull the page up.
 */
export async function scrollTo(page: Page, target: Locator) {
  await target.scrollIntoViewIfNeeded()
  const box = await target.boundingBox()
  if (!box) throw new Error("the control isn't on screen")
  await page.evaluate((top) => window.scrollBy({ top: top - window.innerHeight * 0.9, behavior: "instant" }), box.y)
  await page.waitForTimeout(100)
  const { y, below } = await page.evaluate(() => ({ y: window.scrollY, below: document.documentElement.scrollHeight - window.innerHeight - window.scrollY }))
  expect(y, "the page must be scrolled down far enough for a jump to the top to show").toBeGreaterThanOrEqual(MIN_START_PX)
  expect(below, "room below, so the page isn't pinned to the bottom").toBeGreaterThan(40)
}

async function watch(page: Page) {
  await page.evaluate(() => {
    // The anchor: the control you used (marked by expectHeld), or the first heading, line or row on screen.
    const marked = document.querySelector<HTMLElement>("[data-e2e-anchor]")
    marked?.removeAttribute("data-e2e-anchor")
    // In a sticky or fixed bar (the top bar, the job page's side column): stays put whatever the page does.
    const pinned = (el: Element) => {
      for (let e: Element | null = el; e; e = e.parentElement) if (["sticky", "fixed"].includes(getComputedStyle(e).position)) return true
      return false
    }
    const anchor =
      (marked && !pinned(marked) ? marked : null) ??
      Array.from(document.querySelectorAll<HTMLElement>("main h1, main h2, main h3, main p, main li")).find((el) => {
        const r = el.getBoundingClientRect()
        return r.height > 0 && r.top >= 0 && r.top < window.innerHeight / 2 && !pinned(el)
      })
    const top0 = anchor?.getBoundingClientRect().top ?? 0
    const s = { start: window.scrollY, frames: 0, drift: 0, lost: false, minY: window.scrollY, bodyFocus: 0, anchor: anchor ? `${anchor.tagName} "${(anchor.textContent ?? "").slice(0, 40)}"` : "none", on: true }
    ;(window as unknown as { __watch: typeof s }).__watch = s
    const tick = () => {
      if (!s.on) return
      s.frames++
      if (anchor?.isConnected) s.drift = Math.max(s.drift, Math.abs(anchor.getBoundingClientRect().top - top0))
      else s.lost = true
      s.minY = Math.min(s.minY, window.scrollY)
      if (!document.activeElement || document.activeElement === document.body) s.bodyFocus++
      requestAnimationFrame(tick)
    }
    requestAnimationFrame(tick)
  })
  return () =>
    page.evaluate(() => {
      const s = (window as unknown as { __watch: Sample & { on: boolean } }).__watch
      s.on = false
      return s as Sample
    })
}

/** The toast, once it says `text`. */
export const toast = (page: Page, text: string | RegExp) => page.getByRole("status").filter({ hasText: text }).first()

/**
 * Focuses `control` (as a keyboard user would be on it), does `act`, waits for `done` (a toast,
 * usually), then 1.5s more for late refreshes, and checks every frame since: the content on screen
 * didn't move, the page never jumped up, and focus never fell to <body>.
 *
 * The anchor is the control, unless `anchor: "screen"` (its own section changes in place).
 * `focus: false` when the control goes away (a row that leaves its list): DESIGN.md says where
 * focus goes then, and that move must not scroll either, which the anchor still checks.
 */
export async function expectHeld(
  page: Page,
  opts: {
    control?: Locator
    /**
     * "screen" when the control's own section changes in place: follow what's at the top of the
     * screen instead. "none" when what's on screen is what leaves: the test checks the outcome itself.
     */
    anchor?: "control" | "screen" | "none"
    act: () => Promise<unknown>
    done: () => Promise<unknown>
    focus?: boolean
  },
) {
  if (opts.control) {
    await opts.control.focus()
    if (opts.focus !== false && (opts.anchor ?? "control") === "control") await opts.control.evaluate((el) => el.setAttribute("data-e2e-anchor", ""))
  }
  const stop = await watch(page)
  await opts.act()
  await opts.done()
  await page.waitForTimeout(1500)
  const r = await stop()
  expect(r.frames, "frames were sampled").toBeGreaterThan(10)
  expect(r.start - r.minY, `how far the page went up from ${r.start} at its highest, in px`).toBeLessThan(UP_PX)
  if (opts.anchor !== "none") {
    expect(r.lost, `the anchor (${r.anchor}) stayed on the page`).toBe(false)
    expect(r.drift, `how far the anchor (${r.anchor}) moved on screen, in px`).toBeLessThanOrEqual(2)
  }
  if (opts.focus !== false) expect(r.bodyFocus, "frames where focus had fallen to <body>").toBe(0)
}

/** A background refresh, the way the providers used to do it (a bare router.refresh). */
export const routerRefresh = (page: Page) => page.evaluate(() => (window as unknown as { next: { router: { refresh: () => void } } }).next.router.refresh())

/** Coming back to the tab: the run, email and tailor providers all read their state again. */
export const tabBack = (page: Page) =>
  page.evaluate(() => {
    window.dispatchEvent(new Event("focus"))
    document.dispatchEvent(new Event("visibilitychange"))
  })
