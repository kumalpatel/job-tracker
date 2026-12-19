import { act, renderHook } from "@testing-library/react"
import { beforeEach, describe, expect, it } from "vitest"

import { LifecycleProvider, useLifecycle } from "@/components/app/lifecycle-provider"
import { getJobs, getSettings } from "@/lib/data"
import type { Job } from "@/lib/types"

let jobs: Job[]
let aging: Awaited<ReturnType<typeof getSettings>>["aging"]

beforeEach(async () => {
  localStorage.clear()
  jobs = await getJobs()
  aging = (await getSettings()).aging
})

function setup() {
  return renderHook(() => useLifecycle(), {
    wrapper: ({ children }) => (
      <LifecycleProvider jobs={jobs} today="2026-12-18" lastRun={{ date: "2026-12-18", time: "7:00 AM" }} aging={aging} cutoff={60}>
        {children}
      </LifecycleProvider>
    ),
  })
}

describe("lifecycle store", () => {
  it("undoing an action also undoes later actions on the same job", () => {
    const { result } = setup()
    const id = result.current.lists.newMatches[0].id
    let saveId = 0
    act(() => {
      saveId = result.current.save(id).id
    })
    act(() => {
      result.current.markApplied(id)
    })
    expect(result.current.get(id)?.status).toBe("applied")
    act(() => {
      result.current.undo(saveId)
    })
    expect(result.current.get(id)?.status).toBe("new")
  })

  it("refuses to save a repost, and says why", () => {
    const { result } = setup()
    const repost = jobs.find((j) => j.repostOf && j.status === "new")!
    let kind = ""
    act(() => {
      kind = result.current.save(repost.id).kind
    })
    expect(kind).toBe("blocked")
    expect(result.current.get(repost.id)?.status).toBe("new")
  })

  it("keeps a 'Not yet' answer when an earlier Save is undone", () => {
    const { result } = setup()
    const id = result.current.lists.newMatches.find((j) => !j.repostOf)!.id
    act(() => void result.current.markOpened(id))
    let saveId = 0
    act(() => {
      saveId = result.current.save(id).id
    })
    act(() => void result.current.answerCheckIn(id, false))
    act(() => void result.current.undo(saveId))
    expect(result.current.opened(id)?.answer).toBe("notYet")
  })

  it("Yes on the check-in moves the job to Applications and clears the reminder", () => {
    const { result } = setup()
    const id = result.current.lists.toApply[0].id
    act(() => void result.current.markOpened(id))
    act(() => void result.current.answerCheckIn(id, true))
    expect(result.current.get(id)?.status).toBe("applied")
    expect(result.current.opened(id)).toBeUndefined()
  })
})
