/** Jobs you added yourself: where they show, what's said about them, and the words of the dialog. */
import { spawnSync } from "node:child_process"
import path from "node:path"

import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { AddJob, ScoreAdded } from "@/components/app/add-job"
import { ActionToast } from "@/components/app/action-toast"
import { LifecycleProvider } from "@/components/app/lifecycle-provider"
import { CANT } from "@/lib/add-job-shared"
import { buildLists, listFor, placeOf, wording } from "@/lib/lifecycle"
import { fromLink, homeOf } from "@/lib/routes"
import type { Job } from "@/lib/types"

import { FAKE_JOBS, FAKE_RUN } from "./fixtures/fake-data"

const nav = vi.hoisted(() => ({ push: vi.fn(), refresh: vi.fn() }))
vi.mock("next/navigation", () => ({ usePathname: () => "/to-apply", useSearchParams: () => new URLSearchParams(), useRouter: () => nav }))

const TODAY = "2026-12-28"
const aging = { olderAfterDays: 3, hideAfterDays: 14 }
const base = FAKE_JOBS.find((j) => j.status === "new" && !j.repostOf && !j.moveFor)!
const mine = (over: Partial<Job> = {}): Job => ({ ...base, id: "900", title: "Senior Data Analyst", company: "Saguaro Labs", score: 12, foundOn: "2026-11-01", added: { on: TODAY, hidden: "title says 'senior'", checkable: true, closed: false }, history: [{ status: "new", date: TODAY }], ...over })
const lists = (jobs: Job[]) => buildLists(jobs, { aging, cutoff: 60, today: TODAY })

afterEach(cleanup)

describe("where an added job is", () => {
  it("is in Added by you and no other New list, whatever its score, age or place", () => {
    for (const job of [mine(), mine({ moveFor: "Boston, MA" }), mine({ score: 99, foundOn: TODAY })]) {
      const l = lists([job])
      expect(l.added).toEqual([job])
      expect([l.newMatches, l.older, l.belowCutoff, l.hidden, l.moving, l.movingOlder, l.movingBelow].flat()).toEqual([])
      expect(listFor("added", l)).toEqual([job])
    }
  })
  it("leaves it once it's saved or skipped, and is never where other jobs go", () => {
    expect(lists([mine({ status: "saved" })]).added).toEqual([])
    expect(lists([mine({ status: "skipped" })]).skipped).toHaveLength(1)
    expect(lists([{ ...mine(), added: undefined }]).added).toEqual([])
  })
  it("is named in words and links", () => {
    expect(placeOf("new", true, true)).toBe("Added by you")
    expect(placeOf("saved", false, true)).toBe("To apply")
    expect(wording("skipped", "new", false, true).where).toBe("out of Added by you")
    expect(homeOf("new", false, true)).toEqual({ label: "Added by you", href: "/new#added" })
    expect(fromLink("added").href).toBe("/new#added")
  })
})

it("says the same as Python when a link can't be read", () => {
  const root = path.resolve(import.meta.dirname, "../..")
  const r = spawnSync("uv", ["run", "--project", root, "python", "-c", "import json; from job_tracker.add_job import CANT; print(json.dumps(CANT))"], { cwd: root, encoding: "utf8" })
  expect(JSON.parse(r.stdout)).toEqual(CANT)
}, 30_000)

describe("the dialog", () => {
  const answers: unknown[] = []
  const asked: Record<string, unknown>[] = []
  beforeEach(() => {
    answers.length = asked.length = 0
    nav.push.mockReset()
    nav.refresh.mockReset()
    vi.stubGlobal("fetch", async (_: string, init: RequestInit) => {
      asked.push(JSON.parse(init.body as string))
      const a = answers.shift()
      if (a instanceof Error) throw a
      return { json: async () => a }
    })
  })
  const app = (jobs: Job[]) => (
    <LifecycleProvider jobs={jobs} today={TODAY} lastRun={FAKE_RUN} aging={aging} cutoff={60}>
      <AddJob />
      <ScoreAdded />
      <ActionToast />
    </LifecycleProvider>
  )
  const found = { state: "found", fields: { title: "Senior Data Analyst", company: "Saguaro Labs", location: "Tempe, AZ", pay: "", description: "x".repeat(300) }, flags: ["Asks for 5+ years"], hidden: "level: title says 'senior'", guessed: [], similar: null, repost: false, draft: { n: 1 } }
  const lookUp = async () => {
    fireEvent.click(screen.getByRole("button", { name: "Add a job" }))
    fireEvent.change(await screen.findByLabelText("The job's link"), { target: { value: " https://x.example/1 " } })
    fireEvent.click(screen.getByRole("button", { name: "Look up" }))
  }

  it("adds what you corrected, then saves it to To apply with the usual toast", async () => {
    answers.push(found, { state: "added", id: 900 }, { state: "error" })
    const view = render(app([]))
    await lookUp()
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }))
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Data Analyst" } })
    await act(async () => void fireEvent.click(screen.getByRole("button", { name: "Add to To apply" })))
    expect(asked[0]).toEqual({ do: "look", link: "https://x.example/1" })
    expect(asked[1]).toEqual({ do: "add", draft: { n: 1 }, fields: { ...found.fields, title: "Data Analyst" } })
    expect(nav.refresh).toHaveBeenCalledTimes(1)
    view.rerender(app([mine({ title: "Data Analyst", unscored: true })]))
    await waitFor(() => expect(within(screen.getByRole("status")).getByText("Saved")).toBeTruthy())
    expect(screen.queryByRole("dialog")).toBeNull()
    // Scored once, however often the lists reload.
    view.rerender(app([mine({ title: "Data Analyst", unscored: true })]))
    expect(asked.filter((a) => a.do === "score")).toEqual([{ do: "score", id: 900 }])
  })

  it("opens a job you already have, and says where it is", async () => {
    answers.push({ state: "have", id: 900 })
    render(app([mine({ status: "skipped", history: [{ status: "new", date: "2026-12-01" }, { status: "skipped", date: "2026-12-03" }] })]))
    await lookUp()
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/job/900"))
    expect(screen.getByRole("status").textContent).toContain("You already have this · in Skipped since Dec 3")
  })

  it("lets you decide about a job that only looks the same", async () => {
    answers.push({ ...found, similar: 900 }, { state: "similar", id: 901 }, { state: "added", id: 902 })
    render(app([mine({ status: "saved", history: [{ status: "saved", date: "2026-12-03" }] }), mine({ id: "901", status: "applied", history: [{ status: "applied", date: "2026-12-04" }] })]))
    await lookUp()
    expect(await screen.findByText(/looks like a job you have, in To apply since Dec 3/)).toBeTruthy()
    await act(async () => void fireEvent.click(screen.getByRole("button", { name: "Add to To apply" })))
    expect(asked[1]).toMatchObject({ do: "add", anyway: 900 })
    // Another one turned up meanwhile: asked again, never added unseen.
    expect(await screen.findByText(/in Applied since Dec 4/)).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Open it" }))
    expect(nav.push).toHaveBeenCalledWith("/job/901")
  })

  it("never lets a late answer replace what you're typing", async () => {
    let answer: (a: unknown) => void = () => {}
    vi.stubGlobal("fetch", () => new Promise((r) => (answer = (a) => r({ json: async () => a }))))
    render(app([mine()]))
    await lookUp()
    fireEvent.click(screen.getByRole("button", { name: "Paste the text instead" }))
    fireEvent.change(await screen.findByLabelText("The job's text"), { target: { value: "My text" } })
    await act(async () => answer({ state: "have", id: 900 }))
    expect((screen.getByLabelText("The job's text") as HTMLTextAreaElement).value).toBe("My text")
    expect(nav.push).not.toHaveBeenCalled()
    expect(screen.getByRole("button", { name: "Read it" }).getAttribute("aria-disabled")).toBe("false")
  })

  it("keeps your corrections when you go back and look the same link up again", async () => {
    answers.push(found)
    render(app([]))
    await lookUp()
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }))
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Fixed" } })
    fireEvent.click(screen.getByRole("button", { name: "Back" }))
    fireEvent.click(await screen.findByRole("button", { name: "Back" }))
    fireEvent.click(await screen.findByRole("button", { name: "Look up" }))
    expect(await screen.findByRole("heading", { name: "Fixed" })).toBeTruthy()
    expect(asked).toHaveLength(1)
  })

  it("can't be typed in while it's being saved", async () => {
    vi.stubGlobal("fetch", (_: string, init: RequestInit) => (JSON.parse(init.body as string).do === "look" ? Promise.resolve({ json: async () => found }) : new Promise(() => {})))
    render(app([]))
    await lookUp()
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }))
    fireEvent.click(screen.getByRole("button", { name: "Keep for later" }))
    await waitFor(() => expect((screen.getByLabelText("Title") as HTMLInputElement).readOnly).toBe(true))
  })

  it("still goes to To apply when you leave the page while it's being added", async () => {
    answers.push(found, { state: "added", id: 900 })
    const view = render(app([]))
    await lookUp()
    const add = await screen.findByRole("button", { name: "Add to To apply" })
    fireEvent.click(add)
    view.unmount() // Back, or a reload
    await act(async () => {})
    render(app([mine({ title: "Data Analyst" })]))
    await waitFor(() => expect(within(screen.getByRole("status")).getByText("Saved")).toBeTruthy(), { timeout: 4000 })
    expect(sessionStorage.length).toBe(0)
  })

  it("keeps what you typed when the app can't be reached", async () => {
    answers.push(new Error("down"))
    render(app([]))
    await lookUp()
    expect((await screen.findByRole("alert")).textContent).toContain("Couldn't look it up")
    expect((screen.getByLabelText("The job's link") as HTMLInputElement).value).toBe(" https://x.example/1 ")
  })
})
