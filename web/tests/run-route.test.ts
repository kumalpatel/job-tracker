// @vitest-environment node
/** GET /api/run answers only the dashboard on this computer (lib/same-origin onThisComputer). */
import { describe, expect, it, vi } from "vitest"

vi.mock("next/server", async (orig) => ({ ...(await orig<typeof import("next/server")>()), connection: async () => {} }))
vi.mock("@/lib/run", () => ({ readRunState: () => ({ running: false, last: null }) }))

describe("GET /api/run", () => {
  it("answers the app, refuses another site and another host name", async () => {
    const { GET } = await import("@/app/api/run/route")
    const get = (headers: Record<string, string>) => GET(new Request("http://127.0.0.1:3000/api/run", { headers }))
    expect((await get({ host: "127.0.0.1:3000", "sec-fetch-site": "same-origin" })).status).toBe(200)
    expect((await get({ host: "127.0.0.1:3000", "sec-fetch-site": "cross-site" })).status).toBe(403)
    expect((await get({ host: "evil.example:3000", "sec-fetch-site": "same-origin" })).status).toBe(403)
  })
})
