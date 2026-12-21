import { connection, NextResponse } from "next/server"

import { readEmailState } from "@/lib/email"
import { onThisComputer } from "@/lib/same-origin"

/** Where the email check is, for Settings and the end-of-check toast (polled). Only for the dashboard on this computer. */
export async function GET(req: Request) {
  await connection()
  if (!onThisComputer(req.headers)) return NextResponse.json({ error: "not from this app" }, { status: 403 })
  return NextResponse.json(readEmailState(), { headers: { "Cache-Control": "no-store" } })
}
