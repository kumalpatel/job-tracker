import { connection, NextResponse } from "next/server"

import { onThisComputer } from "@/lib/same-origin"
import { readTailorState } from "@/lib/tailor"

/**
 * Where the tailor run is, for the job page's Tailor button (polled while a run is going). It can
 * hold claims from your resume (a failed fact check), so only the dashboard may read it.
 */
export async function GET(req: Request) {
  await connection() // read per request, never prerendered
  if (!onThisComputer(req.headers)) return NextResponse.json({ error: "not from this app" }, { status: 403 })
  return NextResponse.json(readTailorState(), { headers: { "Cache-Control": "no-store" } })
}
