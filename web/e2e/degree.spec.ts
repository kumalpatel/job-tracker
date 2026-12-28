/**
 * A job that requires a degree above a bachelor's says so in the lists and at the top of its page,
 * with the posting's own sentence, and the page stays put when it refreshes in the background.
 */
import { expect, test } from "@playwright/test"

import { expectHeld, routerRefresh, scrollTo } from "./scroll"

const LABEL = "Requires a master's degree"
const card = /Palo Verde Labs/

for (const width of [1280, 390]) {
  test(`To apply, Home and the job page show it at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 })
    for (const url of ["/to-apply", "/"]) {
      await page.goto(url, { waitUntil: "networkidle" })
      await expect(page.getByRole("listitem").filter({ hasText: card }).getByText(LABEL)).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
    }
    await page.goto("/to-apply", { waitUntil: "networkidle" })
    await page.getByRole("listitem").filter({ hasText: card }).getByRole("link", { name: "Software Engineer" }).first().click()
    const chip = page.getByRole("link", { name: LABEL })
    await expect(chip).toBeInViewport()
    await chip.click()
    await expect(page.getByText(/The posting says: “Master’s degree in Computer Science/)).toBeInViewport()
    // Not hidden under the top bar, which "in the viewport" wouldn't notice.
    const bar = (await page.locator("header").first().boundingBox())!
    expect((await page.getByRole("heading", { name: "Check this first" }).boundingBox())!.y).toBeGreaterThanOrEqual(bar.y + bar.height)
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
  })
}

test("To apply: a background refresh keeps the page where it was", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 450 })
  await page.goto("/to-apply", { waitUntil: "networkidle" })
  const control = page.getByRole("button", { name: /Open posting/ }).last()
  await scrollTo(page, control)
  await expectHeld(page, { control, act: () => routerRefresh(page), done: async () => {} })
})
