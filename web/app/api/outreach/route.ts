import { connection, NextResponse } from "next/server"

import { isJobId } from "@/lib/lifecycle"
import { readDraftRun } from "@/lib/outreach"
import { onThisComputer } from "@/lib/same-origin"

/**
 * Where a job's "Write drafts" run is, for the job page's poll while one is going. It can hold
 * claims from your library (a failed fact check), so only the dashboard may read it.
 */
export async function GET(req: Request) {
  await connection() // read per request, never prerendered
  if (!onThisComputer(req.headers)) return NextResponse.json({ error: "not from this app" }, { status: 403 })
  const job = new URL(req.url).searchParams.get("job")
  if (!isJobId(job)) return NextResponse.json({ error: "not a job" }, { status: 400 })
  return NextResponse.json({ run: readDraftRun(job) }, { headers: { "Cache-Control": "no-store" } })
}
