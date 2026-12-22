/**
 * Overnight tailoring on the page: the words (headline, why it stopped), Home's Tailored resumes
 * block while a batch runs and after it, and the provider following a batch: no toast per job, a
 * reload in place as it moves on, one toast at the end.
 */
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { ActionToast } from "@/components/app/action-toast"
import { LifecycleProvider } from "@/components/app/lifecycle-provider"
import { TailoredBatch } from "@/components/app/tailored-batch"
import { TailorProvider } from "@/components/app/tailor-provider"
import { ToApply } from "@/components/pages/to-apply"
import { batchHeadline, batchStopped, type BatchSummary, type TailorRunState, type ToApplyResume } from "@/lib/tailor-shared"
import type { Job } from "@/lib/types"

import { FAKE_JOBS, FAKE_RUN, FAKE_SETTINGS, FAKE_TODAY } from "./fixtures/fake-data"

const nav = vi.hoisted(() => ({ pathname: "/", refresh: vi.fn() }))
const router = vi.hoisted(() => ({ push: () => {}, replace: () => {}, refresh: (...a: unknown[]) => nav.refresh(...a), back: () => {}, prefetch: () => {} }))
vi.mock("next/navigation", () => ({
  usePathname: () => nav.pathname,
  useSearchParams: () => new URLSearchParams(""),
  useRouter: () => router,
}))

const jobs: Job[] = structuredClone(FAKE_JOBS)

const summary = (over: Partial<BatchSummary> = {}): BatchSummary => ({
  id: 4,
  trigger: "daily",
  state: "done",
  startedOn: FAKE_TODAY,
  startedTime: "7:04 AM",
  finishedTime: "7:21 AM",
  total: 3,
  stopReason: null,
  jobs: [
    { jobId: jobs[0].id, title: jobs[0].title, company: jobs[0].company, outcome: "ready" },
    { jobId: jobs[1].id, title: jobs[1].title, company: jobs[1].company, outcome: "needs_answers" },
    { jobId: jobs[2].id, title: jobs[2].title, company: jobs[2].company, outcome: "failed" },
  ],
  ready: 1,
  needAnswers: 1,
  failed: 1,
  skipped: 0,
  ...over,
})

const running = (index: number, jobId: string | null): TailorRunState => ({
  running: true,
  jobId,
  company: jobId ? "Acme" : null,
  title: jobId ? "Engineer" : null,
  step: 3,
  rewrite: null,
  startedAt: "x",
  startedTime: "7:04 AM",
  batch: { id: 4, index, total: 3, trigger: "daily" },
})
const PAUSE = { until: "2099-01-01T00:00:00.000Z", at: "3:00 PM", known: true, resumes: true }

const ended = (b: BatchSummary | null): TailorRunState => ({
  running: false,
  last: { jobId: null, company: null, title: null, startedAt: "x", finishedTime: "7:21 AM", exitCode: b?.state === "stopped" ? 6 : 0, failure: null, batch: b },
})

function renderWith(node: React.ReactNode, state: TailorRunState, pathname = "/", restart?: () => Promise<void>) {
  nav.pathname = pathname
  let current = state
  const utils = render(
    <LifecycleProvider jobs={jobs} today={FAKE_TODAY} lastRun={FAKE_RUN} aging={FAKE_SETTINGS.aging} cutoff={FAKE_SETTINGS.cutoff}>
      <TailorProvider start={async () => ({ ok: true, state: current })} read={async () => current} restart={restart}>
        {node}
        <ActionToast link={(a) => a.link ?? null} />
      </TailorProvider>
    </LifecycleProvider>,
  )
  return { ...utils, set: (s: TailorRunState) => (current = s) }
}

const flush = () => act(async () => {})

beforeEach(() => nav.refresh.mockClear())
afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

describe("the words", () => {
  it("says how many are ready, need answers and couldn't be tailored", () => {
    const words = (ready: number, needAnswers: number, failed: number) => batchHeadline({ ready, needAnswers, failed })
    expect(words(3, 1, 1)).toBe("3 resumes ready, 1 needs answers, 1 couldn't be tailored")
    expect(words(1, 2, 0)).toBe("1 resume ready, 2 need answers")
    expect(words(5, 0, 0)).toBe("5 resumes ready")
    expect(words(1, 0, 2)).toBe("1 resume ready, 2 couldn't be tailored")
    expect(words(0, 1, 0)).toBe("1 resume needs answers")
    expect(words(0, 2, 1)).toBe("2 resumes need answers, 1 couldn't be tailored")
    expect(words(0, 0, 1)).toBe("1 job couldn't be tailored")
    expect(words(0, 0, 2)).toBe("2 jobs couldn't be tailored")
    expect(words(0, 0, 0)).toBe("No resumes tailored")
  })

  it("says why a batch stopped early, and nothing when it tried them all", () => {
    expect(batchStopped(summary())).toBeNull()
    expect(batchStopped(summary({ state: "stopped", stopReason: "Claude's usage limit was reached" }))).toBe("Stopped after 3 of 3: Claude's usage limit was reached.")
    expect(batchStopped(summary({ state: "stopped", stopReason: "Claude Code isn't signed in", jobs: [] }))).toBe("Stopped before the first one: Claude Code isn't signed in.")
    expect(batchStopped(summary({ state: "crashed", total: 5 }))).toBe("Stopped after 3 of 5: it ended unexpectedly.")
  })
})

describe("Home's Tailored resumes block", () => {
  it("lists only the jobs that couldn't be tailored, each opening its Tailored resume section", async () => {
    renderWith(<TailoredBatch latest={summary()} today={FAKE_TODAY} />, { running: false, last: null })
    await flush()
    const region = screen.getByRole("region", { name: "Tailored resumes" })
    expect(region).toHaveTextContent("1 job couldn't be tailored · last run at 7:21 AM")
    const block = within(region)
    expect(block.getAllByRole("link").map((l) => l.getAttribute("href"))).toEqual([`/job/${jobs[2].id}?from=home#tailor`])
    expect(block.getByText("Couldn't tailor")).toBeInTheDocument()
    expect(block.queryByText("Ready")).toBeNull()
    expect(block.queryByText("Needs answers")).toBeNull()
  })

  it("isn't there when every resume came out, or the failed job has left To apply", async () => {
    const [ready, asks, failed] = summary().jobs
    renderWith(
      <>
        <TailoredBatch latest={summary({ jobs: [ready, asks] })} today={FAKE_TODAY} />
        <TailoredBatch latest={summary({ jobs: [{ ...failed, toApply: false }] })} today={FAKE_TODAY} />
      </>,
      { running: false, last: null },
    )
    await flush()
    expect(screen.queryByRole("region", { name: "Tailored resumes" })).toBeNull()
  })

  it("stopped by the usage limit with nothing failed: says so, and that the rest start again on their own", async () => {
    const b = summary({ state: "stopped", stopReason: "Claude's usage limit was reached", jobs: summary().jobs.slice(0, 1) })
    renderWith(<TailoredBatch latest={b} today={FAKE_TODAY} />, { running: false, last: null, pause: PAUSE })
    await flush()
    const block = screen.getByRole("region", { name: "Tailored resumes" })
    expect(block).toHaveTextContent("Tailoring stopped at 7:21 AM")
    expect(block).toHaveTextContent("Jobs you save wait in To apply until 3:00 PM, when it resets.")
  })

  it("while it runs: Tailoring 3 of 3, with the job it's on", async () => {
    renderWith(<TailoredBatch latest={summary({ state: "running" })} today={FAKE_TODAY} />, running(3, "9"))
    await flush()
    expect(screen.getByRole("region", { name: "Tailored resumes" })).toHaveTextContent("Tailoring 3 of 3 · Engineer at Acme")
  })

  it("a batch that stopped says why", async () => {
    renderWith(<TailoredBatch latest={summary({ state: "stopped", stopReason: "Claude's usage limit was reached" })} today={FAKE_TODAY} />, { running: false, last: null })
    await flush()
    expect(screen.getByRole("region", { name: "Tailored resumes" })).toHaveTextContent("Stopped after 3 of 3: Claude's usage limit was reached.")
  })

  it("just after a batch ends, shows the ending the provider read, not the page's older copy", async () => {
    const partial = summary({ state: "running", jobs: summary().jobs.slice(0, 1), ready: 1, needAnswers: 0, failed: 0 })
    const final = summary({ state: "stopped", stopReason: "Claude's usage limit was reached" })
    renderWith(<TailoredBatch latest={partial} today={FAKE_TODAY} />, ended(final))
    await flush()
    const block = screen.getByRole("region", { name: "Tailored resumes" })
    expect(block).toHaveTextContent("1 job couldn't be tailored")
    expect(block).toHaveTextContent("Stopped after 3 of 3: Claude's usage limit was reached.")
  })

  it("a job with no page now (hidden since the batch) is a plain row, not a link", async () => {
    const b = summary()
    b.jobs[2] = { ...b.jobs[2], hasPage: false }
    renderWith(<TailoredBatch latest={b} today={FAKE_TODAY} />, { running: false, last: null })
    await flush()
    const block = within(screen.getByRole("region", { name: "Tailored resumes" }))
    expect(block.queryAllByRole("link")).toHaveLength(0)
    expect(block.getByText(/no longer in your lists/)).toBeInTheDocument()
  })

  it("isn't there for an earlier day's batch, or one with nothing to tailor", async () => {
    renderWith(
      <>
        <TailoredBatch latest={summary({ startedOn: "2026-01-01" })} today={FAKE_TODAY} />
        <TailoredBatch latest={summary({ total: 0, jobs: [] })} today={FAKE_TODAY} />
        <TailoredBatch latest={null} today={FAKE_TODAY} />
      </>,
      { running: false, last: null },
    )
    await flush()
    expect(screen.queryByRole("region", { name: "Tailored resumes" })).toBeNull()
  })

  it("shows 5 rows, then the rest on request; skipped jobs aren't shown", async () => {
    const many = Array.from({ length: 7 }, (_, i) => ({ jobId: jobs[i].id, title: jobs[i].title, company: jobs[i].company, outcome: "failed" as const }))
    const b = summary({ total: 8, jobs: [...many, { jobId: jobs[7].id, title: "Skipped one", company: "X", outcome: "skipped" }], ready: 0, needAnswers: 0, failed: 7, skipped: 1 })
    renderWith(<TailoredBatch latest={b} today={FAKE_TODAY} />, { running: false, last: null })
    await flush()
    const block = within(screen.getByRole("region", { name: "Tailored resumes" }))
    expect(block.getAllByRole("link")).toHaveLength(5)
    fireEvent.click(block.getByRole("button", { name: /Show 2 more/ }))
    expect(block.getAllByRole("link")).toHaveLength(7)
    expect(block.queryByText("Skipped one")).toBeNull()
  })
})

describe("following a batch", () => {
  it("no toast as it moves from job to job; that job's page reloads in place", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] })
    const r = renderWith(<p>a job</p>, running(1, "9"), "/job/9")
    await flush()
    r.set(running(2, "10"))
    await act(async () => vi.advanceTimersByTime(2000))
    expect(nav.refresh).toHaveBeenCalledTimes(1)
    expect(screen.getByRole("status")).not.toHaveTextContent(/Tailor/)
  })

  it("one toast at the end: how many are ready, need answers and couldn't be tailored, with a link to To apply", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] })
    const r = renderWith(<p>New matches</p>, running(3, "9"), "/new")
    await flush()
    r.set(ended(summary()))
    await act(async () => vi.advanceTimersByTime(2000))
    const toast = screen.getByRole("status")
    expect(toast).toHaveTextContent("Tailored your To apply list · 1 resume ready, 1 needs answers, 1 couldn't be tailored")
    expect(within(toast).getByRole("link", { name: "Open To apply" })).toHaveAttribute("href", "/to-apply")
    expect(nav.refresh).toHaveBeenCalled()
  })

  it("a batch Claude stopped gets a warning toast saying why", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] })
    const r = renderWith(<p>Home</p>, running(2, "9"), "/")
    await flush()
    r.set(ended(summary({ state: "stopped", stopReason: "Claude Code isn't signed in", jobs: summary().jobs.slice(0, 1), ready: 1, needAnswers: 0, failed: 0 })))
    await act(async () => vi.advanceTimersByTime(2000))
    const toast = screen.getByRole("status")
    expect(toast).toHaveTextContent("Tailoring stopped · 1 resume ready")
    expect(toast).toHaveTextContent("Stopped after 1 of 3: Claude Code isn't signed in.")
    // The reason wraps, never cut off with "…".
    expect(within(toast).getByText(/^Stopped after 1 of 3/)).not.toHaveClass("truncate")
    expect(within(toast).getByRole("link", { name: "Open To apply" })).toHaveAttribute("href", "/to-apply")
  })

  it("a save's run of one job says that job's resume is ready, with no link while on To apply", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] })
    const r = renderWith(<p>To apply</p>, running(1, "9"), "/to-apply")
    await flush()
    const one = summary().jobs[0]
    r.set(ended(summary({ trigger: "save", total: 1, jobs: [{ ...one, outcome: "ready" }], ready: 1, needAnswers: 0, failed: 0 })))
    await act(async () => vi.advanceTimersByTime(2000))
    const toast = screen.getByRole("status")
    expect(toast).toHaveTextContent(`Tailored · ${one.company}'s resume is ready`)
    expect(within(toast).queryByRole("link", { name: "Open To apply" })).toBeNull()
  })

  it("a run where nothing could be tailored gets a warning toast, not \"Tailored\"", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] })
    const r = renderWith(<p>New matches</p>, running(1, "9"), "/new")
    await flush()
    const one = summary().jobs[2]
    r.set(ended(summary({ trigger: "save", total: 1, jobs: [one], ready: 0, needAnswers: 0, failed: 1 })))
    await act(async () => vi.advanceTimersByTime(2000))
    expect(screen.getByRole("status")).toHaveTextContent("Couldn't tailor · 1 jobFinished at 7:21 AM")
  })

  it("a queue run that takes over from a job page's run still tells that job how it ended", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] })
    const single: TailorRunState = { running: true, jobId: "5", company: "Acme", title: "Analyst", step: 4, rewrite: null, startedAt: "2026-12-20T20:00:00+00:00", startedTime: "1:00 PM" }
    const r = renderWith(<p>New matches</p>, single, "/new")
    await flush()
    const took: TailorRunState = {
      ...(running(1, "9") as Extract<TailorRunState, { running: true }>),
      previous: { jobId: "5", company: "Acme", title: "Analyst", startedAt: "x", exitCode: 0, failure: null },
    }
    r.set(took)
    await act(async () => vi.advanceTimersByTime(2000))
    const toast = screen.getByRole("status")
    expect(toast).toHaveTextContent("Tailored · Acme's resume is ready")
    expect(within(toast).getByRole("link", { name: "Open job" })).toHaveAttribute("href", "/job/5#tailor")
  })
})

describe("the hand-over from a job page's run", () => {
  it("a poll that lands between the two runs still tells that job, once", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] })
    const single: TailorRunState = { running: true, jobId: "5", company: "Acme", title: "Analyst", step: 4, rewrite: null, startedAt: "2026-12-20T20:00:00+00:00", startedTime: "1:00 PM" }
    const r = renderWith(<p>New matches</p>, single, "/new")
    await flush()
    const previous = { jobId: "5", company: "Acme", title: "Analyst", startedAt: "2026-12-20T20:00:00+00:00", exitCode: 3, failure: null }
    // The worker has the lock but hasn't started its run yet: no job, no batch.
    r.set({ running: true, jobId: null, company: null, title: null, step: 0, rewrite: null, startedAt: "y", startedTime: "1:03 PM", previous })
    await act(async () => vi.advanceTimersByTime(2000))
    expect(screen.getByRole("status")).toHaveTextContent("Tailoring didn't finish · Acme")
    const toasts = () => screen.getAllByRole("status").length
    const before = toasts()
    r.set({ ...(running(1, "9") as Extract<TailorRunState, { running: true }>), previous })
    await act(async () => vi.advanceTimersByTime(2000))
    expect(toasts()).toBe(before)
    expect(screen.getByRole("status")).toHaveTextContent("Tailoring didn't finish · Acme")
  })
})

describe("To apply: each job's resume", () => {
  const saved = jobs.filter((j) => j.status === "saved")

  it("a chip per card, the run going now first; a Resume button once there's a PDF", async () => {
    expect(saved.length).toBeGreaterThanOrEqual(3)
    const [a, b, c, d] = saved
    const resumes: Record<string, ToApplyResume> = {
      [a.id]: { status: "ready", pdfId: 41 },
      [b.id]: { status: "waiting", pdfId: null },
      [c.id]: { status: "failed", pdfId: null },
    }
    renderWith(<ToApply resumes={resumes} />, { ...(running(1, b.id) as Extract<TailorRunState, { running: true }>), batch: { id: 4, index: 1, total: 2, trigger: "save" } }, "/to-apply")
    await flush()
    // By the job's own link: two saved jobs can share a title.
    const card = (j: Job) => within(document.querySelector(`a[href^="/job/${j.id}?"]`)!.closest("li")!)
    expect(card(a).getByText("Ready")).toBeInTheDocument()
    expect(card(a).getByText("Resume").closest("a")).toHaveAttribute("href", "/api/tailor/pdf/41")
    expect(card(b).getByText("Tailoring…")).toBeInTheDocument() // the run is on it now
    expect(card(c).getByText("Couldn't tailor")).toBeInTheDocument()
    expect(card(c).queryByText("Resume")).toBeNull()
    if (d) expect(card(d).getByText("No resume yet")).toBeInTheDocument()
  })

  it("no chip guesses while the resumes are still loading", async () => {
    renderWith(<ToApply />, { running: false, last: null }, "/to-apply")
    await flush()
    expect(screen.queryByText("No resume yet")).toBeNull()
  })
})

describe("the usage-limit pause", () => {
  const saved = jobs.filter((j) => j.status === "saved")

  it("a waiting job says why; a ready one doesn't", async () => {
    const resumes: Record<string, ToApplyResume> = { [saved[0].id]: { status: "waiting", pdfId: null }, [saved[1].id]: { status: "ready", pdfId: 4 } }
    renderWith(<ToApply resumes={resumes} />, { running: false, last: null, pause: PAUSE }, "/to-apply")
    await flush()
    expect(screen.getAllByText("Claude's usage limit, until 3:00 PM")).toHaveLength(1)
  })

  it("looks again once its time has come, and starts the queue once", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] })
    const restart = vi.fn(async () => {})
    // It never saw the pause itself (the 7:00 run hit the limit while this tab sat idle).
    const r = renderWith(<p>Home</p>, { running: false, last: null }, "/", restart)
    await flush()
    expect(restart).not.toHaveBeenCalled()
    r.set({ running: false, last: null, restart: true })
    await act(async () => vi.advanceTimersByTime(60_000))
    await act(async () => vi.advanceTimersByTime(60_000))
    expect(restart).toHaveBeenCalledTimes(1)
  })

  it("a waiting job a run by hand is about to take doesn't say it waits", async () => {
    renderWith(<ToApply resumes={{ [saved[0].id]: { status: "waiting", pdfId: null } }} />, { ...running(1, "9"), pause: PAUSE }, "/to-apply")
    await flush()
    expect(screen.queryByText(/Claude's usage limit/)).toBeNull()
  })

  it("Home: another kind of stop isn't put down to the limit, and a stop with nothing left waiting is gone", async () => {
    const auth = summary({ state: "stopped", stopReason: "Claude Code isn't signed in", jobs: [], waiting: 2 })
    renderWith(<TailoredBatch latest={auth} today={FAKE_TODAY} />, { running: false, last: null, pause: PAUSE })
    await flush()
    expect(screen.getByRole("region", { name: "Tailored resumes" })).toHaveTextContent("The rest wait in To apply for the next morning check")
    cleanup()
    renderWith(<TailoredBatch latest={{ ...auth, waiting: 0 }} today={FAKE_TODAY} />, { running: false, last: null })
    await flush()
    expect(screen.queryByRole("region", { name: "Tailored resumes" })).toBeNull()
  })

  it("starts it when the app is opened after the reset", async () => {
    const restart = vi.fn(async () => {})
    renderWith(<p>Home</p>, { running: false, last: null, restart: true }, "/", restart)
    await flush()
    expect(restart).toHaveBeenCalledTimes(1)
  })
})

describe("after a save", () => {
  it("still looks for the run it started when the save's response brings new copies of the actions", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval"] })
    const read = vi.fn(async (): Promise<TailorRunState> => ({ running: false, last: null }))
    const tree = (list: Job[]) => (
      <LifecycleProvider key="one" jobs={list} today={FAKE_TODAY} lastRun={FAKE_RUN} aging={FAKE_SETTINGS.aging} cutoff={FAKE_SETTINGS.cutoff}>
        <TailorProvider start={async () => ({ ok: true, state: { running: false, last: null } })} read={read}>
          <p>Home</p>
        </TailorProvider>
      </LifecycleProvider>
    )
    const fresh = jobs.find((j) => j.status === "new")!
    const after = jobs.map((j) => (j.id === fresh.id ? { ...j, status: "saved" as const } : j))
    const { rerender } = render(tree(jobs))
    await flush()
    rerender(tree(after))
    await flush()
    rerender(tree(after)) // a new start action, the same jobs
    await flush()
    read.mockClear()
    await act(async () => vi.advanceTimersByTime(41_000))
    expect(read).toHaveBeenCalledTimes(5)
  })
})
