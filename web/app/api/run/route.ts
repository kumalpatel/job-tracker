import { connection, NextResponse } from "next/server"

import { readRunState } from "@/lib/run"
import { onThisComputer } from "@/lib/same-origin"

/** Where the background run is, for the Refresh button (polled while a run is going). Only for the dashboard on this computer. */
export async function GET(req: Request) {
  await connection() // read per request, never prerendered
  if (!onThisComputer(req.headers)) return NextResponse.json({ error: "not from this app" }, { status: 403 })
  return NextResponse.json(readRunState(), { headers: { "Cache-Control": "no-store" } })
}
