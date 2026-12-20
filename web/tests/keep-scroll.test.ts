import { describe, expect, it, vi } from "vitest"

import { HOLD_AFTER_FRAMES, HOLD_MAX_FRAMES, holdScroll } from "@/components/app/keep-scroll"

/** A window with a page that can collapse and come back, and frames we step by hand. */
function fakeWindow(y: number, height = 4000, rows: { id: string; top: number }[] = []) {
  let frames: FrameRequestCallback[] = []
  const listeners = new Map<string, EventListener>()
  const win = {
    scrollY: y,
    innerHeight: 800,
    document: {
      documentElement: { scrollHeight: height },
      // Job rows at fixed places on the page; where they are on screen follows the scroll.
      querySelectorAll: (sel: string) =>
        rows
          .filter((r) => !sel.includes('="') || sel.includes(`"${r.id}"`))
          .map((r) => ({
            dataset: { jobLink: r.id },
            getClientRects: () => [1],
            getBoundingClientRect: () => ({ top: r.top - win.scrollY, bottom: r.top - win.scrollY + 40, height: 40 }),
          })),
    },
    requestAnimationFrame: (cb: FrameRequestCallback) => frames.push(cb),
    cancelAnimationFrame: () => (frames = []),
    scrollTo: vi.fn(({ top }: { top: number }) => (win.scrollY = top)),
    addEventListener: (e: string, fn: EventListener) => listeners.set(e, fn),
    removeEventListener: (e: string) => listeners.delete(e),
  }
  const frame = (n = 1) => {
    for (let i = 0; i < n; i++) {
      const run = frames
      frames = []
      run.forEach((cb) => cb(0))
    }
  }
  return { win: win as unknown as Window & typeof win, rows, frame, fire: (e: string) => listeners.get(e)?.(new Event(e)), listening: () => listeners.size }
}

describe("holding the scroll while the lists reload", () => {
  it("puts the page back where it was when it jumps to the top", () => {
    const f = fakeWindow(2400)
    holdScroll(f.win)
    f.win.scrollY = 0 // the page jumped
    f.frame()
    expect(f.win.scrollY).toBe(2400)
  })

  it("keeps the job you were looking at in view when new matches land above it", () => {
    const f = fakeWindow(2400, 4000, [
      { id: "a", top: 2300 }, // above the screen
      { id: "b", top: 2500 }, // first on screen, 100px down
    ])
    holdScroll(f.win)
    // 600px of new rows arrive above; the page is taller and the browser didn't follow.
    f.rows.forEach((r) => (r.top += 600))
    f.win.document.documentElement.scrollHeight = 4600
    f.frame()
    expect(f.win.scrollY).toBe(3000)
  })

  it("falls back to the same position when that job has left the list", () => {
    const f = fakeWindow(2400, 4000, [{ id: "b", top: 2500 }])
    holdScroll(f.win)
    f.rows.length = 0
    f.win.document.documentElement.scrollHeight = 3900
    f.win.scrollY = 0
    f.frame()
    expect(f.win.scrollY).toBe(2400)
  })

  it("waits out a brief collapse, then goes back once the content returns", () => {
    const f = fakeWindow(2400)
    holdScroll(f.win)
    f.win.document.documentElement.scrollHeight = 800 // collapsed: nowhere to scroll
    f.win.scrollY = 0
    f.frame()
    expect(f.win.scrollY).toBe(0)
    f.win.document.documentElement.scrollHeight = 4000 // back
    f.frame()
    expect(f.win.scrollY).toBe(2400)
  })

  it("goes as far as it can when the new lists are shorter", () => {
    const f = fakeWindow(2400)
    holdScroll(f.win)
    f.win.document.documentElement.scrollHeight = 2000
    f.win.scrollY = 0
    f.frame()
    expect(f.win.scrollY).toBe(1200)
  })

  it("lets go as soon as you scroll yourself", () => {
    const f = fakeWindow(2400)
    holdScroll(f.win)
    f.fire("wheel")
    f.win.scrollY = 100
    f.frame()
    expect(f.win.scrollY).toBe(100)
    expect(f.listening()).toBe(0)
  })

  it("lets go when you drag the scrollbar (a small move, same page height, no input events)", () => {
    const f = fakeWindow(2400)
    holdScroll(f.win)
    f.frame()
    f.win.scrollY = 2340
    f.frame()
    expect(f.win.scrollY).toBe(2340)
    expect(f.listening()).toBe(0)
  })

  it("still holds after a run that ended while the tab was hidden (no frames meanwhile)", () => {
    const f = fakeWindow(2400)
    const h = holdScroll(f.win)
    f.win.scrollY = 0 // the reload collapsed the page while hidden; no frames ran
    f.win.document.documentElement.scrollHeight = 4200
    h.settle()
    f.frame() // first frame back on the tab
    expect(f.win.scrollY).toBe(2400)
  })

  it("stops a moment after the new data is in, and never holds forever", () => {
    const f = fakeWindow(2400)
    const h = holdScroll(f.win)
    h.settle()
    f.frame(HOLD_AFTER_FRAMES + 1)
    f.win.scrollY = 0
    f.frame()
    expect(f.win.scrollY).toBe(0)

    const g = fakeWindow(2400)
    holdScroll(g.win)
    g.frame(HOLD_MAX_FRAMES + 1)
    g.win.scrollY = 0
    g.frame()
    expect(g.win.scrollY).toBe(0)
  })

  it("does nothing at the top of the page", () => {
    const f = fakeWindow(0)
    holdScroll(f.win)
    expect(f.listening()).toBe(0)
  })
})
