import { describe, expect, it } from "vitest"

import { safeUrl } from "@/lib/format"
import { FAMILIES, FAMILY_LABEL, isFamily, listFor } from "@/lib/lifecycle"
import { backTo, fromLink, homeOf, jobHref } from "@/lib/routes"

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

  it("marks a job opened from Home, with no list filter", () => {
    expect(jobHref("abc", "home")).toBe("/job/abc?from=home")
    expect(jobHref("abc", "home", "data")).toBe("/job/abc?from=home")
  })

  it("names the page you came from for the back link, and falls back to Home", () => {
    const titleOf = (id: string) => (id === "7" ? "Data Analyst" : null)
    expect(backTo("/", titleOf)).toEqual({ label: "Home", href: "/" })
    expect(backTo("/new", titleOf)).toEqual({ label: "New matches", href: "/new" })
    expect(backTo("/new?family=data", titleOf)).toEqual({ label: "New matches · Data", href: "/new?family=data" })
    expect(backTo("/applications?stage=interviewing", titleOf)).toEqual({ label: "Applications · Interviewing", href: "/applications?stage=interviewing" })
    expect(backTo("/applications?stage=closed", titleOf)).toEqual({ label: "Closed applications", href: "/applications?stage=closed" })
    expect(backTo("/to-apply", titleOf)).toEqual({ label: "To apply", href: "/to-apply" })
    expect(backTo("/settings", titleOf)).toEqual({ label: "Settings", href: "/settings" })
    expect(backTo("/job/7?from=new", titleOf)).toEqual({ label: "Data Analyst", href: "/job/7?from=new" })
    // None, a job it can't name, a page it doesn't know, or not this app: Home.
    for (const url of [null, "/job/99", "/nowhere", "https://example.com/", "//example.com/new"]) expect(backTo(url, titleOf)).toEqual({ label: "Home", href: "/" })
  })

  it("names the filtered list and links back to it", () => {
    expect(fromLink("new", "data")).toEqual({ label: "New matches · Data", href: "/new?family=data" })
    expect(fromLink("older", "software")).toEqual({ label: "Older · Software", href: "/new?family=software#older" })
    expect(fromLink("to-apply")).toEqual({ label: "To apply", href: "/to-apply" })
    expect(fromLink("applications", "interviewing")).toEqual({ label: "Applications · Interviewing", href: "/applications?stage=interviewing" })
    expect(fromLink("applications")).toEqual({ label: "Applications", href: "/applications" })
  })

  it("carries a role family into Older, Below your cutoff and Skipped", () => {
    expect(fromLink("skipped", "ai_ml")).toEqual({ label: "Skipped · AI & ML", href: "/new?family=ai_ml#skipped" })
    expect(fromLink("below", "it_systems")).toEqual({ label: "Below your cutoff · IT & systems", href: "/new?family=it_systems#below" })
    expect(jobHref("abc", "skipped", "qa")).toBe("/job/abc?from=skipped&family=qa")
  })

  it("sends each status to its page", () => {
    expect(homeOf("saved").href).toBe("/to-apply")
    expect(homeOf("interviewing").href).toBe("/applications?stage=interviewing")
    expect(homeOf("skipped").href).toBe("/new#skipped")
  })

  it("has its own links for Worth moving for and its side column", () => {
    expect(jobHref("abc", "moving", "data")).toBe("/job/abc?from=moving&family=data")
    expect(jobHref("abc", "moving-skipped", "qa")).toBe("/job/abc?from=moving-skipped&family=qa")
    expect(fromLink("moving", "data")).toEqual({ label: "Worth moving for · Data", href: "/moving?family=data" })
    expect(fromLink("moving-older")).toEqual({ label: "Worth moving for · Older", href: "/moving#older" })
    expect(fromLink("moving-below", "web")).toEqual({ label: "Worth moving for · Below your cutoff · Web", href: "/moving?family=web#below" })
    expect(fromLink("moving-skipped")).toEqual({ label: "Worth moving for · Skipped", href: "/moving#skipped" })
    expect(homeOf("new", true)).toEqual({ label: "Worth moving for", href: "/moving" })
    expect(homeOf("skipped", true).href).toBe("/moving#skipped")
    expect(homeOf("saved", true).href).toBe("/to-apply")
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

describe("role families", () => {
  it("has all 15, in the Role filter's order, with their labels", () => {
    expect(FAMILIES.map((f) => FAMILY_LABEL[f])).toEqual([
      "Software", "Web", "Mobile", "AI & ML", "Data", "DevOps & cloud", "QA & testing", "Security", "IT & systems",
      "Networks, telecom & data center", "Hardware & electronics", "Solutions & support", "Business analysis & projects", "UX & technical writing",
      "Product & platform",
    ]) // prettier-ignore
    expect(isFamily("devops_cloud")).toBe(true)
    expect(isFamily("Software")).toBe(false)
    expect(isFamily(null)).toBe(false)
  })

  it("narrows the Skipped list when stepping", () => {
    const job = (id: string, family: "data" | "web") => ({ id, family }) as never
    const lists = { skipped: [job("a", "data"), job("b", "web")] } as never
    expect(listFor("skipped", lists, "web").map((j) => j.id)).toEqual(["b"])
    expect(listFor("skipped", lists, null).map((j) => j.id)).toEqual(["a", "b"])
  })
})
