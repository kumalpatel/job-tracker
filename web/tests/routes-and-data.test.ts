import { describe, expect, it } from "vitest"

import { getJob, getJobs, getResume, getSettings, getSources, getToday } from "@/lib/data"
import { formatLongDate, relativeDay, safeUrl } from "@/lib/format"
import { fromLink, homeOf, jobHref } from "@/lib/routes"

describe("routes", () => {
  it("carries the list and its filter in the job link", () => {
    expect(jobHref("abc", "new", "data")).toBe("/job/abc?from=new&family=data")
    expect(jobHref("abc", "to-apply", "data")).toBe("/job/abc?from=to-apply")
    expect(jobHref("abc")).toBe("/job/abc")
    expect(jobHref("abc", "new", null, { done: true })).toBe("/job/abc?from=new&done=1")
    expect(jobHref("abc", "applications", "interviewing")).toBe("/job/abc?from=applications&stage=interviewing")
    // A filter only goes with the list it belongs to.
    expect(jobHref("abc", "applications", "data")).toBe("/job/abc?from=applications")
    expect(jobHref("abc", "new", "offer")).toBe("/job/abc?from=new")
  })

  it("names the filtered list and links back to it", () => {
    expect(fromLink("new", "data")).toEqual({ label: "New matches · Data", href: "/new?family=data" })
    expect(fromLink("older", "software")).toEqual({ label: "Older · Software", href: "/new?family=software#older" })
    expect(fromLink("to-apply")).toEqual({ label: "To apply", href: "/to-apply" })
    expect(fromLink("applications", "interviewing")).toEqual({ label: "Applications · Interviewing", href: "/applications?stage=interviewing" })
    expect(fromLink("applications")).toEqual({ label: "Applications", href: "/applications" })
  })

  it("sends each status to its page", () => {
    expect(homeOf("saved").href).toBe("/to-apply")
    expect(homeOf("interviewing").href).toBe("/applications?stage=interviewing")
    expect(homeOf("skipped").href).toBe("/new#skipped")
  })
})

describe("data module", () => {
  it("returns every job, best match first, with unique ids", async () => {
    const jobs = await getJobs()
    expect(jobs.length).toBeGreaterThan(50)
    expect(new Set(jobs.map((j) => j.id)).size).toBe(jobs.length)
    for (let i = 1; i < jobs.length; i++) expect(jobs[i - 1].score).toBeGreaterThanOrEqual(jobs[i].score)
  })

  it("finds one job by id, or null", async () => {
    const [first] = await getJobs()
    expect((await getJob(first.id))?.title).toBe(first.title)
    expect(await getJob("no-such-job")).toBeNull()
  })

  it("hands out job copies too", async () => {
    const [first] = await getJobs()
    first.history.push({ status: "skipped", date: "2026-12-18" })
    expect((await getJob(first.id))?.history.length).toBe(first.history.length - 1)
  })

  it("hands out copies, so callers can't change the source", async () => {
    const s = await getSettings()
    s.cutoff = 5
    expect((await getSettings()).cutoff).toBe(60)
    expect((await getSources()).length).toBeGreaterThan(0)
    expect((await getResume()).skills.length).toBeGreaterThan(0)
  })

  it("has a fixed today while the data is fake", async () => {
    const today = await getToday()
    expect(formatLongDate(today)).toBe("Friday, December 18")
    expect(relativeDay("2026-12-17", today)).toBe("yesterday")
    expect(relativeDay("2026-10-06", today)).toBe("Oct 6")
  })
})

describe("safeUrl", () => {
  it("only lets plain web links through", () => {
    expect(safeUrl("https://boards.greenhouse.io/acme/jobs/1")).toBe("https://boards.greenhouse.io/acme/jobs/1")
    expect(safeUrl("javascript:alert(1)")).toBeNull()
    expect(safeUrl("data:text/html,hi")).toBeNull()
    expect(safeUrl("not a url")).toBeNull()
    expect(safeUrl(null)).toBeNull()
  })
})
