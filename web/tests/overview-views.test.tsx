/** The Companies and People views and the job page's "You applied here" line, as rendered. */
import { act, fireEvent, render, screen, within } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"

import { LifecycleProvider } from "@/components/app/lifecycle-provider"
import { OutreachProvider, type OutreachWrites } from "@/components/app/outreach-provider"
import { HereLine } from "@/components/app/overview-parts"
import { Applications } from "@/components/pages/applications"
import type { Overview, Person } from "@/lib/overview-shared"
import type { Job, Status } from "@/lib/types"

import { FAKE_JOBS, FAKE_RUN, FAKE_SETTINGS } from "./fixtures/fake-data"

const TODAY = "2026-12-29"
const nav = vi.hoisted(() => ({ search: "" }))
const router = vi.hoisted(() => ({ push: () => {}, replace: () => {}, refresh: () => {}, back: () => {}, prefetch: () => {} }))
vi.mock("next/navigation", () => ({ usePathname: () => "/applications", useSearchParams: () => new URLSearchParams(nav.search), useRouter: () => router }))
vi.mock("@/components/app/keep-scroll", () => ({ holdScroll: () => ({ settle: () => {}, stop: () => {} }) }))

const job = (id: number, company: string, title: string, day: string, status: Status = "applied"): Job => ({
  ...FAKE_JOBS[0], repostOf: undefined, closedReason: undefined, id: String(id), company, title, status, history: [{ status: "new", date: "2026-11-01" }, ...(status === "new" ? [] : [{ status, date: day }])],
}) // prettier-ignore
const person = (id: number, name: string, more: Partial<Person> = {}): Person => ({
  id: String(id), jobId: "1", name, role: null, linkedinUrl: null, stored: more.status ?? "asked", status: "asked", askedOn: "2026-12-15", nudgedOn: null, fromPost: false, version: "v", title: "Data Analyst", company: "Arroyo Health", jobStatus: "applied", open: true, ...more,
}) // prettier-ignore

beforeEach(() => {
  nav.search = ""
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver
  Element.prototype.scrollIntoView ??= () => {}
})

async function show(node: React.ReactNode, jobs: Job[], writes?: Partial<OutreachWrites>) {
  await act(async () => {
    render(
      <LifecycleProvider jobs={jobs} today={TODAY} lastRun={FAKE_RUN} aging={FAKE_SETTINGS.aging} cutoff={FAKE_SETTINGS.cutoff}>
        <OutreachProvider writes={writes as OutreachWrites}>{node}</OutreachProvider>
      </LifecycleProvider>,
    )
  })
}
const view = (v: string, jobs: Job[], o: Partial<Overview> = {}, writes?: Partial<OutreachWrites>) => {
  nav.search = v
  return show(<Applications overview={Promise.resolve({ people: [], latest: {}, ...o })} />, jobs, writes)
}
const region = (name: string) => screen.getByRole("region", { name })

describe("Applications' views", () => {
  it("opens on the timeline, and a stage filter is always the timeline", async () => {
    await view("", [job(1, "A", "X", "2026-12-01")])
    expect(region("Timeline")).toBeInTheDocument()
    expect(within(screen.getByRole("navigation", { name: "Applications views" })).getByRole("link", { current: "page" })).toHaveTextContent("Timeline")
  })

  it("the timeline shows even when the people can't be read", async () => {
    const broken = Promise.reject(new Error("busy"))
    broken.catch(() => {})
    await show(<Applications overview={broken} />, [job(1, "A", "X", "2026-12-01")])
    expect(region("Timeline")).toBeInTheDocument()
  })

  it("Companies: jobs under their company, with the stage, the dates and who you know", async () => {
    const closed = { ...job(2, "Arroyo Health LLC", "BI Developer", "2026-11-20"), status: "closed" as const, closedReason: "Rejected" }
    closed.history = [...closed.history, { status: "closed", date: "2026-12-01" }]
    await view("view=companies", [job(1, "Arroyo Health", "Data Analyst", "2026-12-03"), closed, job(3, "Mesa", "New one", "", "new")], { people: [person(1, "Priya Shah", { status: "replied" }), person(2, "Marcus Lee")] })
    const r = region("Companies")
    expect(within(r).getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual(["Arroyo Health"])
    expect(r).toHaveTextContent("You know Priya Shah. You wrote to Marcus Lee, Dec 15.")
    expect(r).toHaveTextContent("Rejected, Dec 1")
    expect(r).toHaveTextContent("BI Developer · Arroyo Health LLC")
    expect(within(r).getByRole("link", { name: "Data Analyst" })).toHaveAttribute("href", "/job/1")
    expect(within(r).queryByRole("searchbox")).toBeNull()
  })

  it("Companies: 10 at a time, then Find, which never says you haven't applied", async () => {
    await view("view=companies", Array.from({ length: 23 }, (_, i) => job(i + 1, `Co ${"abcdefghijklmnopqrstuvw"[i]}`, "Dev", "2026-12-01")))
    const rows = () => within(region("Companies")).queryAllByRole("heading", { level: 3 }).length
    expect(rows()).toBe(10)
    fireEvent.click(screen.getByRole("button", { name: "Show 10 more" }))
    expect(rows()).toBe(20)
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "co w" } })
    expect(rows()).toBe(1)
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "zebra" } })
    expect(region("Companies")).toHaveTextContent("Nothing in the tracker matches “zebra”.")
  })

  it("a company with many jobs shows 3, then the rest", async () => {
    await view("view=companies", Array.from({ length: 5 }, (_, i) => job(i + 1, "Big Co", `Dev ${i}`, "2026-12-01")))
    expect(within(region("Companies")).getAllByRole("link")).toHaveLength(3)
    fireEvent.click(screen.getByRole("button", { name: /2 more/ }))
    expect(within(region("Companies")).getAllByRole("link")).toHaveLength(5)
  })

  it("empty: one short message each", async () => {
    await view("view=companies", [])
    expect(region("Companies")).toHaveTextContent("No applications yet")
  })

  it("People: a job the app hides isn't a link, and empty has a message", async () => {
    await view("view=people", [], { people: [person(1, "Sam", { open: false, title: "Hidden role" })] })
    const r = region("People")
    expect(r).toHaveTextContent("Hidden role")
    expect(within(r).queryByRole("link")).toBeNull()
    expect(r).toHaveTextContent("nudge overdue since Dec 19")
  })
})

describe("Find", () => {
  it("stays while it's filtering, even when the list drops to 10", async () => {
    const people = Array.from({ length: 11 }, (_, i) => person(i + 1, `P${i}`, { company: i ? "Mesa" : "Cactus" }))
    const removePerson = vi.fn(async () => ({ ok: true as const, undo: "u" }))
    await view("view=people", [], { people }, { removePerson } as unknown as Partial<OutreachWrites>)
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "cactus" } })
    fireEvent.click(screen.getByRole("button", { name: "More for P0" }))
    await act(async () => fireEvent.click(await screen.findByRole("menuitem", { name: /Remove/ })))
    expect(region("People")).toHaveTextContent("Nothing in the tracker matches “cactus”.")
    expect(screen.getByRole("searchbox")).toHaveValue("cactus")
  })
})

describe("Add a person", () => {
  const jobs = [job(1, "Mesa Robotics", "QA Engineer", "2026-12-15"), job(2, "Arroyo", "Analyst", "2026-12-15")]
  const open = async (addPerson = vi.fn(async () => ({ ok: true as const, id: "9", undo: "u" }))) => {
    await view("view=people", jobs, {}, { addPerson } as unknown as Partial<OutreachWrites>)
    fireEvent.click(screen.getByRole("button", { name: "Add a person" }))
    return { addPerson, dialog: await screen.findByRole("dialog") }
  }

  it("finds the job by words from its company and title, and saves the day", async () => {
    const { addPerson, dialog } = await open()
    const d = within(dialog)
    fireEvent.change(d.getByLabelText("Name"), { target: { value: "Rosa" } })
    fireEvent.change(d.getByPlaceholderText(/Search your jobs/), { target: { value: "mesa qa" } })
    fireEvent.click(d.getByRole("option", { name: /QA Engineer/ }))
    fireEvent.change(d.getByLabelText("Day you wrote"), { target: { value: "2026-12-20" } })
    expect(dialog).toHaveTextContent("A nudge was due Dec 24, so this shows on Home right away.")
    await act(async () => {
      const button = d.getByRole("button", { name: "Add" })
      fireEvent.click(button)
      fireEvent.click(button)
    })
    expect(addPerson).toHaveBeenCalledTimes(1)
    expect(addPerson).toHaveBeenCalledWith({ jobId: "1", name: "Rosa", role: undefined, linkedin: undefined, wrote: { day: "2026-12-20", status: "asked" } })
  })

  it("says what's missing, one thing at a time, and refuses a day to come", async () => {
    const { addPerson, dialog } = await open()
    const d = within(dialog)
    const add = () => fireEvent.click(d.getByRole("button", { name: "Add" }))
    add()
    expect(d.getByRole("alert")).toHaveTextContent("Add their name.")
    fireEvent.change(d.getByLabelText("Name"), { target: { value: "Rosa" } })
    add()
    expect(d.getByRole("alert")).toHaveTextContent("Pick the job you wrote about.")
    fireEvent.change(d.getByPlaceholderText(/Search your jobs/), { target: { value: "mesa" } })
    fireEvent.click(d.getByRole("option", { name: /QA Engineer/ }))
    fireEvent.change(d.getByLabelText("Day you wrote"), { target: { value: "2026-12-30" } })
    add()
    expect(d.getByRole("alert")).toHaveTextContent("That day hasn't come yet.")
    expect(addPerson).not.toHaveBeenCalled()
  })
})

describe("the job page's line", () => {
  const here = job(1, "Verolia", "New role", "", "new")
  const line = async (jobs: Job[], people: Person[] = []) => {
    await show(<HereLine job={here} people={people} />, [here, ...jobs])
    return document.body.textContent
  }

  it("isn't there with nothing to say", async () => {
    expect(await line([job(2, "Other", "Dev", "2026-12-03")])).toBe("")
  })
  it("names the applications and who you know", async () => {
    expect(await line([job(2, "VEROLIA, Inc.", "Data Analyst", "2026-12-03", "applied")], [person(3, "Priya Shah", { company: "Verolia", jobId: "2", status: "replied" })])).toBe("You applied here: Data Analyst, Dec 3 · Applied. You know Priya Shah.")
  })
  it("a similar name is only a hint", async () => {
    expect(await line([job(2, "Verolina", "Dev", "2026-12-03")])).toBe("Similar name: you applied to Verolina on Dec 3. It may be another company.")
  })
})
