import { storeFilters } from "@/lib/settings-store"

/**
 * The last filter change, sent with navigator.sendBeacon as Settings unloads (reload, tab closed,
 * a typed address), when a server action's request would be cancelled. No re-score starts here:
 * the saved filters differ from the applied ones, so the next page load starts it (filtersPending).
 *
 * Same origin only: the dashboard listens on 127.0.0.1, but any page in the browser could still
 * post to it, so a request from another site (by Origin or Sec-Fetch-Site) is refused. The Origin
 * must name the host the browser asked for (the Host header; Next's own request URL says
 * "localhost" even when the page is open at 127.0.0.1), and that host must be this computer, so a
 * site whose name is pointed at 127.0.0.1 (DNS rebinding) is refused too.
 */
const LOOPBACK = new Set(["127.0.0.1", "localhost", "[::1]"])

function fromThisApp(req: Request): boolean {
  const origin = req.headers.get("origin")
  const host = req.headers.get("host")
  const site = req.headers.get("sec-fetch-site")
  if (!origin || !host || (site !== null && site !== "same-origin")) return false
  let url: URL
  try {
    url = new URL(origin)
  } catch {
    return false
  }
  return (url.protocol === "http:" || url.protocol === "https:") && url.host === host && LOOPBACK.has(url.hostname)
}
export async function POST(req: Request) {
  if (!fromThisApp(req)) {
    return Response.json({ ok: false, error: "not from this app" }, { status: 403 })
  }
  let body: unknown
  try {
    body = JSON.parse(await req.text())
  } catch {
    return Response.json({ ok: false, error: "the filters weren't valid" }, { status: 400 })
  }
  try {
    const result = storeFilters((body as { filters?: unknown } | null)?.filters)
    return Response.json(result, { status: result.ok ? 200 : 400 })
  } catch (e) {
    console.error("[settings] beacon save failed:", e)
    return Response.json({ ok: false, error: "the database couldn't be written" }, { status: 503 })
  }
}
