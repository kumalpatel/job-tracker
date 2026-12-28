/**
 * The job page's Tailored resume section and the app-wide tailor provider: each state the design
 * note names, starting a run, following it, and the toast when it ends elsewhere.
 */
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { ActionToast } from "@/components/app/action-toast"
import { LifecycleProvider } from "@/components/app/lifecycle-provider"
import { TailorProvider } from "@/components/app/tailor-provider"
import { JobPage } from "@/components/pages/job-page"
import type { StartTailorResult } from "@/lib/tailor"
import type { Tailored, TailoredResume, TailorRunState } from "@/lib/tailor-shared"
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
const job = jobs.find((j) => j.status === "saved")!
const other = jobs.find((j) => j.id !== job.id)!

const resume = (over: Partial<TailoredResume> = {}): TailoredResume => ({
  id: 11,
  folder: "2026-12-20-acme-engineer",
  madeOn: "2026-12-20",
  madeTime: "2:16 PM",
  present: true,
  sent: false,
  needsAnswers: true,
  keywords: { base: 42, tailored: 42, gained: [], missing: [{ term: "GraphQL", status: "ask" }, { term: "MySQL", status: "never_used" }] },
  questions: [
    { heading: "Questions the job asks", items: ["The job asks: Do you have experience with Go?"] },
    { heading: "Keywords you might have", items: ["GraphQL (required keyword) isn't anywhere in the library."] },
    { heading: "Library additions to consider", items: ["Add the stack to the dashboards bullet."] },
  ],
  ...over,
})

const idle: TailorRunState = { running: false, last: null }

function renderJob(opts: { tailored?: Tailored; state?: TailorRunState; start?: (id: string) => Promise<StartTailorResult>; read?: () => Promise<TailorRunState | null>; page?: React.ReactNode; pathname?: string } = {}) {
  nav.pathname = opts.pathname ?? `/job/${job.id}`
  let current = opts.state ?? idle
  const read = opts.read ?? (async () => current)
  const utils = render(
    <LifecycleProvider jobs={jobs} today={FAKE_TODAY} lastRun={FAKE_RUN} aging={FAKE_SETTINGS.aging} cutoff={FAKE_SETTINGS.cutoff}>
      <TailorProvider start={opts.start ?? (async () => ({ ok: true, state: current }))} read={read}>
        {opts.page ?? <JobPage id={job.id} tailored={opts.tailored} />}
        <ActionToast link={(a) => a.link ?? null} />
      </TailorProvider>
    </LifecycleProvider>,
  )
  return { ...utils, set: (s: TailorRunState) => (current = s) }
}

const section = () => within(screen.getByRole("region", { name: "Tailored resume" }))
const flush = () => act(async () => {})

beforeEach(() => nav.refresh.mockReset())
afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

describe("the Tailored resume section", () => {
  it("before the first run: what it does and an outline Tailor resume button", async () => {
    renderJob({ tailored: { latest: null, sent: null, plan: { kind: "first" } } })
    await flush()
    expect(section().getByText(/one-page resume for this job in about 2 minutes, using only your library/)).toBeInTheDocument()
    expect(section().getByRole("button", { name: "Tailor resume" })).not.toHaveAttribute("aria-disabled")
    expect(screen.queryByRole("link", { name: /Needs answers/ })).not.toBeInTheDocument()
  })

  it("keeps keyboard focus on the button when a run starts", async () => {
    const running: TailorRunState = { running: true, jobId: job.id, company: null, title: null, step: 1, rewrite: null, startedAt: "x", startedTime: "" }
    renderJob({ start: async () => ({ ok: true as const, state: running }) })
    await flush()
    const button = section().getByRole("button", { name: "Tailor resume" })
    button.focus()
    fireEvent.click(button)
    await flush()
    expect(document.activeElement).toBe(section().getByRole("button", { name: "Tailoring…" }))
  })

  it("only suggestions: no chip, no questions, and the suggestions stay closed until asked for", async () => {
    renderJob({ tailored: { latest: resume({ needsAnswers: false, questions: resume().questions.slice(1) }), sent: null, plan: { kind: "replace" } } })
    await flush()
    expect(screen.queryByRole("link", { name: "Needs answers" })).not.toBeInTheDocument()
    expect(section().getByText("No questions. This resume is ready.")).toBeInTheDocument()
    const toggle = section().getByRole("button", { name: "Suggestions (2)" })
    expect(toggle).toHaveAttribute("aria-expanded", "false")
    expect(section().getByText("Library additions to consider")).not.toBeVisible()
    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute("aria-expanded", "true")
    expect(section().getByText("Library additions to consider")).toBeVisible()
    expect(section().getByText(/GraphQL \(required keyword\)/)).toBeVisible()
  })

  it("conditions and questions about the company: shown for the application, no chip, the resume is ready", async () => {
    const items = ["The job asks: Able to travel less than 10%?", "The job asks: Which of our products is your favorite, and why?"]
    renderJob({ tailored: { latest: resume({ needsAnswers: false, questions: [{ heading: "Questions the job asks", items }] }), sent: null, plan: { kind: "replace" } } })
    await flush()
    const s = section()
    expect(screen.queryByRole("link", { name: "Needs answers" })).not.toBeInTheDocument()
    expect(s.getByText("None that would change your resume. It's ready.")).toBeInTheDocument()
    expect(s.getByRole("heading", { name: "For your application" })).toBeInTheDocument()
    expect(s.getByText("Able to travel less than 10%?")).toBeVisible()
    expect(s.getByText("Which of our products is your favorite, and why?")).toBeVisible()
    expect(s.queryByText(/The job asks:/)).not.toBeInTheDocument()
  })

  it("while Claude's usage limit is reached: still tailors by hand, and says it may stop too", async () => {
    const start = vi.fn(async () => ({ ok: true as const, state: idle }))
    renderJob({ start, tailored: { latest: resume(), sent: null, plan: { kind: "replace" } }, state: { ...idle, pause: { until: "2099-01-01T00:00:00.000Z", at: "3:00 PM", known: true, resumes: true } } })
    await flush()
    expect(section().getByText("Claude's usage limit was reached, so this may stop too before it resets (3:00 PM).")).toBeInTheDocument()
    fireEvent.click(section().getByRole("button", { name: "Tailor again" }))
    await flush()
    expect(start).toHaveBeenCalledWith(job.id)
  })

  it("starts a run and shows its step while it goes", async () => {
    const running: TailorRunState = { running: true, jobId: job.id, company: job.company, title: job.title, step: 3, rewrite: 1, startedAt: "x", startedTime: "2:14 PM" }
    const start = vi.fn(async () => ({ ok: true as const, state: running }))
    renderJob({ start })
    await flush()
    fireEvent.click(section().getByRole("button", { name: "Tailor resume" }))
    await flush()
    expect(start).toHaveBeenCalledWith(job.id)
    expect(section().getByText("Step 3 of 6 · Writing the resume · rewrite 1 of 2")).toBeInTheDocument()
    expect(section().getByText(/Started at 2:14 PM\. You can leave this page; it keeps going\./)).toBeInTheDocument()
    expect(section().getByRole("button", { name: "Tailoring…" })).toHaveAttribute("aria-disabled", "true")
  })

  it("while another job is tailoring: disabled, naming it, with a link", async () => {
    renderJob({ state: { running: true, jobId: other.id, company: other.company, title: other.title, step: 2, rewrite: null, startedAt: "x", startedTime: "2:14 PM" } })
    await flush()
    expect(section().getByRole("button", { name: "Tailor resume" })).toHaveAttribute("aria-disabled", "true")
    fireEvent.click(section().getByRole("button", { name: "Tailor resume" })) // does nothing
    expect(section().getByText(new RegExp(`One at a time: tailoring ${other.title} at ${other.company} · Step 2 of 6`))).toBeInTheDocument()
    expect(section().getByRole("link", { name: "Open that job" })).toHaveAttribute("href", `/job/${other.id}#tailor`)
  })

  it("done: the PDF, keyword match base vs tailored, missing keywords by why, the questions and the chip", async () => {
    renderJob({ tailored: { latest: resume(), sent: null, plan: { kind: "replace" } } })
    await flush()
    const s = section()
    expect(s.getByRole("link", { name: /Open resume PDF/ })).toHaveAttribute("href", "/api/tailor/pdf/11")
    expect(s.getByRole("link", { name: /Open resume PDF/ })).toHaveAttribute("target", "_blank")
    expect(s.getByText("Made Dec 20 at 2:16 PM")).toBeInTheDocument()
    expect(s.getByText("Same as your base resume.")).toBeInTheDocument()
    expect(s.getByText("No keywords gained.")).toBeInTheDocument()
    expect(s.getByText("You might have these · see Suggestions below")).toBeInTheDocument()
    expect(s.getByText("Your library says you've never used these")).toBeInTheDocument()
    expect(s.getByRole("heading", { name: /Questions to answer/ })).toHaveTextContent("Questions to answer1") // suggestions aren't counted
    expect(s.getByRole("button", { name: "Suggestions (2)" })).toBeInTheDocument()
    expect(s.getByText("Tailoring again replaces this resume.")).toBeInTheDocument()
    expect(s.getByRole("button", { name: "Tailor again" })).not.toHaveAttribute("aria-disabled")
    expect(screen.getByRole("link", { name: "Needs answers" })).toHaveAttribute("href", "#tailor-questions")
  })

  it("after applying: says it makes a new copy, and links the one you sent", async () => {
    renderJob({ tailored: { latest: resume({ sent: true }), sent: null, plan: { kind: "new-copy", appliedOn: "2026-12-20" } } })
    await flush()
    expect(section().getByText("You applied on Dec 20, so this makes a new copy. The one you sent stays as it was.")).toBeInTheDocument()
    cleanup()
    renderJob({ tailored: { latest: resume({ id: 12 }), sent: resume({ id: 11, sent: true }), plan: { kind: "replace-copy" } } })
    await flush()
    expect(section().getByText("Tailoring again replaces the copy made after you applied. The one you sent stays as it was.")).toBeInTheDocument()
    expect(section().getByRole("link", { name: /Open the one you sent/ })).toHaveAttribute("href", "/api/tailor/pdf/11")
  })

  it.each([
    [{ kind: "fact_check" as const, message: "", failures: [{ claimId: "summary", text: "Led a team of 5", problem: "No team lead role." }], questions: ["Did you lead a team?"], dropped: [] }, 3, ["The fact check stopped it", "Led a team of 5", "No team lead role.", "Did you lead a team?", "Nothing was written. Answer these in your library, then tailor again."]],
    [{ kind: "too_long" as const, message: "", failures: [], questions: [], dropped: ["team/dashboards"] }, 4, ["It won't fit on one page", "team/dashboards", "Make room: take a project off, or shorten the summary"]],
    [{ kind: "busy" as const, message: "tailor: a tailor run is already going (for Acme (US)); wait for it to finish", failures: [], questions: [], dropped: [] }, 5, ["Another tailor run is already going", "It was tailoring Acme (US). Tailor this one once it finishes."]],
    [{ kind: "error" as const, message: "the claude command isn't on PATH (install Claude Code)", failures: [], questions: [], dropped: [] }, 1, ["Tailoring didn't finish", "the claude command isn't on PATH (install Claude Code)", "Details in data/logs/last-tailor.log"]],
    [{ kind: "crashed" as const, message: "", failures: [], questions: [], dropped: [] }, null, ["Tailoring stopped unexpectedly"]],
  ])("an error says what stopped it (%#), above the last resume", async (failure, exitCode, texts) => {
    renderJob({
      tailored: { latest: resume(), sent: null, plan: { kind: "replace" } },
      state: { running: false, last: { jobId: job.id, company: job.company, title: job.title, startedAt: "x", finishedTime: null, exitCode, failure } },
    })
    await flush()
    const alert = within(section().getByRole("alert"))
    for (const t of texts) expect(alert.getByText(new RegExp(t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")))).toBeInTheDocument()
    expect(section().getByText("Your last resume, from Dec 20")).toBeInTheDocument()
  })

  it("an error on another job isn't shown here", async () => {
    renderJob({
      state: { running: false, last: { jobId: other.id, company: null, title: null, startedAt: "x", finishedTime: null, exitCode: 1, failure: { kind: "error", message: "boom", failures: [], questions: [], dropped: [] } } },
    })
    await flush()
    expect(section().queryByRole("alert")).not.toBeInTheDocument()
  })
})

describe("following a run", () => {
  const running = (id: string): TailorRunState => ({ running: true, jobId: id, company: "Acme", title: "Engineer", step: 5, rewrite: null, startedAt: "x", startedTime: "2:14 PM" })
  const done = (id: string, exitCode: number): TailorRunState => ({
    running: false,
    last: { jobId: id, company: "Acme", title: "Engineer", startedAt: "x", finishedTime: "2:16 PM", exitCode, failure: exitCode ? { kind: "error", message: "", failures: [], questions: [], dropped: [] } : null },
  })

  it("on the job's own page, the section reloads in place without a toast", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] })
    const r = renderJob({ state: running(job.id) })
    await flush()
    r.set(done(job.id, 0))
    await act(async () => vi.advanceTimersByTime(2000))
    expect(nav.refresh).toHaveBeenCalled()
    expect(screen.getByRole("status")).not.toHaveTextContent("Tailored")
  })

  it("elsewhere, a toast says it's ready, with a link to the job", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] })
    const r = renderJob({ state: running(job.id), page: <p>Home</p>, pathname: "/" })
    await flush()
    r.set(done(job.id, 0))
    await act(async () => vi.advanceTimersByTime(2000))
    expect(screen.getByRole("status")).toHaveTextContent("Tailored · Acme's resume is ready")
    expect(within(screen.getByRole("status")).getByRole("link", { name: "Open job" })).toHaveAttribute("href", `/job/${job.id}#tailor`)
  })

  it("elsewhere, a failed run gets a warning toast", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] })
    const r = renderJob({ state: running(job.id), page: <p>Home</p>, pathname: "/" })
    await flush()
    r.set(done(job.id, 4))
    await act(async () => vi.advanceTimersByTime(2000))
    expect(screen.getByRole("status")).toHaveTextContent("Tailoring didn't finish · Acme")
  })

  it("a start that fails says why", async () => {
    renderJob({ start: async () => ({ ok: false, busy: false, error: "couldn't find uv (set JOB_TRACKER_UV to its full path)" }) })
    await flush()
    fireEvent.click(section().getByRole("button", { name: "Tailor resume" }))
    await flush()
    expect(section().getByText(/Couldn't start: couldn't find uv/)).toBeInTheDocument()
  })
})
