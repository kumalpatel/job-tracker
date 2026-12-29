import { NextResponse, type NextRequest } from "next/server"

import { jobExists } from "@/lib/db"
import { mayPass } from "@/lib/same-origin"

/**
 * Runs before every page, data route and action, with no matcher, so none can be left out of it. Only the
 * developer tools `next dev` adds (/__nextjs…, no job data) answer before it, with Next's own checks.
 *
 * 1. Refuses anything that isn't the dashboard open on this computer (lib/same-origin.ts mayPass).
 * 2. Unknown job links get a real 404 status. With Cache Components the page starts streaming (as
 *    200) before it can call notFound(), so the check runs here, before rendering. Next ignores a
 *    status on a rewrite, so an unknown job is rewritten to a path with no route: that renders
 *    app/not-found.tsx with a 404, and the address bar keeps the link you opened.
 */
export function proxy(request: NextRequest) {
  if (!mayPass(request)) return new NextResponse("Not from this app. Open the dashboard at its own address on this computer.", { status: 403, headers: { "cache-control": "no-store" } })
  const raw = /^\/job\/([^/]+)$/.exec(request.nextUrl.pathname)?.[1]
  if (raw === undefined) return NextResponse.next()
  let id = raw
  try {
    id = decodeURIComponent(raw)
  } catch {
    // Malformed: it won't match a job.
  }
  let exists: boolean
  try {
    exists = jobExists(id)
  } catch {
    // Database missing or busy: let the page render and show its own error.
    return NextResponse.next()
  }
  if (exists) return NextResponse.next()
  return NextResponse.rewrite(new URL(NO_ROUTE, request.url))
}

/** No page lives here, so Next answers with app/not-found.tsx and a 404. */
const NO_ROUTE = "/_job-not-found"
