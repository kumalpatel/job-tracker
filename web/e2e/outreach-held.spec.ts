/**
 * DESIGN.md, "Scroll and focus", for Networking: Home's Follow-ups due and the job page's Reach out.
 * Each action reloads in place: the page stays where it was and focus never falls to <body>.
 * e2e/global-setup.mts seeds one saved job with Ada Park (to message), Ben Cho (asked 6 days ago,
 * so a nudge is due) and five drafts. These run in order: each one leaves the data for the next.
 */
import { expect, test, type Page } from "@playwright/test"

import { expectHeld, scrollTo, toast } from "./scroll"

const job = () => {
  const id = process.env.E2E_OUTREACH_JOB
  if (!id) throw new Error("E2E_OUTREACH_JOB isn't set (e2e/global-setup.mts sets it)")
  return id
}

async function open(page: Page, url: string) {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(e.message))
  await page.goto(url, { waitUntil: "networkidle" })
  await page.waitForTimeout(300)
  return errors
}

const notBody = (page: Page) => page.evaluate(() => document.activeElement?.tagName)

test.describe.configure({ mode: "serial" })

test.describe("Reach out", () => {
  test("Mark asked: saved, focus stays on the person, and the page stays put", async ({ page }) => {
    const errors = await open(page, `/job/${job()}`)
    const button = page.locator("#reach-out").getByRole("button", { name: "Mark asked" })
    await scrollTo(page, button)
    await expectHeld(page, { control: button, anchor: "screen", act: () => button.press("Enter"), done: () => expect(toast(page, /Ada Park is Asked/)).toBeVisible({ timeout: 15_000 }), focus: false })
    await expect.poll(() => notBody(page), { message: "focus is on Ada, not <body>" }).not.toBe("BODY")
    expect(errors).toEqual([])
  })

  test("A status from the menu: the menu closes, it's saved, and the page stays put", async ({ page }) => {
    await open(page, `/job/${job()}`)
    const menu = page.getByRole("button", { name: "More for Ada Park" })
    await scrollTo(page, menu)
    // Opening the menu isn't the action: the save is.
    await menu.press("Enter")
    const item = page.getByRole("menuitemradio", { name: "Replied" })
    await expect(item).toBeVisible()
    await expectHeld(page, {
      control: item,
      anchor: "screen",
      act: () => item.press("Enter"),
      done: () => expect(toast(page, /Ada Park is Replied/)).toBeVisible({ timeout: 15_000 }),
      focus: false,
    })
    await expect(page.getByRole("menu")).toHaveCount(0)
  })

  test("Remove: the person leaves, focus moves on, and Undo brings them back", async ({ page }) => {
    await open(page, `/job/${job()}`)
    const menu = page.getByRole("button", { name: "More for Ada Park" })
    await scrollTo(page, menu)
    // Opening the menu isn't the action: the save is.
    await menu.press("Enter")
    const item = page.getByRole("menuitem", { name: "Remove Ada" })
    await expect(item).toBeVisible()
    await expectHeld(page, {
      control: item,
      anchor: "screen",
      act: () => item.press("Enter"),
      done: () => expect(toast(page, "Removed")).toBeVisible({ timeout: 15_000 }),
      focus: false,
    })
    expect(await notBody(page), "focus moved on, not to <body>").not.toBe("BODY")
    await toast(page, "Removed").getByRole("button", { name: "Undo" }).click()
    await expect(page.locator("#reach-out").getByText("Ada Park")).toBeVisible({ timeout: 15_000 })
  })

  test("Edit a draft: saved in place, focus back on Edit", async ({ page }) => {
    await open(page, `/job/${job()}`)
    const row = page.locator("#draft-connection")
    if ((await row.getByRole("button", { name: "Edit", exact: true }).count()) === 0) await row.getByRole("button", { expanded: false }).click()
    const edit = row.getByRole("button", { name: "Edit", exact: true })
    await scrollTo(page, edit)
    await edit.press("Enter")
    await row.getByRole("textbox").fill("Hi {first_name}, I'd love to hear how your team works.")
    const save = row.getByRole("button", { name: "Save" })
    await expectHeld(page, { control: save, anchor: "screen", act: () => save.press("Enter"), done: () => expect(toast(page, /your edit to the connection note/)).toBeVisible({ timeout: 15_000 }), focus: false })
    await expect(row.getByRole("button", { name: "Edit", exact: true })).toBeFocused()
  })
})

test.describe("Home", () => {
  test("A follow-up's link opens its draft on the job page and brings it into view", async ({ page }) => {
    for (let i = 0; i < 3; i++) {
      await open(page, "/")
      await page.getByRole("link", { name: "Nudge Ben Cho" }).click()
      await page.waitForURL(/#draft-nudge$/)
      const row = page.locator("#draft-nudge")
      await expect(row.getByRole("button", { expanded: true })).toBeFocused({ timeout: 5000 })
      await expect(row).toBeInViewport()
    }
  })

  test("Follow-ups due, Done: the row leaves, focus moves on, and the page stays put", async ({ page }) => {
    await open(page, "/")
    const done = page.getByRole("region", { name: "Follow-ups due" }).getByRole("button", { name: "Done" }).last()
    await scrollTo(page, done)
    await expectHeld(page, { control: done, act: () => done.press("Enter"), done: () => expect(toast(page, /sent/)).toBeVisible({ timeout: 15_000 }), focus: false })
    expect(await notBody(page), "focus moved on, not to <body>").not.toBe("BODY")
  })
})
