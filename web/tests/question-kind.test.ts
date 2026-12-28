import { readFileSync } from "node:fs"
import path from "node:path"

import { describe, expect, it } from "vitest"

import { questionKind, questionText } from "@/lib/question-kind"
import { askedQuestions, needsAnswers } from "@/lib/tailor-shared"

// The cases Python's tests/test_question_kind.py reads too, so both sort every question the same way.
const cases = JSON.parse(readFileSync(path.resolve(process.cwd(), "../tests/fixtures/question_kinds.json"), "utf8")) as [string, string][]

describe("which of a job's questions hold a resume back", () => {
  it.each(cases)("%s → %s", (question, kind) => {
    expect(questionKind(question)).toBe(kind)
    expect(needsAnswers([{ heading: "Questions the job asks", items: [question] }])).toBe(kind === "resume")
  })

  it("only what the job asks counts, and it's shown without its prefix", () => {
    const items = ["The job asks: Do you have experience with Go?"]
    expect(needsAnswers([{ heading: "Keywords you might have", items }])).toBe(false)
    expect(askedQuestions([{ heading: "Questions the job asks", items }], "resume")).toEqual(["Do you have experience with Go?"])
    expect(questionText("Can you travel?")).toBe("Can you travel?")
  })
})
