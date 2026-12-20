import { readFileSync } from "node:fs"

import { connection } from "next/server"

import { onThisComputer } from "@/lib/same-origin"
import { resumePdfPath } from "@/lib/tailor"

/**
 * A tailored resume.pdf, by its applications row id, shown in the browser's PDF viewer. Only a
 * folder directly inside applications/ is served (lib/tailor.ts folderPath). It's personal data,
 * so a request another site makes (an embed, a fetch) is refused, and so is a host name that isn't
 * this computer (DNS rebinding). Opening it from the job page, or typing the address, works.
 */
export async function GET(req: Request, { params }: RouteContext<"/api/tailor/pdf/[id]">) {
  await connection()
  if (!onThisComputer(req.headers)) return new Response("Not from this app", { status: 403 })
  const raw = (await params).id
  if (!/^[1-9]\d{0,9}$/.test(raw)) return new Response("Not found", { status: 404 })
  let file: string | null
  try {
    file = resumePdfPath(Number(raw))
  } catch (e) {
    console.error("[tailor] pdf lookup failed:", e)
    return new Response("The database couldn't be read", { status: 503 })
  }
  if (!file) return new Response("Not found", { status: 404 })
  const body = readFileSync(/*turbopackIgnore: true*/ file)
  return new Response(body, {
    headers: {
      "Content-Type": "application/pdf",
      "Content-Disposition": 'inline; filename="resume.pdf"',
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
    },
  })
}
