/** Draft answers' server side and wording: which questions may be sent, sites, AI rules, and what's shown. */
import { readFileSync, rmSync } from "node:fs"
import path from "node:path"

import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"

import { aiRule, findRule } from "@/lib/ai-rule"
import { canDraft } from "@/lib/answers-shared"
import { cleanSite, companyKey, siteLine } from "@/lib/drafting-shared"

import { buildFixtureDb } from "./fixtures/db"

vi.mock("server-only", () => ({}))
const cases = JSON.parse(readFileSync(path.resolve(process.cwd(), "../tests/fixtures/ai_rules.json"), "utf8")) as [string, null | "interviews" | "applying"][]
const postings = JSON.parse(readFileSync(path.resolve(process.cwd(), "../tests/fixtures/ai_rule_postings.json"), "utf8")) as [string, string, null | "interviews" | "applying"][]
const covers = (text: string) => {
  const r = findRule(text)
  return r && (r.interviewsOnly ? "interviews" : "applying")
}

describe("employers with a rule about AI", () => {
  it.each(cases)("%s → %s", (text, rule) => {
    expect(covers(`About us\n${text}\nBenefits`)).toBe(rule)
    if (rule) expect(findRule(`About us\n${text}\nBenefits`)?.quote).toBe(text)
  })
  it.each(postings)("the posting: %s", (_, text, what) => expect(covers(text)).toBe(what))
  it("links Anthropic's own rule, and otherwise the posting", () => {
    expect(aiRule("Anthropic, PBC", "", null)?.url).toBe("https://www.anthropic.com/candidate-ai-guidance")
    expect(aiRule("Acme", cases[3][0], "https://acme.com/1")).toMatchObject({ url: "https://acme.com/1", quote: cases[3][0] })
    expect(aiRule("Acme", "Nothing about it.", "https://acme.com/1")).toBeNull()
    // A form can state its rule in a question; there's no page to link then.
    expect(aiRule("Acme", "", "https://acme.com/1", ["Why us?", "Please do not use AI to answer these questions."])).toMatchObject({ url: null, quote: "Please do not use AI to answer these questions." })
  })
})

describe("a company's site", () => {
  it.each([
    ["acme.com", "https://acme.com/"],
    [" http://www.Acme.com/about?x=1#y ", "https://www.acme.com/about"],
    ["linkedin.com/company/acme", null],
    ["https://uk.linkedin.com", null],
    ["jobs.lever.co/acme", null],
    ["127.0.0.1", null],
    ["localhost:3000", null],
    ["printer.local", null],
    ["https://me:pw@acme.com", null],
    ["file:///etc/passwd", null],
    ["not a site", null],
  ])("%s → %s", (typed, url) => {
    const r = cleanSite(typed)
    expect(r.ok ? r.url : null).toBe(url)
  })
  it("one key for a company's jobs", () => expect(["Acme, Inc.", "ACME LLC", "The Acme Company", "Smith & Co"].map(companyKey)).toEqual(["acme", "acme", "acme", "smith and"]))
  it("says how reading went, without guessing", () => {
    const c = { url: "https://www.acme.com/", givenBy: "posting" as const, triedOn: "2026-12-28", readOn: null, facts: [] }
    expect(siteLine({ ...c, state: "little" })).toBe("acme.com says too little to use.")
    expect(siteLine({ ...c, state: "blocked", facts: [{ about: "Product", sentence: "x", url: "https://acme.com" }] })).toBe("acme.com turned the reader away, so it stopped. The 1 fact from before is kept.")
  })
})

it.each([
  ["Why do you want to work here?", true],
  ["Which of our products is your favorite, and why?", true],
  ["Do you have a disability?", false],
  ["Do you agree to our AI policy for candidates?", false],
  ["Will you now or in the future require sponsorship?", false],
  ["Have you ever been convicted of a felony?", false],
])("%s may be drafted: %s", (q, yes) => expect(canDraft({ text: q })).toBe(yes))

describe("on the database", () => {
  let dir: string
  let drafting: typeof import("@/lib/drafting")
  let answers: typeof import("@/lib/answers")
  let conn: ReturnType<typeof import("@/lib/db").db>
  beforeAll(async () => {
    const built = buildFixtureDb()
    dir = built.dir
    process.env.JOB_TRACKER_DB = built.file
    process.env.JOB_TRACKER_UV = "/nowhere/uv"
    vi.resetModules()
    drafting = await import("@/lib/drafting")
    answers = await import("@/lib/answers")
    conn = (await import("@/lib/db")).db()
  })
  afterAll(() => rmSync(dir, { recursive: true, force: true }))
  beforeEach(() => void conn.exec("DELETE FROM application_questions; DELETE FROM company_facts; DELETE FROM company_sites; DELETE FROM answer_runs"))

  const add = (...texts: string[]) => answers.addQuestions("1", texts.map((text) => ({ text, required: false })))
  const store = (text: string, draft: string | null, reason: string | null, sources: unknown = []) =>
    conn.prepare("INSERT INTO answer_drafts (question_id, text, reason, sources, created_at) SELECT id, ?, ?, ?, '2026-12-20T12:00:00+00:00' FROM application_questions WHERE text = ?").run(draft, reason, JSON.stringify(sources), text)
  const shown = () => drafting.withDrafts("1", answers.readQuestions("1", [])).questions

  it("shows a draft with its sources, and never one on a legal question even if one is stored", () => {
    add("How do you learn?", "Do you have a disability?")
    store("How do you learn?", "By doing.", null, [{ kind: "company", label: "Values", text: "We learn.", url: "https://acme.com/a", on: "2026-12-20T12:00:00+00:00" }, { kind: "company", label: "Bad", text: "x", url: "javascript:alert(1)", on: "2026-12-20" }, { kind: "try", text: "Try it." }])
    store("Do you have a disability?", "Yes.", null)
    const [a, b] = shown()
    expect(a.draft).toMatchObject({ kind: "draft", text: "By doing.", tryFirst: "Try it.", sources: [{ label: "Values" }] })
    expect(b.draft).toBeNull()
  })

  it("a form's set choices are never drafted, whatever the question", () => {
    expect(canDraft({ text: "Why us?", choices: ["A", "B"] })).toBe(false)
    expect(canDraft({ text: "Why us?", mine: true })).toBe(false)
  })

  it("with a rule only about interviews, drafts show and so does the rule", () => {
    add("How do you learn?")
    store("How do you learn?", "By doing.", null)
    const { description } = conn.prepare("SELECT description FROM jobs WHERE id = 1").get() as { description: string | null }
    const [quote] = cases.find(([, what]) => what === "interviews")!
    conn.prepare("UPDATE jobs SET description = ? WHERE id = 1").run(quote)
    const seen = drafting.withDrafts("1", answers.readQuestions("1", []))
    conn.prepare("UPDATE jobs SET description = ? WHERE id = 1").run(description)
    expect(seen.drafting?.rule).toMatchObject({ quote, interviewsOnly: true })
    expect(seen.questions[0].draft).toMatchObject({ kind: "draft" })
  })

  it("with an AI rule, a first draft from before isn't shown", () => {
    add("How do you learn?")
    store("How do you learn?", "By doing.", null)
    expect(drafting.readDrafts("1", true).size).toBe(0)
  })

  it("a new site drops the old one's facts; the same one keeps them until it's read again", () => {
    expect(drafting.saveSite("1", "acme.com")).toEqual({ ok: true })
    const key = (conn.prepare("SELECT company FROM company_sites").get() as { company: string }).company
    conn.prepare("INSERT INTO company_facts (company, url, fact, sentence, checked_at) VALUES (?, 'https://acme.com/', 'Product', 'A fact.', '2026-12-20T12:00:00+00:00')").run(key)
    drafting.saveSite("1", "https://www.acme.com/about")
    expect(drafting.withDrafts("1", []).drafting?.company).toMatchObject({ state: null, givenBy: "you", facts: [{ sentence: "A fact." }] })
    drafting.saveSite("1", "other.com")
    expect(drafting.withDrafts("1", []).drafting?.company?.facts).toEqual([])
    expect(drafting.saveSite("1", "https://linkedin.com/company/acme")).toMatchObject({ ok: false })
  })

  it("won't start with nothing to draft, or during the usage limit", async () => {
    add("Do you have a disability?")
    expect(await drafting.startDrafting("1")).toEqual({ ok: false, error: "there's no question here to draft" })
    add("How do you learn?")
    conn.prepare("INSERT INTO app_settings (key, value, updated_at) VALUES ('tailor_pause', ?, '')").run(JSON.stringify({ until: new Date(Date.now() + 60_000).toISOString(), known: true }))
    expect(await drafting.startDrafting("1")).toMatchObject({ ok: false, error: expect.stringContaining("usage limit") })
    conn.exec("DELETE FROM app_settings WHERE key = 'tailor_pause'")
    expect(await drafting.startDrafting("1")).toEqual({ ok: false, error: "couldn't find uv (set JOB_TRACKER_UV to its full path)" })
  })

  it("a run whose process is gone is one that stopped partway, and what it wrote is counted", () => {
    add("How do you learn?")
    conn.exec("INSERT INTO answer_runs (id, job_id, state, pid, queued_at, started_at) VALUES (5, 1, 'running', 999999, '2026-12-20T12:00:00+00:00', '2026-12-20T12:00:00+00:00')")
    conn.exec("INSERT INTO answer_drafts (question_id, run_id, text, created_at) SELECT id, 5, 'By doing.', '2026-12-20T12:00:00+00:00' FROM application_questions")
    expect(drafting.readDraftingState("1")).toMatchObject({ running: null, last: { error: "crashed", made: 1, none: 0 } })
  })

  describe("in line after tailoring", () => {
    const run = () => conn.prepare("SELECT state, error FROM answer_runs ORDER BY id DESC LIMIT 1").get()
    const queue = () => conn.exec("INSERT INTO answer_runs (job_id, state, queued_at) VALUES (1, 'queued', '2026-12-28T12:00:00+00:00')")
    let status: string
    beforeEach(() => {
      status = (conn.prepare("SELECT status FROM jobs WHERE id = 1").get() as { status: string }).status
      conn.exec("UPDATE jobs SET status = 'saved' WHERE id = 1")
    })
    afterEach(() => void conn.prepare("UPDATE jobs SET status = ? WHERE id = 1").run(status))

    it("says it waits, leaves the line with the job, and rejoins it on Undo", async () => {
      const line = await import("@/lib/drafting-queue")
      queue()
      expect(drafting.readDraftingState("1")).toMatchObject({ waiting: true, last: null })
      line.leaveLine(conn, 1)
      expect(run()).toEqual({ state: "stopped", error: "left" })
      expect(drafting.readDraftingState("1").last).toMatchObject({ left: true, error: null })
      expect(line.rejoinLine(conn, 1)).toBe(true)
      expect(run()).toEqual({ state: "queued", error: null })
      expect(line.rejoinLine(conn, 1)).toBe(false)
    })
    it("only a run that stopped because it left comes back", async () => {
      const line = await import("@/lib/drafting-queue")
      queue()
      line.clearLine(conn)
      expect(run()).toEqual({ state: "stopped", error: "off" })
      expect(line.rejoinLine(conn, 1)).toBe(false)
    })
  })

  describe("a Greenhouse form", () => {
    const form = (key: string, text: string, options: object) => conn.prepare("INSERT INTO application_questions (job_id, key, text, source, options, created_at) VALUES (1, ?, ?, 'form', ?, '2026-12-28')").run(key, text, JSON.stringify(options))
    it("lists its questions with their choices; one that has left it stays only with an answer", () => {
      form("why acme", "Why Acme?", { help: "Why do you want to work at Acme?" })
      form("visa", "Do you require visa sponsorship?", { choices: ["Yes", "No"] })
      form("which shift suits you", "Which shift suits you?", { gone: true })
      const read = () => answers.readQuestions("1", [{ heading: "Questions the job asks", items: ["The job asks: Why do you want to work at Acme?"] }]).map((q) => [q.text, q.source, q.choices, q.removable])
      expect(read()).toEqual([["Why Acme?", "form", null, false], ["Do you require visa sponsorship?", "form", ["Yes", "No"], false]])
      expect(answers.saveAnswer("1", { question: "Which shift suits you?", source: "form", text: "Days.", version: null })).toMatchObject({ ok: true })
      expect(read()).toContainEqual(["Which shift suits you?", "form", null, true])
    })
    it("pasting one of its questions in other words adds nothing", () => {
      form("why acme", "Why Acme?", { help: "Why do you want to work at Acme?" })
      expect(answers.addQuestions("1", [{ text: "Why do you want to work at Acme?", required: false }, { text: "How do you learn?", required: false }])).toMatchObject({ added: 1, already: 1 })
    })
    it("only a saved Greenhouse job has one, and it says when it was read", () => {
      const was = conn.prepare("SELECT status, url FROM jobs WHERE id = 1").get() as { status: string; url: string }
      conn.exec("UPDATE jobs SET status = 'saved', url = 'https://job-boards.greenhouse.io/acme/jobs/12' WHERE id = 1")
      expect(answers.readForm("1")).toEqual({ state: "unread", on: null })
      conn.prepare("INSERT OR REPLACE INTO app_settings (key, value, updated_at) VALUES ('greenhouse_forms', ?, '')").run(JSON.stringify({ 1: { state: "failed", at: "2026-12-28T18:00:00+00:00", read_at: "2026-12-27T18:00:00+00:00" } }))
      expect(answers.readForm("1")).toEqual({ state: "failed", on: "2026-12-27" })
      conn.exec("UPDATE jobs SET status = 'new' WHERE id = 1")
      expect(answers.readForm("1")).toBeNull()
      conn.prepare("UPDATE jobs SET status = ?, url = ? WHERE id = 1").run(was.status, was.url)
      conn.exec("DELETE FROM app_settings WHERE key = 'greenhouse_forms'")
    })
  })
})
