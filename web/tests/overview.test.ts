/**
 * Companies you've applied to and people you've contacted: the pure rules (docs/COMPANIES_PEOPLE_PLAN.md).
 * Same company, similar names, applied dates, the last thing that happened, and who counts as known.
 */
import { describe, expect, it } from "vitest"

import {
  appliedOn,
  appliedWords,
  atThisCompany,
  companyGroups,
  dueOn,
  knownPeople,
  knownWords,
  lastThing,
  lastWrote,
  likeness,
  matches,
  maybeSameCompany,
  nudgesDue,
  personGroups,
  sameCompanyKey,
  wroteDayOk,
  wroteWords,
  type Person,
} from "@/lib/overview-shared"
import { backTo, readView, viewHref } from "@/lib/routes"
import type { Job, Status, StatusEvent } from "@/lib/types"

import { FAKE_JOBS } from "./fixtures/fake-data"

const TODAY = "2026-12-29"
const h = (...e: [Status, string][]): StatusEvent[] => e.map(([status, date]) => ({ status, date }))
let next = 100
function job(company: string, history: StatusEvent[], more: Partial<Job> = {}): Job {
  const id = String(next++)
  return { ...FAKE_JOBS[0], repostOf: undefined, closedReason: undefined, id, title: `Job ${id}`, company, history, status: history[history.length - 1].status, ...more }
}
const applied = (company: string, day: string, more: Partial<Job> = {}) => job(company, h(["new", "2026-11-01"], ["applied", day]), more)
function person(name: string, more: Partial<Person> = {}): Person {
  const status = more.status ?? "asked"
  return { id: String(next++), jobId: "1", name, role: null, linkedinUrl: null, stored: status, status, askedOn: null, nudgedOn: null, fromPost: false, version: "v", title: "Data Analyst", company: "Arroyo Health", jobStatus: "applied", open: true, ...more }
}

describe("the same company", () => {
  it("ignores capitals, punctuation and legal endings", () => {
    for (const [a, b] of [["Mesa Robotics, Inc.", "MESA ROBOTICS"], ["Cogent Security LLC", "COGENT SECURITY"], ["GitLab Inc", "GitLab"]]) expect(sameCompanyKey(a)).toBe(sameCompanyKey(b))
  })

  it("matches nothing when the posting names no company", () => {
    for (const n of ["", "  ", "Unknown company", "!!!"]) expect(sameCompanyKey(n)).toBe("")
    const a = applied("Unknown company", "2026-12-01")
    const b = applied("Unknown company", "2026-12-02")
    expect(companyGroups([a, b], { people: [], latest: {} })).toHaveLength(2)
    expect(atThisCompany(a, [a, b], [person("X", { company: "Unknown company", jobId: b.id })])).toEqual({ applied: [], know: [], wrote: [], similar: null })
  })
})

describe("similar names are a hint, never a match", () => {
  it("finds the pairs in the tracker on Dec 29, 2026", () => {
    const pairs = [
      ["Verolia", "Verolina"],
      ["Accenture", "Accenture Federal Services"],
      ["Forge", "Forge Biologics"],
      ["Raytheon", "Raytheon Rafael Area Protection Systems R2S"],
      ["Siemens", "Siemens Healthineers"],
      ["TTEC", "TTEC Digital"],
    ]
    for (const [a, b] of pairs) {
      expect(maybeSameCompany(sameCompanyKey(a), sameCompanyKey(b)), `${a} / ${b}`).toBe(true)
      expect(maybeSameCompany(sameCompanyKey(b), sameCompanyKey(a)), `${b} / ${a}`).toBe(true)
    }
  })

  it("leaves different companies alone", () => {
    for (const [a, b] of [["RTX", "Raytheon"], ["Meta", "Metabase"], ["Honeywell", "Honeycomb"], ["", "Acme"], ["Acme", "Acme"]]) expect(maybeSameCompany(sameCompanyKey(a), sameCompanyKey(b)), `${a} / ${b}`).toBe(false)
  })

  it("measures like rapidfuzz's ratio", () => {
    expect(likeness("verolia", "verolina")).toBeCloseTo(93.33, 1)
    expect(likeness("abc", "xyz")).toBe(0)
    expect(likeness("same", "same")).toBe(100)
  })

  it("keeps them as two companies, each naming the other", () => {
    const groups = companyGroups([applied("Verolia", "2026-12-01"), applied("Verolina", "2026-12-03")], { people: [], latest: {} })
    expect(groups.map((g) => [g.name, g.similar])).toEqual([["Verolina", ["Verolia"]], ["Verolia", ["Verolina"]]])
  })
})

describe("the day you applied", () => {
  it("is the first Applied since the job was last New, To apply or Skipped", () => {
    expect(appliedOn(h(["new", "2026-12-01"], ["saved", "2026-12-02"], ["applied", "2026-12-03"], ["interviewing", "2026-12-10"], ["applied", "2026-12-12"]))).toBe("2026-12-03")
    expect(appliedOn(h(["new", "2026-12-01"], ["applied", "2026-12-03"], ["saved", "2026-12-04"], ["applied", "2026-12-08"]))).toBe("2026-12-08")
  })

  it("isn't guessed when the job went straight to Interviewing", () => {
    const j = job("A", h(["saved", "2026-12-01"], ["interviewing", "2026-12-05"]))
    expect(appliedOn(j.history)).toBeNull()
    expect(appliedWords(j)).toBe("date not recorded · Interviewing")
  })
})

describe("the last thing that happened", () => {
  const j = applied("A", "2026-12-03", { id: "7" })
  const at = (what: string, day: string, stage?: true) => ({ "7": { jobId: "7", at: `${day}T18:00:00.000Z`, day, what, ...(stage && { stage }) } })

  it("is empty when nothing has happened since you applied", () => {
    expect(lastThing(j, {})).toBeNull()
    expect(lastThing(j, at("Applied", "2026-12-03", true))).toBeNull()
  })

  it("names an email, a message or a stage change with its day", () => {
    expect(lastThing(j, at("Interview email", "2026-12-18"))).toBe("Interview email, Dec 18")
    expect(lastThing({ ...j, status: "closed", closedReason: "Rejected", history: [...j.history, { status: "closed", date: "2026-12-20" }] }, at("Rejected", "2026-12-20", true))).toBe("Rejected, Dec 20")
  })

  it("a move back to Applied isn't a second application", () => {
    const moved = (d: string) => ({ ...j, history: h(["new", "2026-11-01"], ["applied", "2026-12-03"], ["interviewing", d], ["applied", d]) })
    expect(lastThing(moved("2026-12-12"), {})).toBe("Moved back to Applied, Dec 12")
    expect(lastThing(moved("2026-12-03"), {})).toBe("Moved back to Applied, Dec 3")
  })

  it("shows a stage change just made here, before the page's data has it", () => {
    expect(lastThing({ ...j, status: "interviewing", history: [...j.history, { status: "interviewing", date: "2026-12-29" }] }, at("Interview email", "2026-12-18"))).toBe("Moved to Interviewing, Dec 29")
  })
})

describe("companies", () => {
  it("counts applied, further and closed jobs, not New, To apply or Skipped", () => {
    const jobs = [applied("A", "2026-12-01"), job("B", h(["new", "2026-12-01"])), job("C", h(["saved", "2026-12-01"])), job("D", h(["skipped", "2026-12-01"])), job("E", h(["applied", "2026-12-01"], ["closed", "2026-12-05"]))]
    expect(companyGroups(jobs, { people: [], latest: {} }).map((g) => g.name)).toEqual(["E", "A"])
  })

  it("puts the newest activity first, and a company's people with it", () => {
    const old = applied("Old Co", "2026-11-20")
    const recent = applied("New Co", "2026-12-20")
    const groups = companyGroups([recent, old], { people: [person("Ana", { company: "OLD CO", jobId: "999" })], latest: { [old.id]: { jobId: old.id, at: "2026-12-28T10:00:00.000Z", day: "2026-12-28", what: "Interview email" } } })
    expect(groups.map((g) => [g.name, g.people.length])).toEqual([["Old Co", 1], ["New Co", 0]])
  })
})

describe("people", () => {
  it("last wrote: the later of asked and nudged, or null when neither is stored", () => {
    expect(lastWrote({ askedOn: "2026-12-01", nudgedOn: "2026-12-05" })).toBe("2026-12-05")
    expect(lastWrote({ askedOn: "2026-12-10", nudgedOn: "2026-12-05" })).toBe("2026-12-10")
    expect(lastWrote({ askedOn: null, nudgedOn: null })).toBeNull()
  })

  it("a nudge is due 4 days after asking, only while the job is in To apply or further", () => {
    const p = person("A", { askedOn: "2026-12-25" })
    expect(dueOn(p)).toBe("2026-12-29")
    expect(dueOn({ ...p, jobStatus: "closed" })).toBeNull()
    expect(nudgesDue([p, { ...p, jobStatus: "closed" }, { ...p, askedOn: "2026-12-26" }], TODAY)).toBe(1)
  })

  it("says each state plainly, without a reply date or a guess", () => {
    expect(wroteWords(person("A", { askedOn: "2026-12-25" }), TODAY)).toBe("Wrote Dec 25 · nudge due today")
    expect(wroteWords(person("A", { askedOn: "2026-12-20" }), TODAY)).toBe("Wrote Dec 20 · nudge overdue since Dec 24")
    expect(wroteWords(person("A", { askedOn: "2026-12-29" }), TODAY)).toBe("Wrote today · nudge due Jan 2")
    expect(wroteWords(person("A", { askedOn: "2026-12-15", nudgedOn: "2026-12-19", status: "no_reply", stored: "asked" }), TODAY)).toBe("Nudged Dec 19")
    expect(wroteWords(person("A", { status: "replied" }), TODAY)).toBe("Day you wrote not recorded")
    expect(wroteWords(person("A", { status: "to_message" }), TODAY)).toBe("Not written to yet")
  })

  it("joins two jobs only by the same LinkedIn link", () => {
    const url = "https://www.linkedin.com/in/ana"
    const groups = personGroups([person("Ana", { linkedinUrl: url }), person("Ana R", { linkedinUrl: url.toUpperCase().replace("HTTPS://WWW.LINKEDIN.COM/IN/", "https://www.linkedin.com/in/") }), person("Ben"), person("Ben")], TODAY)
    expect(groups.map((g) => g.entries.length).sort()).toEqual([1, 1, 2])
  })

  it("puts due nudges first (oldest first), then the last written to, then those not written to", () => {
    const order = personGroups(
      [person("Waiting", { status: "to_message" }), person("Old", { status: "replied", askedOn: "2026-12-01" }), person("Due", { askedOn: "2026-12-25" }), person("Overdue", { askedOn: "2026-12-10" }), person("New", { askedOn: "2026-12-28" })],
      TODAY,
    ).map((g) => g.name)
    expect(order).toEqual(["Overdue", "Due", "New", "Old", "Waiting"])
  })
})

describe("who you know", () => {
  it("only someone who replied or referred you; the rest you wrote to", () => {
    const people = [person("Priya Shah", { status: "replied", askedOn: "2026-12-04" }), person("Marcus Lee", { askedOn: "2026-12-15" }), person("Not Yet", { status: "to_message" })]
    expect(knownWords(knownPeople(people))).toEqual(["You know Priya Shah.", "You wrote to Marcus Lee, Dec 15."])
  })

  it("says a name once, and that a day isn't recorded", () => {
    expect(knownWords(knownPeople([person("Ana", { status: "replied" }), person("ana ", { askedOn: "2026-12-01" })]))).toEqual(["You know Ana."])
    expect(knownWords(knownPeople([person("Sam Diaz Jr.", { status: "replied" })]))).toEqual(["You know Sam Diaz Jr."])
    expect(knownWords(knownPeople([person("Ben", { status: "no_reply" })]))).toEqual(["You wrote to Ben, day not recorded."])
  })

  it("gives the day you first wrote, not the nudge's", () => {
    expect(knownWords(knownPeople([person("Marcus Lee", { askedOn: "2026-12-15", nudgedOn: "2026-12-19" })]))).toEqual(["You wrote to Marcus Lee, Dec 15."])
  })

  it("stays short with many people", () => {
    const many = ["A", "B", "C", "D"].map((n, i) => person(n, { status: "replied", askedOn: `2026-12-0${i + 1}` }))
    expect(knownWords(knownPeople(many))).toEqual(["You know D, C and 2 others."])
    expect(knownWords(knownPeople(many.map((p) => ({ ...p, status: "asked" as const }))))).toEqual(["You wrote to D, Dec 4, and 3 others."])
  })
})

describe("the job page's line", () => {
  const here = job("Arroyo Health", h(["new", "2026-12-28"]))
  it("finds other applications and people at the company, not its own", () => {
    const other = applied("ARROYO HEALTH, LLC", "2026-12-03")
    const r = atThisCompany(here, [here, other], [person("Priya", { status: "replied", jobId: other.id }), person("Own", { jobId: here.id })])
    expect(r.applied).toEqual([other])
    expect(r.know.map((p) => p.name)).toEqual(["Priya"])
    expect(r.wrote).toEqual([])
  })

  it("leaves out the application a repost already names", () => {
    const old = applied("Arroyo Health", "2026-12-03")
    expect(atThisCompany({ ...here, repostOf: { jobId: old.id } as Job["repostOf"] }, [here, old], []).applied).toEqual([])
  })

  it("hints at a similar name", () => {
    const near = applied("Arroyo Health Partners", "2026-12-03")
    expect(atThisCompany(here, [here, near], [])).toMatchObject({ applied: [], similar: { company: "Arroyo Health Partners" } })
  })
})

describe("the rest", () => {
  it("a day you wrote is real, not in the future, not a mistyped year", () => {
    expect(wroteDayOk("2026-12-29", TODAY)).toBe(true)
    for (const d of ["2026-12-30", "2026-02-30", "0026-12-01", "", "12/01/2026"]) expect(wroteDayOk(d, TODAY), d).toBe(false)
  })

  it("Find needs every word, in any case", () => {
    expect(matches("mesa QA", "Mesa Robotics", null, "QA Engineer")).toBe(true)
    expect(matches("mesa data", "Mesa Robotics", "QA Engineer")).toBe(false)
    expect(matches("  ", "anything")).toBe(true)
  })

  it("the URL picks the view; a stage filter is always the timeline", () => {
    const view = (q: string) => readView(new URLSearchParams(q))
    expect([view(""), view("view=companies"), view("view=people"), view("view=x"), view("stage=applied&view=people")]).toEqual(["timeline", "companies", "people", "timeline", "timeline"])
    expect(viewHref("timeline")).toBe("/applications")
    expect(backTo("/applications?view=people", () => null)).toEqual({ label: "Applications · People", href: "/applications?view=people" })
    expect(backTo("/applications?stage=offer", () => null)).toEqual({ label: "Applications · Offer", href: "/applications?stage=offer" })
  })
})
