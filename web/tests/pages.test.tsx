import { act, fireEvent, render, screen, within } from "@testing-library/react"
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest"

import { LifecycleProvider, type LifecycleWrites } from "@/components/app/lifecycle-provider"
import { Shell } from "@/components/app/shell"
import { Applications } from "@/components/pages/applications"
import { Home } from "@/components/pages/home"
import { JobPage } from "@/components/pages/job-page"
import { NewMatches } from "@/components/pages/new-matches"
import { SettingsPage } from "@/components/pages/settings"
import { Styleguide } from "@/components/pages/styleguide"
import { ToApply } from "@/components/pages/to-apply"
import type { Job, Resume, RunInfo, Settings, SourceInfo } from "@/lib/types"

import { FAKE_JOBS, FAKE_RESUME, FAKE_RUN, FAKE_SETTINGS, FAKE_SOURCES, FAKE_TODAY } from "./fixtures/fake-data"

const nav = vi.hoisted(() => ({ pathname: "/", search: "", push: vi.fn(), replace: vi.fn() }))
vi.mock("next/navigation", () => ({
  usePathname: () => nav.pathname,
  useSearchParams: () => new URLSearchParams(nav.search),
  useRouter: () => ({ push: nav.push, replace: nav.replace, back: vi.fn(), prefetch: vi.fn() }),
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

function renderApp(page: React.ReactNode, pathname = "/", search = "", writes?: LifecycleWrites) {
  nav.pathname = pathname
  nav.search = search
  return render(
    <LifecycleProvider jobs={jobs} today={today} lastRun={lastRun} aging={settings.aging} cutoff={settings.cutoff} writes={writes}>
      <Shell>{page}</Shell>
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
    for (const sw of screen.getAllByRole("switch")) expect(sw).toHaveAttribute("aria-disabled", "true")
    const hide = screen.getByLabelText("Hide after")
    fireEvent.change(hide, { target: { value: "20" } })
    fireEvent.blur(hide)
    await vi.waitFor(() => expect(saveSettings).toHaveBeenCalledWith(expect.objectContaining({ aging: { olderAfterDays: 3, hideAfterDays: 20 } })), { timeout: 2000 })
  })
})
