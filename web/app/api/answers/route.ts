import { connection } from "next/server"

import { addQuestions, saveAnswer, saveFact, setRemoved, setRequired, type AnswersResult } from "@/lib/answers"
import { getFactNeeded } from "@/lib/data"
import { fromThisApp, jsonBody, onThisComputer } from "@/lib/same-origin"

/** Whether a saved job needs a fact that isn't set, for the dot in the top bar: only yes or no, never which. */
export async function GET(req: Request) {
  await connection() // read per request, never prerendered
  if (!onThisComputer(req.headers)) return Response.json({ error: "not from this app" }, { status: 403 })
  return Response.json({ needed: await getFactNeeded() }, { headers: { "Cache-Control": "no-store" } })
}

/**
 * Every save of an application answer or a fact About you. A route, not a server action: `next dev`
 * writes server actions' arguments to its log file, and these must never be in a log. What's logged
 * here is the kind of error and the job's number. Same origin only (lib/same-origin).
 */
export async function POST(req: Request) {
  if (!fromThisApp(req)) return Response.json({ ok: false, error: "not from this app" }, { status: 403 })
  const body = (await jsonBody(req)) as Record<string, unknown> | null
  if (body === null || typeof body !== "object" || Array.isArray(body)) return Response.json({ ok: false, error: "that wasn't valid" }, { status: 400 })
  try {
    const result = save(body)
    return Response.json(result, { status: result.ok ? 200 : 400 })
  } catch (e) {
    const busy = e instanceof Error && /locked|busy/i.test(e.message)
    const code = e instanceof Error ? ((e as NodeJS.ErrnoException).code ?? e.name) : "unknown"
    console.error(`[answers] save failed (${busy ? "busy" : code})${typeof body.jobId === "string" && /^\d{1,12}$/.test(body.jobId) ? `, job ${body.jobId}` : ""}`)
    return Response.json({ ok: false, error: busy ? "the database is busy with a run" : "the database couldn't be written" }, { status: 503 })
  }
}

function save(b: Record<string, unknown>): AnswersResult {
  switch (b.do) {
    case "fact":
      return saveFact(b.key, b.value, b.setAt, b.expect)
    case "add":
      return addQuestions(b.jobId, b.items)
    case "answer":
      return saveAnswer(b.jobId, b)
    case "required":
      return setRequired(b.jobId, b.question, b.source, b.required)
    case "remove":
      return setRemoved(b.jobId, b.question, b.removed)
    default:
      return { ok: false, error: "that wasn't valid" }
  }
}
