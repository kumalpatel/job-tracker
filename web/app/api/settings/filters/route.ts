import { fromThisApp, jsonBody } from "@/lib/same-origin"
import { storeFilters } from "@/lib/settings-store"

/**
 * The last filter change, sent with navigator.sendBeacon as Settings unloads (reload, tab closed,
 * a typed address), when a server action's request would be cancelled. No re-score starts here:
 * the saved filters differ from the applied ones, so the next page load starts it (filtersPending).
 * Same origin only (lib/same-origin).
 */
export async function POST(req: Request) {
  if (!fromThisApp(req)) {
    return Response.json({ ok: false, error: "not from this app" }, { status: 403 })
  }
  const body = await jsonBody(req)
  if (body === null) return Response.json({ ok: false, error: "the filters weren't valid" }, { status: 400 })
  try {
    const result = storeFilters((body as { filters?: unknown }).filters)
    return Response.json(result, { status: result.ok ? 200 : 400 })
  } catch (e) {
    console.error("[settings] beacon save failed:", e)
    return Response.json({ ok: false, error: "the database couldn't be written" }, { status: 503 })
  }
}
