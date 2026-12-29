/**
 * Application questions and About you (lib/answers-shared.ts, lib/answers.ts, app/api/answers): what each
 * kind of question is, what a fact says, that your answers outlast tailoring again, and that nothing
 * personal reaches a log. Every fact here is made up.
 */
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import os from "node:os"
import path from "node:path"

import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"

import { POST } from "@/app/api/answers/route"
import { librarySuggestions, readFacts, readQuestions, saveAnswer, saveFact } from "@/lib/answers"
import { answerFromFacts, answerOf, askOf, choiceFor, cleanFact, FACT_KEYS, factSentence, parsePasted, questionKey, sameQuestion, type Facts } from "@/lib/answers-shared"
import { closeDb, db } from "@/lib/db"

import { buildFixtureDb, type FixtureDb } from "./fixtures/db"

const TODAY = "2026-12-28"
const facts = (o: Record<string, string>): Facts => Object.fromEntries(Object.entries(o).map(([k, value]) => [k, { value, setOn: TODAY, setAt: `${TODAY}T12:00:00+00:00` }]))
const says = (q: string, known: Record<string, string>, required = false) => answerFromFacts(askOf(q).facts, facts(known), required, TODAY)

const fixture = (name: string) => JSON.parse(readFileSync(path.resolve(process.cwd(), "../tests/fixtures", name), "utf8")) as unknown[][]
describe("the same as Python (tests/test_ask.py, tests/test_form.py)", () => {
  it.each(fixture("asks.json") as [string, string, string[]][])("%s", (q, kind, keys) => expect(askOf(q)).toEqual({ kind, facts: keys }))
  it.each(fixture("same_questions.json") as [string, string, string, boolean][])("%s = %s", (a, b, hint, same) => expect(sameQuestion(a, b, hint)).toBe(same))
})

describe("a form's choices: one is suggested only when your facts plainly say which", () => {
  const pick = (q: string, known: Record<string, string>, choices = ["Yes", "No"], help?: string) => choiceFor(q, choices, facts(known), help)
  it.each([
    ["Do you require visa sponsorship?", { sponsorship: "no" }, "No"],
    ["Do you require visa sponsorship?", { sponsorship: "now" }, "Yes"],
    ["Do you require visa sponsorship?", { sponsorship: "later" }, null],
    ["Will you now or in the future require sponsorship?", { sponsorship: "later" }, "Yes"],
    ["Will you now or in the future not require sponsorship?", { sponsorship: "no" }, null],
    ["Can you work here without visa sponsorship?", { sponsorship: "no", work_authorization: "citizen" }, null],
    ["Are you authorized to work in the US without sponsorship?", { sponsorship: "no", work_authorization: "citizen" }, "Yes"],
    ["Are you authorized to work in the US without sponsorship?", { sponsorship: "now", work_authorization: "visa" }, "No"],
    ["Are you authorized to work in the US without sponsorship?", { sponsorship: "later", work_authorization: "visa" }, null],
    ["Are you authorized to work in the US?", { work_authorization: "none" }, "No"],
    ["Are you a U.S. citizen?", { work_authorization: "resident" }, "No"],
    ...(
      [
        ["Are you a U.S. citizen or otherwise authorized to work in the United States?", { work_authorization: "resident" }],
        ["Are you a U.S. citizen or green card holder?", { work_authorization: "resident" }],
        ["Candidates who need visa sponsorship cannot be considered. Do you meet this requirement?", { work_authorization: "citizen", sponsorship: "no" }],
        ["We are unable to hire candidates who require visa sponsorship. Do you meet this requirement?", { sponsorship: "no" }],
        ["Are you able to work in the U.S. with no need for visa sponsorship?", { work_authorization: "citizen", sponsorship: "no" }],
        ["Is it correct that you require no visa sponsorship?", { sponsorship: "no" }],
        ["Is your right to work in the United States time-limited?", { work_authorization: "citizen" }],
        ["Are you authorized to work in the U.S. under OPT or CPT?", { work_authorization: "citizen" }],
        ["Are you authorized to work in the U.S. indefinitely?", { work_authorization: "permit" }],
        ["Are you willing to travel 25% to 50% of the time?", { travel: "25" }],
        ["Are you willing to travel more than 25% of the time?", { travel: "25" }],
        ["Are you local to San Francisco or willing to relocate?", { relocation: "no" }],
      ] as const
    ).map(([q, known]): [string, Record<string, string>, null] => [q, { ...known } as Record<string, string>, null]),
    ["Are you authorized to work in the U.S.?", { work_authorization: "permit" }, "Yes"],
    ["Are you legally authorized to work in the United States for any employer?", { work_authorization: "permit" }, null],
    ["Are you open to relocation for this role?", { relocation: "yes" }, "Yes"],
    ["Aren't you willing to relocate?", { relocation: "yes" }, null],
    ["Can you travel up to 25% of the time?", { travel: "50" }, "Yes"],
    ["Can you travel up to 25% of the time?", { travel: "10" }, "No"],
    ["Are you willing to travel?", { travel: "10" }, null],
  ])("%s %j → %s", (q, known, choice) => expect(pick(q, known as unknown as Record<string, string>)).toBe(choice))
  it("nothing for choices that aren't a plain Yes and No, or with no fact", () => {
    expect(pick("Do you require visa sponsorship?", { sponsorship: "no" }, ["Yes", "No, but later", "No"])).toBeNull()
    expect(pick("Are you authorized to work in the United States?", { work_authorization: "permit" }, ["Yes", "No"], "Answer No if you will need sponsorship.")).toBeNull()
    expect(pick("Do you require visa sponsorship?", { sponsorship: "no" }, ["Yes, now", "No, never"])).toBeNull()
    expect(pick("Do you require visa sponsorship?", {})).toBeNull()
    const q = { text: "Do you require visa sponsorship?", required: true, choices: ["H-1B", "None"] }
    expect(answerOf(q, facts({ sponsorship: "no" }), TODAY)).toMatchObject({ text: null, says: expect.any(String) })
  })
  it("Anthropic's own form: what a citizen's facts fill", () => {
    const form = JSON.parse(readFileSync(path.resolve(process.cwd(), "../tests/fixtures/greenhouse_form_anthropic.json"), "utf8")) as { questions: { label: string; fields: { values: { label: string }[] }[] }[] }
    const filled = form.questions.flatMap((q) => {
      const choices = q.fields[0].values.map((v) => v.label)
      const { text } = answerOf({ text: q.label, required: true, choices: choices.length ? choices : null }, facts({ sponsorship: "no", work_authorization: "citizen" }), TODAY)
      return text ? [[q.label.slice(0, 30), text]] : []
    })
    expect(filled).toEqual([["Do you require visa sponsorshi", "No"], ["Will you now or will you in th", "No"]])
  })
})

describe("what a question is", () => {
  it.each([
    "What is your race?", "Gender", "Please select your ethnicity", "Are you Hispanic or Latino?", "Do you have a disability?", "Are you a protected veteran?",
    "What are your pronouns?", "Will you need an accommodation for the interview?", "Have you ever been convicted of a felony?", "Do you consent to a background check?",
    "Are you willing to take a drug test?", "Are you at least 18 years old?", "I agree to the terms and conditions", "Are you bound by a non-compete?",
    "I have read the privacy policy", "Are you a U.S. person under ITAR?", "Do you certify that your answers are true and complete?",
    "Did you use AI to write this application?", "Do you agree to our AI policy for candidates?", "Will you follow our guidelines on using AI in interviews?",
    "Do you require sponsorship, and do you have a disability?",
    "Are you 18 years of age or older?", "Have you ever served in the military?", "Have you ever pleaded guilty or no contest to a crime?", "Are you bound by a non-solicitation agreement?",
    "Do you have a medical condition?", "How do you identify?", "Did you use AI to write this?", "Have you used AI tools in completing this form?", "Did you use ChatGPT for these answers?",
    "Can you confirm you will not use AI tools during interviews?", "Are you willing to be on camera to verify you are not using AI?", "May we record your video interview?", "Is your spouse a U.S. citizen?",
    "Do you hold dual citizenship with any other country?", "Has your Public Trust ever been denied or revoked?", "Is there anything in your background that would prevent you from obtaining a Public Trust?",
    "Do you have any physical limitations that would affect travel?", "Have you used marijuana in the last year?", "Do you hold an active security clearance?", "Social Security Number", "What city and state were you born in?",
    "Are you related to anyone who works here?",
    "Have you ever been fired or asked to resign?",
    "Have you ever been sued?",
    "Do you smoke or use nicotine?",
    "Do you have tattoos?",
    "Do you need any adjustments for the interview?",
  ])("legal or personal, always yours: %s", (q) => expect(askOf(q)).toEqual({ kind: "mine", facts: [] }))

  it.each([
    ["Are you legally authorized to work in the United States?", ["work_authorization"]],
    ["Are you a U.S. citizen?", ["work_authorization"]],
    ["Will you now or in the future require sponsorship for employment visa status (e.g. H-1B)?", ["sponsorship"]],
    ["Are you authorized to work in the US without sponsorship?", ["work_authorization", "sponsorship"]],
    ["Are you willing to relocate?", ["relocation"]],
    ["Able to travel less than 10%?", ["travel"]],
    ["Travel: 20-40% travel to work on-site with customers", ["travel"]],
    ["Where are you currently located?", ["location"]],
    ["Able to work remotely from within the USA?", ["location"]],
    ["Do you live near an international airport (preferred)?", ["airport"]],
    ["Able to obtain and maintain a Public Trust (background investigation)?", ["public_trust"]],
    ["Willing to complete biometric identity verification and be on camera during virtual interviews?", ["identity_check", "camera"]],
    ["What is your earliest start date?", ["start_date"]],
    ["When can you start?", ["start_date"]],
    ["What are your salary expectations?", ["salary"]],
    ["Will you need a visa?", ["sponsorship"]],
    ["Can you legally work in the U.S.?", ["work_authorization"]],
    ["Are you willing to relocate to Austin, TX?", ["relocation"]],
    ["Are you willing to relocate to our Seattle office?", ["relocation"]],
    ["Current residence (city, state)", ["location"]],
    ["How soon could you join us?", ["start_date"]],
  ])("a fact: %s", (q, wanted) => expect(askOf(`The job asks: ${q}`)).toEqual({ kind: "fact", facts: wanted }))

  it.each([
    "Are you authorized to work in Canada?", "Would you relocate to Germany?", "Do you need relocation assistance?", "What is your current salary?", "Can you travel internationally?",
    "Do you currently hold a Public Trust?", "Tell us about a time you had to travel for a customer.", "Which of our products is your favorite, and why?", "How long have you lived in Arizona?",
    "How did you hear about us?", "LinkedIn profile",
    "Do you hold a Public Trust?", "Have you ever held a Public Trust?", "What level of Public Trust have you held?", "Are you authorized to work in Costa Rica?", "Are you eligible to work in Vietnam?",
    "What is the expiration date of your work authorization?", "Has a previous employer ever sponsored you for a visa?", "In the past, have you needed visa sponsorship?", "Are you willing to relocate to Bangalore?",
    "Are you willing to relocate without assistance?", "Would you need help relocating?", "What was the start date of your most recent job?", "Start date of your current role", "School start date",
    "Are you available to begin work at 6 AM?", "When are you available to start interviewing?", "What is your current base salary?", "What is your desired hourly rate?", "What are your salary expectations in EUR?",
    "Can you relocate to our Hyderabad office?", "What are your salary expectations in CHF?", "What are your day rate salary expectations?", "Are you eligible to work nights and weekends?", "Are you allowed to work a second job?",
    "Do you require sponsorship for a professional license (e.g. FINRA)?", "Can you edit video calls?", "Would you be comfortable creating on-camera content for our YouTube channel?", "Are you able to implement biometric login?",
    "Are you comfortable building identity verification products?", "When can you begin the assessment?", "When would you be able to join a call?", "Is there anything that would limit your ability to travel?",
    "Do you use a biometric timeclock at your current job?", "Have you ever worked at an airport?", "Are you able to obtain an airport security badge?", "City and state of your last employer",
    "Do you have reliable transportation to travel to the office daily?", "What percentage of the time did you travel in your last role?", "Are you unable to travel?",
  ])("nothing to fill in: %s", (q) => expect(askOf(q)).toEqual({ kind: "other", facts: [] }))

  it("a skill question could change the resume", () => expect(askOf("Do you have experience with Kubernetes?").kind).toBe("resume"))
  it("a race condition isn't a personal question", () => expect(askOf("How would you debug a race condition?").kind).toBe("other"))
})

describe("what a fact says", () => {
  it("whole sentences that are true however the question is put", () => {
    expect(says("Do you require sponsorship?", { sponsorship: "no" }).text).toBe("I don't need visa sponsorship, now or in the future.")
    expect(says("Can you work without sponsorship?", { sponsorship: "no" }).text).toBe("I don't need visa sponsorship, now or in the future.")
    expect(says("Can you travel up to 50%?", { travel: "25" }).text).toBe("I'm able to travel up to 25% of the time.")
    expect(says("Where do you live?", { location: "Fakeville, Nowhere" }).text).toBe("I live in Fakeville, Nowhere.")
  })
  it("public trust: willing to go through the process, never able to obtain it", () => {
    expect(says("Able to obtain a Public Trust?", { public_trust: "yes" }).text).toBe("I'm willing to go through the process.")
    for (const k of FACT_KEYS) for (const v of ["yes", "no", "citizen", "now", "2w"]) expect(factSentence(k, v, TODAY) ?? "").not.toMatch(/obtain/i)
  })
  it("fills in nothing until every fact the question needs is there", () => {
    const q = "Willing to verify your identity (biometric) and be on camera?"
    expect(says(q, { camera: "yes" })).toMatchObject({ text: null, missing: ["identity_check"] })
    expect(says(q, { camera: "yes", identity_check: "yes" }).text).toBe("I'm willing to verify my identity, biometrics included. I'm willing to be on camera in interviews.")
  })
  it("salary stays blank unless the form requires it", () => {
    const q = "What are your salary expectations and start date?"
    const known = { salary: "90000-110000", start_date: "2w" }
    expect(says(q, known)).toMatchObject({ text: "I can start two weeks after an offer.", salaryHeld: true })
    expect(says("Desired salary", known)).toMatchObject({ text: null, missing: [], salaryHeld: true })
    expect(says("Desired salary", known, true).text).toBe("I'm looking for $90,000 to $110,000 a year.")
  })
  it("a start day that has passed isn't used", () => {
    expect(says("What is your start date?", { start_date: "date:2027-01-15" }).text).toBe("I can start on January 15, 2027.")
    expect(says("What is your start date?", { start_date: "date:2026-12-27" })).toMatchObject({ text: null, missing: ["start_date"] })
  })
  it.each([["travel", "33"], ["salary", "110000-90000"], ["salary", "0-5"], ["start_date", "date:2027-02-30"], ["location", " "], ["camera", "maybe"]] as const)("refuses %s = %s", (k, v) => expect(cleanFact(k, v)).toBeNull())
})

it("long input is quick to sort and read", () => {
  const at = Date.now()
  for (const s of ["*".repeat(60_000), "a ".repeat(30_000), "willing ".repeat(7_000), "ai policy ".repeat(6_000), "(".repeat(60_000)]) {
    parsePasted(s)
    askOf(s)
  }
  expect(Date.now() - at).toBeLessThan(500)
})

it("reads pasted questions one a line, without bullets, numbers, choices or doubles", () => {
  expect(parsePasted("1. Why us? *\n\n• Are you a U.S. citizen?\n  ☐ Yes\n  No\nSelect...\nPrefer not to say\n*\n- Why us?\n**Notice period** (required)\nPlease select your gender *")).toEqual([
    { text: "Why us?", required: true },
    { text: "Are you a U.S. citizen?", required: false },
    { text: "Notice period", required: true },
    { text: "Please select your gender", required: true },
  ])
  expect(questionKey("The job asks:  Why US?")).toBe(questionKey("why us"))
})

describe("stored", () => {
  let fx: FixtureDb
  let job: string
  const posting = (...items: string[]) => [{ heading: "Questions the job asks", items: items.map((i) => `The job asks: ${i}`) }]
  const send = (body: unknown, headers: Record<string, string> = {}) =>
    POST(new Request("http://127.0.0.1:3000/api/answers", { method: "POST", headers: { host: "127.0.0.1:3000", origin: "http://127.0.0.1:3000", ...headers }, body: JSON.stringify(body) }))
  const post = async (body: unknown) => (await (await send(body)).json()) as { ok: boolean; error?: string; version?: string; added?: number; already?: number; was?: { value: string; setAt: string } | null }

  beforeAll(() => {
    fx = buildFixtureDb()
    vi.stubEnv("JOB_TRACKER_DB", fx.file)
    job = String((db().prepare("SELECT id FROM jobs WHERE status = 'saved' LIMIT 1").get() as { id: number }).id)
  })
  beforeEach(() => db().exec("DELETE FROM application_questions; DELETE FROM answer_facts"))
  afterAll(() => {
    closeDb()
    vi.unstubAllEnvs()
    rmSync(fx.dir, { recursive: true, force: true })
  })

  it("an answer outlasts tailoring again, even when the posting's questions are worded differently", async () => {
    const saved = await post({ do: "answer", jobId: job, question: "Can you travel?", source: "posting", text: "Up to a week a month.", version: null })
    expect(saved.ok).toBe(true)
    expect(readQuestions(job, posting("Can you travel?", "Why us?")).map((q) => [q.text, q.answer?.text, q.removable])).toEqual([["Can you travel?", "Up to a week a month.", false], ["Why us?", undefined, false]])
    expect(readQuestions(job, posting("Able to travel?")).map((q) => [q.text, q.answer?.text, q.removable])).toEqual([["Able to travel?", undefined, false], ["Can you travel?", "Up to a week a month.", true]])
  })

  it("an older tab can't save over a newer answer", async () => {
    const base = { do: "answer", jobId: job, question: "Why us?", source: "pasted" }
    const first = await post({ ...base, text: "One", version: null })
    expect(await post({ ...base, text: "Two", version: null })).toMatchObject({ ok: false, error: expect.stringContaining("saved meanwhile") })
    expect((await post({ ...base, text: "Three", version: first.version })).ok).toBe(true)
    expect(await post({ ...base, text: "", version: first.version })).toMatchObject({ ok: false })
    expect(readQuestions(job, [])[0].answer?.text).toBe("Three")
  })

  it("pasting adds each question once; removing keeps the answer for Undo and pasting again", async () => {
    const items = parsePasted("Why us?\nSalary? *")
    expect(await post({ do: "add", jobId: job, items })).toMatchObject({ ok: true, added: 2, already: 0 })
    expect(await post({ do: "add", jobId: job, items: parsePasted("why us\nNotice period?") })).toMatchObject({ added: 1, already: 1 })
    await post({ do: "answer", jobId: job, question: "Why us?", source: "pasted", text: "Mine", version: null })
    expect((await post({ do: "remove", jobId: job, question: "Why us?", removed: true })).ok).toBe(true)
    expect(readQuestions(job, []).map((q) => [q.text, q.required])).toEqual([["Salary?", true], ["Notice period?", false]])
    await post({ do: "remove", jobId: job, question: "Why us?", removed: false })
    expect(readQuestions(job, [])[0]).toMatchObject({ text: "Why us?", answer: { text: "Mine" } })
  })

  it("a fact keeps the day you set it; Undo puts the old value and its day back", async () => {
    await post({ do: "fact", key: "travel", value: "25", setAt: "2026-12-20T18:00:00+00:00" })
    expect(readFacts().travel).toMatchObject({ value: "25", setOn: "2026-12-20" })
    await post({ do: "fact", key: "travel", value: "50" })
    expect(readFacts().travel!.setOn).not.toBe("2026-12-20")
    await post({ do: "fact", key: "travel", value: null })
    expect(readFacts()).toEqual({})
    expect((await post({ do: "fact", key: "travel", value: "a lot" })).ok).toBe(false)
  })

  it("Undo of a fact is refused once it's been set again, and a day already past can't be set", async () => {
    const first = await post({ do: "fact", key: "travel", value: "25" })
    await post({ do: "fact", key: "travel", value: "50" })
    expect(await post({ do: "fact", key: "travel", value: null, expect: first.version })).toMatchObject({ ok: false, error: expect.stringContaining("another tab") })
    expect(readFacts().travel!.value).toBe("50")
    expect((await post({ do: "fact", key: "start_date", value: "date:2020-01-01" })).ok).toBe(false)
  })

  it("a posting question you cleared, then pasted once the posting dropped it, shows again", async () => {
    const q = { do: "answer", jobId: job, question: "Can you travel?", source: "posting" }
    const { version } = await post({ ...q, text: "Yes", version: null })
    await post({ ...q, text: "", version })
    expect(readQuestions(job, [])).toEqual([])
    await post({ do: "add", jobId: job, items: parsePasted("Can you travel?") })
    expect(readQuestions(job, []).map((x) => x.text)).toEqual(["Can you travel?"])
  })

  it("Undo of a fact goes back to what the database had, not what the page showed", async () => {
    const { version } = await post({ do: "fact", key: "travel", value: "10" })
    const second = await post({ do: "fact", key: "travel", value: "25" })
    expect(`${second.was!.value}|${second.was!.setAt}`).toBe(version)
  })

  it("answering a question taken off in another tab brings it back; a conflict sends the answer it met", async () => {
    await post({ do: "add", jobId: job, items: parsePasted("Why this team?") })
    const q = { do: "answer", jobId: job, question: "Why this team?", source: "pasted" }
    const { version } = await post({ ...q, text: "First", version: null })
    await post({ do: "remove", jobId: job, question: "Why this team?", removed: true })
    expect(await post({ ...q, text: "Second", version: null })).toMatchObject({ ok: false, current: { text: "First", version } })
    expect((await post({ ...q, text: "Second", version })).ok).toBe(true)
    expect(readQuestions(job, []).find((x) => x.text === "Why this team?")!.answer!.text).toBe("Second")
  })

  it("only this app can save, and only for a job that's there", async () => {
    expect((await send({ do: "fact", key: "travel", value: "25" }, { origin: "https://evil.example" })).status).toBe(403)
    expect(await post({ do: "add", jobId: "999999", items: parsePasted("Why?") })).toMatchObject({ ok: false })
    expect((await post({ do: "nope" })).ok).toBe(false)
    expect(readFacts()).toEqual({})
  })

  it("nothing personal is logged, even when a save fails", async () => {
    const logged: string[] = []
    const spies = (["log", "info", "warn", "error", "debug"] as const).map((m) => vi.spyOn(console, m).mockImplementation((...a) => void logged.push(a.map((x) => (x instanceof Error ? `${x.stack} ${JSON.stringify(x)}` : String(x))).join(" "))))
    try {
      saveFact("location", "Fakeville, Nowhere")
      saveAnswer(job, { question: "Fake question?", source: "pasted", text: "Fake private answer", version: null })
      db().exec("ALTER TABLE answer_facts RENAME TO gone; ALTER TABLE answer_edits RENAME TO gone2")
      const a = await send({ do: "fact", key: "location", value: "Fakeville, Elsewhere" })
      const b = await send({ do: "answer", jobId: job, question: "Fake question?", source: "pasted", text: "Fake private answer 2", version: null })
      expect([a.status, b.status]).toEqual([503, 503])
    } finally {
      db().exec("ALTER TABLE gone RENAME TO answer_facts; ALTER TABLE gone2 RENAME TO answer_edits")
      spies.forEach((s) => s.mockRestore())
    }
    expect(logged).toHaveLength(2)
    expect(logged.join("\n")).toContain(`job ${job}`)
    expect(logged.join("\n")).not.toMatch(/fake/i)
  })
})

it("offers what the resume library says, and nothing it doesn't", () => {
  const dir = mkdtempSync(path.join(os.tmpdir(), "library-"))
  mkdirSync(path.join(dir, "library"))
  const write = (s: string) => writeFileSync(path.join(dir, "library", "rules.yaml"), s)
  vi.stubEnv("TAILOR_RESUME_DIR", dir)
  try {
    write("# answers:\nexclusions:\n  - id: x\nanswers:\n  relocation:\n    willing: true\n  salary:\n    expectation: null   # blank\n  work_authorization:\n    status: US citizen\n    requires_sponsorship: false   # follows\n")
    expect(librarySuggestions()).toEqual({ work_authorization: "citizen", sponsorship: "no", relocation: "yes" })
    write("answers:\n  work_authorization:\n    status: something else\n")
    expect(librarySuggestions()).toEqual({})
    rmSync(dir, { recursive: true })
    expect(librarySuggestions()).toEqual({})
  } finally {
    vi.unstubAllEnvs()
    rmSync(dir, { recursive: true, force: true })
  }
})
