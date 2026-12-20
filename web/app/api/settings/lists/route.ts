import { fromThisApp, jsonBody } from "@/lib/same-origin"
import { storeLists } from "@/lib/settings-store"

/**
 * The last aging-days or score-cutoff change, sent with navigator.sendBeacon as the page unloads
 * (reload, tab closed, a typed address), when a server action's request would be cancelled. Body:
 * { aging?: { olderAfterDays, hideAfterDays }, cutoff?: number }. Same origin only (lib/same-origin).
 */
export async function POST(req: Request) {
  if (!fromThisApp(req)) {
    return Response.json({ ok: false, error: "not from this app" }, { status: 403 })
  }
  const body = await jsonBody(req)
  if (body === null || typeof body !== "object" || Array.isArray(body)) return Response.json({ ok: false, error: "the settings weren't valid" }, { status: 400 })
  try {
    const result = storeLists(body)
    return Response.json(result, { status: result.ok ? 200 : 400 })
  } catch (e) {
    console.error("[settings] beacon save failed:", e)
    return Response.json({ ok: false, error: "the database couldn't be written" }, { status: 503 })
  }
}
