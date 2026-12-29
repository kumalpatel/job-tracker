import { askPython } from "@/lib/add-job"
import type { AddRequest } from "@/lib/add-job-shared"
import { fromThisApp, jsonBody } from "@/lib/same-origin"

/**
 * Look up, add or score one job. A route, not a server action: `next dev` writes server actions'
 * arguments to its log file, and a link or a posting someone sent mustn't be in a log.
 */
export async function POST(req: Request) {
  if (!fromThisApp(req)) return Response.json({ state: "error" }, { status: 403 })
  const request = check(await jsonBody(req))
  if (!request) return Response.json({ state: "error" }, { status: 400 })
  return Response.json(await askPython(request), { headers: { "Cache-Control": "no-store" } })
}

/** Only the three requests, with only their own fields. Python checks every value again. */
function check(v: unknown): AddRequest | null {
  if (typeof v !== "object" || v === null) return null
  const b = v as Record<string, unknown>
  if (b.do === "look" && typeof b.link === "string" && (b.text === undefined || typeof b.text === "string")) return { do: "look", link: b.link, text: b.text }
  if (b.do === "add" && typeof b.draft === "object" && b.draft && typeof b.fields === "object" && b.fields) 
    return { do: "add", draft: b.draft, fields: b.fields as never, ...(Number.isSafeInteger(b.anyway) && { anyway: b.anyway as number }) }
  if (b.do === "score" && Number.isSafeInteger(b.id)) return { do: "score", id: b.id as number }
  return null
}
