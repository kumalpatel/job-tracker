import { act, fireEvent, render, renderHook, screen } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"

import { ActionToast } from "@/components/app/action-toast"
import { LifecycleProvider, useLifecycle, type LifecycleWrites } from "@/components/app/lifecycle-provider"
import type { WriteResult } from "@/lib/actions"
import type { AgingRule, Job } from "@/lib/types"

import { FAKE_JOBS, FAKE_SETTINGS } from "./fixtures/fake-data"

let jobs: Job[]
let aging: AgingRule

beforeEach(() => {
  jobs = structuredClone(FAKE_JOBS).sort((a, b) => b.score - a.score)
  aging = FAKE_SETTINGS.aging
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

describe("saving failures", () => {
  it("an Undo that fails after its Save also failed leaves the job where the database has it", async () => {
    let failSave: (r: { ok: false; error: string }) => void = () => {}
    let failUndo: (r: { ok: false; error: string }) => void = () => {}
    const writes = {
      saveStatus: () => new Promise<{ ok: false; error: string }>((r) => (failSave = r)),
      undoActions: () => new Promise<{ ok: false; error: string }>((r) => (failUndo = r)),
      saveOpened: async () => ({ ok: true as const }),
      saveNotYet: async () => ({ ok: true as const }),
      saveSettings: async () => ({ ok: true as const }),
    }
    const { result } = renderHook(() => useLifecycle(), {
      wrapper: ({ children }) => (
        <LifecycleProvider jobs={jobs} today="2026-12-18" lastRun={{ date: "2026-12-18", time: "7:00 AM" }} aging={aging} cutoff={60} writes={writes}>
          {children}
        </LifecycleProvider>
      ),
    })
    const id = result.current.lists.newMatches.find((j) => !j.repostOf)!.id
    act(() => void result.current.save(id))
    act(() => void result.current.undo())
    await act(async () => failSave({ ok: false, error: "busy" }))
    await act(async () => failUndo({ ok: false, error: "busy" }))
    expect(result.current.get(id)?.status).toBe("new")
  })

  /** The store with saves that work, except the ones given. */
  function setupWith(writes: Partial<LifecycleWrites>) {
    const ok = async () => ({ ok: true as const })
    const all: LifecycleWrites = { saveStatus: ok, undoActions: ok, saveOpened: ok, saveNotYet: ok, saveSettings: ok, ...writes }
    return renderHook(() => useLifecycle(), {
      wrapper: ({ children }) => (
        <LifecycleProvider jobs={jobs} today="2026-12-18" lastRun={{ date: "2026-12-18", time: "7:00 AM" }} aging={aging} cutoff={60} writes={all}>
          {children}
        </LifecycleProvider>
      ),
    })
  }
  const busy = { ok: false as const, error: "the database is busy with a run" }

  it("puts the cutoff and the aging days back to what was last saved when a save fails", async () => {
    vi.useFakeTimers()
    try {
      const saveSettings = vi.fn(async (): Promise<WriteResult> => ({ ok: true }))
      const { result } = setupWith({ saveSettings })
      act(() => result.current.setCutoff(40))
      await act(() => vi.advanceTimersByTimeAsync(600))
      saveSettings.mockResolvedValue(busy)
      act(() => result.current.setCutoff(75))
      act(() => result.current.setAging({ hideAfterDays: 25 }))
      expect(result.current.cutoff).toBe(75)
      await act(() => vi.advanceTimersByTimeAsync(600))
      expect(saveSettings).toHaveBeenCalledTimes(2)
      expect(result.current.cutoff).toBe(40) // the last one saved, not the one the page came with
      expect(result.current.aging).toEqual(aging)
      expect(result.current.toast).toMatchObject({ kind: "failed", headline: "Couldn't save", where: busy.error, detail: "Your settings are as they were" })
    } finally {
      vi.useRealTimers()
    }
  })

  /** A save on its way that you can fail, and what's on screen. */
  async function failedSave() {
    let answer: (r: WriteResult) => void = () => {}
    const { result } = setupWith({ saveStatus: () => new Promise((r) => (answer = r)) })
    const [a, b] = result.current.lists.newMatches.map((j) => j.id)
    act(() => void result.current.save(a))
    await act(async () => answer(busy))
    return { L: () => result.current, a, b, says: () => result.current.toast?.headline, answer: (r: WriteResult) => act(async () => answer(r)) }
  }
  const runEnded = { kind: "refreshed" as const, news: true, headline: "Re-scored", where: "lists are up to date", detail: "Finished at 7:12 AM" }

  it("a run that ends as a save fails doesn't take the place of Couldn't save: its toast waits", async () => {
    const { L, a, says } = await failedSave()
    act(() => L().notify(runEnded))
    act(() => L().notify({ ...runEnded, headline: "Email checked" }))
    expect(L().toast).toMatchObject({ kind: "failed", headline: "Couldn't save", where: `${busy.error} · it's back in New matches` })
    expect(L().get(a)?.status).toBe("new")
    const shown: (string | undefined)[] = []
    for (let i = 0; i < 3; i++) {
      act(() => L().dismissToast())
      shown.push(says())
    }
    expect(shown).toEqual(["Re-scored", "Email checked", undefined])
  })

  it("the other way round, Couldn't save shows at once", async () => {
    let answer: (r: WriteResult) => void = () => {}
    const { result } = setupWith({ saveStatus: () => new Promise((r) => (answer = r)) })
    act(() => void result.current.save(result.current.lists.newMatches[0].id))
    act(() => result.current.notify(runEnded))
    expect(result.current.toast?.headline).toBe("Re-scored")
    await act(async () => answer(busy))
    expect(result.current.toast?.headline).toBe("Couldn't save")
  })

  const answer = { kind: "refreshed" as const, headline: "Ashby on", where: "included in the next check", detail: "" }

  it("the answer to a click from before the failure waits; to one made since, it shows at once; news waits either way", async () => {
    const { L, says } = await failedSave()
    act(() => L().notify(answer))
    expect(says()).toBe("Couldn't save")
    fireEvent.click(document.body)
    act(() => L().notify(runEnded))
    expect(says()).toBe("Couldn't save")
    act(() => L().notify({ ...answer, headline: "Lever on" }))
    expect(says()).toBe("Lever on")
    act(() => L().dismissToast())
    expect(says()).toBe("Ashby on")
    act(() => L().notify({ ...answer, headline: "Undone" })) // its Undo: never behind what still waits
    expect(says()).toBe("Undone")
    act(() => L().dismissToast())
    expect(says()).toBe("Re-scored")
  })

  it("going through a list: a failure covered within 2 seconds comes back, unless it was about that same job", async () => {
    vi.useFakeTimers()
    try {
      const { L, a, b, says, answer: reply } = await failedSave()
      act(() => void L().skip(b))
      expect(says()).toBe("Skipped")
      act(() => L().dismissToast())
      expect(L().toast).toMatchObject({ headline: "Couldn't save", jobId: a })
      act(() => void L().save(a))
      act(() => L().dismissToast())
      expect(L().toast).toBeNull()
      await reply(busy)
      expect(L().toast).toMatchObject({ headline: "Couldn't save", jobId: a })
      vi.advanceTimersByTime(2500) // read by now
      act(() => void L().skip(b))
      act(() => L().dismissToast())
      expect(L().toast).toBeNull()
    } finally {
      vi.useRealTimers()
    }
  })

  it("a failure's time stops while you're in another tab; other toasts' doesn't", () => {
    vi.useFakeTimers()
    const hidden = vi.spyOn(document, "visibilityState", "get")
    const see = (v: DocumentVisibilityState) => act(() => (hidden.mockReturnValue(v), void document.dispatchEvent(new Event("visibilitychange"))))
    try {
      let L!: ReturnType<typeof useLifecycle>
      const Show = () => ((L = useLifecycle()), (<ActionToast />))
      render(
        <LifecycleProvider jobs={jobs} today="2026-12-18" lastRun={{ date: "2026-12-18", time: "7:00 AM" }} aging={aging} cutoff={60}>
          <Show />
        </LifecycleProvider>,
      )
      see("hidden")
      act(() => L.notify({ ...runEnded, kind: "failed", headline: "Couldn't save" }))
      act(() => vi.advanceTimersByTime(60_000))
      see("visible")
      expect(screen.getByRole("status")).toHaveTextContent("Couldn't save")
      act(() => vi.advanceTimersByTime(6100))
      expect(screen.getByRole("status")).toBeEmptyDOMElement()
      see("hidden")
      act(() => L.notify(runEnded))
      act(() => vi.advanceTimersByTime(6100))
      expect(screen.getByRole("status")).toBeEmptyDOMElement()
    } finally {
      hidden.mockRestore()
      vi.useRealTimers()
    }
  })

  it("a failed settings save doesn't undo a newer change still waiting", async () => {
    vi.useFakeTimers()
    try {
      let fail: (r: WriteResult) => void = () => {}
      const saveSettings = vi.fn((): Promise<WriteResult> => new Promise((r) => (fail = r)))
      const { result } = setupWith({ saveSettings })
      act(() => result.current.setCutoff(40))
      await act(() => vi.advanceTimersByTimeAsync(600))
      act(() => result.current.setCutoff(50))
      await act(async () => fail(busy))
      expect(result.current.cutoff).toBe(50)
    } finally {
      vi.useRealTimers()
    }
  })

  it("asks again when 'Not yet' couldn't be saved", async () => {
    const { result } = setupWith({ saveNotYet: async () => busy })
    const id = result.current.lists.toApply[0].id
    act(() => void result.current.markOpened(id))
    await act(async () => void result.current.answerCheckIn(id, false))
    expect(result.current.opened(id)?.answer).toBeNull()
    expect(result.current.checkIn?.id).toBe(id)
    expect(result.current.checkInFocus).toBe(false)
    expect(result.current.toast).toMatchObject({ kind: "failed", headline: "Couldn't save" })
  })
})
