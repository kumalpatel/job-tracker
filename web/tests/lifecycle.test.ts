import { describe, expect, it } from "vitest"

import {
  ageBucket,
  ageNote,
  applyBlocked,
  buildLists,
  clampAging,
  freshPhrase,
  listFor,
  progressIndex,
  reopenTo,
  saveBlocked,
  searchJobs,
  statusesOf,
  wording,
} from "@/lib/lifecycle"
import type { Job } from "@/lib/types"

const TODAY = "2026-12-18"
const RULE = { olderAfterDays: 3, hideAfterDays: 14 }

function job(over: Partial<Job> & { id: string }): Job {
  return {
    title: `Job ${over.id}`,
    company: "Acme",
    location: "Phoenix, AZ",
    remote: false,
    source: "Greenhouse",
    family: "software",
    score: 80,
    foundOn: TODAY,
    reasons: [],
    flags: [],
    about: "",
    does: [],
    wants: [],
    status: "new",
    history: [{ status: "new", date: over.foundOn ?? TODAY }],
    url: "https://example.com",
    ...over,
  }
}

describe("aging", () => {
  it("keeps a job in New matches for 3 days, Older until 14, then hides it", () => {
    expect(ageBucket("2026-12-18", RULE, TODAY)).toBe("fresh")
    expect(ageBucket("2026-12-16", RULE, TODAY)).toBe("fresh")
    expect(ageBucket("2026-12-15", RULE, TODAY)).toBe("older")
    expect(ageBucket("2026-12-05", RULE, TODAY)).toBe("older")
    expect(ageBucket("2026-12-04", RULE, TODAY)).toBe("hidden")
  })

  it("says what happened in plain words", () => {
    expect(ageNote("2026-12-18", RULE, TODAY)).toBe("Found today")
    expect(ageNote("2026-12-16", RULE, TODAY)).toBe("Found 2 days ago · moves to Older tomorrow")
    expect(ageNote("2026-12-13", RULE, TODAY)).toBe("Found 5 days ago · moved to Older")
    expect(ageNote("2026-12-01", RULE, TODAY)).toBe("Found 17 days ago · hidden after 14 days untouched")
  })

  it("headings follow the rule", () => {
    expect(freshPhrase({ olderAfterDays: 3 })).toBe("found today or in the past 2 days")
    expect(freshPhrase({ olderAfterDays: 2 })).toBe("found today or yesterday")
    expect(freshPhrase({ olderAfterDays: 1 })).toBe("found today")
  })

  it("never lets hiding come before Older", () => {
    expect(clampAging({ olderAfterDays: 20 }, RULE)).toEqual({ olderAfterDays: 20, hideAfterDays: 21 })
    expect(clampAging({ olderAfterDays: 0 }, RULE)).toEqual({ olderAfterDays: 1, hideAfterDays: 14 })
  })
})

describe("lists", () => {
  const jobs = [
    job({ id: "fresh-high", score: 90 }),
    job({ id: "fresh-low", score: 50 }),
    job({ id: "fresh-data", score: 70, family: "data" }),
    job({ id: "older", score: 75, foundOn: "2026-12-12" }),
    job({ id: "hidden", score: 99, foundOn: "2026-11-01" }),
    job({ id: "saved", status: "saved", history: [{ status: "new", date: "2026-12-10" }, { status: "saved", date: "2026-12-11" }] }),
    job({ id: "offer", status: "offer", history: [{ status: "applied", date: "2026-12-01" }, { status: "offer", date: "2026-12-15" }] }),
    job({ id: "applied", status: "applied", history: [{ status: "applied", date: "2026-12-17" }] }),
  ]
  const lists = buildLists(jobs, { aging: RULE, cutoff: 60, today: TODAY })

  it("applies the 60 cutoff to untouched jobs only", () => {
    expect(lists.newMatches.map((j) => j.id)).toEqual(["fresh-high", "fresh-data"])
    expect(lists.belowCutoff.map((j) => j.id)).toEqual(["fresh-low"])
    expect(lists.older.map((j) => j.id)).toEqual(["older"])
    expect(lists.hidden.map((j) => j.id)).toEqual(["hidden"])
  })

  it("orders applications furthest along first", () => {
    expect(lists.applications.map((j) => j.id)).toEqual(["offer", "applied"])
  })

  it("carries the Software / Data filter into stepping, only for New matches lists", () => {
    expect(listFor("new", lists, "data").map((j) => j.id)).toEqual(["fresh-data"])
    expect(listFor("new", lists, null).map((j) => j.id)).toEqual(["fresh-high", "fresh-data"])
    expect(listFor("to-apply", lists, "data").map((j) => j.id)).toEqual(["saved"])
  })

  it("steps through Applications in the page's order: furthest along first", () => {
    expect(listFor("applications", lists).map((j) => j.id)).toEqual(["offer", "applied"])
  })

  it("carries the stage filter into stepping through Applications", () => {
    expect(listFor("applications", lists, "applied").map((j) => j.id)).toEqual(["applied"])
    expect(listFor("applications", lists, "interviewing")).toEqual([])
    expect(listFor("applications", lists, "data").map((j) => j.id)).toEqual(["offer", "applied"])
  })

  it("search finds hidden jobs too", () => {
    expect(searchJobs(jobs, "job hidden").map((j) => j.id)).toEqual(["hidden"])
    expect(searchJobs(jobs, "   ")).toEqual([])
  })

  it("knows which statuses belong to each list", () => {
    expect(statusesOf("older")).toEqual(["new"])
    expect(statusesOf("applications")).toEqual(["applied", "interviewing", "offer"])
    expect(statusesOf("applications", "offer")).toEqual(["offer"])
    expect(statusesOf("to-apply", "offer")).toEqual(["saved"])
  })
})

describe("actions", () => {
  it("says what happened and where the job went", () => {
    expect(wording("saved", "new")).toEqual({ headline: "Saved", where: "moved to To apply" })
    expect(wording("skipped", "new")).toEqual({ headline: "Skipped", where: "hidden from New matches" })
    expect(wording("applied", "saved")).toEqual({ headline: "Marked as applied", where: "moved to Applications" })
    expect(wording("saved", "applied")).toEqual({ headline: "Moved back", where: "now in To apply" })
  })

  it("refuses to save or apply to a repost of an application", () => {
    const repost = job({ id: "r", repostOf: { jobId: "x", kind: "applied", on: "2026-11-20" } })
    expect(saveBlocked(repost)?.headline).toBe("Already applied Nov 20")
    expect(applyBlocked(repost)?.headline).toBe("Already applied Nov 20")
    expect(saveBlocked(job({ id: "n" }))).toBeNull()
    expect(applyBlocked(job({ id: "a", status: "interviewing" }))?.headline).toBe("Already applied")
  })

  it("shows progress at the current step, or the furthest reached after closing", () => {
    expect(progressIndex(job({ id: "s", status: "saved" }))).toBe(1)
    const closed = job({
      id: "c",
      status: "closed",
      history: [
        { status: "applied", date: "2026-12-01" },
        { status: "interviewing", date: "2026-12-05" },
        { status: "closed", date: "2026-12-10" },
      ],
    })
    expect(progressIndex(closed)).toBe(3)
    expect(reopenTo(closed)).toBe("interviewing")
  })
})

describe("About the job paragraphs", () => {
  it("splits on blank lines, and groups run-on text into a few sentences each", async () => {
    const { toParagraphs } = await import("@/components/pages/job-page")
    expect(toParagraphs("One.\n\nTwo\nlines.")).toEqual(["One.", "Two\nlines."])
    expect(toParagraphs("A one. B two! C three? D four. E five.")).toEqual(["A one. B two! C three?", "D four. E five."])
    expect(toParagraphs("No full stop at the end")).toEqual(["No full stop at the end"])
    // A full stop inside a word, a number or an abbreviation isn't the end of a sentence.
    expect(
      toParagraphs("A framework (e.g. React). Back end (e.g. Node.js). Pay: $95,700.00 - $116,000.00 per year. Acme Inc. hires in the U.S. now. Last one."),
    ).toEqual(["A framework (e.g. React). Back end (e.g. Node.js). Pay: $95,700.00 - $116,000.00 per year.", "Acme Inc. hires in the U.S. now. Last one."])
    // A list number stays with its item, even across a paragraph break.
    expect(toParagraphs("What You'll Do: 1. Design the system. 2. Build it. 3. Ship it. 4. Support it.")).toEqual([
      "What You'll Do: 1. Design the system. 2. Build it. 3. Ship it.",
      "4. Support it.",
    ])
    expect(toParagraphs("Python, Java, etc. Benefits are good. One. Two.")).toEqual(["Python, Java, etc. Benefits are good. One.", "Two."])
    // Long run-on text stays fast (each piece is checked once, not the growing sentence).
    const started = performance.now()
    expect(toParagraphs("x a. B ".repeat(20000)).length).toBeGreaterThan(0)
    expect(performance.now() - started).toBeLessThan(1000)
    expect(toParagraphs("Ends with quote.\" Next one! Why? 5 more.")).toEqual(["Ends with quote.\" Next one! Why?", "5 more."])
    expect(toParagraphs("   ")).toEqual([])
  })
})

describe("Worth moving for", () => {
  const away = (over: Partial<Job> & { id: string }) => job({ moveFor: "Boston, MA", location: "Boston, MA", ...over })
  const jobs = [
    job({ id: "near", score: 90 }),
    job({ id: "near-skipped", status: "skipped", history: [{ status: "skipped", date: TODAY }] }),
    away({ id: "away-high", score: 88 }),
    away({ id: "away-data", score: 70, family: "data" }),
    away({ id: "away-low", score: 40 }),
    away({ id: "away-older", score: 75, foundOn: "2026-12-12" }),
    away({ id: "away-hidden", score: 95, foundOn: "2026-11-01" }),
    away({ id: "away-skipped", status: "skipped", history: [{ status: "skipped", date: TODAY }] }),
    away({ id: "away-saved", status: "saved", history: [{ status: "saved", date: TODAY }] }),
  ]
  const lists = buildLists(jobs, { aging: RULE, cutoff: 60, today: TODAY })

  it("keeps jobs that need a move out of New matches and its side column", () => {
    expect(lists.newMatches.map((j) => j.id)).toEqual(["near"])
    expect(lists.older).toEqual([])
    expect(lists.belowCutoff).toEqual([])
    expect(lists.skipped.map((j) => j.id)).toEqual(["near-skipped"])
  })

  it("gives them their own lists, with the same cutoff and aging", () => {
    expect(lists.moving.map((j) => j.id)).toEqual(["away-high", "away-data"])
    expect(lists.movingOlder.map((j) => j.id)).toEqual(["away-older"])
    expect(lists.movingBelow.map((j) => j.id)).toEqual(["away-low"])
    expect(lists.movingSkipped.map((j) => j.id)).toEqual(["away-skipped"])
    expect(lists.hidden.map((j) => j.id)).toEqual(["away-hidden"]) // search still finds it
  })

  it("sends a saved one to To apply like any other", () => {
    expect(lists.toApply.map((j) => j.id)).toEqual(["away-saved"])
  })

  it("steps through its lists, with the Role filter", () => {
    expect(listFor("moving", lists).map((j) => j.id)).toEqual(["away-high", "away-data"])
    expect(listFor("moving", lists, "data").map((j) => j.id)).toEqual(["away-data"])
    expect(listFor("moving-older", lists).map((j) => j.id)).toEqual(["away-older"])
    expect(listFor("moving-below", lists).map((j) => j.id)).toEqual(["away-low"])
    expect(listFor("moving-skipped", lists).map((j) => j.id)).toEqual(["away-skipped"])
    expect(statusesOf("moving")).toEqual(["new"])
    expect(statusesOf("moving-skipped")).toEqual(["skipped"])
  })

  it("names its list in what an action says", () => {
    expect(wording("skipped", "new", true)).toEqual({ headline: "Skipped", where: "hidden from Worth moving for" })
    expect(wording("new", "saved", true)).toEqual({ headline: "Moved back", where: "now in Worth moving for" })
    expect(wording("saved", "new", true)).toEqual({ headline: "Saved", where: "moved to To apply" })
    expect(wording("new", "skipped")).toEqual({ headline: "Moved back", where: "now in New matches" })
  })
})
