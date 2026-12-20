import { connection, NextResponse } from "next/server"

import { readRunState } from "@/lib/run"

/** Where the background run is, for the Refresh button (polled while a run is going). */
export async function GET() {
  await connection() // read per request, never prerendered
  return NextResponse.json(readRunState(), { headers: { "Cache-Control": "no-store" } })
}
