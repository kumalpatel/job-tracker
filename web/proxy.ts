import { NextResponse, type NextRequest } from "next/server"

import { jobExists } from "@/lib/db"

/**
 * Unknown job links get a real 404 status. With Cache Components the page starts streaming (as
 * 200) before it can call notFound(), so the check runs here, before rendering. Next ignores a
 * status on a rewrite, so an unknown job is rewritten to a path with no route: that renders
 * app/not-found.tsx with a 404, and the address bar keeps the link you opened.
 */
export function proxy(request: NextRequest) {
  const raw = request.nextUrl.pathname.slice("/job/".length)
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

// Prefetches skip the check (a link to every job on a page would each run a query); the real visit gets it.
export const config = { matcher: [{ source: "/job/:id", missing: [{ type: "header", key: "next-router-prefetch" }] }] }
