import { act, fireEvent, render, screen, within } from "@testing-library/react"
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest"

import { LifecycleProvider } from "@/components/app/lifecycle-provider"
import { Shell } from "@/components/app/shell"
import { Applications } from "@/components/pages/applications"
import { Home } from "@/components/pages/home"
import { JobPage } from "@/components/pages/job-page"
import { NewMatches } from "@/components/pages/new-matches"
import { SettingsPage } from "@/components/pages/settings"
import { Styleguide } from "@/components/pages/styleguide"
import { ToApply } from "@/components/pages/to-apply"
import { getJobs, getLastRun, getResume, getSettings, getSources, getToday } from "@/lib/data"
import type { Job, Resume, RunInfo, Settings, SourceInfo } from "@/lib/types"

const nav = vi.hoisted(() => ({ pathname: "/", search: "", push: vi.fn(), replace: vi.fn() }))
vi.mock("next/navigation", () => ({
  usePathname: () => nav.pathname,
  useSearchParams: () => new URLSearchParams(nav.search),
  useRouter: () => ({ push: nav.push, replace: nav.replace, back: vi.fn(), prefetch: vi.fn() }),
}))

let jobs: Job[], settings: Settings, today: string, lastRun: RunInfo, sources: SourceInfo[], resume: Resume

beforeAll(async () => {
  ;[jobs, settings, today, lastRun, sources, resume] = await Promise.all([getJobs(), getSettings(), getToday(), getLastRun(), getSources(), getResume()])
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
  localStorage.clear()
})

function renderApp(page: React.ReactNode, pathname = "/", search = "") {
  nav.pathname = pathname
  nav.search = search
  return render(
    <LifecycleProvider jobs={jobs} today={today} lastRun={lastRun} aging={settings.aging} cutoff={settings.cutoff}>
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
