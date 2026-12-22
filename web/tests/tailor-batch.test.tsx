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
import { batchHeadline, batchStopped, type BatchSummary, type TailorRunState } from "@/lib/tailor-shared"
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
  needsLook: 2,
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
const ended = (b: BatchSummary | null): TailorRunState => ({
  running: false,
  last: { jobId: null, company: null, title: null, startedAt: "x", finishedTime: "7:21 AM", exitCode: b?.state === "stopped" ? 6 : 0, failure: null, batch: b },
})

function renderWith(node: React.ReactNode, state: TailorRunState, pathname = "/") {
  nav.pathname = pathname
  let current = state
  const utils = render(
    <LifecycleProvider jobs={jobs} today={FAKE_TODAY} lastRun={FAKE_RUN} aging={FAKE_SETTINGS.aging} cutoff={FAKE_SETTINGS.cutoff}>
      <TailorProvider start={async () => ({ ok: true, state: current })} read={async () => current}>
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
  it("says how many are ready and how many need a look", () => {
    expect(batchHeadline({ ready: 8, needsLook: 2 })).toBe("8 resumes ready, 2 need a look")
    expect(batchHeadline({ ready: 5, needsLook: 0 })).toBe("5 resumes ready")
    expect(batchHeadline({ ready: 1, needsLook: 1 })).toBe("1 resume ready, 1 needs a look")
    expect(batchHeadline({ ready: 0, needsLook: 1 })).toBe("1 resume needs a look")
    expect(batchHeadline({ ready: 0, needsLook: 0 })).toBe("No resumes tailored")
  })

  it("says why a batch stopped early, and nothing when it tried them all", () => {
    expect(batchStopped(summary())).toBeNull()
    expect(batchStopped(summary({ state: "stopped", stopReason: "Claude's usage limit was reached" }))).toBe("Stopped after 3 of 3: Claude's usage limit was reached.")
    expect(batchStopped(summary({ state: "stopped", stopReason: "Claude Code isn't signed in", jobs: [] }))).toBe("Stopped before the first one: Claude Code isn't signed in.")
    expect(batchStopped(summary({ state: "crashed", total: 5 }))).toBe("Stopped after 3 of 5: it ended unexpectedly.")
  })
})

describe("Home's Tailored resumes block", () => {
  it("after a batch: the headline and a row per job, each opening its Tailored resume section", async () => {
    renderWith(<TailoredBatch latest={summary()} today={FAKE_TODAY} />, { running: false, last: null })
    await flush()
    const block = within(screen.getByRole("region", { name: "Tailored resumes" }))
    expect(block.getByText("1 resume ready, 2 need a look")).toBeInTheDocument()
    expect(block.getByText(/after the morning check at 7:04 AM/)).toBeInTheDocument()
    const links = block.getAllByRole("link")
    expect(links.map((l) => l.getAttribute("href"))).toEqual(summary().jobs.map((j) => `/job/${j.jobId}?from=home#tailor`))
    expect(block.getByText("Ready")).toBeInTheDocument()
    expect(block.getByText("Needs answers")).toBeInTheDocument()
    expect(block.getByText("Couldn't tailor")).toBeInTheDocument()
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
    const partial = summary({ state: "running", jobs: summary().jobs.slice(0, 1), ready: 1, needsLook: 0 })
    const final = summary({ state: "stopped", stopReason: "Claude's usage limit was reached" })
    renderWith(<TailoredBatch latest={partial} today={FAKE_TODAY} />, ended(final))
    await flush()
    const block = screen.getByRole("region", { name: "Tailored resumes" })
    expect(block).toHaveTextContent("1 resume ready, 2 need a look")
    expect(block).toHaveTextContent("Stopped after 3 of 3: Claude's usage limit was reached.")
  })

  it("a job with no page now (hidden since the batch) is a plain row, not a link", async () => {
    const b = summary()
    b.jobs[2] = { ...b.jobs[2], hasPage: false }
    renderWith(<TailoredBatch latest={b} today={FAKE_TODAY} />, { running: false, last: null })
    await flush()
    const block = within(screen.getByRole("region", { name: "Tailored resumes" }))
    expect(block.getAllByRole("link")).toHaveLength(2)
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

  it("shows 5 rows, then the rest on request; skipped jobs are a note, not rows", async () => {
    const many = Array.from({ length: 7 }, (_, i) => ({ jobId: jobs[i].id, title: jobs[i].title, company: jobs[i].company, outcome: "ready" as const }))
    const b = summary({ total: 8, jobs: [...many, { jobId: jobs[7].id, title: "Skipped one", company: "X", outcome: "skipped" }], ready: 7, needsLook: 0, skipped: 1 })
    renderWith(<TailoredBatch latest={b} today={FAKE_TODAY} />, { running: false, last: null })
    await flush()
    const block = within(screen.getByRole("region", { name: "Tailored resumes" }))
    expect(block.getAllByRole("link")).toHaveLength(5)
    expect(block.getByText(/1 skipped: saved, skipped or tailored before its turn/)).toBeInTheDocument()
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

  it("one toast at the end: how many are ready and need a look, with a link to Home", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] })
    const r = renderWith(<p>New matches</p>, running(3, "9"), "/new")
    await flush()
    r.set(ended(summary()))
    await act(async () => vi.advanceTimersByTime(2000))
    const toast = screen.getByRole("status")
    expect(toast).toHaveTextContent("Tailored top matches · 1 resume ready, 2 need a look")
    expect(within(toast).getByRole("link", { name: "Open Home" })).toHaveAttribute("href", "/#tailored")
    expect(nav.refresh).toHaveBeenCalled()
  })

  it("a batch Claude stopped gets a warning toast saying why", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] })
    const r = renderWith(<p>Home</p>, running(2, "9"), "/")
    await flush()
    r.set(ended(summary({ state: "stopped", stopReason: "Claude Code isn't signed in", jobs: summary().jobs.slice(0, 1), ready: 1, needsLook: 0 })))
    await act(async () => vi.advanceTimersByTime(2000))
    const toast = screen.getByRole("status")
    expect(toast).toHaveTextContent("Tailoring stopped · 1 resume ready")
    expect(toast).toHaveTextContent("Stopped after 1 of 3: Claude Code isn't signed in.")
    expect(within(toast).queryByRole("link", { name: "Open Home" })).toBeNull() // already on Home
  })
})
