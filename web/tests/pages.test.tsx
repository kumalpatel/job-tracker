import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest"

import { LifecycleProvider, type LifecycleWrites } from "@/components/app/lifecycle-provider"
import { noteVisit, resetHistory } from "@/components/app/nav-history"
import { describeRun, finishedNotice, RunProvider, useRun, useRunProgress } from "@/components/app/run-provider"
import { Shell } from "@/components/app/shell"
import { Applications } from "@/components/pages/applications"
import { Home } from "@/components/pages/home"
import { JobPage } from "@/components/pages/job-page"
import { NewMatches, WorthMoving } from "@/components/pages/new-matches"
import { SettingsPage } from "@/components/pages/settings"
import { Styleguide } from "@/components/pages/styleguide"
import { ToApply } from "@/components/pages/to-apply"
import { formatLongDate } from "@/lib/format"
import type { WriteResult } from "@/lib/actions"
import { NO_OVERVIEW } from "@/lib/overview-shared"
import type { Job, Resume, RunInfo, RunState, Settings, SourceInfo } from "@/lib/types"

import { FAKE_JOBS, FAKE_RESUME, FAKE_RUN, FAKE_SETTINGS, FAKE_SOURCES, FAKE_TODAY } from "./fixtures/fake-data"

/** The timeline never reads it. */
const NOTHING_STORED = Promise.resolve(NO_OVERVIEW)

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
  resetHistory()
  nav.pathname = "/"
  nav.search = ""
  nav.push.mockReset()
  nav.replace.mockReset()
})

function renderApp(page: React.ReactNode, pathname = "/", search = "", writes?: LifecycleWrites, list: Job[] = jobs, strict = false) {
  nav.pathname = pathname
  nav.search = search
  return render(
    <LifecycleProvider jobs={list} today={today} lastRun={lastRun} aging={settings.aging} cutoff={settings.cutoff} writes={writes}>
      <RunProvider schedule={{ on: true, time: "7:00 AM" }} jobs={list}>
        <Shell>{page}</Shell>
      </RunProvider>
    </LifecycleProvider>,
    { reactStrictMode: strict },
  )
}

describe("every page renders its heading", () => {
  it.each([
    ["Today", () => <Home />, "/"],
    ["New matches", () => <NewMatches />, "/new"],
    ["To apply", () => <ToApply />, "/to-apply"],
    ["Applications", () => <Applications overview={NOTHING_STORED} />, "/applications"],
    ["Settings", () => <SettingsPage filters={settings.filters} passing={settings.passing} sources={sources} resume={resume} />, "/settings"],
    ["Styleguide", () => <Styleguide />, "/styleguide"],
  ])("%s", (title, page, path) => {
    renderApp(page(), path)
    expect(screen.getByRole("heading", { level: 1, name: title })).toBeInTheDocument()
  })
})

describe("About you in the top bar", () => {
  const show = (pathname: string, factNeeded?: boolean) => {
    nav.pathname = pathname
    render(
      <LifecycleProvider jobs={jobs} today={today} lastRun={lastRun} aging={settings.aging} cutoff={settings.cutoff}>
        <RunProvider schedule={{ on: true, time: "7:00 AM" }} jobs={jobs}>
          <Shell factNeeded={factNeeded === undefined ? undefined : { needed: factNeeded }}>page</Shell>
        </RunProvider>
      </LifecycleProvider>,
    )
    return { about: screen.getByRole("link", { name: "About you" }), gear: screen.getByRole("link", { name: "Settings" }) }
  }

  it("shows a dot only while a saved job needs a fact, and says so to screen readers", () => {
    const { about } = show("/", true)
    expect(about.querySelector(".bg-warning")).toBeInTheDocument()
    expect(about).toHaveAccessibleDescription("A saved job needs a fact that isn't set.")
    cleanup()
    const none = show("/", false).about
    expect(none.querySelector(".bg-warning")).toBeNull()
    expect(none).not.toHaveAttribute("aria-describedby")
  })

  it("looks the same as the gear, selected or not", () => {
    const on = show("/about-you")
    const [aboutOn, gearOff] = [on.about.className, on.gear.className]
    expect(on.about).toHaveAttribute("aria-current", "page")
    expect(on.gear).not.toHaveAttribute("aria-current")
    cleanup()
    const off = show("/settings")
    expect(off.gear.className).toBe(aboutOn)
    expect(off.about.className).toBe(gearOff)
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

describe("Applications groups", () => {
  const heading = (name: string) => screen.queryByRole("heading", { level: 3, name: new RegExp(`^${name}`) })
  const onlyApplied = () => jobs.filter((j) => !["offer", "interviewing"].includes(j.status))

  it("leaves out a stage with nothing in it", () => {
    renderApp(<Applications overview={NOTHING_STORED} />, "/applications", "", undefined, onlyApplied())
    expect(heading("Applied")).toBeInTheDocument()
    expect(heading("Offer")).not.toBeInTheDocument()
    expect(heading("Interviewing")).not.toBeInTheDocument()
    expect(screen.queryByText("None right now.")).not.toBeInTheDocument()
  })

  it("still shows a stage you filtered to, even when it's empty", () => {
    renderApp(<Applications overview={NOTHING_STORED} />, "/applications", "stage=offer", undefined, onlyApplied())
    expect(heading("Offer")).toBeInTheDocument()
    expect(screen.getByText("None right now.")).toBeInTheDocument()
  })

  it("doesn't say 'No applications yet' when every application is closed", () => {
    const onlyClosed = jobs.filter((j) => !["applied", "interviewing", "offer"].includes(j.status))
    expect(onlyClosed.some((j) => j.status === "closed")).toBe(true)
    renderApp(<Applications overview={NOTHING_STORED} />, "/applications", "", undefined, onlyClosed)
    expect(screen.queryByText("No applications yet")).not.toBeInTheDocument()
    expect(screen.getByRole("button", { name: /^Closed/ })).toBeInTheDocument()
    cleanup()
    renderApp(<Applications overview={NOTHING_STORED} />, "/applications", "stage=closed", undefined, onlyClosed)
    expect(screen.queryByText("No applications yet")).not.toBeInTheDocument()
    expect(screen.getByRole("button", { name: /^Closed/ })).toHaveAttribute("aria-expanded", "true")
  })

  it("says there are no applications yet when there are none", () => {
    renderApp(<Applications overview={NOTHING_STORED} />, "/applications", "", undefined, jobs.filter((j) => !["applied", "interviewing", "offer", "closed"].includes(j.status)))
    expect(screen.getByText("No applications yet")).toBeInTheDocument()
    expect(heading("Applied")).not.toBeInTheDocument()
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

describe("Back link with no list to step through", () => {
  const newJob = () => jobs.find((j) => j.status === "new")!

  it("opened from Home (?from=home): Back to Home, with no counter", () => {
    const job = newJob()
    renderApp(<JobPage id={job.id} />, `/job/${job.id}`, "from=home")
    expect(screen.getByRole("link", { name: "Back to Home" })).toHaveAttribute("href", "/")
    expect(screen.queryByRole("navigation", { name: /^Jobs in/ })).toBeNull()
  })

  it("no ?from= and no page before it in this tab: Home, not the job's list", () => {
    const job = newJob()
    renderApp(<JobPage id={job.id} />, `/job/${job.id}`)
    expect(screen.getByRole("link", { name: "Back to Home" })).toHaveAttribute("href", "/")
  })

  it("no ?from=, after another page in this tab: back to that page", () => {
    const job = newJob()
    noteVisit("/applications?stage=interviewing")
    renderApp(<JobPage id={job.id} />, `/job/${job.id}`)
    expect(screen.getByRole("link", { name: "Back to Applications · Interviewing" })).toHaveAttribute("href", "/applications?stage=interviewing")
  })

  it("Back to Home stays when the job's status changes on the page", () => {
    const job = newJob()
    renderApp(<JobPage id={job.id} />, `/job/${job.id}`, "from=home")
    fireEvent.click(screen.getAllByRole("button", { name: /^Save/ })[0])
    expect(screen.getByRole("link", { name: "Back to Home" })).toHaveAttribute("href", "/")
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
  const ok = async (): Promise<WriteResult> => ({ ok: true })
  const lifecycleWrites = (saveSettings = vi.fn(ok)): LifecycleWrites => ({ saveStatus: ok, undoActions: ok, saveOpened: ok, saveNotYet: ok, saveSettings })

  /** Settings with working saves and a run provider whose re-score can be watched. */
  function setup({ passing = settings.passing, list = sources, saveFilters = vi.fn(ok), saveSource = vi.fn(ok), resumeCompany = vi.fn(ok) } = {}) {
    let next: RunState = { running: false, last: null }
    const read = vi.fn(async () => next)
    const rescoring: RunState = { running: true, kind: "score-only", startedAt: "2026-12-18T15:00:00+00:00", startedTime: "8:00 AM", stage: "processing", done: null, total: null }
    const startRescore = vi.fn(async () => ({ ok: true as const, state: rescoring }))
    const runWrites = { startRefresh: vi.fn(async () => ({ ok: true as const, state: rescoring })), startRescore, setDailyRun: vi.fn() }
    const tree = (n: number, f = settings.filters) => (
      <LifecycleProvider jobs={jobs} today={today} lastRun={lastRun} aging={settings.aging} cutoff={settings.cutoff} writes={lifecycleWrites()}>
        <RunProvider schedule={{ on: true, time: "7:00 AM" }} jobs={jobs} writes={runWrites} read={read}>
          <Shell>
            <SettingsPage filters={f} passing={n} movingPassing={settings.movingPassing} salesHidden={settings.salesHidden} sources={list} resume={resume} writes={{ saveFilters, saveSource, resumeCompany }} />
          </Shell>
        </RunProvider>
      </LifecycleProvider>
    )
    nav.pathname = "/settings"
    const view = render(tree(passing))
    return { saveFilters, saveSource, startRescore, read, rerender: (n: number, f = settings.filters) => view.rerender(tree(n, f)), finish: (s: RunState) => (next = s) }
  }

  it("has no 'Not used yet' notes: every filter and source switch works; Replace is still coming later", () => {
    setup()
    expect(screen.queryByText(/Not used yet/)).not.toBeInTheDocument()
    expect(screen.getByRole("button", { name: /Replace/ })).toBeDisabled()
    expect(screen.getByText(/^Coming later: for now the resume is rebuilt/)).toBeInTheDocument()
    for (const sw of screen.getAllByRole("switch", { name: /^Check (Greenhouse|Lever|Ashby|Workable|Workday|Indeed)$/ })) expect(sw).not.toHaveAttribute("aria-disabled", "true")
    expect(screen.getByRole("combobox", { name: "Most years a job can require" })).toHaveTextContent("No limit")
    // Remote (US) is the fifth chip, after the places, in the same list; there's no remote switch any more.
    const chips = within(screen.getByRole("group", { name: "Where" })).getAllByRole("button")
    expect(chips.map((c) => c.textContent)).toEqual(["Phoenix Metro", "Tucson", "Prescott", "Casa Grande & Maricopa", "Remote (US)"])
    for (const c of chips) expect(c).toHaveAttribute("aria-pressed", "true")
    expect(screen.queryByRole("switch", { name: /remote/i })).not.toBeInTheDocument()
    expect(screen.getByText(/untouched jobs pass these filters/)).toHaveTextContent("Right now: 142 untouched jobs pass these filters.")
  })

  it("turns Remote (US) off like a place chip, and warns once every chip and Worth moving for are off", async () => {
    const t = setup()
    for (const name of ["Phoenix Metro", "Tucson", "Prescott", "Casa Grande & Maricopa"]) fireEvent.click(screen.getByRole("button", { name }))
    expect(screen.queryByText(/Nothing can pass these filters/)).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "Remote (US)" }))
    expect(screen.getByRole("button", { name: "Remote (US)" })).toHaveAttribute("aria-pressed", "false")
    // Worth moving for jobs can still pass.
    expect(screen.queryByText(/Nothing can pass these filters/)).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole("switch", { name: "Worth moving for" }))
    expect(screen.getByText("Nothing can pass these filters: turn on a place, Remote (US) or Worth moving for.")).toBeInTheDocument()
    expect(screen.getByText("Off: these jobs are kept out, like jobs outside the US.")).toBeInTheDocument()
    await vi.waitFor(
      () =>
        expect(t.saveFilters).toHaveBeenCalledWith({
          filters: { maxRequiredYears: null, places: { phoenix_metro: false, tucson: false, prescott: false, casa_grande_maricopa: false }, remote: false, worthMoving: false },
        }),
      { timeout: 3000 },
    )
  }, 10_000)

  it("shows the Worth moving for switch on, with its count", () => {
    setup()
    expect(screen.getByRole("switch", { name: "Worth moving for" })).toBeChecked()
    expect(screen.getByText(/would need a move/)).toHaveTextContent("Right now: 40 untouched jobs would need a move.")
  })

  it("counts the sales roles hidden and lists their titles", async () => {
    setup()
    expect(screen.getByText("2 sales roles hidden")).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "See titles" }))
    const dialog = await screen.findByRole("dialog", { name: "2 sales roles hidden" })
    const rows = within(within(dialog).getByRole("list", { name: "Hidden titles" })).getAllByRole("listitem")
    expect(rows.map((r) => r.textContent)).toEqual(["Presales Systems EngineerMesa Grid", "Sales Engineer - Commercial - EastFleetline"])
  })

  it("keeps the hidden titles open through a re-score, and doesn't open them during one", async () => {
    const t = setup()
    await vi.waitFor(() => expect(t.read).toHaveBeenCalled())
    fireEvent.click(screen.getByRole("button", { name: "See titles" }))
    await screen.findByRole("dialog", { name: "2 sales roles hidden" })
    t.finish({ running: true, kind: "score-only", startedAt: "2026-12-18T15:00:00+00:00", startedTime: "8:00 AM", stage: "processing", done: null, total: null })
    await act(() => void window.dispatchEvent(new Event("focus")))
    await vi.waitFor(() => expect(document.getElementById("sales")).toHaveTextContent("Right now: updating once the re-score is done."))
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Close" }))
    await vi.waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument())
    const button = screen.getByRole("button", { name: "See titles" })
    expect(button).toHaveAttribute("aria-disabled", "true")
    fireEvent.click(button)
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
  })

  it("says the hidden count is old while a filter change hasn't been applied", () => {
    renderApp(<SettingsPage filters={settings.filters} passing={1} filtersPending sources={sources} resume={resume} />, "/settings")
    expect(document.getElementById("sales")).toHaveTextContent("That count is from before the last change, which applies on the next check.")
  })

  it("says so, with no button, when no sales roles are hidden", () => {
    renderApp(<SettingsPage filters={settings.filters} passing={1} sources={sources} resume={resume} />, "/settings")
    expect(screen.getByText("No sales roles hidden")).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "See titles" })).not.toBeInTheDocument()
  })

  it("saves a filter change, re-scores, and shows the count before and after", async () => {
    const t = setup()
    await vi.waitFor(() => expect(t.read).toHaveBeenCalled())
    fireEvent.click(screen.getByRole("button", { name: "Tucson" }))
    fireEvent.click(screen.getByRole("button", { name: "Remote (US)" }))
    expect(screen.getByRole("button", { name: "Tucson" })).toHaveAttribute("aria-pressed", "false")
    expect(screen.getByText(/Re-scoring your matches/)).toHaveTextContent("Before the change, 142 untouched jobs passed.")
    // One save for both changes, once the controls are still.
    await vi.waitFor(() => expect(t.saveFilters).toHaveBeenCalledTimes(1), { timeout: 3000 })
    expect(t.saveFilters).toHaveBeenCalledWith({ filters: { maxRequiredYears: null, places: { phoenix_metro: true, tucson: false, prescott: true, casa_grande_maricopa: true }, remote: false, worthMoving: true } })
    await vi.waitFor(() => expect(t.startRescore).toHaveBeenCalledTimes(1))
    await vi.waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Saved · re-scoring your matches"))

    // The re-score ends, the page data comes back with the new count.
    t.finish({ running: false, last: { kind: "score-only", startedAt: "2026-12-18T15:00:00+00:00", finishedTime: "8:01 AM", exitCode: 0, runId: null, runStatus: null, runError: null } })
    await act(() => void window.dispatchEvent(new Event("focus")))
    await vi.waitFor(() => expect(nav.refresh).toHaveBeenCalled())
    act(() => t.rerender(97, { maxRequiredYears: null, places: { phoenix_metro: true, tucson: false, prescott: true, casa_grande_maricopa: true }, remote: false, worthMoving: true }))
    await vi.waitFor(() => expect(screen.getByText(/untouched jobs pass these filters/)).toHaveTextContent("Right now: 97 untouched jobs pass these filters (was 142)."))
  }, 10_000)

  it("waits for a run that's going before it re-scores", async () => {
    const t = setup()
    const going: RunState = { running: true, kind: "collect", startedAt: "2026-12-18T14:02:00+00:00", startedTime: "7:02 AM", stage: "boards", done: 3, total: 79 }
    t.finish(going)
    await act(() => void window.dispatchEvent(new Event("focus")))
    await vi.waitFor(() => expect(screen.getByRole("button", { name: "Refreshing" })).toBeInTheDocument())
    fireEvent.click(screen.getByRole("button", { name: "Remote (US)" }))
    await vi.waitFor(() => expect(t.saveFilters).toHaveBeenCalledTimes(1), { timeout: 3000 })
    await new Promise((r) => setTimeout(r, 50))
    expect(t.startRescore).not.toHaveBeenCalled()
    t.finish({ running: false, last: { kind: "collect", startedAt: going.startedAt, finishedTime: "7:09 AM", exitCode: 0, runId: 5, runStatus: "ok", runError: null } })
    await act(() => void window.dispatchEvent(new Event("focus")))
    await vi.waitFor(() => expect(t.startRescore).toHaveBeenCalledTimes(1))
  }, 10_000)

  it("puts the filters back and says so when the save fails", async () => {
    const saveFilters = vi.fn(async (): Promise<WriteResult> => ({ ok: false, error: "the database is busy with a run" }))
    const t = setup({ saveFilters })
    fireEvent.click(screen.getByRole("button", { name: "Prescott" }))
    await vi.waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Couldn't save · the database is busy with a run"), { timeout: 3000 })
    expect(screen.getByRole("button", { name: "Prescott" })).toHaveAttribute("aria-pressed", "true")
    expect(t.startRescore).not.toHaveBeenCalled()
  })

  it("names a paused Workday company and turns it back on, keeping the focus in its row", async () => {
    const list = sources.map((s) =>
      s.key === "workday"
        ? { ...s, paused: [{ id: 7, name: "Boeing", again: "2026-12-24" }], waiting: { names: ["Acme", "Globex"], more: 0 }, partly: [{ name: "Intel", error: "stopped at this app's limit of 60 pages" }] }
        : s,
    )
    const resumeCompany = vi.fn<(input: { id: number }) => Promise<{ ok: true } | { ok: false; error: string }>>(async () => ({ ok: false, error: "the database is busy with a run" }))
    setup({ list, resumeCompany: resumeCompany as never })
    expect(screen.getByText(/is paused: its site kept blocking us/)).toHaveTextContent("Boeing is paused: its site kept blocking us. We'll try again on Dec 24.")
    expect(screen.getByText(/First in line/)).toHaveTextContent("First in line for the next check: Acme and Globex")
    expect(screen.getByText(/Intel was read only in part: stopped at this app's limit of 60 pages/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "Turn back on Boeing" }))
    expect(await screen.findByText("Couldn't turn Boeing back on")).toBeInTheDocument()
    resumeCompany.mockResolvedValue({ ok: true })
    fireEvent.click(screen.getByRole("button", { name: "Turn back on Boeing" }))
    expect(await screen.findByText("Boeing back on")).toBeInTheDocument()
    expect(resumeCompany).toHaveBeenLastCalledWith({ id: 7 })
    expect(screen.getByRole("switch", { name: "Check Workday" })).toHaveFocus()
  })

  it("turns a source off: saved, its row says so, and the last one on stays on", async () => {
    const t = setup({ list: sources.map((s) => ({ ...s, enabled: s.key === "lever" || s.key === "indeed" })) })
    const lever = screen.getByRole("switch", { name: "Check Lever" })
    const indeed = screen.getByRole("switch", { name: "Check Indeed" })
    fireEvent.click(lever)
    await vi.waitFor(() => expect(t.saveSource).toHaveBeenCalledWith({ source: "lever", on: false }))
    expect(within(lever.closest("li")!).getByText("Off: not checked")).toBeInTheDocument()
    await vi.waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Lever off · skipped from the next check"))
    // Indeed is now the only one on.
    await vi.waitFor(() => expect(indeed).toHaveAttribute("aria-disabled", "true"))
    expect(screen.getByText("Indeed is the only source on, so it stays on.")).toBeInTheDocument()
    expect(t.startRescore).not.toHaveBeenCalled()
  })

  it("still saves a change when you leave the page before the pause ends", async () => {
    const t = setup()
    const view = screen.getByRole("button", { name: "Prescott" })
    fireEvent.click(view)
    expect(t.saveFilters).not.toHaveBeenCalled()
    cleanup() // leaves Settings at once
    expect(t.saveFilters).toHaveBeenCalledWith({ filters: { maxRequiredYears: null, places: { phoenix_metro: true, tucson: true, prescott: false, casa_grande_maricopa: true }, remote: true, worthMoving: true } })
  })

  it("sends the last change as a beacon when the page unloads (reload, closed tab)", () => {
    const sendBeacon = vi.fn(() => true)
    Object.defineProperty(navigator, "sendBeacon", { value: sendBeacon, configurable: true })
    try {
      const t = setup()
      fireEvent.click(screen.getByRole("button", { name: "Tucson" }))
      act(() => void window.dispatchEvent(new Event("pagehide")))
      expect(sendBeacon).toHaveBeenCalledTimes(1)
      expect(sendBeacon.mock.calls[0]).toEqual(["/api/settings/filters", expect.any(Blob)])
      cleanup() // and nothing is sent twice when the page goes
      expect(t.saveFilters).not.toHaveBeenCalled()
    } finally {
      Reflect.deleteProperty(navigator, "sendBeacon")
    }
  })

  it("remembers a beaconed filter change, so a reload that rendered before it landed still shows and saves it", async () => {
    const sendBeacon = vi.fn(() => true)
    Object.defineProperty(navigator, "sendBeacon", { value: sendBeacon, configurable: true })
    try {
      setup()
      fireEvent.click(screen.getByRole("button", { name: "Tucson" }))
      act(() => void window.dispatchEvent(new Event("pagehide")))
      cleanup()
      // The reload rendered with the old filters (Tucson on): it takes the remembered change.
      const t = setup()
      expect(screen.getByRole("button", { name: "Tucson" })).toHaveAttribute("aria-pressed", "false")
      await vi.waitFor(() => expect(t.saveFilters).toHaveBeenCalledWith({ filters: expect.objectContaining({ places: expect.objectContaining({ tucson: false }) }) }), { timeout: 3000 })
      cleanup()
      // Taken once: the next load doesn't apply it again.
      const again = setup()
      expect(screen.getByRole("button", { name: "Tucson" })).toHaveAttribute("aria-pressed", "true")
      await new Promise((r) => setTimeout(r, 1200))
      expect(again.saveFilters).not.toHaveBeenCalled()
    } finally {
      Reflect.deleteProperty(navigator, "sendBeacon")
      sessionStorage.clear()
    }
  }, 10_000)

  it("ignores a remembered filter change the server already has, or one that's too old", async () => {
    try {
      const same = { maxRequiredYears: null, places: { phoenix_metro: true, tucson: true, prescott: true, casa_grande_maricopa: true }, remote: true }
      sessionStorage.setItem("job-tracker:unsent", JSON.stringify({ filters: { value: same, at: Date.now() } }))
      const a = setup()
      cleanup()
      sessionStorage.setItem("job-tracker:unsent", JSON.stringify({ filters: { value: { ...same, remote: false }, at: Date.now() - 120_000 } }))
      const b = setup()
      expect(screen.getByRole("button", { name: "Remote (US)" })).toHaveAttribute("aria-pressed", "true")
      await new Promise((r) => setTimeout(r, 1200))
      expect(a.saveFilters).not.toHaveBeenCalled()
      expect(b.saveFilters).not.toHaveBeenCalled()
      expect(sessionStorage.getItem("job-tracker:unsent")).toBeNull()
    } finally {
      sessionStorage.clear()
    }
  }, 10_000)

  it("re-scores once per change, even when the server says one is due as the save lands", async () => {
    let next: RunState = { running: false, last: null }
    const read = vi.fn(async () => next)
    const rescoring: RunState = { running: true, kind: "score-only", startedAt: "2026-12-18T15:00:00+00:00", startedTime: "8:00 AM", stage: "processing", done: null, total: null }
    const startRescore = vi.fn(async () => ({ ok: true as const, state: rescoring }))
    const saveFilters = vi.fn(async (): Promise<WriteResult> => {
      act(() => view.rerender(tree(true))) // the save's fresh page data: filters pending
      return { ok: true }
    })
    const tree = (pending: boolean) => (
      <LifecycleProvider jobs={jobs} today={today} lastRun={lastRun} aging={settings.aging} cutoff={settings.cutoff}>
        <RunProvider schedule={{ on: true, time: "7:00 AM" }} jobs={jobs} writes={{ startRefresh: vi.fn(), startRescore, setDailyRun: vi.fn() }} read={read} filtersPending={pending}>
          <Shell>
            <SettingsPage filters={settings.filters} passing={settings.passing} filtersPending={pending} sources={sources} resume={resume} writes={{ saveFilters, saveSource: vi.fn() }} />
          </Shell>
        </RunProvider>
      </LifecycleProvider>
    )
    const view = render(tree(false))
    await vi.waitFor(() => expect(read).toHaveBeenCalled())
    fireEvent.click(screen.getByRole("button", { name: "Tucson" }))
    await vi.waitFor(() => expect(startRescore).toHaveBeenCalledTimes(1), { timeout: 3000 })
    next = rescoring
    await new Promise((r) => setTimeout(r, 2000)) // past the grace period
    expect(startRescore).toHaveBeenCalledTimes(1)
    // The re-score ends: the old page data still says pending, then the fresh data says it's done.
    next = { running: false, last: { kind: "score-only", startedAt: "2026-12-18T15:00:00+00:00", finishedTime: "8:01 AM", exitCode: 0, runId: null, runStatus: null, runError: null } }
    await act(() => void window.dispatchEvent(new Event("focus")))
    await vi.waitFor(() => expect(nav.refresh).toHaveBeenCalled())
    act(() => view.rerender(tree(true)))
    await new Promise((r) => setTimeout(r, 300))
    act(() => view.rerender(tree(false)))
    await new Promise((r) => setTimeout(r, 2000))
    expect(startRescore).toHaveBeenCalledTimes(1)
  }, 15_000)

  it("saves one change at a time, and an earlier failure doesn't undo a newer change", async () => {
    let finish: (r: WriteResult) => void = () => {}
    const saveFilters = vi.fn((): Promise<WriteResult> => new Promise((r) => (finish = r)))
    setup({ saveFilters })
    fireEvent.click(screen.getByRole("button", { name: "Tucson" }))
    await vi.waitFor(() => expect(saveFilters).toHaveBeenCalledTimes(1), { timeout: 3000 })
    fireEvent.click(screen.getByRole("button", { name: "Prescott" }))
    await new Promise((r) => setTimeout(r, 1200)) // its pause is over, but the first save is still out
    expect(saveFilters).toHaveBeenCalledTimes(1)
    await act(async () => finish({ ok: false, error: "the database is busy with a run" }))
    // The newer change stays on screen and goes next.
    expect(screen.getByRole("button", { name: "Prescott" })).toHaveAttribute("aria-pressed", "false")
    await vi.waitFor(() => expect(saveFilters).toHaveBeenCalledTimes(2))
    expect(saveFilters).toHaveBeenLastCalledWith({ filters: { maxRequiredYears: null, places: { phoenix_metro: true, tucson: false, prescott: false, casa_grande_maricopa: true }, remote: true, worthMoving: true } })
  }, 10_000)

  it("re-scores filters that were saved but never applied (the tab that saved them closed)", async () => {
    const read = vi.fn(async (): Promise<RunState> => ({ running: false, last: null }))
    const rescoring: RunState = { running: true, kind: "score-only", startedAt: "2026-12-18T15:00:00+00:00", startedTime: "8:00 AM", stage: "processing", done: null, total: null }
    const startRescore = vi.fn(async () => ({ ok: true as const, state: rescoring }))
    render(
      <LifecycleProvider jobs={jobs} today={today} lastRun={lastRun} aging={settings.aging} cutoff={settings.cutoff}>
        <RunProvider schedule={{ on: true, time: "7:00 AM" }} jobs={jobs} writes={{ startRefresh: vi.fn(), startRescore, setDailyRun: vi.fn() }} read={read} filtersPending>
          <Shell>
            <SettingsPage filters={settings.filters} passing={settings.passing} filtersPending sources={sources} resume={resume} />
          </Shell>
        </RunProvider>
      </LifecycleProvider>,
    )
    await vi.waitFor(() => expect(startRescore).toHaveBeenCalledTimes(1), { timeout: 3000 })
    await new Promise((r) => setTimeout(r, 50))
    expect(startRescore).toHaveBeenCalledTimes(1)
  }, 10_000)

  it("saves the aging rule", async () => {
    const saveSettings = vi.fn(ok)
    renderApp(<SettingsPage filters={settings.filters} passing={settings.passing} sources={sources} resume={resume} />, "/settings", "", lifecycleWrites(saveSettings))
    const hide = screen.getByLabelText("Hide after")
    fireEvent.change(hide, { target: { value: "20" } })
    fireEvent.blur(hide)
    await vi.waitFor(() => expect(saveSettings).toHaveBeenCalledWith(expect.objectContaining({ aging: { olderAfterDays: 3, hideAfterDays: 20 } })), { timeout: 2000 })
  })

  it("sends an aging or cutoff change as a beacon when the page unloads (reload, closed tab)", async () => {
    const sendBeacon = vi.fn<(url: string, body: Blob) => boolean>(() => true)
    Object.defineProperty(navigator, "sendBeacon", { value: sendBeacon, configurable: true })
    try {
      const saveSettings = vi.fn(ok)
      renderApp(<SettingsPage filters={settings.filters} passing={settings.passing} sources={sources} resume={resume} />, "/settings", "", lifecycleWrites(saveSettings))
      const hide = screen.getByLabelText("Hide after")
      fireEvent.change(hide, { target: { value: "20" } })
      fireEvent.blur(hide)
      act(() => void window.dispatchEvent(new Event("pagehide")))
      expect(sendBeacon).toHaveBeenCalledTimes(1)
      expect(sendBeacon.mock.calls[0][0]).toBe("/api/settings/lists")
      expect(JSON.parse(await sendBeacon.mock.calls[0][1].text())).toMatchObject({ aging: { olderAfterDays: 3, hideAfterDays: 20 } })
      await new Promise((r) => setTimeout(r, 700)) // past the pause: nothing is sent twice
      expect(saveSettings).not.toHaveBeenCalled()
      // Nothing waiting: a later unload sends nothing.
      act(() => void window.dispatchEvent(new Event("pagehide")))
      expect(sendBeacon).toHaveBeenCalledTimes(1)
    } finally {
      Reflect.deleteProperty(navigator, "sendBeacon")
    }
  })

  it("remembers a beaconed aging or cutoff change for the reload, and saves it the normal way", async () => {
    const sendBeacon = vi.fn(() => true)
    Object.defineProperty(navigator, "sendBeacon", { value: sendBeacon, configurable: true })
    try {
      renderApp(<SettingsPage filters={settings.filters} passing={settings.passing} sources={sources} resume={resume} />, "/settings", "", lifecycleWrites())
      const hide = screen.getByLabelText("Hide after")
      fireEvent.change(hide, { target: { value: "20" } })
      fireEvent.blur(hide)
      act(() => void window.dispatchEvent(new Event("pagehide")))
      cleanup()
      const saveSettings = vi.fn(ok)
      renderApp(<SettingsPage filters={settings.filters} passing={settings.passing} sources={sources} resume={resume} />, "/settings", "", lifecycleWrites(saveSettings))
      expect(screen.getByLabelText("Hide after")).toHaveValue("20")
      await vi.waitFor(() => expect(saveSettings).toHaveBeenCalledWith(expect.objectContaining({ aging: { olderAfterDays: 3, hideAfterDays: 20 } })), { timeout: 2000 })
    } finally {
      Reflect.deleteProperty(navigator, "sendBeacon")
      sessionStorage.clear()
    }
  })

  it("saves a remembered aging change under Strict Mode too (dev runs effects twice)", async () => {
    sessionStorage.setItem("job-tracker:unsent", JSON.stringify({ lists: { value: { aging: { olderAfterDays: 3, hideAfterDays: 25 }, cutoff: settings.cutoff }, at: Date.now() } }))
    const saveSettings = vi.fn(ok)
    renderApp(<SettingsPage filters={settings.filters} passing={settings.passing} sources={sources} resume={resume} />, "/settings", "", lifecycleWrites(saveSettings), jobs, true)
    expect(screen.getByLabelText("Hide after")).toHaveValue("25")
    await vi.waitFor(() => expect(saveSettings).toHaveBeenCalledWith(expect.objectContaining({ aging: { olderAfterDays: 3, hideAfterDays: 25 } })), { timeout: 2000 })
    expect(sessionStorage.getItem("job-tracker:unsent")).toBeNull()
  })

  it("forgets a remembered change once a newer one is made, so a later reload can't bring it back", async () => {
    sessionStorage.setItem("job-tracker:unsent", JSON.stringify({ lists: { value: { aging: settings.aging, cutoff: 40 }, at: Date.now() } }))
    // The tab came back from the back-forward cache: nothing remounted, the entry is still there.
    const saveSettings = vi.fn(ok)
    renderApp(<SettingsPage filters={settings.filters} passing={settings.passing} sources={sources} resume={resume} />, "/settings", "", lifecycleWrites(saveSettings))
    sessionStorage.setItem("job-tracker:unsent", JSON.stringify({ lists: { value: { aging: settings.aging, cutoff: 40 }, at: Date.now() } }))
    const hide = screen.getByLabelText("Hide after")
    fireEvent.change(hide, { target: { value: "20" } })
    fireEvent.blur(hide)
    expect(sessionStorage.getItem("job-tracker:unsent")).toBeNull()
  })

  it("remembers a beaconed tailoring count for the reload, and saves it the normal way", async () => {
    const sendBeacon = vi.fn<(url: string, body: Blob) => boolean>(() => true)
    Object.defineProperty(navigator, "sendBeacon", { value: sendBeacon, configurable: true })
    const info = { settings: { on: true, count: 5, draft: true }, latest: null, untailored: 3, queued: 0 }
    const page = (saveTailorBatch = vi.fn(ok)) => (
      <SettingsPage filters={settings.filters} passing={settings.passing} sources={sources} resume={resume} tailorBatch={info}
        writes={{ saveFilters: vi.fn(ok), saveSource: vi.fn(ok), saveTailorBatch }} />
    )  // prettier-ignore
    try {
      renderApp(page(), "/settings")
      fireEvent.change(screen.getByLabelText("Morning catch-up"), { target: { value: "11" } })
      act(() => void window.dispatchEvent(new Event("pagehide")))
      expect(JSON.parse(await sendBeacon.mock.calls[0][1].text())).toEqual({ tailor: { count: 11 } })
      cleanup()
      const save = vi.fn(ok)
      renderApp(page(save), "/settings") // rendered before the beacon landed: the server still says 5
      expect(screen.getByLabelText("Morning catch-up")).toHaveValue("11")
      await vi.waitFor(() => expect(save).toHaveBeenCalledWith({ count: 11 }), { timeout: 2000 })
    } finally {
      Reflect.deleteProperty(navigator, "sendBeacon")
      sessionStorage.clear()
    }
  })

  it("falls back to a normal save on unload when the browser has no beacon", async () => {
    const saveSettings = vi.fn(ok)
    renderApp(<SettingsPage filters={settings.filters} passing={settings.passing} sources={sources} resume={resume} />, "/settings", "", lifecycleWrites(saveSettings))
    const hide = screen.getByLabelText("Hide after")
    fireEvent.change(hide, { target: { value: "20" } })
    fireEvent.blur(hide)
    act(() => void window.dispatchEvent(new Event("pagehide")))
    expect(saveSettings).toHaveBeenCalledWith(expect.objectContaining({ aging: { olderAfterDays: 3, hideAfterDays: 20 } }))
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
            <SettingsPage filters={settings.filters} passing={settings.passing} sources={sources} resume={resume} />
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
    // The page is held where it is from just before the reload, until a moment after the reload's
    // transition is over (refresh-in-place.ts; with the mocked router, that's at once).
    expect(hold.start).toHaveBeenCalledTimes(1)
    await vi.waitFor(() => expect(hold.settle).toHaveBeenCalledTimes(1))
    // The fresh page data brings one new job that lands in New matches.
    const fresh: Job = { ...structuredClone(jobs.find((j) => j.status === "new" && j.score >= 90 && !j.repostOf)!), id: "999", title: "Brand New Role" }
    act(() => t.rerender([...jobs, fresh]))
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
})

describe("run wording", () => {
  it("names each stage", () => {
    const base = { running: true as const, kind: "collect" as const, startedAt: "", startedTime: "", done: null, total: null }
    expect(describeRun({ ...base, stage: "indeed" })).toBe("Searching Indeed")
    expect(describeRun({ ...base, stage: "scoring" })).toBe("Scoring matches")
    expect(describeRun({ ...base, stage: "boards", done: 90, total: 79 })).toBe("Checking boards · 79 of 79")
    expect(describeRun({ ...base, kind: "score-only", stage: "scoring" })).toBe("Re-scoring your matches")
    expect(describeRun({ running: false, last: null })).toBeNull()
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
            <SettingsPage filters={settings.filters} passing={settings.passing} sources={sources} resume={resume} />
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
            <SettingsPage filters={settings.filters} passing={settings.passing} sources={sources} resume={resume} />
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

describe("Worth moving for", () => {
  /** Two of the fake new matches, as jobs that need a move. */
  function withMoves(): Job[] {
    const fresh = jobs.filter((j) => j.status === "new" && j.score >= settings.cutoff && j.foundOn === today && !j.repostOf)
    const ids = new Set(fresh.slice(0, 2).map((j) => j.id))
    return jobs.map((j) => (ids.has(j.id) ? { ...j, moveFor: "Boston, MA", location: "Boston, MA" } : j))
  }

  it("lists jobs that need a move on their own page, not in New matches", () => {
    const list = withMoves()
    const moving = list.filter((j) => j.moveFor)
    renderApp(<WorthMoving on />, "/moving", "", undefined, list)
    expect(screen.getByRole("heading", { level: 1, name: "Worth moving for" })).toBeInTheDocument()
    expect(screen.getByText(/elsewhere in the US/)).toHaveTextContent("2 jobs elsewhere in the US")
    expect(screen.getAllByText("Move to Boston, MA")).toHaveLength(2)
    const hrefs = screen.getAllByRole("link").map((a) => a.getAttribute("href") ?? "")
    expect(hrefs).toContain(`/job/${moving[0].id}?from=moving`)
    cleanup()
    renderApp(<NewMatches />, "/new", "", undefined, list)
    expect(screen.queryByText("Move to Boston, MA")).not.toBeInTheDocument()
  })

  it("says Skip hid it from Worth moving for", () => {
    const list = withMoves()
    renderApp(<WorthMoving on />, "/moving", "", undefined, list)
    fireEvent.click(screen.getAllByRole("button", { name: /^Skip/ })[0])
    expect(screen.getByRole("status")).toHaveTextContent("Skipped · hidden from Worth moving for")
  })

  it("steps through Worth moving for from a job page", () => {
    const list = withMoves()
    const moving = list.filter((j) => j.moveFor).sort((a, b) => b.score - a.score)
    renderApp(<JobPage id={moving[0].id} />, `/job/${moving[0].id}`, "from=moving", undefined, list)
    expect(screen.getByRole("navigation", { name: "Jobs in Worth moving for" })).toHaveTextContent("1 of 2 in Worth moving for")
    expect(screen.getByText("Needs a move. You haven't saved or skipped it yet")).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: /Save & next/ }))
    expect(screen.getByRole("status")).toHaveTextContent("Saved · moved to To apply")
  })

  it("is a calm page while its switch is off", () => {
    renderApp(<WorthMoving on={false} />, "/moving")
    expect(screen.getByText("Worth moving for is off")).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "Open Settings" })).toHaveAttribute("href", "/settings#moving")
  })

  it("is in the nav only while the switch is on, and Settings is an icon button", () => {
    const shell = (moving: boolean) =>
      render(
        <LifecycleProvider jobs={jobs} today={today} lastRun={lastRun} aging={settings.aging} cutoff={settings.cutoff}>
          <RunProvider schedule={{ on: true, time: "7:00 AM" }} jobs={jobs}>
            <Shell moving={moving}>
              <p>page</p>
            </Shell>
          </RunProvider>
        </LifecycleProvider>,
      )
    shell(true)
    expect(screen.getAllByRole("link", { name: "Worth moving for" }).length).toBeGreaterThan(0)
    expect(screen.getByRole("link", { name: "Settings" })).toHaveAttribute("href", "/settings")
    cleanup()
    shell(false)
    expect(screen.queryByRole("link", { name: "Worth moving for" })).not.toBeInTheDocument()
  })
})
