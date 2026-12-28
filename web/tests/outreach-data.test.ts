// @vitest-environment node
/**
 * Networking's rules and server side: the shown status and nudge day, filling drafts, LinkedIn
 * links, and what Home's Follow-ups due lists as people, applications and interviews change. The
 * people and drafts are made up; Python's schema makes the database.
 */
import { writeFileSync } from "node:fs"
import path from "node:path"
import { DatabaseSync } from "node:sqlite"

import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"

import { FAMILIES } from "@/lib/lifecycle"
import type { Family } from "@/lib/types"

import { buildFixtureDb, type FixtureDb } from "./fixtures/db"

vi.mock("next/cache", () => ({ cacheTag: () => {}, cacheLife: () => {}, updateTag: vi.fn() }))
vi.mock("next/server", () => ({ connection: async () => {} }))

let fx: FixtureDb
let outreach: typeof import("@/lib/outreach")
let shared: typeof import("@/lib/outreach-shared")
let dbm: typeof import("@/lib/db")
let raw: DatabaseSync

beforeAll(async () => {
  fx = buildFixtureDb()
  process.env.JOB_TRACKER_DB = fx.file
  outreach = await import("@/lib/outreach")
  shared = await import("@/lib/outreach-shared")
  dbm = await import("@/lib/db")
  raw = new DatabaseSync(fx.file)
}, 60_000)

afterAll(() => {
  raw?.close()
  dbm?.closeDb()
})

beforeEach(() => {
  raw.exec("DELETE FROM contacts; DELETE FROM outreach_drafts; DELETE FROM outreach_runs; DELETE FROM interviews; DELETE FROM followups; DELETE FROM email_messages;")
})

function jobIn(status: string): string {
  const row = raw.prepare("SELECT id FROM jobs WHERE status = ? ORDER BY id LIMIT 1").get(status) as { id: number } | undefined
  if (!row) throw new Error(`the fixture has no ${status} job`)
  return String(row.id)
}

const T = (fn: (c: DatabaseSync) => unknown) => dbm.inTransaction(fn)
const dayAgo = (n: number) => new Date(Date.now() - n * 86_400_000).toISOString().replace(/\.\d{3}Z$/, "+00:00")
const today = () => dbm.localDay(new Date())

describe("rules", () => {
  it("Asked becomes No reply 4 days after the one nudge", () => {
    expect(shared.shownStatus("asked", null, "2026-12-21")).toBe("asked")
    expect(shared.shownStatus("asked", "2026-12-18", "2026-12-21")).toBe("asked")
    expect(shared.shownStatus("asked", "2026-12-17", "2026-12-21")).toBe("no_reply")
    expect(shared.shownStatus("replied", "2026-12-01", "2026-12-21")).toBe("replied")
  })

  it("a nudge is due 4 days after asking, once", () => {
    expect(shared.nudgeDue({ stored: "asked", askedOn: "2026-12-17", nudgedOn: null })).toBe("2026-12-21")
    expect(shared.nudgeDue({ stored: "asked", askedOn: "2026-12-17", nudgedOn: "2026-12-21" })).toBeNull()
    expect(shared.nudgeDue({ stored: "replied", askedOn: "2026-12-17", nudgedOn: null })).toBeNull()
  })

  it("fills a draft's placeholders", () => {
    expect(shared.fill("Hi {first_name}, here: {job_link}", { name: "Jamie Rivera", jobUrl: "https://x.example/1" })).toBe("Hi Jamie, here: https://x.example/1")
    expect(shared.fill("Hi {first_name}, {job_link}", { name: null, jobUrl: null })).toBe("Hi there, [paste the job link]")
    expect(shared.noteLength("Hi {first_name}!", "Al Smith")).toBe(6)
  })

  it("accepts only LinkedIn profile links", () => {
    expect(shared.profileUrl("linkedin.com/in/jane-doe/")).toBe("https://www.linkedin.com/in/jane-doe")
    expect(shared.profileUrl("https://uk.linkedin.com/in/jane?trk=x")).toBe("https://www.linkedin.com/in/jane")
    expect(shared.profileUrl("https://evil.example/in/jane")).toBeNull()
    expect(shared.profileUrl("javascript:alert(1)")).toBeNull()
    expect(shared.profileUrl("https://www.linkedin.com/company/acme")).toBeNull()
  })

  it("builds keyword people searches on LinkedIn", () => {
    const u = new URL(shared.peopleSearch("alumni", "Acme", "Arizona State University", "data"))
    expect(u.origin + u.pathname).toBe("https://www.linkedin.com/search/results/people/")
    expect(u.searchParams.get("keywords")).toBe('Acme "Arizona State University"')
    expect(new URL(shared.peopleSearch("recruiters", "Acme & Co", null, "data")).searchParams.get("keywords")).toBe("Acme & Co recruiter")
    expect(shared.schoolShort("Arizona State University")).toBe("ASU")
    expect(shared.schoolShort("Stanford")).toBe("Stanford")
  })

  it("searches for people who do the job's kind of work", () => {
    const words = (family: Family) => new URL(shared.peopleSearch("team", "Acme", null, family)).searchParams.get("keywords")
    expect(FAMILIES.map((f) => [f, words(f)])).toEqual([
      ["software", "Acme software engineer"],
      ["web", "Acme web developer"],
      ["mobile", "Acme mobile developer"],
      ["ai_ml", "Acme machine learning engineer"],
      ["data", "Acme data analyst"],
      ["devops_cloud", "Acme cloud engineer"],
      ["qa", "Acme QA engineer"],
      ["security", "Acme security analyst"],
      ["it_systems", "Acme IT support"],
      ["networks", "Acme network engineer"],
      ["hardware", "Acme hardware engineer"],
      ["solutions_support", "Acme support engineer"],
      ["analysis_projects", "Acme business analyst"],
      ["ux_writing", "Acme UX designer"],
      ["product_platform", "Acme platform engineer"],
    ])
  })
})

describe("the school", () => {
  it("comes from resume.md's Education", () => {
    const file = path.join(fx.dir, "resume.md")
    writeFileSync(file, "# Test Person\n\n## Education\n\n### B.S. Computer Science, Arizona State University\nTempe, AZ\n")
    expect(outreach.readSchool()).toBe("Arizona State University")
    writeFileSync(file, "# Test Person\n")
    expect(outreach.readSchool()).toBeNull()
  })
})

describe("people and follow-ups", () => {
  it("adds a person, marks them asked, and lists the nudge on day 4", () => {
    const job = jobIn("applied")
    const id = T((c) => outreach.addContact(c, { jobId: job, name: "Jamie Rivera", role: "Recruiter", linkedinUrl: null, fromPost: false })) as string
    let person = outreach.readOutreach(job).contacts[0]
    expect(person.status).toBe("to_message")
    T((c) => outreach.setContactStatus(c, id, "asked", person.version, today()))
    person = outreach.readOutreach(job).contacts[0]
    expect(person.askedOn).toBe(today())
    expect(outreach.readFollowups().filter((f) => f.kind === "nudge")).toHaveLength(0)

    raw.prepare("UPDATE contacts SET asked_at = ? WHERE id = ?").run(dayAgo(4), Number(id))
    const due = outreach.readFollowups().filter((f) => f.kind === "nudge")
    expect(due).toHaveLength(1)
    expect(due[0]).toMatchObject({ refId: id, person: "Jamie Rivera", draft: null })

    // Done: nudged, no more reminders; 4 days later it shows No reply.
    T((c) => outreach.settleNudge(c, id, "done"))
    expect(outreach.readFollowups().filter((f) => f.kind === "nudge")).toHaveLength(0)
    raw.prepare("UPDATE contacts SET nudged_at = ? WHERE id = ?").run(dayAgo(4), Number(id))
    expect(outreach.readOutreach(job).contacts[0].status).toBe("no_reply")
  })

  it("a stale page can't change a person, and Undo puts them back exactly, once", () => {
    const job = jobIn("saved")
    const id = T((c) => outreach.addContact(c, { jobId: job, name: "Ana", role: null, linkedinUrl: "https://www.linkedin.com/in/ana", fromPost: false })) as string
    expect(() => T((c) => outreach.setContactStatus(c, id, "replied", "old", today()))).toThrow(outreach.OutreachRefused)
    const token = T((c) => {
      const before = outreach.snapshotOf(c, id)
      outreach.removeContact(c, id)
      return outreach.keepUndo(c, before.id, before, today())
    }) as string
    expect(outreach.readOutreach(job).contacts).toHaveLength(0)
    T((c) => outreach.restoreContact(c, token, today()))
    expect(outreach.readOutreach(job).contacts[0]).toMatchObject({ id, name: "Ana", linkedinUrl: "https://www.linkedin.com/in/ana" })
    expect(() => T((c) => outreach.restoreContact(c, token, today()))).toThrow(outreach.OutreachRefused)
    expect(() => T((c) => outreach.restoreContact(c, "00000000-0000-0000-0000-000000000000", today()))).toThrow(outreach.OutreachRefused)
  })

  it("Undo is refused once the person changed again, and a removed id is never reused", () => {
    const job = jobIn("saved")
    const id = T((c) => outreach.addContact(c, { jobId: job, name: "Bo", role: null, linkedinUrl: null, fromPost: false })) as string
    const v = outreach.readOutreach(job).contacts[0].version
    const token = T((c) => {
      const before = outreach.snapshotOf(c, id)
      outreach.setContactStatus(c, id, "replied", v, today())
      return outreach.keepUndo(c, before.id, before, today())
    }) as string
    raw.prepare("UPDATE contacts SET status = 'referred', updated_at = 'later' WHERE id = ?").run(Number(id))
    expect(() => T((c) => outreach.restoreContact(c, token, today()))).toThrow(/changed since/)
    T((c) => outreach.removeContact(c, id))
    const next = T((c) => outreach.addContact(c, { jobId: job, name: "Cy", role: null, linkedinUrl: null, fromPost: false })) as string
    expect(Number(next)).toBeGreaterThan(Number(id))
  })

  it("Undo of an add takes them out only while they're unchanged, and a from-the-post person can't come back twice", () => {
    const job = jobIn("saved")
    const add = (name: string, fromPost = false) =>
      T((c) => {
        const id = outreach.addContact(c, { jobId: job, name, role: null, linkedinUrl: null, fromPost })
        return { id, token: outreach.keepUndo(c, id, null, today()) }
      }) as { id: string; token: string }
    const a = add("Eve")
    raw.prepare("UPDATE contacts SET status = 'asked', asked_at = ?, updated_at = 'later' WHERE id = ?").run(dayAgo(0), Number(a.id))
    expect(() => T((c) => outreach.restoreContact(c, a.token, today()))).toThrow(/changed since/)
    const b = add("Fay")
    T((c) => outreach.restoreContact(c, b.token, today()))
    expect(outreach.readOutreach(job).contacts.map((x) => x.name)).toEqual(["Eve"])

    const named = add("Gus", true).id
    const removed = T((c) => {
      const before = outreach.snapshotOf(c, named)
      outreach.removeContact(c, named)
      return outreach.keepUndo(c, named, before, today())
    }) as string
    add("Gus", true)
    expect(() => T((c) => outreach.restoreContact(c, removed, today()))).toThrow(/already back/)
  })

  it("asking again after a reply or No reply starts a fresh clock and a new nudge", () => {
    const job = jobIn("saved")
    const id = T((c) => outreach.addContact(c, { jobId: job, name: "Di", role: null, linkedinUrl: null, fromPost: false })) as string
    raw.prepare("UPDATE contacts SET status = 'asked', asked_at = ?, nudged_at = ? WHERE id = ?").run(dayAgo(12), dayAgo(8), Number(id))
    let p = outreach.readOutreach(job).contacts[0]
    expect(p.status).toBe("no_reply")
    T((c) => outreach.setContactStatus(c, id, "asked", p.version, today()))
    p = outreach.readOutreach(job).contacts[0]
    expect(p).toMatchObject({ status: "asked", askedOn: today(), nudgedOn: null })
  })

  it("only one person from the post, and Skip on a nudge means No reply", () => {
    const job = jobIn("saved")
    T((c) => outreach.addContact(c, { jobId: job, name: "Jamie", role: "Recruiter", linkedinUrl: null, fromPost: true }))
    expect(() => T((c) => outreach.addContact(c, { jobId: job, name: "Jamie", role: "Recruiter", linkedinUrl: null, fromPost: true }))).toThrow(outreach.OutreachRefused)
    const id = outreach.readOutreach(job).contacts[0].id
    raw.prepare("UPDATE contacts SET status = 'asked', asked_at = ? WHERE id = ?").run(dayAgo(5), Number(id))
    T((c) => outreach.settleNudge(c, id, "skipped"))
    expect(outreach.readOutreach(job).contacts[0].status).toBe("no_reply")
    expect(() => T((c) => outreach.settleNudge(c, id, "done"))).toThrow(outreach.OutreachRefused)
  })

  it("a check-in is due 7 days after applying, unless an email came back", () => {
    const job = jobIn("applied")
    raw.prepare("UPDATE status_history SET changed_at = ? WHERE job_id = ? AND status = 'applied'").run(dayAgo(8), Number(job))
    raw.prepare("INSERT INTO outreach_drafts (job_id, kind, text, original, created_at, updated_at) VALUES (?, 'check_in', 'Subject: Hi\n\nHi {first_name},', 'x', 'x', 'x')").run(Number(job))
    raw.prepare("INSERT INTO outreach_runs (job_id, state, started_at, named_name, named_role) VALUES (?, 'done', 'x', 'Jamie Rivera', 'recruiter')").run(Number(job))
    const due = outreach.readFollowups().find((f) => f.key === `check_in:${job}`)
    expect(due).toMatchObject({ kind: "check_in", person: "Jamie Rivera", draft: "Subject: Hi\n\nHi {first_name}," })

    T((c) => outreach.settleFollowup(c, "check_in", job, "done"))
    expect(outreach.readFollowups().find((f) => f.key === `check_in:${job}`)).toBeUndefined()
    T((c) => outreach.unsettleFollowup(c, "check_in", job))
    expect(outreach.readFollowups().find((f) => f.key === `check_in:${job}`)).toBeDefined()

    raw.prepare("INSERT INTO email_messages (gmail_id, received_at, kind, job_id, outcome, created_at, updated_at) VALUES ('g1', ?, 'rejection', ?, 'suggested', 'x', 'x')").run(dayAgo(1), Number(job))
    expect(outreach.readFollowups().find((f) => f.key === `check_in:${job}`)).toBeUndefined()
  })

  it("Mark interviewed makes a thank-you due today; only in Interviewing", () => {
    const job = jobIn("interviewing")
    const id = T((c) => outreach.markInterviewed(c, job, today())) as string
    const due = outreach.readFollowups().find((f) => f.kind === "thank_you")
    expect(due).toMatchObject({ refId: id, dueOn: today() })
    expect(outreach.readOutreach(job).interviews).toEqual([{ id, day: today() }])
    expect(() => T((c) => outreach.markInterviewed(c, job, today()))).toThrow(/already marked/)
    expect(() => T((c) => outreach.undoInterviewed(c, id, "999999"))).toThrow(/already undone/)
    T((c) => outreach.undoInterviewed(c, id, job))
    expect(outreach.readFollowups().find((f) => f.kind === "thank_you")).toBeUndefined()
    expect(() => T((c) => outreach.markInterviewed(c, jobIn("applied"), today()))).toThrow(outreach.OutreachRefused)
  })

  it("an edit is kept, and an empty edit puts the text as written back", () => {
    const job = jobIn("saved")
    raw.prepare("INSERT INTO outreach_drafts (job_id, kind, text, original, created_at, updated_at) VALUES (?, 'nudge', 'orig', 'orig', 'x', 'x')").run(Number(job))
    expect(() => T((c) => outreach.saveDraft(c, job, "nudge", "Hi {firstname}", "x"))).toThrow(/won't be filled in/)
    expect(() => T((c) => outreach.saveDraft(c, job, "nudge", "see {job_link}", "x"))).toThrow(/only filled in/)
    const v = T((c) => outreach.saveDraft(c, job, "nudge", "mine", "x")) as string
    expect(outreach.readOutreach(job).drafts[0]).toMatchObject({ kind: "nudge", text: "mine", edited: true, version: v })
    // A page that saw the old text can't write over the new one.
    expect(() => T((c) => outreach.saveDraft(c, job, "nudge", "stale", "x"))).toThrow(/another tab/)
    T((c) => outreach.saveDraft(c, job, "nudge", "  ", v))
    expect(outreach.readOutreach(job).drafts[0]).toMatchObject({ kind: "nudge", text: "orig", edited: false })
  })

  it("a running row whose process is gone reads as crashed; a done one gives the named person", () => {
    const job = jobIn("saved")
    raw.prepare("INSERT INTO outreach_runs (job_id, state, pid, started_at, finished_at, named_name, named_role) VALUES (?, 'done', 1, ?, ?, 'Jamie Rivera', 'hiring_manager')").run(Number(job), dayAgo(1), dayAgo(1))
    raw.prepare("INSERT INTO outreach_runs (job_id, state, pid, started_at) VALUES (?, 'running', 999999, ?)").run(Number(job), dayAgo(0))
    const o = outreach.readOutreach(job)
    expect(o.named).toEqual({ name: "Jamie Rivera", role: "hiring_manager" })
    expect(o.run).toMatchObject({ running: false, failure: { kind: "crashed" } })
  })
})
