/**
 * Applications' Companies and People views in the real app: the view switch, opening a job and coming back,
 * the ⋯ menu and Add a person. Actions never move the page and focus never falls to <body> (DESIGN.md,
 * Scroll and focus). The 14 people it needs are added to the throwaway database here and taken out again.
 */
import { DatabaseSync } from "node:sqlite"

import { expect, test, type Page } from "@playwright/test"

import { expectHeld, scrollTo, toast } from "./scroll"

const NAMES = Array.from({ length: 14 }, (_, i) => `Demo ${"ABCDEFGHIJKLMN"[i]}`)
const iso = (days: number) => new Date(Date.now() - days * 86_400_000).toISOString().replace(/\.\d{3}Z$/, "+00:00")
const day = (days: number) => new Intl.DateTimeFormat("en-CA", { timeZone: "America/Phoenix" }).format(Date.now() - days * 86_400_000)

function db<T>(fn: (c: DatabaseSync) => T): T {
  const c = new DatabaseSync(process.env.E2E_DB!)
  try {
    c.exec("PRAGMA busy_timeout = 5000")
    return fn(c)
  } finally {
    c.close()
  }
}
let applied: { id: number; title: string; company: string }

test.beforeAll(() => {
  db((c) => {
    applied = c.prepare("SELECT id, title, company FROM jobs WHERE status = 'applied' AND company != 'Hidden Co' ORDER BY id LIMIT 1").get() as typeof applied
    const add = c.prepare("INSERT INTO contacts (job_id, name, role, status, asked_at, created_at, updated_at) VALUES (?, ?, 'Recruiter', 'asked', ?, ?, ?)")
    NAMES.forEach((n, i) => add.run(applied.id, n, iso(i % 3), iso(0), iso(0)))
  })
})
test.afterAll(() => {
  db((c) => c.prepare("DELETE FROM contacts WHERE name LIKE 'Demo %' OR name = 'Rosa Velez'").run())
})

async function open(page: Page, url: string) {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(e.message))
  await page.goto(url, { waitUntil: "networkidle" })
  await page.waitForTimeout(300)
  return errors
}
const people = (page: Page) => page.getByRole("region", { name: "People" })
const focusTag = (page: Page) => page.evaluate(() => document.activeElement?.tagName)

test.describe.configure({ mode: "serial" })

test("the switch: by keyboard, focus stays on it, no extra Back step", async ({ page }) => {
  await open(page, "/")
  await page.goto("/applications", { waitUntil: "networkidle" })
  const nav = page.getByRole("navigation", { name: "Applications views" })
  await expect(nav.getByRole("link", { name: "Timeline" })).toHaveAttribute("aria-current", "page")
  await expectHeld(page, { control: nav.getByRole("link", { name: "Companies" }), act: () => page.keyboard.press("Enter"), done: () => expect(page.getByRole("region", { name: "Companies" })).toBeVisible() })
  await expect(page).toHaveURL(/\/applications\?view=companies$/)
  await nav.getByRole("link", { name: "People" }).press("Enter")
  await expect(people(page)).toBeVisible()
  await nav.getByRole("link", { name: "Timeline" }).press("Enter")
  await expect(page.getByRole("region", { name: "Timeline" })).toBeVisible()
  await expect(page).toHaveURL(/\/applications$/)
  await page.goBack()
  await expect(page).toHaveURL(/3217\/$|431\d\/$/)
})

test("Companies: a job opens, both ways back return to Companies, and a stage changed there shows", async ({ page }) => {
  const errors = await open(page, "/applications?view=companies")
  const link = page.getByRole("region", { name: "Companies" }).locator(`a[href="/job/${applied.id}"]`)
  await link.press("Enter")
  await page.waitForURL(new RegExp(`/job/${applied.id}$`))
  const back = page.getByRole("link", { name: "Back to Applications · Companies" })
  await expect(back).toHaveAttribute("href", "/applications?view=companies")
  await page.getByRole("button", { name: "Move to Interviewing" }).first().click()
  await expect(toast(page, /Interviewing/)).toBeVisible({ timeout: 15_000 })
  await back.click()
  const row = link.locator("xpath=ancestor::li[1]")
  await expect(row).toContainText("Interviewing", { timeout: 15_000 })
  await expect(row).toContainText("Moved to Interviewing")
  expect(errors).toEqual([])
})

test("Show 10 more: focus goes to the first new row and the page stays put", async ({ page }) => {
  await open(page, "/applications?view=people")
  const more = people(page).getByRole("button", { name: /^Show \d+ more$/ })
  const before = await people(page).getByRole("button", { name: /^More for/ }).count()
  await scrollTo(page, more)
  await expectHeld(page, { control: more, anchor: "screen", act: () => more.press("Enter"), done: () => expect(people(page).getByRole("button", { name: /^More for/ })).not.toHaveCount(before), focus: false })
  expect(await focusTag(page)).not.toBe("BODY")
})

test("Back from a job far down the list: as many rows as before, in the same place", async ({ page }) => {
  await open(page, "/applications?view=people")
  await people(page).getByRole("button", { name: /^Show \d+ more$/ }).click()
  const count = await people(page).getByRole("button", { name: /^More for/ }).count()
  const link = people(page).locator("a[data-outreach-focus]").nth(count - 2)
  await scrollTo(page, link)
  const y = await page.evaluate(() => window.scrollY)
  await link.click()
  await page.waitForURL(/\/job\//)
  await page.goBack()
  await expect(people(page).getByRole("button", { name: /^More for/ })).toHaveCount(count)
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeCloseTo(y, -1)
})

test("A status from ⋯: saved, the page stays put, and Undo puts it back", async ({ page }) => {
  await open(page, "/applications?view=people")
  const menu = people(page).getByRole("button", { name: /^More for Demo/ }).nth(4)
  const name = (await menu.getAttribute("aria-label"))!.replace("More for ", "")
  await scrollTo(page, menu)
  await menu.press("Enter")
  const item = page.getByRole("menuitemradio", { name: "Replied" })
  await expect(item).toBeVisible()
  await expectHeld(page, { control: item, anchor: "none", act: () => item.press("Enter"), done: () => expect(toast(page, new RegExp(`${name} is Replied`))).toBeVisible({ timeout: 15_000 }), focus: false })
  expect(db((c) => c.prepare("SELECT status FROM contacts WHERE name = ?").get(name))).toMatchObject({ status: "replied" })
  await toast(page, /is Replied/).getByRole("button", { name: "Undo" }).click()
  await expect.poll(() => db((c) => (c.prepare("SELECT status FROM contacts WHERE name = ?").get(name) as { status: string }).status)).toBe("asked")
})

test("A status that changes the order: the row and its focus stay where they are", async ({ page }) => {
  // The most overdue of all: Replied puts them last, past the 10 shown.
  db((c) => c.prepare("UPDATE contacts SET asked_at = ? WHERE name = 'Demo N'").run(iso(40)))
  await open(page, "/applications?view=people")
  const menu = page.getByRole("button", { name: "More for Demo N" })
  await menu.press("Enter")
  await page.getByRole("menuitemradio", { name: "Replied" }).press("Enter")
  await expect(toast(page, /Demo N is Replied/)).toBeVisible({ timeout: 15_000 })
  await page.waitForTimeout(1000)
  await expect(menu).toBeFocused()
  await expect(people(page).getByRole("listitem").first()).toContainText("Demo N")
  await toast(page, /Demo N is Replied/).getByRole("button", { name: "Undo" }).click()
  await expect(people(page).locator("[data-outreach-focus]:focus")).toHaveCount(1, { timeout: 15_000 })
})

test("Remove: focus moves to the next person, and Undo brings them back", async ({ page }) => {
  await open(page, "/applications?view=people")
  const menu = people(page).getByRole("button", { name: /^More for Demo/ }).nth(3)
  const name = (await menu.getAttribute("aria-label"))!.replace("More for ", "")
  await scrollTo(page, menu)
  await menu.press("Enter")
  const item = page.getByRole("menuitem", { name: /^Remove/ })
  await expect(item).toBeVisible()
  await expectHeld(page, { control: item, anchor: "none", act: () => item.press("Enter"), done: () => expect(toast(page, "Removed")).toBeVisible({ timeout: 15_000 }), focus: false })
  expect(await focusTag(page)).not.toBe("BODY")
  await expect(people(page).getByText(name, { exact: true })).toHaveCount(0)
  await toast(page, "Removed").getByRole("button", { name: "Undo" }).click()
  await expect.poll(() => db((c) => (c.prepare("SELECT COUNT(*) AS n FROM contacts WHERE name = ?").get(name) as { n: number }).n)).toBe(1)
})

test("Add a person with only the keyboard: Enter picks the job, an old day says a nudge is overdue, and the page stays put", async ({ page }) => {
  const errors = await open(page, "/applications?view=people")
  const add = people(page).getByRole("button", { name: "Add a person" })
  await page.evaluate(() => window.scrollTo(0, 150))
  const y = await page.evaluate(() => window.scrollY)
  await add.press("Enter")
  await expect(page.getByLabel("Name")).toBeFocused()
  await page.keyboard.type("Rosa Velez")
  await page.keyboard.press("Tab")
  await page.keyboard.type(`${applied.company} ${applied.title}`)
  await expect(page.getByRole("option").first()).toBeVisible()
  await page.keyboard.press("Enter")
  await expect(page.getByRole("button", { name: "Change job" })).toBeFocused()
  await page.getByLabel("Day you wrote").fill(day(9))
  await expect(page.getByText(/A nudge was due .* shows on Home right away/)).toBeVisible()
  const submit = page.getByRole("dialog").getByRole("button", { name: "Add", exact: true })
  await expectHeld(page, { control: submit, anchor: "none", act: () => submit.press("Enter"), done: () => expect(toast(page, /Rosa Velez is in your people/)).toBeVisible({ timeout: 15_000 }), focus: false })
  await expect(page.getByRole("dialog")).toHaveCount(0)
  await expect(add).toBeFocused()
  expect(await page.evaluate(() => window.scrollY)).toBe(y)
  await expect(people(page).getByRole("listitem").filter({ hasText: "Rosa Velez" }).first()).toContainText("nudge overdue since")
  await toast(page, /Rosa Velez is in/).getByRole("button", { name: "Undo" }).click()
  await expect(people(page).getByText("Rosa Velez")).toHaveCount(0, { timeout: 15_000 })
  await expect(add).toBeFocused()
  expect(errors).toEqual([])
})
