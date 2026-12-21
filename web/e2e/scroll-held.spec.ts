/**
 * DESIGN.md, "Scroll and focus": actions, toasts and background refreshes never move the scroll
 * position. On Home, Settings and the job page, each test scrolls down, does one thing (an action
 * with a toast, a check or run ending, a background refresh) and checks every frame until a moment
 * after it settled: the page stayed where it was, and focus never fell back to the top.
 */
import { spawn } from "node:child_process"
import path from "node:path"

import { expect, test, type Page } from "@playwright/test"

import { expectHeld, routerRefresh, scrollTo, tabBack, toast } from "./scroll"

/** Loaded, hydrated and settled (the providers' first reads are done). */
async function open(page: Page, url: string) {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(e.message))
  await page.goto(url, { waitUntil: "networkidle" })
  await page.waitForTimeout(300)
  return errors
}

/** The hourly email check, which this tab didn't start: its end is seen by the poll. */
function checkFromElsewhere() {
  const db = process.env.E2E_DB
  if (!db) throw new Error("E2E_DB isn't set (e2e/global-setup.mts sets it)")
  const fake = path.resolve("e2e", "fake-uv.mjs")
  return new Promise<void>((resolve, reject) => {
    const child = spawn(process.execPath, [fake, "run", "python", "-m", "inbox", "--check", "--trigger", "hourly", "--db", db], { stdio: "ignore", env: { ...process.env, E2E_FAKE_MS: "100" } })
    child.once("exit", (code) => (code === 0 ? resolve() : reject(new Error(`fake check exited ${code}`))))
  })
}

test.describe("Settings", () => {
  test("Check email now: the check ends with a toast and the page stays put", async ({ page }) => {
    const errors = await open(page, "/settings")
    const button = page.getByRole("button", { name: /Check email now/ })
    await scrollTo(page, button)
    await expectHeld(page, {
      control: button,
      act: () => button.press("Enter"),
      done: () => expect(toast(page, "Email checked")).toBeVisible({ timeout: 15_000 }),
    })
    expect(errors).toEqual([])
  })

  test("Check email every hour: the switch's toast doesn't move the page", async ({ page }) => {
    await open(page, "/settings")
    const sw = page.getByRole("switch", { name: "Check email every hour" })
    await scrollTo(page, sw)
    await expectHeld(page, { control: sw, act: () => sw.press("Space"), done: () => expect(toast(page, /Email checks (on|off)/)).toBeVisible({ timeout: 15_000 }) })
  })

  test("A source switch: saved, and the page stays put", async ({ page }) => {
    await open(page, "/settings")
    const sw = page.getByRole("switch", { name: "Check Lever" })
    await scrollTo(page, sw)
    await expectHeld(page, {
      control: sw,
      anchor: "screen", // its own row changes ("Off: not checked"); what's above it mustn't move
      act: () => sw.press("Space"),
      done: () => expect(toast(page, "Lever off")).toBeVisible({ timeout: 15_000 }),
    })
  })

  test("Check every morning: the switch's toast doesn't move the page", async ({ page }) => {
    await open(page, "/settings")
    const sw = page.getByRole("switch", { name: "Check every morning" })
    await scrollTo(page, sw)
    await expectHeld(page, {
      control: sw,
      anchor: "screen", // its own line changes ("On: at 7:00 AM…" / "Off: …")
      act: () => sw.press("Space"),
      done: () => expect(toast(page, /Daily check (on|off)|Couldn't change the daily check/)).toBeVisible({ timeout: 15_000 }),
    })
  })

  test("Closing a toast from the keyboard puts focus back where it was, without scrolling", async ({ page }) => {
    await open(page, "/settings")
    const sw = page.getByRole("switch", { name: "Check Lever" })
    await scrollTo(page, sw)
    await sw.focus()
    await sw.press("Space")
    const dismiss = toast(page, /^Lever (on|off)/).getByRole("button", { name: "Dismiss" })
    await expect(dismiss).toBeVisible({ timeout: 15_000 })
    await dismiss.focus()
    await expectHeld(page, { control: dismiss, anchor: "screen", focus: false, act: () => dismiss.press("Enter"), done: () => expect(dismiss).toHaveCount(0) })
    await expect(sw, "focus went back to the switch, not to the top of the page").toBeFocused()
  })

  test("A filter change: saved, the re-score runs and ends, and the page stays put", async ({ page }) => {
    await open(page, "/settings")
    // Worth moving for's switch is one of the filters, and halfway down the page.
    const sw = page.locator("#moving").getByRole("switch")
    await scrollTo(page, sw)
    await expectHeld(page, { control: sw, act: () => sw.press("Space"), done: () => expect(toast(page, /Re-scored|Check finished|Refreshed/)).toBeVisible({ timeout: 20_000 }) })
  })

  test("A background refresh and coming back to the tab don't move the page", async ({ page }) => {
    await open(page, "/settings")
    const sw = page.getByRole("switch", { name: "Check Greenhouse" })
    await scrollTo(page, sw)
    await expectHeld(page, {
      control: sw,
      act: async () => {
        await routerRefresh(page)
        await tabBack(page)
      },
      done: () => page.waitForLoadState("networkidle"),
    })
  })
})

test.describe("Home", () => {
  test("An email check from elsewhere lands (an interview invite above you) and the page stays put", async ({ page }) => {
    await open(page, "/")
    const row = page.locator("main [data-job-link]").last()
    await scrollTo(page, row)
    await expectHeld(page, {
      control: row,
      act: async () => {
        await checkFromElsewhere()
        await tabBack(page) // the poll, without waiting 30s
      },
      done: () => expect(toast(page, "Email checked")).toBeVisible({ timeout: 15_000 }),
    })
  })

  test("Got it on the last interview invite: focus goes to the next block's heading, without scrolling", async ({ page }) => {
    await open(page, "/")
    const gotIt = page.getByRole("button", { name: /^Got it/ })
    // Its own invite (and down to one), whatever ran before it.
    if ((await gotIt.count()) === 0) {
      await checkFromElsewhere()
      await tabBack(page)
      await expect(gotIt.first()).toBeVisible({ timeout: 15_000 })
    }
    for (let n = await gotIt.count(); n > 1; n--) {
      await gotIt.first().click()
      await expect(gotIt).toHaveCount(n - 1, { timeout: 15_000 })
    }
    // When the last invite leaves, focus goes to the next block's heading (DESIGN.md). Scroll the
    // page heading just off the top of the screen, so a jump to the top would bring it back.
    await page.evaluate(() => {
      const h1 = document.querySelector("main h1")!
      window.scrollTo({ top: window.scrollY + h1.getBoundingClientRect().bottom + 4, behavior: "instant" })
    })
    await expect(gotIt).toBeInViewport()
    await expectHeld(page, { control: gotIt, anchor: "none", focus: false, act: () => gotIt.press("Enter"), done: () => expect(gotIt).toHaveCount(0, { timeout: 15_000 }) })
    const focused = await page.evaluate(() => {
      const a = document.activeElement
      return { tag: a?.tagName, heading: !!a?.closest("h2"), inSection: !!a?.closest("main section") }
    })
    expect(focused, "focus is on the next block's heading, not the page heading or <body>").toEqual({ tag: focused.tag, heading: true, inSection: true })
    await expect(page.locator("main h1"), "the page didn't scroll up to the top").not.toBeInViewport()
  })

  test("A reload that briefly empties the page doesn't leave you at the top", async ({ page }) => {
    // What the hold in refresh-in-place.ts is for: a frame mid-reload where the page has no height
    // (here made by hand) makes the browser drop the scroll to the top; the page must come back to
    // where you were. With a bare router.refresh() this ends at the top.
    await open(page, "/")
    const row = page.locator("main [data-job-link]").last()
    await scrollTo(page, row)
    const start = await page.evaluate(() => window.scrollY)
    await checkFromElsewhere()
    await tabBack(page)
    await expect(toast(page, "Email checked")).toBeVisible({ timeout: 15_000 }) // the reload has started
    await page.evaluate(async () => {
      const main = document.querySelector("main")!
      main.style.display = "none"
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))
      main.style.display = ""
    })
    await expect.poll(() => page.evaluate(() => window.scrollY), { timeout: 3000, message: "the page came back to where you were" }).toBeGreaterThan(start - 10)
  })

  test("Mark as applied: the row leaves, focus moves on, and the page stays put", async ({ page }) => {
    await open(page, "/")
    const button = page.getByRole("button", { name: /^Mark as applied to / }).last()
    await scrollTo(page, button)
    await expectHeld(page, { control: button, act: () => button.press("Enter"), done: () => expect(toast(page, /Applied|Marked|Moved/)).toBeVisible({ timeout: 15_000 }), focus: false })
    expect(await page.evaluate(() => document.activeElement?.tagName), "focus moved to the next row, not <body>").not.toBe("BODY")
  })

  test("Refresh: the run ends with a toast and the page stays put", async ({ page }) => {
    await open(page, "/")
    await scrollTo(page, page.locator("main [data-job-link]").last())
    const refresh = page.getByRole("button", { name: /^Refresh/ })
    // A re-score an earlier test set off may still be going: start from a quiet page.
    await expect(refresh).toHaveAccessibleName(/^Refresh: check/, { timeout: 20_000 })
    await page.waitForTimeout(2500)
    await expect(refresh).toHaveAccessibleName(/^Refresh: check/, { timeout: 20_000 })
    await expectHeld(page, { control: refresh, act: () => refresh.press("Enter"), done: () => expect(toast(page, /^Refreshed/)).toBeVisible({ timeout: 20_000 }) })
  })

  test("A background refresh doesn't move the page", async ({ page }) => {
    await open(page, "/")
    const row = page.locator("main [data-job-link]").last()
    await scrollTo(page, row)
    await expectHeld(page, { control: row, act: () => routerRefresh(page), done: () => page.waitForLoadState("networkidle") })
  })
})

test.describe("Job page", () => {
  test("Tailor resume: the run ends, the section updates in place, and the page stays put", async ({ page }) => {
    await open(page, "/job/1")
    const button = page.getByRole("button", { name: /Tailor resume|Tailor again/ })
    await scrollTo(page, button)
    // The section updates in place (the failure shows above the button): what's above it mustn't move.
    await expectHeld(page, {
      control: button,
      anchor: "screen",
      act: () => button.press("Enter"),
      done: () => expect(page.getByText("the test's fake tailor stopped here").first()).toBeVisible({ timeout: 20_000 }),
    })
  })

  test("Skip: the toast keeps the page where it was", async ({ page }) => {
    await open(page, "/job/3")
    const skip = page.getByRole("button", { name: /^Skip/ })
    const tailor = page.getByRole("button", { name: /Tailor resume|Tailor again/ })
    await scrollTo(page, tailor)
    await expectHeld(page, { control: skip, act: () => skip.press("Enter"), done: () => expect(toast(page, "Skipped")).toBeVisible({ timeout: 15_000 }), focus: false })
  })

  test("A background refresh doesn't move the page", async ({ page }) => {
    await open(page, "/job/1")
    const button = page.getByRole("button", { name: /Tailor resume|Tailor again/ })
    await scrollTo(page, button)
    await expectHeld(page, { control: button, act: () => routerRefresh(page), done: () => page.waitForLoadState("networkidle") })
  })
})
