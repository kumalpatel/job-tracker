/**
 * Capture pages in light and dark mode at desktop (1440px) and mobile (390px) widths.
 *
 *   npm run screenshots                         # every static page under app/
 *   npm run screenshots -- /applications "/applications?stage=interviewing"
 *
 * Uses the dev server at BASE_URL if one is running, otherwise starts one on port 3100.
 * Next allows only one dev server per folder, so if `npm run dev` is already running,
 * point at it instead: BASE_URL=http://localhost:3001 npm run screenshots
 *
 * Output: web/screenshots/<route>__<theme>__<width>.png
 * Shots are full-page, but pages with their own scroll panes only show what fits the viewport.
 */
import { spawn, type ChildProcess } from "node:child_process"
import { mkdir, readdir, rm } from "node:fs/promises"
import path from "node:path"

import { chromium, type Browser } from "@playwright/test"

const WEB_DIR = path.resolve(import.meta.dirname, "..")
const APP_DIR = path.join(WEB_DIR, "app")
const OUT_DIR = path.join(WEB_DIR, "screenshots")
const BASE_URL = process.env.BASE_URL ?? "http://localhost:3100"

const THEMES = ["light", "dark"] as const
const WIDTHS = [
  { name: "1440", width: 1440, height: 900 },
  { name: "390", width: 390, height: 844 },
] as const

async function findRoutes(dir: string, prefix = ""): Promise<string[]> {
  const routes: string[] = []
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    // Only page.tsx: this app has no .js/.jsx pages or parallel (@slot) routes.
    if (entry.isFile() && entry.name === "page.tsx") routes.push(prefix || "/")
    if (!entry.isDirectory()) continue
    // Skip dynamic segments ([id]) and private folders (_components); keep route groups ((group)).
    if (entry.name.startsWith("[") || entry.name.startsWith("_")) continue
    const segment = entry.name.startsWith("(") ? "" : `/${entry.name}`
    routes.push(...(await findRoutes(path.join(dir, entry.name), prefix + segment)))
  }
  return routes.sort()
}

async function isUp(url: string): Promise<boolean> {
  try {
    await fetch(url, { signal: AbortSignal.timeout(2000) })
    return true
  } catch {
    return false
  }
}

async function startServer(): Promise<ChildProcess> {
  const port = new URL(BASE_URL).port || "3100"
  const nextBin = path.join(WEB_DIR, "node_modules", ".bin", "next")
  // detached: own process group, so stopServer can kill next and its workers together.
  const server = spawn(nextBin, ["dev", "-H", "127.0.0.1", "-p", port], {
    cwd: WEB_DIR,
    stdio: ["ignore", "ignore", "pipe"],
    detached: true,
  })
  let stderr = ""
  server.stderr?.on("data", (chunk) => (stderr = (stderr + chunk).slice(-2000)))
  let exited: string | null = null
  server.on("exit", (code) => (exited = `exited with code ${code}`))
  server.on("error", (err) => (exited = err.message))

  for (let i = 0; i < 120; i++) {
    if (exited) throw new Error(`Dev server ${exited}:\n${stderr.trim()}`)
    if (await isUp(BASE_URL)) return server
    await new Promise((r) => setTimeout(r, 1000))
  }
  stopServer(server)
  throw new Error(`Dev server did not start at ${BASE_URL} within 120s:\n${stderr.trim()}`)
}

function stopServer(server: ChildProcess) {
  if (!server.pid || server.exitCode !== null) return
  try {
    process.kill(-server.pid, "SIGTERM")
  } catch (err) {
    // ESRCH: the process group is already gone.
    if ((err as NodeJS.ErrnoException).code !== "ESRCH") throw err
  }
}

function fileName(route: string, theme: string, width: string): string {
  const slug = route === "/" ? "home" : route.replace(/^\//, "").replace(/[^a-zA-Z0-9]+/g, "-")
  return `${slug}__${theme}__${width}.png`
}

async function main() {
  const requested = process.argv.slice(2)
  const routes = requested.length > 0 ? requested : await findRoutes(APP_DIR)

  const server = (await isUp(BASE_URL)) ? null : await startServer()
  // The server is detached, so Ctrl+C won't reach it on its own.
  const onSignal = () => {
    if (server) stopServer(server)
    process.exit(130)
  }
  process.once("SIGINT", onSignal)
  process.once("SIGTERM", onSignal)

  const failures: string[] = []
  let browser: Browser | undefined

  try {
    browser = await chromium.launch()
    // Only clear old shots on a full run, so a partial run doesn't wipe the rest.
    if (requested.length === 0) await rm(OUT_DIR, { recursive: true, force: true })
    await mkdir(OUT_DIR, { recursive: true })

    for (const theme of THEMES) {
      for (const size of WIDTHS) {
        const context = await browser.newContext({
          viewport: { width: size.width, height: size.height },
          colorScheme: theme,
          deviceScaleFactor: 1,
        })
        // next-themes reads its choice from localStorage before first paint.
        await context.addInitScript((t) => window.localStorage.setItem("theme", t), theme)
        const page = await context.newPage()

        for (const route of routes) {
          const file = fileName(route, theme, size.name)
          try {
            const res = await page.goto(BASE_URL + route, { waitUntil: "networkidle" })
            if (!res || !res.ok()) throw new Error(`HTTP ${res?.status() ?? "no response"}`)
            await page.screenshot({ path: path.join(OUT_DIR, file), fullPage: true, animations: "disabled" })
            console.log(`✓ ${file}`)
          } catch (err) {
            failures.push(`${route} (${theme}, ${size.name}px): ${(err as Error).message}`)
            console.error(`✗ ${file}`)
          }
        }
        await context.close()
      }
    }
  } finally {
    await browser?.close()
    if (server) stopServer(server)
  }

  console.log(`\nSaved to ${path.relative(process.cwd(), OUT_DIR) || OUT_DIR}`)
  if (failures.length > 0) {
    console.error(`\n${failures.length} failed:\n  ${failures.join("\n  ")}`)
    process.exit(1)
  }
}

main().catch((err) => {
  console.error(err)
  process.exit(1)
})
