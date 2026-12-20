import { act, fireEvent, render, screen, within } from "@testing-library/react"
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest"

import { LifecycleProvider, type LifecycleWrites } from "@/components/app/lifecycle-provider"
import { describeRun, finishedNotice, percentOf, RunProvider, useRun, useRunProgress } from "@/components/app/run-provider"
import { Shell } from "@/components/app/shell"
import { Applications } from "@/components/pages/applications"
import { Home } from "@/components/pages/home"
import { JobPage } from "@/components/pages/job-page"
import { NewMatches } from "@/components/pages/new-matches"
import { SettingsPage } from "@/components/pages/settings"
import { Styleguide } from "@/components/pages/styleguide"
import { ToApply } from "@/components/pages/to-apply"
import { formatLongDate } from "@/lib/format"
import type { Job, Resume, RunInfo, RunState, Settings, SourceInfo } from "@/lib/types"

import { FAKE_JOBS, FAKE_RESUME, FAKE_RUN, FAKE_SETTINGS, FAKE_SOURCES, FAKE_TODAY } from "./fixtures/fake-data"

const nav = vi.hoisted(() => ({ pathname: "/", search: "", push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }))
// One router object, as in Next.js (a new one per call would make every callback that uses it change).
const router = vi.hoisted(() => ({
  push: (...a: unknown[]) => nav.push(...a),
  replace: (...a: unknown[]) => nav.replace(...a),
  refresh: (...a: unknown[]) => nav.refresh(...a),
  back: () => {},
  prefetch: () => {},
}))
// jsdom can't scroll: the hold is checked on its own in keep-scroll.test.ts; here, only when it's used.
const hold = vi.hoisted(() => ({ start: vi.fn(), settle: vi.fn(), stop: vi.fn() }))
vi.mock("@/components/app/keep-scroll", () => ({
  holdScroll: () => {
    hold.start()
    return { settle: hold.settle, stop: hold.stop }
  },
}))
vi.mock("next/navigation", () => ({
  usePathname: () => nav.pathname,
  useSearchParams: () => new URLSearchParams(nav.search),
  useRouter: () => router,
}))

let jobs: Job[], settings: Settings, today: string, lastRun: RunInfo, sources: SourceInfo[], resume: Resume

beforeAll(() => {
  ;[jobs, settings, today, lastRun, sources, resume] = [structuredClone(FAKE_JOBS).sort((a, b) => b.score - a.score), FAKE_SETTINGS, FAKE_TODAY, FAKE_RUN, FAKE_SOURCES, FAKE_RESUME]
  // jsdom has no ResizeObserver (the timeline measures its width).
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver
})

beforeEach(() => {
  nav.pathname = "/"
  nav.search = ""
  nav.push.mockReset()
  nav.replace.mockReset()
})

function renderApp(page: React.ReactNode, pathname = "/", search = "", writes?: LifecycleWrites, list: Job[] = jobs) {
  nav.pathname = pathname
  nav.search = search
  return render(
    <LifecycleProvider jobs={list} today={today} lastRun={lastRun} aging={settings.aging} cutoff={settings.cutoff} writes={writes}>
      <RunProvider schedule={{ on: true, time: "7:00 AM" }} jobs={list}>
        <Shell>{page}</Shell>
      </RunProvider>
    </LifecycleProvider>,
  )
}

describe("every page renders its heading", () => {
  it.each([
    ["Today", () => <Home />, "/"],
    ["New matches", () => <NewMatches />, "/new"],
    ["To apply", () => <ToApply />, "/to-apply"],
    ["Applications", () => <Applications />, "/applications"],
    ["Settings", () => <SettingsPage filters={settings.filters} sources={sources} resume={resume} />, "/settings"],
    ["Styleguide", () => <Styleguide />, "/styleguide"],
  ])("%s", (title, page, path) => {
    renderApp(page(), path)
    expect(screen.getByRole("heading", { level: 1, name: title })).toBeInTheDocument()
  })
})

describe("Save with Undo", () => {
  it("moves a job to To apply and back, and says so", () => {
    renderApp(<Home />)
    const best = screen.getByRole("region", { name: "Best new matches" })
    const rowLinks = () => within(best).getAllByRole("link").map((a) => a.getAttribute("href")).filter((h) => h?.startsWith("/job/"))
    const first = rowLinks()[0]
    const numbers = screen.getByRole("navigation", { name: "Your job search, step by step" })
    const toApplyCount = () => Number(within(numbers).getByRole("link", { name: /^To apply/ }).textContent?.match(/\d+/)?.[0])
    const toApplyBefore = toApplyCount()

    fireEvent.click(within(best).getAllByRole("button", { name: /^Save/ })[0])
    const status = screen.getByRole("status")
    expect(status).toHaveTextContent("Saved · moved to To apply")
    expect(rowLinks()).not.toContain(first)
    expect(toApplyCount()).toBe(toApplyBefore + 1)

    act(() => {
      fireEvent.keyDown(window, { key: "z", metaKey: true })
    })
    expect(status).toHaveTextContent("Undone · back in New matches")
    expect(rowLinks()[0]).toBe(first)
  })
})

describe("job page stepping", () => {
  it("links from a filtered list carry the filter", () => {
    const data = jobs.filter((j) => j.status === "new" && j.family === "data")
    renderApp(<NewMatches />, "/new", "family=data")
    const firstLink = screen.getAllByRole("link").find((a) => a.getAttribute("href")?.startsWith("/job/"))!
    expect(firstLink.getAttribute("href")).toContain("family=data")
    const id = decodeURIComponent(firstLink.getAttribute("href")!.split("?")[0].replace("/job/", ""))
    expect(data.some((j) => j.id === id)).toBe(true)
  })

  it("Mark as applied & next on a job opened from To apply", () => {
    const saved = jobs.filter((j) => j.status === "saved")
    renderApp(<JobPage id={saved[0].id} />, `/job/${saved[0].id}`, "from=to-apply")
    expect(screen.getByRole("navigation", { name: "Jobs in To apply" })).toHaveTextContent(new RegExp(`\\d+ of ${saved.length} in To apply`))
    fireEvent.click(screen.getByRole("button", { name: /Mark as applied & next/ }))
    expect(screen.getByRole("status")).toHaveTextContent("Marked as applied · moved to Applications")
    expect(nav.push).toHaveBeenCalledWith(expect.stringMatching(/^\/job\/.+\?from=to-apply$/), { scroll: true })
  })
})

describe("Stepping through one stage of Applications", () => {
  it("keeps the stage, and names the new stage when a job moves on", () => {
    const interviewing = jobs.filter((j) => j.status === "interviewing")
    const job = interviewing[0]
    renderApp(<JobPage id={job.id} />, `/job/${job.id}`, "from=applications&stage=interviewing")
    const bar = screen.getByRole("navigation", { name: "Jobs in Applications · Interviewing" })
    expect(bar).toHaveTextContent(new RegExp(`\\d+ of ${interviewing.length} in Applications · Interviewing`))
    expect(screen.getByRole("link", { name: /Back to Applications · Interviewing/ })).toHaveAttribute("href", "/applications?stage=interviewing")

    fireEvent.click(screen.getByRole("button", { name: /Move to Offer/ }))
    expect(screen.getByRole("link", { name: "Applications · Offer" })).toHaveAttribute("href", "/applications?stage=offer")
  })

  it("ignores a stage on a list it doesn't belong to", () => {
    const saved = jobs.filter((j) => j.status === "saved")
    renderApp(<JobPage id={saved[0].id} />, `/job/${saved[0].id}`, "from=to-apply&stage=offer")
    expect(screen.getByRole("navigation", { name: "Jobs in To apply" })).toHaveTextContent(new RegExp(`of ${saved.length} in To apply`))
  })
})

describe("Did you apply? check-in", () => {
  it("asks on return and Yes moves the job to Applications", () => {
    const saved = jobs.find((j) => j.status === "saved")!
    const open = vi.spyOn(window, "open").mockReturnValue(null)
    renderApp(<JobPage id={saved.id} />, `/job/${saved.id}`)
    fireEvent.click(screen.getByRole("button", { name: /Open posting to apply/ }))
    expect(open).toHaveBeenCalledWith(saved.url, "_blank", "noopener,noreferrer")
    act(() => {
      window.dispatchEvent(new Event("focus"))
    })
    const question = screen.getByRole("region", { name: new RegExp(`Did you apply to ${saved.title}`) })
    fireEvent.click(within(question).getByRole("button", { name: "Yes, applied" }))
    expect(screen.getByRole("status")).toHaveTextContent("Marked as applied")
    open.mockRestore()
  })
})

describe("Role filter", () => {
  it("lists All roles and only the families that have jobs, with new-match counts", async () => {
    renderApp(<NewMatches />, "/new")
    const trigger = screen.getByRole("combobox", { name: "Role" })
    expect(trigger).toHaveTextContent("All roles")
    fireEvent.click(trigger)
    const options = await screen.findAllByRole("option")
    expect(options.map((o) => o.textContent?.replace(/\d+$/, ""))).toEqual(["All roles", "Software", "Data"])
  })

  it("shows the chosen family even with nothing in it, and offers all roles", () => {
    renderApp(<NewMatches />, "/new", "family=ai_ml")
    expect(screen.getByRole("combobox", { name: "Role" })).toHaveTextContent("AI & ML")
    expect(screen.getByText("No new AI & ML matches right now.")).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "Show all roles" })).toHaveAttribute("href", "/new")
  })

  it("drops an unknown family from the URL", () => {
    renderApp(<NewMatches />, "/new", "family=marketing")
    expect(screen.getByRole("combobox", { name: "Role" })).toHaveTextContent("All roles")
    expect(nav.replace).toHaveBeenCalledWith("/new", { scroll: false })
  })
})

describe("Saving", () => {
  const ok = async () => ({ ok: true as const })
  const writesWith = (saveStatus: LifecycleWrites["saveStatus"]): LifecycleWrites => ({
    saveStatus,
    undoActions: vi.fn(ok),
    saveOpened: vi.fn(ok),
    saveNotYet: vi.fn(ok),
    saveSettings: vi.fn(ok),
  })

  it("sends Save to the database with the move it made", () => {
    const saveStatus = vi.fn(ok)
    renderApp(<Home />, "/", "", writesWith(saveStatus))
    const best = screen.getByRole("region", { name: "Best new matches" })
    fireEvent.click(within(best).getAllByRole("button", { name: /^Save/ })[0])
    expect(saveStatus).toHaveBeenCalledWith(expect.objectContaining({ from: "new", to: "saved", actionId: expect.stringMatching(/^[0-9a-f-]{36}$/) }))
  })

  it("puts the job back and says so when the database refuses", async () => {
    const saveStatus = vi.fn(async () => ({ ok: false as const, error: "the database is busy with a run" }))
    renderApp(<Home />, "/", "", writesWith(saveStatus))
    const best = screen.getByRole("region", { name: "Best new matches" })
    const first = within(best).getAllByRole("link").find((a) => a.getAttribute("href")?.startsWith("/job/"))!.getAttribute("href")
    fireEvent.click(within(best).getAllByRole("button", { name: /^Save/ })[0])
    expect(await screen.findByText(/Couldn't save/)).toBeInTheDocument()
    expect(screen.getByRole("status")).toHaveTextContent("the database is busy with a run · it's back in New matches")
    expect(within(best).getAllByRole("link").map((a) => a.getAttribute("href"))).toContain(first)
  })
})

describe("Settings", () => {
  it("shows experience, places, remote and sources read-only, and saves the cutoff", async () => {
    const saveSettings = vi.fn(async () => ({ ok: true as const }))
    const ok = async () => ({ ok: true as const })
    renderApp(<SettingsPage filters={settings.filters} sources={sources} resume={resume} />, "/settings", "", {
      saveStatus: ok,
      undoActions: ok,
      saveOpened: ok,
      saveNotYet: ok,
      saveSettings,
    })
    expect(screen.getAllByText(/Not used yet/)).toHaveLength(2)
    expect(screen.queryByText("Kinds of role")).not.toBeInTheDocument()
    for (const sw of screen.getAllByRole("switch", { name: /^Check .+ every morning$/ })) expect(sw).toHaveAttribute("aria-disabled", "true")
    expect(screen.getByRole("switch", { name: "Check every morning" })).not.toHaveAttribute("aria-disabled", "true")
    const hide = screen.getByLabelText("Hide after")
    fireEvent.change(hide, { target: { value: "20" } })
    fireEvent.blur(hide)
    await vi.waitFor(() => expect(saveSettings).toHaveBeenCalledWith(expect.objectContaining({ aging: { olderAfterDays: 3, hideAfterDays: 20 } })), { timeout: 2000 })
  })
})

describe("Refresh", () => {
  type Finished = Extract<RunState, { running: false }>
  const idle: Finished = { running: false, last: null }
  const going: RunState = { running: true, kind: "collect", startedAt: "2026-12-18T14:02:00+00:00", startedTime: "7:02 AM", stage: "boards", done: 23, total: 79 }
  const done = (over: Partial<NonNullable<Finished["last"]>> = {}): Finished => ({
    running: false,
    last: { kind: "collect", startedAt: going.startedAt, finishedTime: "7:09 AM", exitCode: 0, runId: 5, runStatus: "ok", runError: null, ...over },
  })

  function setup({ first = idle as RunState, schedule = { on: true, time: "7:00 AM" } } = {}) {
    hold.start.mockReset()
    hold.settle.mockReset()
    let next: RunState = first
    const read = vi.fn(async () => next)
    const startRefresh = vi.fn(async () => ({ ok: true as const, state: going }))
    const setDailyRun = vi.fn(async (on: boolean) => ({ ok: true as const, schedule: { on, time: "7:00 AM" }, warning: null }))
    const tree = (list: Job[]) => (
      <LifecycleProvider jobs={list} today={today} lastRun={lastRun} aging={settings.aging} cutoff={settings.cutoff}>
        <RunProvider schedule={schedule} jobs={list} writes={{ startRefresh, setDailyRun }} read={read}>
          <Shell>
            <SettingsPage filters={settings.filters} sources={sources} resume={resume} />
          </Shell>
        </RunProvider>
      </LifecycleProvider>
    )
    nav.pathname = "/settings"
    const view = render(tree(jobs))
    return { read, startRefresh, setDailyRun, rerender: (list: Job[]) => view.rerender(tree(list)), finish: (s: RunState) => (next = s) }
  }
  const focus = () => act(() => void window.dispatchEvent(new Event("focus")))
  const refreshButton = () => screen.getByRole("button", { name: /^Refresh/ })

  it("starts a run, shows its progress, and reports new matches when it's done", async () => {
    const t = setup()
    await vi.waitFor(() => expect(t.read).toHaveBeenCalled())
    fireEvent.click(refreshButton())
    await vi.waitFor(() => expect(screen.getByRole("button", { name: "Refreshing" })).toBeInTheDocument())
    expect(t.startRefresh).toHaveBeenCalledTimes(1)
    expect((await screen.findAllByText(/Checking boards · 23 of 79/)).length).toBeGreaterThan(0)

    t.finish(done())
    await focus()
    await vi.waitFor(() => expect(nav.refresh).toHaveBeenCalled())
    // The page is held where it is from just before the reload…
    expect(hold.start).toHaveBeenCalledTimes(1)
    expect(hold.settle).not.toHaveBeenCalled()
    // The fresh page data brings one new job that lands in New matches.
    const fresh: Job = { ...structuredClone(jobs.find((j) => j.status === "new" && j.score >= 90 && !j.repostOf)!), id: "999", title: "Brand New Role" }
    act(() => t.rerender([...jobs, fresh]))
    // …until a moment after the new lists are in.
    expect(hold.settle).toHaveBeenCalledTimes(1)
    const toast = await screen.findByRole("status")
    await vi.waitFor(() => expect(toast).toHaveTextContent("Refreshed · 1 new match"))
    expect(within(toast).getByRole("link", { name: "Open New matches" })).toHaveAttribute("href", "/new")
  })

  it("says a run is already going instead of starting another", async () => {
    const t = setup({ first: going })
    await vi.waitFor(() => expect(screen.getByRole("button", { name: "Refreshing" })).toBeInTheDocument())
    fireEvent.click(screen.getByRole("button", { name: "Refreshing" }))
    expect(await screen.findByRole("status")).toHaveTextContent("Already refreshing · started at 7:02 AM")
    expect(t.startRefresh).not.toHaveBeenCalled()
  })

  it("says so when the run fails", async () => {
    const t = setup({ first: going })
    await vi.waitFor(() => expect(screen.getByRole("button", { name: "Refreshing" })).toBeInTheDocument())
    t.finish(done({ exitCode: 1, runStatus: "failed", runError: "interrupted" }))
    await focus()
    await vi.waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("The check didn't finish · the run was stopped before it finished"))
  })

  it("turns the daily check off and says so", async () => {
    const t = setup()
    fireEvent.click(screen.getByRole("switch", { name: "Check every morning" }))
    await vi.waitFor(() => expect(t.setDailyRun).toHaveBeenCalledWith(false))
    await vi.waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Daily check off · use Refresh to check"))
    expect(screen.getByText(/Off: nothing checks on its own/)).toBeInTheDocument()
  })

  it("has no run button of its own in Settings: Refresh in the top bar is the one way to check", () => {
    setup()
    expect(screen.queryByRole("button", { name: /Check all sources now|Checking…/ })).not.toBeInTheDocument()
    expect(screen.queryByText(/Takes about 10 minutes/)).not.toBeInTheDocument()
    expect(screen.getByRole("switch", { name: "Check every morning" })).toBeInTheDocument()
    expect(screen.getAllByRole("button", { name: /^Refresh/ })).toHaveLength(1)
  })

  it("shows how each source did on the last check", () => {
    setup()
    expect(screen.getByText(/2 of 25 boards didn't answer/)).toBeInTheDocument()
    expect(screen.getByText("Northwind: HTTP 503")).toBeInTheDocument()
    expect(screen.getByText(/all 61 boards answered/)).toBeInTheDocument()
    expect(screen.queryByText(/Coming later: checking/)).not.toBeInTheDocument()
  })
})

describe("polling during a run", () => {
  const at = (done: number): RunState => ({ running: true, kind: "collect", startedAt: "2026-12-18T14:02:00+00:00", startedTime: "7:02 AM", stage: "boards", done, total: 79 })
  const renders = { run: 0, progress: 0 }
  function RunReader() {
    useRun()
    renders.run++
    return null
  }
  function ProgressReader() {
    const { progressText } = useRunProgress()
    renders.progress++
    return <p>{progressText}</p>
  }

  it("redraws only what shows the progress, and nothing when a poll brings nothing new", async () => {
    let next = at(23)
    const read = vi.fn(async () => next)
    render(
      <LifecycleProvider jobs={jobs} today={today} lastRun={lastRun} aging={settings.aging} cutoff={settings.cutoff}>
        <RunProvider schedule={{ on: true, time: "7:00 AM" }} jobs={jobs} writes={{ startRefresh: vi.fn(), setDailyRun: vi.fn() }} read={read}>
          <RunReader />
          <ProgressReader />
        </RunProvider>
      </LifecycleProvider>,
    )
    const poll = () => act(async () => void window.dispatchEvent(new Event("focus")))
    await screen.findByText("Checking boards · 23 of 79")
    const before = { ...renders }

    // The same answer again: nothing re-renders.
    await poll()
    await poll()
    expect(renders).toEqual(before)

    // A new count: the progress readers redraw, the rest (pages, Settings, Refresh) don't.
    next = at(24)
    await poll()
    await screen.findByText("Checking boards · 24 of 79")
    expect(renders.run).toBe(before.run)
    expect(renders.progress).toBeGreaterThan(before.progress)
  })

  it("keeps the top bar's fill element while it counts, so it glides instead of starting over", async () => {
    let next = at(10)
    const read = vi.fn(async () => next)
    nav.pathname = "/new"
    render(
      <LifecycleProvider jobs={jobs} today={today} lastRun={lastRun} aging={settings.aging} cutoff={settings.cutoff}>
        <RunProvider schedule={{ on: true, time: "7:00 AM" }} jobs={jobs} writes={{ startRefresh: vi.fn(), setDailyRun: vi.fn() }} read={read}>
          <Shell>
            <NewMatches />
          </Shell>
        </RunProvider>
      </LifecycleProvider>,
    )
    const fill = () => document.querySelector("header [data-slot=progress-indicator]")
    await vi.waitFor(() => expect(fill()).not.toBeNull())
    const first = fill()
    next = at(40)
    await act(async () => void window.dispatchEvent(new Event("focus")))
    await vi.waitFor(() => expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "51"))
    expect(fill()).toBe(first)
  })
})

describe("run wording", () => {
  it("names each stage", () => {
    const base = { running: true as const, kind: "collect" as const, startedAt: "", startedTime: "", done: null, total: null }
    expect(describeRun({ ...base, stage: "indeed" })).toBe("Searching Indeed")
    expect(describeRun({ ...base, stage: "scoring" })).toBe("Scoring matches")
    expect(describeRun({ ...base, stage: "boards", done: 90, total: 79 })).toBe("Checking boards · 79 of 79")
    expect(describeRun({ ...base, kind: "score-only", stage: "scoring" })).toBe("Re-scoring your matches")
    expect(describeRun({ running: false, last: null })).toBeNull()
    expect(percentOf({ ...base, stage: "boards", done: 20, total: 80 })).toBe(25)
    expect(percentOf({ ...base, stage: "indeed" })).toBeNull()
  })

  it("words the end of a run", () => {
    const last = { kind: "collect" as const, startedAt: "x", finishedTime: "7:09 AM", exitCode: 0, runId: 1, runStatus: "partial" as const, runError: null }
    expect(finishedNotice(last, 0)).toMatchObject({
      kind: "refreshed",
      where: "no new matches",
      detail: "Some boards didn't answer · see Settings",
      link: { label: "Open Settings", href: "/settings#sources" },
    })
    expect(finishedNotice(last, 0, false).headline).toBe("Check finished")
    expect(finishedNotice({ ...last, exitCode: null }, null)).toMatchObject({ kind: "failed", where: "the run stopped unexpectedly" })
    expect(finishedNotice({ ...last, kind: "score-only", runStatus: null }, 3)).toMatchObject({ headline: "Re-scored", link: null })
  })
})

describe("Refresh races", () => {
  it("follows the run that won the start, reloads, and doesn't claim it never started", async () => {
    const other: RunState = { running: true, kind: "collect", startedAt: "2026-12-18T14:00:00+00:00", startedTime: "7:00 AM", stage: "indeed", done: null, total: null }
    const spawned: RunState = { running: true, kind: "collect", startedAt: "2026-12-18T14:00:05+00:00", startedTime: "7:00 AM", stage: "starting", done: null, total: null }
    let next: RunState = { running: false, last: null }
    const read = vi.fn(async () => next)
    const startRefresh = vi.fn(async () => ({ ok: true as const, state: spawned }))
    const setDailyRun = vi.fn()
    nav.pathname = "/settings"
    render(
      <LifecycleProvider jobs={jobs} today={today} lastRun={lastRun} aging={settings.aging} cutoff={settings.cutoff}>
        <RunProvider schedule={{ on: false, time: "7:00 AM" }} jobs={jobs} writes={{ startRefresh, setDailyRun }} read={read}>
          <Shell>
            <SettingsPage filters={settings.filters} sources={sources} resume={resume} />
          </Shell>
        </RunProvider>
      </LifecycleProvider>,
    )
    await vi.waitFor(() => expect(read).toHaveBeenCalled())
    fireEvent.click(screen.getByRole("button", { name: /^Refresh/ }))
    await vi.waitFor(() => expect(startRefresh).toHaveBeenCalled())
    next = other // the daily run took the lock first; ours exited
    await act(async () => void window.dispatchEvent(new Event("focus")))
    await screen.findAllByText(/Searching Indeed/)
    nav.refresh.mockReset()
    next = { running: false, last: { kind: "collect", startedAt: other.startedAt, finishedTime: "7:08 AM", exitCode: 0, runId: 6, runStatus: "ok", runError: null } }
    await act(async () => void window.dispatchEvent(new Event("focus")))
    await vi.waitFor(() => expect(nav.refresh).toHaveBeenCalled())
    expect(screen.queryByText(/didn't start/)).not.toBeInTheDocument()
  })
})

describe("A run nobody watched", () => {
  it("is still reported when it started and finished between two reads (the 7am run, tab left open)", async () => {
    const yesterday = { kind: "collect" as const, startedAt: "2026-12-17T14:00:00+00:00", finishedTime: "7:08 AM", exitCode: 0, runId: 4, runStatus: "ok" as const, runError: null }
    let next: RunState = { running: false, last: yesterday }
    const read = vi.fn(async () => next)
    nav.pathname = "/settings"
    nav.refresh.mockReset()
    render(
      <LifecycleProvider jobs={jobs} today={today} lastRun={lastRun} aging={settings.aging} cutoff={settings.cutoff}>
        <RunProvider schedule={{ on: true, time: "7:00 AM" }} jobs={jobs} writes={{ startRefresh: vi.fn(), setDailyRun: vi.fn() }} read={read}>
          <Shell>
            <SettingsPage filters={settings.filters} sources={sources} resume={resume} />
          </Shell>
        </RunProvider>
      </LifecycleProvider>,
    )
    await vi.waitFor(() => expect(read).toHaveBeenCalled())
    expect(nav.refresh).not.toHaveBeenCalled() // an old finished run on load isn't news
    next = { running: false, last: { ...yesterday, startedAt: "2026-12-18T14:00:00+00:00", runId: 5 } }
    await act(async () => void window.dispatchEvent(new Event("focus")))
    await vi.waitFor(() => expect(nav.refresh).toHaveBeenCalled())
  })
})

describe("Home", () => {
  it("dates the heading without the last-checked time (that sits by Refresh)", () => {
    renderApp(<Home />)
    const dateLine = screen.getByText(formatLongDate(today))
    expect(dateLine.textContent).toBe(formatLongDate(today))
    expect(dateLine.textContent).not.toMatch(/checked/i)
  })

  it("links to every application", () => {
    renderApp(<Home />)
    const block = screen.getByRole("region", { name: "Where your applications stand" })
    expect(within(block).getByRole("link", { name: /^See all \d+/ })).toBeInTheDocument()
    expect(within(block).getByText(/furthest along/)).toBeInTheDocument()
  })

  it("hides See all and the count note when there are no applications", () => {
    const none = jobs.filter((j) => j.status === "new" || j.status === "saved" || j.status === "skipped")
    renderApp(<Home />, "/", "", undefined, none)
    const block = screen.getByRole("region", { name: "Where your applications stand" })
    expect(within(block).getByText("No applications yet")).toBeInTheDocument()
    expect(within(block).queryByRole("link", { name: /See all/ })).toBeNull()
    expect(within(block).queryByText(/furthest along/)).toBeNull()
  })
})
