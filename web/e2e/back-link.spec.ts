/**
 * The job page's "Back to" link goes back where you came from, and nothing on the page moves it.
 * From one of Home's blocks (?from=home) it's Home. With no ?from= it's the page you came from in
 * this tab, or Home when there's none (a typed URL, an old link). The nav then shows the page you're on.
 *
 * Home's Tailored resumes block needs a batch from today: this file adds one for a new job (and a
 * resume, so its page says Tailor again) and takes both out again at the end, so the other tests'
 * Home is unchanged.
 */
import { DatabaseSync } from "node:sqlite"

import { expect, test, type Page } from "@playwright/test"

let jobId = ""
let title = ""
let batchId = 0
const FOLDER = "applications/e2e-back-link"

function withDb<T>(fn: (db: DatabaseSync) => T): T {
  const file = process.env.E2E_DB
  if (!file) throw new Error("E2E_DB isn't set (e2e/global-setup.mts sets it)")
  const db = new DatabaseSync(file)
  try {
    return fn(db)
  } finally {
    db.close()
  }
}

test.describe.configure({ mode: "serial" })

test.beforeAll(() => {
  withDb((db) => {
    // A new match at the top of New matches (fixture job 2), that no other test uses.
    const job = db.prepare("SELECT id, title FROM jobs WHERE id = 2 AND status = 'new'").get() as { id: number; title: string }
    jobId = String(job.id)
    title = job.title
    const now = new Date().toISOString().replace(/\.\d{3}Z$/, "+00:00")
    batchId = Number(db.prepare("INSERT INTO tailor_batches (trigger, started_at, finished_at, state, total) VALUES ('daily', ?, ?, 'done', 1)").run(now, now).lastInsertRowid)
    db.prepare("INSERT INTO tailor_batch_jobs (batch_id, job_id, position, outcome, folder, finished_at) VALUES (?, ?, 0, 'ready', ?, ?)").run(batchId, job.id, FOLDER, now)
    db.prepare("INSERT INTO applications (job_id, folder, created_at, updated_at) VALUES (?, ?, ?, ?)").run(job.id, FOLDER, now, now)
  })
})

test.afterAll(() => {
  // Only the rows this file added.
  withDb((db) => {
    db.prepare("DELETE FROM tailor_batches WHERE id = ?").run(batchId)
    db.prepare("DELETE FROM applications WHERE folder = ?").run(FOLDER)
  })
})

async function open(page: Page, url: string) {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(e.message))
  await page.goto(url, { waitUntil: "networkidle" })
  return errors
}

const backLink = (page: Page) => page.getByRole("link", { name: /^Back to / }).first()
const current = (page: Page) => page.getByRole("navigation", { name: "Main" }).first().locator('a[aria-current="page"]')

test("Home's Tailored resumes → job → Tailor again → Back goes to Home", async ({ page }) => {
  const errors = await open(page, "/")
  const row = page.getByRole("region", { name: "Tailored resumes" }).getByRole("link", { name: title })
  await expect(row).toHaveAttribute("href", `/job/${jobId}?from=home#tailor`)
  await row.click()
  await page.waitForURL(new RegExp(`/job/${jobId}\\?from=home`))
  await expect(backLink(page)).toHaveText("Back to Home")
  await expect(backLink(page)).toHaveAttribute("href", "/")

  // Tailor again: the run, its toast and the refresh after it leave the back link alone.
  await page.getByRole("button", { name: "Tailor again" }).click()
  await expect(page.getByText("the test's fake tailor stopped here").first()).toBeVisible({ timeout: 20_000 })
  await page.waitForLoadState("networkidle")
  await expect(backLink(page)).toHaveText("Back to Home")
  // A reload too.
  await page.reload({ waitUntil: "networkidle" })
  await expect(backLink(page)).toHaveText("Back to Home")

  await backLink(page).click()
  await page.waitForURL((u) => u.pathname === "/")
  await expect(page.getByRole("heading", { level: 1, name: "Today" })).toBeVisible()
  await expect(current(page)).toHaveText("Home")
  expect(errors).toEqual([])
})

test("No ?from=, opened by typing its URL: Back goes to Home, not the job's list", async ({ page }) => {
  const errors = await open(page, `/job/${jobId}`)
  await expect(backLink(page)).toHaveText("Back to Home")
  await backLink(page).click()
  await page.waitForURL((u) => u.pathname === "/")
  await expect(current(page)).toHaveText("Home")
  expect(errors).toEqual([])
})

test("No ?from=, opened from search on To apply: Back goes to To apply, also after a reload, and the nav shows it", async ({ page }) => {
  const errors = await open(page, "/to-apply")
  await page.getByRole("button", { name: /Search/ }).first().click()
  await page.getByPlaceholder(/Search every job/).fill(title)
  await page.getByRole("option", { name: new RegExp(title) }).first().click()
  await page.waitForURL((u) => u.pathname === `/job/${jobId}` && !u.searchParams.has("from"))
  await expect(backLink(page)).toHaveText("Back to To apply")
  await page.reload({ waitUntil: "networkidle" })
  await expect(backLink(page)).toHaveText("Back to To apply")

  await backLink(page).click()
  await page.waitForURL((u) => u.pathname === "/to-apply")
  await expect(current(page)).toHaveText("To apply")
  expect(errors).toEqual([])
})

test("From a list, Back goes to that list and the nav shows it", async ({ page }) => {
  // The fixture's new matches are a few days old by now: they're in Older, which #older opens.
  const errors = await open(page, "/new#older")
  await page.locator('main a[href*="?from=older"]').first().click()
  await page.waitForURL(/\/job\/[^?]+\?from=older/)
  const back = backLink(page)
  await expect(back).toHaveText("Back to Older")
  await back.click()
  await page.waitForURL((u) => u.pathname === "/new")
  await expect(current(page)).toHaveText("New matches")
  expect(errors).toEqual([])
})
