import { act, renderHook } from "@testing-library/react"
import { beforeEach, describe, expect, it } from "vitest"

import { markGoingBack, noteBrowserBack, noteVisit, resetHistory, usePreviousPage } from "@/components/app/nav-history"

beforeEach(() => resetHistory())

const previous = (current: string) => renderHook(() => usePreviousPage(current)).result

describe("the pages you came through", () => {
  it("has nothing before the first page of the tab (a typed URL)", () => {
    noteVisit("/job/5")
    expect(previous("/job/5").current).toBeNull()
  })

  it("is the page you came from, even before the job page is recorded", () => {
    noteVisit("/")
    expect(previous("/job/5").current).toBe("/")
    noteVisit("/job/5")
    expect(previous("/job/5").current).toBe("/")
  })

  it("a #hash change, a refresh or the same URL again doesn't move it", () => {
    noteVisit("/to-apply")
    noteVisit("/job/5")
    noteVisit("/job/5")
    expect(previous("/job/5").current).toBe("/to-apply")
  })

  it("going back takes the top off, so the page before that is next", () => {
    noteVisit("/")
    noteVisit("/job/5")
    noteVisit("/job/6")
    expect(previous("/job/6").current).toBe("/job/5")
    markGoingBack()
    noteVisit("/job/5")
    expect(previous("/job/5").current).toBe("/")
  })

  it("the browser's Back, said before or just after the page is noted", () => {
    for (const late of [false, true]) {
      resetHistory()
      for (const u of ["/settings", "/job/5", "/about-you"]) noteVisit(u)
      if (!late) noteBrowserBack("/job/5")
      noteVisit("/job/5")
      if (late) noteBrowserBack("/job/5")
      expect(previous("/job/5").current).toBe("/settings")
      noteVisit("/about-you") // and nothing is left over for the next page
      expect(previous("/about-you").current).toBe("/job/5")
    }
  })

  it("a link forward to a page you've been on is a new step, not a step back", () => {
    noteVisit("/job/5")
    noteVisit("/new")
    noteVisit("/job/5")
    expect(previous("/job/5").current).toBe("/new")
  })

  it("survives a reload (kept in sessionStorage)", () => {
    noteVisit("/applications")
    noteVisit("/job/5")
    const saved = window.sessionStorage.getItem("job-tracker:history")
    resetHistory()
    window.sessionStorage.setItem("job-tracker:history", saved!)
    expect(previous("/job/5").current).toBe("/applications")
  })

  it("updates when a page is recorded", () => {
    const result = previous("/job/5")
    expect(result.current).toBeNull()
    act(() => noteVisit("/new"))
    expect(result.current).toBe("/new")
  })
})
