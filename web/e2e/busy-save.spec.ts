/**
 * Saving while a run is writing (DESIGN.md, "Every action is saved"): a save waits up to 5 seconds for
 * the database. If it still can't, a toast says why, the button and the job go back, and the page stays
 * where it was. The lock is held by another process, as a run holds it.
 */
import { DatabaseSync } from "node:sqlite"

import { expect, test, type Page } from "@playwright/test"

import { holdLock } from "../tests/fixtures/hold-lock"
import { expectHeld, scrollTo, toast } from "./scroll"

const file = () => process.env.E2E_DB!

function read<T>(sql: string, ...args: (string | number)[]) {
  const conn = new DatabaseSync(file(), { readOnly: true })
  try {
    return conn.prepare(sql).get(...args) as T
  } finally {
    conn.close()
  }
}
const status = (id: string) => read<{ status: string }>("SELECT status FROM jobs WHERE id = ?", Number(id)).status

async function open(page: Page, url: string) {
  await page.goto(url, { waitUntil: "networkidle" })
  await page.waitForTimeout(300)
}

/** The last To apply job on Home, well down the page, and its Mark as applied button. */
async function lastRow(page: Page) {
  await open(page, "/")
  const row = page.locator("main li").filter({ has: page.getByRole("button", { name: /^Mark as applied to / }) }).last()
  const id = (await row.locator("[data-job-link]").first().getAttribute("data-job-link"))!
  const button = page.locator("main li").filter({ has: page.locator(`[data-job-link="${id}"]`) }).getByRole("button", { name: /^Mark as applied to / })
  await scrollTo(page, button)
  return { id, button }
}

test("a lock held for 2 seconds: the save waits, then lands", async ({ page }) => {
  const { id, button } = await lastRow(page)
  const { released } = await holdLock(file(), 2000)
  await expectHeld(page, { control: button, anchor: "screen", focus: false, act: () => button.press("Enter"), done: () => released })
  await expect.poll(() => status(id)).toBe("applied")
  await expect(toast(page, "Couldn't save")).toHaveCount(0)
  await expect(button).toHaveCount(0)
})

test("a lock held past 5 seconds: a clear message, the job and its button back, the page still", async ({ page }) => {
  const { id, button } = await lastRow(page)
  const { released } = await holdLock(file(), 8000)
  await expectHeld(page, {
    control: button,
    anchor: "screen",
    focus: false,
    act: () => button.press("Enter"),
    done: () => expect(toast(page, /Couldn't save.*the database is busy with a run.*it's back in To apply/)).toBeVisible({ timeout: 15_000 }),
  })
  await expect(button).toBeVisible()
  await expect(button).toBeEnabled()
  await released
  expect(status(id)).toBe("saved")
  // And it works once the run is done.
  await button.press("Enter")
  await expect.poll(() => status(id)).toBe("applied")
})

test("Settings: a source switch goes back when its save fails, and the page stays put", async ({ page }) => {
  await open(page, "/settings")
  const sw = page.getByRole("switch", { name: "Check Ashby" })
  await scrollTo(page, sw)
  const before = await sw.getAttribute("aria-checked")
  const { released } = await holdLock(file(), 8000)
  await expectHeld(page, {
    control: sw,
    anchor: "screen",
    act: () => sw.press("Space"),
    done: () => expect(toast(page, /Couldn't turn Ashby (on|off).*the database is busy with a run/)).toBeVisible({ timeout: 15_000 }),
  })
  await expect(sw).toHaveAttribute("aria-checked", before!)
  await released
})
