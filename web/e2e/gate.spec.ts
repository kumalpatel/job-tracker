/**
 * Only the dashboard open on this computer gets in (proxy.ts, lib/same-origin.ts), against the real server:
 * raw requests with another host name, and a real browser on another site.
 */
import { request } from "node:http"
import { DatabaseSync } from "node:sqlite"

import { expect, test, type Page } from "@playwright/test"

import { toast } from "./scroll"

const PAGES = ["/", "/applications", "/applications?view=companies", "/applications?view=people", "/new", "/moving", "/to-apply", "/settings", "/about-you", "/styleguide", "/job/1", "/nowhere"]
const ROUTES = ["/api/run", "/api/email", "/api/tailor", "/api/outreach?job=1", "/api/drafting?job=1", "/api/answers?job=1"]

/** A request as sent, with any Host (a browser's fetch can't set it). */
function send(base: string, path: string, headers: Record<string, string>, method = "GET", body = ""): Promise<{ status: number; body: string }> {
  const { port } = new URL(base)
  return new Promise((resolve, reject) => {
    const req = request({ host: "127.0.0.1", port, path, method, headers: { host: `127.0.0.1:${port}`, ...headers } }, (res) => {
      let text = ""
      res.on("data", (d) => (text += d))
      res.on("end", () => resolve({ status: res.statusCode!, body: text }))
    })
    req.on("error", reject)
    req.end(body)
  })
}
const nobody = (r: { status: number; body: string }, what: string) => {
  expect(r.status, what).toBe(403)
  expect(r.body, what).toMatch(/^(Not from this app|\{)/)
  expect(r.body.length, what).toBeLessThan(120)
}

test("another host name gets nothing: pages, page data, routes, actions", async ({ baseURL }) => {
  const evil = { host: `evil.example:${new URL(baseURL!).port}`, "sec-fetch-site": "same-origin" }
  for (const p of [...PAGES, ...ROUTES, "/_next/static/chunks/x.js"]) nobody(await send(baseURL!, p, evil), p)
  for (const p of PAGES) {
    nobody(await send(baseURL!, p, { ...evil, rsc: "1" }), `${p} rsc`)
    nobody(await send(baseURL!, p, { ...evil, rsc: "1", "next-router-prefetch": "1" }), `${p} prefetch`)
    nobody(await send(baseURL!, p, { ...evil, "x-forwarded-host": new URL(baseURL!).host, "x-middleware-subrequest": "proxy:proxy:proxy:proxy:proxy" }, "GET"), `${p} forged headers`)
    nobody(await send(baseURL!, p, { ...evil, origin: `http://${evil.host}`, "next-action": "0".repeat(42), "content-type": "text/plain" }, "POST", "[]"), `${p} action`)
  }
})

test("the terminal and both names get in", async ({ baseURL }) => {
  const { port } = new URL(baseURL!)
  for (const h of [`127.0.0.1:${port}`, `localhost:${port}`]) for (const p of ["/", "/applications?view=people", "/settings", "/api/run"]) expect((await send(baseURL!, p, { host: h })).status, `${h}${p}`).toBe(200)
  expect((await send(baseURL!, "/job/999999", {})).status).toBe(404)
})

async function elsewhere(page: Page, html: string) {
  await page.route("http://mail.example/**", (r) => r.fulfill({ contentType: "text/html", body: html }))
  await page.goto("http://mail.example/")
}

test("a link in an email opens the dashboard, in the same tab and in a new one", async ({ page, baseURL }) => {
  const localhost = baseURL!.replace("127.0.0.1", "localhost")
  await elsewhere(page, `<a id=a href="${baseURL}/job/1">job</a><a id=b target=_blank href="${localhost}/applications">apps</a>`)
  const [tab] = await Promise.all([page.waitForEvent("popup"), page.click("#b")])
  await expect(tab.getByRole("heading", { level: 1, name: "Applications" })).toBeVisible()
  await page.click("#a")
  await expect(page.locator("main h1")).toBeVisible()
  await page.reload()
  await expect(page.locator("main h1")).toBeVisible()
})

test("another site can send you to a page, but not frame it, fetch it, reach a data route or post", async ({ page, baseURL }) => {
  // As Chromium labels each one. Sent raw, because it blocks some of them itself before they get here.
  const from = (mode: string, dest: string) => ({ "sec-fetch-site": "cross-site", "sec-fetch-mode": mode, "sec-fetch-dest": dest })
  for (const p of PAGES.slice(0, -1)) {
    expect((await send(baseURL!, p, from("navigate", "document"))).status, `${p} opened`).toBe(200)
    for (const [mode, dest] of [["navigate", "iframe"], ["cors", "empty"], ["no-cors", "script"]]) nobody(await send(baseURL!, p, from(mode, dest)), `${p} as ${dest}`)
  }
  for (const r of ROUTES) nobody(await send(baseURL!, r, from("navigate", "document")), r)
  await elsewhere(page, `<form method=post action="${baseURL}/settings"><input name=a value=b></form>`)
  const [posted] = await Promise.all([page.waitForResponse((r) => r.request().method() === "POST"), page.evaluate(() => document.querySelector("form")!.submit())])
  expect(posted.status()).toBe(403)
})

test("saving works at localhost too, and there are no page errors", async ({ page, baseURL }) => {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(e.message))
  page.on("response", (r) => r.status() === 403 && errors.push(`403 ${r.request().method()} ${r.url()}`))
  const db = new DatabaseSync(process.env.E2E_DB!, { readOnly: true })
  const { id } = db.prepare("SELECT id FROM jobs WHERE status = 'new' AND excluded_reason IS NULL AND duplicate_of IS NULL AND listing_closed_at IS NULL AND repost_of IS NULL AND id != 2 ORDER BY id LIMIT 1").get() as { id: number }
  const status = () => (db.prepare("SELECT status FROM jobs WHERE id = ?").get(id) as { status: string }).status
  await page.goto(`${baseURL!.replace("127.0.0.1", "localhost")}/job/${id}`, { waitUntil: "networkidle" })
  await page.getByRole("button", { name: "Skip" }).first().click()
  await expect.poll(status).toBe("skipped")
  await toast(page, /Skipped/).getByRole("button", { name: "Undo" }).click()
  await expect.poll(status).toBe("new")
  db.close()
  expect(errors).toEqual([])
})
