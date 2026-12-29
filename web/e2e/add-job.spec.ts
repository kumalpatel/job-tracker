/** Add a job, from the button to the card: with the real app and a stand-in for Python (fake-uv.mjs). */
import { expect, test, type Page } from "@playwright/test"

import { expectHeld, scrollTo, toast } from "./scroll"

test.use({ actionTimeout: 10_000 })

// The first page ever opened on the throwaway database starts a re-score, whose toast would land on these.
test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage()
  await page.goto("/to-apply", { waitUntil: "networkidle" })
  await page.waitForTimeout(6000)
  await page.close()
})

const open = async (page: Page, url = "/to-apply") => {
  await page.goto(url, { waitUntil: "networkidle" })
  await page.waitForTimeout(300)
}
const button = (page: Page) => page.getByRole("button", { name: "Add a job" })
const dialog = (page: Page) => page.getByRole("dialog", { name: "Add a job" })
const lookUp = async (page: Page, link: string) => {
  await button(page).click()
  await dialog(page).getByLabel("The job's link").fill(link)
  await dialog(page).getByRole("button", { name: "Look up" }).click()
}

test("a link: seen, added to To apply, scored, and nothing moved", async ({ page }) => {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(e.message))
  await open(page)
  await lookUp(page, "https://jobs.example/senior-1")
  await expect(dialog(page).getByRole("heading", { name: "Senior Data Analyst" })).toBeVisible()
  await expect(dialog(page)).toContainText("Your filters would hide this: title says 'senior'. It stays visible because you're adding it.")
  await dialog(page).getByRole("button", { name: "Add to To apply" }).click()
  await expect(toast(page, "Saved")).toBeVisible({ timeout: 15_000 })
  await expect(dialog(page)).toBeHidden()
  await expect(button(page)).toBeFocused()
  const card = page.getByRole("listitem").filter({ hasText: "Senior Data Analyst" }).first()
  await expect(card).toContainText("Just saved")
  // Undo keeps it: it goes to Added by you.
  await toast(page, "Saved").getByRole("button", { name: "Undo" }).click()
  await expect(toast(page, "Undone")).toContainText("back in Added by you")
  expect(errors).toEqual([])
  // The same link again opens the job.
  await lookUp(page, "https://jobs.example/senior-1")
  await expect(page).toHaveURL(/\/job\/\d+/)
  await expect(toast(page, "You already have this")).toBeVisible()
  await expect(page.locator("main:visible")).toContainText("It stays because you added it.")
})

test("a look-alike: open it, or add this one anyway", async ({ page }) => {
  await open(page)
  await lookUp(page, "https://jobs.example/twin-a")
  await dialog(page).getByRole("button", { name: "Add to To apply" }).click()
  await expect(toast(page, "Saved")).toBeVisible({ timeout: 15_000 })
  await lookUp(page, "https://jobs.example/twin-b")
  await expect(dialog(page)).toContainText("This looks like a job you have, in To apply")
  await dialog(page).getByRole("button", { name: "Open it" }).click()
  await expect(page).toHaveURL(/\/job\/\d+/)
})

for (const leave of ["reload", "goBack"] as const)
  test(`leaving with ${leave} while it's being added: it still goes to To apply`, async ({ page }) => {
    await open(page, "/new")
    await open(page)
    await lookUp(page, `https://jobs.example/leave-${leave}`)
    const sent = page.waitForRequest((r) => r.url().endsWith("/api/add-job") && r.postData()!.includes('"add"'))
    await dialog(page).getByRole("button", { name: "Add to To apply" }).click()
    await sent
    await page.waitForTimeout(150) // it takes about 300 ms here, longer for real
    await page[leave]()
    await expect(toast(page, "Saved")).toContainText("moved to To apply", { timeout: 15_000 })
  })

test("the score arrives by itself", async ({ page }) => {
  await open(page)
  await lookUp(page, "https://jobs.example/score")
  await dialog(page).getByRole("button", { name: "Add to To apply" }).click()
  const card = page.getByRole("listitem").filter({ has: page.getByRole("button", { name: /^Mark as applied/ }) }).first()
  await expect(card).toContainText("Not scored yet", { timeout: 15_000 })
  await expect(card).toContainText("41", { timeout: 15_000 })
  await expect(card).toContainText("Matches your Python and SQL")
})

test("kept for later: in its own block on New matches, which goes when it's empty", async ({ page }) => {
  await open(page)
  await lookUp(page, "https://jobs.example/keep")
  await dialog(page).getByRole("button", { name: "Keep for later" }).click()
  await expect(toast(page, "Kept for later")).toBeVisible({ timeout: 15_000 })
  await toast(page, "Kept for later").getByRole("link", { name: "Open New matches" }).click()
  const block = page.locator("section", { has: page.getByRole("heading", { name: "Added by you" }) })
  await expect(block).toContainText("Saguaro Labs")
  const rows = block.getByRole("button", { name: /^Skip/ })
  while (await rows.count()) {
    const n = await rows.count()
    await rows.first().click()
    await expect(rows).toHaveCount(n - 1)
  }
  await expect(page.getByRole("heading", { name: "Added by you" })).toHaveCount(0)
})

test("pasted text: empty boxes are asked for, and what's wrong is said without losing anything", async ({ page }) => {
  await open(page)
  await lookUp(page, "https://www.linkedin.com/jobs/view/1")
  await expect(dialog(page).getByRole("alert")).toContainText("doesn't open LinkedIn")
  const text = dialog(page).getByLabel("The job's text")
  await expect(text).toBeFocused()
  await text.fill("Too short")
  await dialog(page).getByRole("button", { name: "Read it" }).click()
  await expect(dialog(page).getByRole("alert")).toContainText("too short to tailor from")
  await text.fill("A posting about dashboards. ".repeat(12))
  await dialog(page).getByRole("button", { name: "Read it" }).click()
  await dialog(page).getByLabel("Title").fill("Reporting Analyst")
  await dialog(page).getByLabel("Company").fill("Busy Co")
  await expect(dialog(page).getByLabel("Pay")).toHaveCount(0) // only what the posting didn't say
  await dialog(page).getByRole("button", { name: "Edit" }).click()
  await expect(dialog(page).getByLabel("Title")).toBeFocused()
  await expect(dialog(page).getByLabel("Title")).toHaveValue("Reporting Analyst")
  await dialog(page).getByLabel("Pay").fill("a lot")
  const add = dialog(page).getByRole("button", { name: "Add to To apply" })
  await add.click()
  await expect(dialog(page).getByLabel("Pay")).toBeFocused()
  await dialog(page).getByLabel("Pay").fill("")
  await add.click()
  await expect(dialog(page).getByRole("alert")).toContainText("busy with a run")
  // Closed by mistake: it's all still there.
  await page.keyboard.press("Escape")
  await expect(dialog(page)).toBeHidden()
  await button(page).click()
  await expect(dialog(page).getByLabel("Title")).toHaveValue("Reporting Analyst")
  await dialog(page).getByLabel("Company").fill("Mesa Data")
  await add.click()
  await expect(toast(page, "Saved")).toContainText("Reporting Analyst at Mesa Data", { timeout: 15_000 })
})

for (const [host, words] of [["blocked.example", "doesn't allow reading"], ["empty.example", "Couldn't find the job's details"], ["gone.example", "isn't there any more"], ["down.example", "didn't answer"]])
  test(`a link that can't be read: ${host}`, async ({ page }) => {
    await open(page)
    await lookUp(page, `https://${host}/job`)
    await expect(dialog(page).getByRole("alert")).toContainText(words)
    await expect(dialog(page).getByLabel(/link/i)).toHaveValue(`https://${host}/job`)
  })

test("the score arriving doesn't move a page you've scrolled", async ({ page }) => {
  await open(page)
  await lookUp(page, "https://jobs.example/scroll")
  await dialog(page).getByRole("button", { name: "Add to To apply" }).click()
  await expect(dialog(page)).toBeHidden({ timeout: 15_000 })
  const last = page.getByRole("button", { name: /^Mark as applied/ }).last()
  await scrollTo(page, last)
  await expectHeld(page, {
    control: last,
    act: async () => {},
    done: () => expect(page.getByRole("listitem").filter({ hasText: "Saguaro Labs" }).filter({ hasText: "41" }).first()).toBeAttached({ timeout: 15_000 }),
  })
})

test("390px: the dialog fits, with full-width buttons", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 700 })
  await open(page)
  await lookUp(page, "https://jobs.example/senior-phone")
  await dialog(page).getByRole("button", { name: "Edit" }).click()
  await expect(dialog(page).getByLabel("Title")).toBeFocused()
  const box = (await dialog(page).boundingBox())!
  expect(box.x).toBeGreaterThanOrEqual(0)
  expect(box.x + box.width).toBeLessThanOrEqual(390)
  expect(box.height).toBeLessThanOrEqual(700)
  const add = dialog(page).getByRole("button", { name: "Add to To apply" })
  await add.scrollIntoViewIfNeeded()
  expect((await add.boundingBox())!.width).toBeGreaterThan(box.width * 0.8)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
})
