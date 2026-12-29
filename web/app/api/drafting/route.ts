import { connection } from "next/server"

import { readDraftingState, readFormNow, saveSite, startDrafting } from "@/lib/drafting"
import { isJobId } from "@/lib/lifecycle"
import { fromThisApp, jsonBody, onThisComputer } from "@/lib/same-origin"

/** Where a job's drafting is, for the job page's poll. Only the dashboard may read it. */
export async function GET(req: Request) {
  await connection() // read per request, never prerendered
  if (!onThisComputer(req.headers)) return Response.json({ error: "not from this app" }, { status: 403 })
  const job = new URL(req.url).searchParams.get("job")
  if (!isJobId(job)) return Response.json({ error: "not a job" }, { status: 400 })
  return Response.json(readDraftingState(job), { headers: { "Cache-Control": "no-store" } })
}

/** Starts drafting, reads the job's public form, or saves the company's site. A route, like app/api/answers: `next dev` logs server actions' arguments. */
export async function POST(req: Request) {
  if (!fromThisApp(req)) return Response.json({ ok: false, error: "not from this app" }, { status: 403 })
  const body = (await jsonBody(req)) as Record<string, unknown> | null
  try {
    const result = body?.do === "start" ? await startDrafting(body.jobId) : body?.do === "site" ? saveSite(body.jobId, body.url) : body?.do === "form" ? await readFormNow(body.jobId) : { ok: false as const, error: "that wasn't valid" }
    return Response.json(result, { status: result.ok ? 200 : 400 })
  } catch (e) {
    const busy = e instanceof Error && /locked|busy/i.test(e.message)
    console.error(`[drafting] failed (${busy ? "busy" : e instanceof Error ? ((e as NodeJS.ErrnoException).code ?? e.name) : "unknown"})${isJobId(body?.jobId) ? `, job ${body.jobId}` : ""}`)
    return Response.json({ ok: false, error: busy ? "the database is busy with a run" : "something went wrong" }, { status: 503 })
  }
}
