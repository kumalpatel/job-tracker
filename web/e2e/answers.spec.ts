/**
 * Application questions on the job page and About you (its own page, opened from Settings): paste, write, edit and copy; answers
 * outlast a reload; a fact given on one job fills in the others; and the page never moves by itself.
 */
import { readFileSync, writeFileSync } from "node:fs"
import path from "node:path"

import { expect, test, type Page } from "@playwright/test"

import { expectHeld, routerRefresh, scrollTo, toast } from "./scroll"

const jobUrl = () => `/job/${process.env.E2E_QUESTIONS_JOB}`
const row = (page: Page, text: string) => page.locator("li[data-hold]").filter({ hasText: text })
const fact = (page: Page, key: string) => page.locator(`li[data-hold="fact:${key}"]`)
const noSideScroll = async (page: Page) => expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
/** By keyboard: Playwright's mouse scrolls the page itself to reach a control under the phone's tab bar, or an option below the screen. */
const choose = async (page: Page, trigger: ReturnType<Page["getByRole"]>, option: string) => {
  await trigger.press("Enter")
  await expect(page.getByRole("option", { name: option, exact: true })).toBeVisible()
  await page.keyboard.type(option)
  await page.keyboard.press("Enter")
}

test.use({ permissions: ["clipboard-read", "clipboard-write"] })

for (const width of [1280, 390]) {
  test(`paste, write, copy, edit and remove a question at ${width}px`, async ({ page }) => {
    const q = `Why do you want to work here, at ${width}?`
    await page.setViewportSize({ width, height: 700 })
    await page.goto(jobUrl(), { waitUntil: "networkidle" })
    const section = page.getByRole("region", { name: /Application questions/ })
    await expect(section.getByText("Which of our products is your favorite, and why?")).toBeVisible()
    await expect(row(page, "Do you have a disability?").getByText("Yours to answer")).toBeVisible()
    // Nothing is drafted by itself, and the legal question never offers one.
    await expect(row(page, "Do you have a disability?").getByText(/\bdraft\b/i)).toHaveCount(0)

    const paste = section.getByRole("button", { name: "Paste questions" })
    await paste.click()
    await section.getByLabel(/Questions from the form/).fill(`1. ${q} *\n\nYes\nNo`)
    await expect(section.getByText(/^1 question found/)).toBeVisible()
    await noSideScroll(page)
    await section.getByRole("button", { name: "Add questions" }).click()
    await expect(toast(page, "1 question")).toBeVisible()
    await expect(paste).toBeFocused()
    await expect(row(page, q).getByText("Required")).toBeVisible()

    await row(page, q).getByRole("button", { name: "Write an answer" }).click()
    await row(page, q).getByRole("textbox").fill("Because I like the work.")
    // Typed but not saved: a background refresh and a reload both keep it.
    await routerRefresh(page)
    await page.waitForTimeout(500)
    await expect(row(page, q).getByRole("textbox")).toHaveValue("Because I like the work.")
    await page.reload({ waitUntil: "networkidle" })
    await expect(row(page, q).getByRole("textbox")).toHaveValue("Because I like the work.")
    await row(page, q).getByRole("button", { name: "Save answer" }).click()
    await expect(row(page, q).getByText(/Your answer, saved/)).toBeVisible()
    await page.reload({ waitUntil: "networkidle" })
    await expect(row(page, q).getByText("Because I like the work.")).toBeVisible()
    await row(page, q).getByRole("button", { name: "Copy" }).click()
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("Because I like the work.")

    await row(page, q).getByRole("button", { name: "Edit" }).click()
    await row(page, q).getByRole("textbox").fill("Changed.")
    await row(page, q).getByRole("button", { name: "Save answer" }).click()
    await expect(row(page, q).getByText("Changed.")).toBeVisible()
    await toast(page, "Saved").getByRole("button", { name: /Undo/ }).click()
    await expect(row(page, q).getByText("Because I like the work.")).toBeVisible()

    await row(page, q).getByRole("button", { name: "Remove" }).press("Enter")
    await expect(row(page, q)).toHaveCount(0)
    await expect(toast(page, "Removed")).toBeVisible()
    expect(await page.evaluate(() => document.activeElement?.tagName)).not.toBe("BODY")
    await toast(page, "Removed").getByRole("button", { name: /Undo/ }).click()
    await expect(row(page, q).getByText("Because I like the work.")).toBeVisible()
    await noSideScroll(page)
  })
}

test("a missing fact answered on the job page is saved for every job, and the page stays put", async ({ page }) => {
  await page.goto(jobUrl(), { waitUntil: "networkidle" })
  const q = row(page, "Willing to be on camera")
  const control = q.getByRole("combobox")
  await scrollTo(page, control)
  await expectHeld(page, {
    control,
    anchor: "screen",
    act: () => choose(page, control, "Yes"),
    done: async () => {
      await expect(toast(page, "Being on camera: Yes")).toBeVisible()
      await expect(q.getByText("I'm willing to be on camera in interviews.")).toBeVisible()
    },
  })
  await expect(q.getByText(/From About you, set/)).toBeVisible()
  await q.getByRole("link", { name: "About you" }).click()
  await page.waitForURL((u) => u.pathname === "/about-you")
  await expect(fact(page, "camera").getByRole("button", { name: "Yes" })).toHaveAttribute("aria-pressed", "true")
})

test("saving an answer keeps the page where it was", async ({ page }) => {
  await page.goto(jobUrl(), { waitUntil: "networkidle" })
  const q = row(page, "Which of our products")
  await scrollTo(page, q.getByRole("button", { name: "Write an answer" }))
  await q.getByRole("button", { name: "Write an answer" }).click()
  await q.getByRole("textbox").fill("The one I tried.")
  const control = q.getByRole("button", { name: "Save answer" })
  await expectHeld(page, { control, anchor: "screen", act: () => control.click(), done: () => expect(toast(page, "Saved")).toBeVisible() })
})

for (const width of [1280, 390]) {
  test(`About you at ${width}px: nothing set by itself, one click takes the library's answer, and it can be cleared`, async ({ page }) => {
    await page.setViewportSize({ width, height: 450 })
    await page.goto("/about-you", { waitUntil: "networkidle" })
    const r = fact(page, "relocation")
    const next = fact(page, "travel")
    await expect(r.getByText(/^Set /)).toHaveCount(0)
    const use = r.getByRole("button", { name: "Use this for Relocation" })
    await scrollTo(page, use)
    const gap = async () => (await next.boundingBox())!.y - (await r.boundingBox())!.y
    const before = await gap()
    await expectHeld(page, { control: use, anchor: "screen", act: () => use.press("Enter"), done: () => expect(toast(page, "Relocation: Yes")).toBeVisible() })
    await expect(r.getByText(/^Set /)).toBeVisible()
    await expect(r.getByRole("button", { name: "Yes" })).toHaveAttribute("aria-pressed", "true")
    // Changing it by its choices holds the page too, and the question below stays put.
    const no = r.getByRole("button", { name: "No", exact: true })
    await expectHeld(page, { control: no, anchor: "screen", act: () => no.press("Enter"), done: () => expect(toast(page, "Relocation: No")).toBeVisible() })
    expect(Math.abs((await gap()) - before)).toBeLessThanOrEqual(1)
    await noSideScroll(page)

    // Three choices in a row: shown at once, and the last one is what's saved.
    const travel = fact(page, "travel")
    for (const name of ["Up to 10%", "Up to 50%", "Any amount"]) await travel.getByRole("button", { name }).evaluate((b: HTMLElement) => b.click())
    await expect(travel.getByRole("button", { name: "Any amount" })).toHaveAttribute("aria-pressed", "true", { timeout: 400 })
    await expect(toast(page, "Travel for work: Any amount")).toBeVisible()
    await page.reload({ waitUntil: "networkidle" })
    await expect(travel.getByRole("button", { name: "Any amount" })).toHaveAttribute("aria-pressed", "true")
    // Undo goes back one step, and the choice shown follows.
    await travel.getByRole("button", { name: "No travel" }).click()
    await toast(page, "Travel for work: No travel").getByRole("button", { name: "Undo" }).click()
    await expect(travel.getByRole("button", { name: "Any amount" })).toHaveAttribute("aria-pressed", "true")
    await travel.getByRole("button", { name: "Clear Travel for work" }).click()
    await expect(toast(page, "Cleared")).toBeVisible()

    const money = fact(page, "salary")
    const tall = (await money.boundingBox())!.height
    await money.getByLabel(/Lowest/).fill("110,000")
    await money.getByLabel(/Highest/).fill("90,000")
    await money.getByRole("button", { name: "Save" }).click()
    await expect(money.getByRole("alert")).toBeVisible()
    // The error takes the line that's always there: the next question didn't move.
    expect(Math.abs((await money.boundingBox())!.height - tall)).toBeLessThanOrEqual(1)
    await money.getByLabel(/Highest/).fill("$120,000")
    await money.getByRole("button", { name: "Save" }).click()
    await expect(toast(page, "Salary range: $110,000 to $120,000")).toBeVisible()
    for (const [key, label] of [["relocation", "Relocation"], ["salary", "Salary range"]]) {
      await fact(page, key).getByRole("button", { name: `Clear ${label}` }).press("Enter")
      await expect(fact(page, key).getByText(/^Set /)).toHaveCount(0)
      await expect(fact(page, key).getByRole("heading")).toBeFocused()
    }
  })

  test(`Settings links to About you beside its title at ${width}px, and Back returns to where you came from`, async ({ page }) => {
    await page.setViewportSize({ width, height: 600 })
    await page.goto("/settings", { waitUntil: "networkidle" })
    const main = page.getByRole("main")
    const link = main.getByRole("link", { name: /^About you/ })
    await expect(link).toHaveCount(1)
    const [title, at] = [(await main.getByRole("heading", { level: 1 }).boundingBox())!, (await link.boundingBox())!]
    expect(at.x).toBeGreaterThan(title.x + title.width - 1)
    expect(Math.abs(at.y + at.height / 2 - (title.y + title.height / 2))).toBeLessThan(title.height / 2)
    await expect(link).toHaveAccessibleName(/a saved job needs a fact/)
    await link.press("Enter")
    await page.waitForURL((u) => u.pathname === "/about-you")
    await expect(page.getByRole("navigation", { name: "Main" }).first().getByRole("link", { name: "About you" })).toHaveCount(0)
    await page.getByRole("link", { name: "Back to Settings" }).click()
    await page.waitForURL((u) => u.pathname === "/settings")
    await expect(link).toBeFocused()
    await noSideScroll(page)

    // From a job's question: back to that question, even after a reload and a change.
    await page.goto(jobUrl(), { waitUntil: "networkidle" })
    const q = row(page, "less than 10%")
    await q.getByRole("combobox").press("Enter")
    await page.keyboard.type("Any")
    await page.keyboard.press("Enter")
    const from = q.getByRole("link", { name: "About you" })
    await expect(from).toBeVisible()
    await from.evaluate((el) => window.scrollBy({ top: el.getBoundingClientRect().top - 300, behavior: "instant" }))
    const y = async () => (await from.boundingBox())!.y
    const before = await y()
    await from.press("Enter")
    await page.waitForURL((u) => u.pathname === "/about-you")
    await expect(page.getByRole("heading", { level: 1, name: "About you" })).toBeVisible()
    expect(await page.evaluate(() => window.scrollY)).toBe(0)
    await page.reload({ waitUntil: "networkidle" })
    await fact(page, "airport").getByRole("button", { name: "Yes" }).click()
    await expect(toast(page, "Near an airport: Yes")).toBeVisible()
    await page.getByRole("link", { name: /^Back to/ }).click()
    await page.waitForURL("**/job/**")
    await expect(from).toBeFocused()
    expect(Math.abs((await y()) - before)).toBeLessThanOrEqual(2)

    // Put back for the next width.
    await page.goto("/about-you", { waitUntil: "networkidle" })
    for (const [key, label] of [["airport", "Near an airport"], ["travel", "Travel for work"]]) {
      await fact(page, key).getByRole("button", { name: `Clear ${label}` }).click()
      await expect(fact(page, key).getByText(/^Set /)).toHaveCount(0)
    }
  })
}

test("the old address of About you still works", async ({ page }) => {
  await page.goto("/settings/about-you")
  await page.waitForURL((u) => u.pathname === "/about-you")
  await expect(page.getByRole("heading", { level: 1, name: "About you" })).toBeVisible()
})

test("two tabs: an older edit never replaces a newer answer without showing it, even after a reload", async ({ page, context }) => {
  const q = "Do you have a disability?"
  const answer = async (p: Page, text: string) => {
    await row(p, q).getByRole("button", { name: /Write an answer|Edit/ }).click()
    await row(p, q).getByRole("textbox").fill(text)
  }
  await page.goto(jobUrl(), { waitUntil: "networkidle" })
  await answer(page, "Mine")
  const other = await context.newPage()
  await other.goto(jobUrl(), { waitUntil: "networkidle" })
  await answer(other, "Other")
  await row(other, q).getByRole("button", { name: "Save answer" }).click()
  await expect(toast(other, "Saved")).toBeVisible()
  // Saved again straight away, before the page has reloaded: no false conflict.
  await answer(other, "Other two")
  await row(other, q).getByRole("button", { name: "Save answer" }).click()
  await expect(row(other, q).getByText("Other two")).toBeVisible()
  await other.close()

  await row(page, q).getByRole("button", { name: "Save answer" }).click()
  await expect(toast(page, "saved meanwhile")).toBeVisible()
  await expect(row(page, q).getByRole("alert")).toContainText("Other two")
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.reload({ waitUntil: "networkidle" })
  await expect(row(page, q).getByRole("alert")).toContainText("Other two")
  await expect(row(page, q).getByRole("textbox")).toHaveValue("Mine")
  // The box that opened by itself took neither the scroll nor the focus (the page puts it on its heading).
  expect(await page.evaluate(() => [window.scrollY, document.activeElement?.tagName])).toEqual([0, "H1"])
  await row(page, q).getByRole("button", { name: "Keep the saved one" }).click()
  await expect(row(page, q).getByText("Other two")).toBeVisible()
})

test("what you're typing stays when tailoring again words the question differently", async ({ page }) => {
  const file = path.join(path.dirname(process.env.E2E_DB!), "applications", "2026-12-20-test", "questions.md")
  const old = readFileSync(file, "utf8")
  await page.goto(jobUrl(), { waitUntil: "networkidle" })
  const q = row(page, "Which of our products")
  await q.getByRole("button", { name: /Write an answer|Edit/ }).click()
  await q.getByRole("textbox").fill("Half an ans")
  try {
    writeFileSync(file, old.replace("Which of our products is your favorite, and why?", "What do you like about the app?"))
    await routerRefresh(page)
    await expect(row(page, "What do you like about the app?")).toBeVisible()
    await expect(q.getByRole("textbox")).toHaveValue("Half an ans")
    await page.reload({ waitUntil: "networkidle" })
    await expect(q.getByRole("textbox")).toHaveValue("Half an ans")
    await q.getByRole("button", { name: "Save answer" }).click()
    await expect(q.getByText(/Your answer, saved/)).toBeVisible()
  } finally {
    writeFileSync(file, old)
  }
})
