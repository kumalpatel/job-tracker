/**
 * Application questions on the job page and About you (its own page, opened from the top bar): paste, write, edit and copy; answers
 * outlast a reload; a fact given on one job fills in the others; and the page never moves by itself.
 */
import { readFileSync, writeFileSync } from "node:fs"
import path from "node:path"
import { DatabaseSync } from "node:sqlite"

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
    // No blank line under a fact that isn't set: the same space below its choices as above its question.
    for (const key of ["airport", "public_trust", "travel"]) {
      const li = (await fact(page, key).boundingBox())!
      const chip = (await fact(page, key).getByRole("button").last().boundingBox())!
      expect(li.y + li.height - chip.y - chip.height).toBeLessThanOrEqual(17)
    }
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
    await money.getByLabel(/Lowest/).fill("110,000")
    await money.getByLabel(/Highest/).fill("90,000")
    await money.getByRole("button", { name: "Save" }).click()
    await expect(money.getByRole("alert")).toBeVisible()
    const tall = (await money.boundingBox())!.height
    await money.getByLabel(/Highest/).fill("$120,000")
    await money.getByRole("button", { name: "Save" }).click()
    await expect(toast(page, "Salary range: $110,000 to $120,000")).toBeVisible()
    for (const [key, label] of [["relocation", "Relocation"], ["salary", "Salary range"]]) {
      await fact(page, key).getByRole("button", { name: `Clear ${label}` }).press("Enter")
      await expect(fact(page, key).getByText(/^Set /)).toHaveCount(0)
      await expect(fact(page, key).getByRole("heading")).toBeFocused()
    }
    // Cleared: its line stays, with words in it, so the page never gets shorter under you.
    await expect(money.getByText("Not set.")).toBeVisible()
    expect(Math.abs((await money.boundingBox())!.height - tall)).toBeLessThanOrEqual(1)
  })

  test(`The top bar's About you matches the gear at ${width}px, and Back returns to where you came from`, async ({ page }) => {
    await page.setViewportSize({ width, height: 600 })
    await page.goto("/settings", { waitUntil: "networkidle" })
    const main = page.getByRole("main")
    await expect(main.getByRole("link", { name: /About you/ })).toHaveCount(0)
    const bar = page.getByRole("banner")
    const link = bar.getByRole("link", { name: "About you", exact: true })
    const gear = bar.getByRole("link", { name: "Settings", exact: true })
    const look = (el: Element) => {
      const [s, i] = [getComputedStyle(el), getComputedStyle(el.querySelector("svg")!)]
      return [s.width, s.height, s.color, s.backgroundColor, s.borderRadius, i.width, i.height, i.strokeWidth, i.fill]
    }
    const [selected, plain] = [await gear.evaluate(look), await link.evaluate(look)]
    expect(selected).not.toEqual(plain)
    // Right beside it, with the same gap as between the gear and the theme button, all on one line.
    const boxes = await Promise.all([link, gear, bar.getByRole("button", { name: /light and dark/ })].map(async (l) => (await l.boundingBox())!))
    expect(boxes[1].x - boxes[0].x - boxes[0].width).toBe(boxes[2].x - boxes[1].x - boxes[1].width)
    expect(new Set(boxes.map((b) => b.y)).size).toBe(1)
    await expect(link).toHaveAccessibleDescription(/a saved job needs a fact/i)

    // Pressing the gear on Settings keeps the page where it is.
    await page.evaluate(() => window.scrollTo({ top: 200, behavior: "instant" }))
    await gear.click()
    await page.waitForTimeout(300)
    expect(await page.evaluate(() => window.scrollY)).toBe(200)

    // From any page, at the same spot, with the page's own way back.
    // A short window, so every page is long enough to scroll.
    await page.setViewportSize({ width, height: 400 })
    for (const [url, name] of [["/settings", "Settings"], ["/", "Home"], ["/new", "New matches"], ["/moving", "Worth moving for"], ["/to-apply", "To apply"], ["/applications?stage=applied", "Applications · Applied"], [jobUrl(), null]] as [string, string | null][]) {
      await page.goto(url, { waitUntil: "networkidle" })
      await page.evaluate(() => window.scrollTo({ top: 150, behavior: "instant" }))
      const y = await page.evaluate(() => window.scrollY)
      expect(y, `${url} is long enough to scroll`).toBeGreaterThan(0)
      await link.click()
      await page.waitForURL((u) => u.pathname === "/about-you")
      await expect(page.getByRole("heading", { level: 1, name: "About you" })).toBeVisible()
      expect(await page.evaluate(() => window.scrollY)).toBe(0)
      await expect(link).toHaveAttribute("aria-current", "page")
      await page.mouse.move(5, 300)
      await expect.poll(() => link.evaluate(look)).toEqual(selected)
      await expect.poll(() => gear.evaluate(look)).toEqual(plain)
      // Pressing it again keeps the way back, and the page where it is.
      await page.evaluate(() => window.scrollTo({ top: 200, behavior: "instant" }))
      await link.click()
      await page.waitForTimeout(300)
      expect(await page.evaluate(() => window.scrollY)).toBe(200)
      await page.getByRole("link", { name: name ? `Back to ${name}` : /^Back to/, exact: true }).evaluate((el: HTMLElement) => el.click())
      await page.waitForURL((u) => u.pathname + u.search === url)
      await expect(link).toBeFocused()
      await expect.poll(() => page.evaluate(() => window.scrollY), { message: `spot on ${url}` }).toBe(y)
      await noSideScroll(page)
      // The browser's Back to About you, and its back link again: still the same spot.
      if (url === "/new") {
        await page.goBack()
        await page.waitForURL((u) => u.pathname === "/about-you")
        await page.getByRole("link", { name: "Back to New matches", exact: true }).evaluate((el: HTMLElement) => el.click())
        await page.waitForURL((u) => u.pathname === url)
        await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(y)
      }
    }

    await page.setViewportSize({ width, height: 600 })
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

test("The dot goes when the last missing fact is set, and comes when a question arrives in the background", async ({ page }) => {
  const link = page.getByRole("banner").getByRole("link", { name: "About you", exact: true })
  const said = /a saved job needs a fact/i
  await page.goto("/about-you", { waitUntil: "networkidle" })
  await expect(link).toHaveAccessibleDescription(said)
  // The two facts the posting asks for.
  await fact(page, "travel").getByRole("button", { name: "Any amount" }).click()
  await expect(toast(page, "Travel for work: Any amount")).toBeVisible()
  await fact(page, "camera").getByRole("button", { name: "Yes" }).click()
  await expect(link).toHaveAccessibleDescription("")
  const db = new DatabaseSync(process.env.E2E_DB!)
  try {
    db.prepare("INSERT INTO application_questions (job_id, key, text, source, created_at) VALUES (?, 'dot-test', 'Do you live near an international airport?', 'form', '2026-12-28T00:00:00+00:00')").run(Number(process.env.E2E_QUESTIONS_JOB))
    await page.getByRole("link", { name: "To apply" }).first().click()
    await page.waitForURL("**/to-apply")
    await expect(link).toHaveAccessibleDescription(said)
  } finally {
    db.prepare("DELETE FROM application_questions WHERE key = 'dot-test'").run()
    db.close()
  }
  await page.goto("/about-you", { waitUntil: "networkidle" })
  for (const [key, label] of [["travel", "Travel for work"], ["camera", "Being on camera"]]) {
    await fact(page, key).getByRole("button", { name: `Clear ${label}` }).click()
    await expect(fact(page, key).getByText("Not set.")).toBeVisible()
  }
  await expect(link).toHaveAccessibleDescription(said)
})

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
