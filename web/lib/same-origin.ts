import "server-only"

/**
 * Who may use the dashboard: only the dashboard itself, open on this computer. It's checked in three shared
 * places: proxy.ts for every request (`mayPass`), lib/data.ts for every read (`here`) and lib/actions.ts for
 * every write (`write`). The routes in app/api check for themselves too.
 */

/**
 * Is this request from the dashboard itself? For the beacon routes Settings uses as the page
 * unloads (app/api/settings/*), when a server action's request would be cancelled.
 *
 * The dashboard listens on 127.0.0.1, but any page in the browser could still post to it, so a
 * request from another site (by Origin or Sec-Fetch-Site) is refused. The Origin must name the host
 * the browser asked for (the Host header; Next's own request URL says "localhost" even when the
 * page is open at 127.0.0.1), and that host must be this computer, so a site whose name is pointed
 * at 127.0.0.1 (DNS rebinding) is refused too.
 */
const LOOPBACK = new Set(["127.0.0.1", "localhost", "[::1]"])

export function fromThisApp(req: Request): boolean {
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

/** A beacon's JSON body, or null if it isn't JSON. */
export async function jsonBody(req: Request): Promise<unknown | null> {
  try {
    return JSON.parse(await req.text())
  } catch {
    return null
  }
}

/**
 * Is this a read or start the dashboard itself (or Kumal typing the address) made? For the routes
 * and actions that show a run's state, start one (Refresh, re-score, tailor) or change the daily
 * check, which carry personal data, start a Claude run or write a LaunchAgent: the Host must be this
 * computer (so a site whose name points at 127.0.0.1 is refused), and another site's embed or
 * fetch (Sec-Fetch-Site cross-site or same-site) is refused. A request with no Sec-Fetch-Site
 * (an older browser, curl) is allowed: the host check still applies.
 */
export function onThisComputer(headers: Headers): boolean {
  const site = headers.get("sec-fetch-site")
  if (site !== null && site !== "same-origin" && site !== "none") return false
  return hostIsThisComputer(headers)
}

/**
 * The Host alone: for reading a page, which a link from anywhere may open. It has to be this computer's own
 * name (any port), so a site whose name is pointed at 127.0.0.1 (DNS rebinding) is refused.
 */
export function hostIsThisComputer(headers: Headers): boolean {
  return /^(127\.0\.0\.1|localhost|\[::1\])(:\d{1,5})?$/i.test(headers.get("host") ?? "")
}

/**
 * The gate in front of every request (proxy.ts). Let through:
 * - reading, from the dashboard itself, a typed address, a bookmark or the terminal;
 * - opening a page in a tab from a link anywhere (an email, another site). Not framed, not fetched, and not a
 *   data route: another site can send you here, but never see what comes back;
 * - changing something, only from the dashboard's own pages (a request with no Origin is refused).
 */
export function mayPass(req: Request): boolean {
  if (!hostIsThisComputer(req.headers)) return false
  if (req.method !== "GET" && req.method !== "HEAD") return fromThisApp(req)
  if (onThisComputer(req.headers)) return true
  const opened = req.headers.get("sec-fetch-mode") === "navigate" && req.headers.get("sec-fetch-dest") === "document"
  return opened && !new URL(req.url).pathname.startsWith("/api/")
}
