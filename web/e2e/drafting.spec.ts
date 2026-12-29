/**
 * Draft answers on the job page: progress, a draft with its sources, the company's link when the posting names
 * none, your own answer never replaced, and the page never moves by itself. Claude and the company's site are
 * faked (fake-uv.mjs).
 */
import { DatabaseSync } from "node:sqlite"

import { expect, test, type Page } from "@playwright/test"

import { expectHeld, scrollTo, toast } from "./scroll"

const job = () => Number(process.env.E2E_DRAFT_JOB)
const ruleJob = () => Number(process.env.E2E_RULE_JOB)
const row = (page: Page, text: string) => page.locator("li[data-hold]").filter({ hasText: text })
const card = (page: Page) => page.getByRole("region", { name: /Application questions/ })
const noSideScroll = async (page: Page) => expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0)
const sql = <T>(fn: (conn: DatabaseSync) => T): T => {
  const conn = new DatabaseSync(process.env.E2E_DB!)
  try {
    return fn(conn)
  } finally {
    conn.close()
  }
}
const ask = (jobId: number, ...texts: string[]) =>
  sql((c) => {
    for (const t of texts) c.prepare("INSERT INTO application_questions (job_id, key, text, source, created_at) VALUES (?, ?, ?, 'pasted', '2026-12-20T00:00:00+00:00')").run(jobId, t.toLowerCase().replace(/[?.]+$/, ""), t)
  })
/** Two jobs saved for this file, one at an employer with a rule about AI, and put back after it. */
type Before = { id: number; status: string; description: string | null; url: string | null }
let before: Before[] = []
/** The pages are cached until the dashboard's own write counter moves. */
const bump = (c: DatabaseSync) => c.exec("INSERT INTO app_settings (key, value, updated_at) VALUES ('write_counter', '1000', '2026-12-20') ON CONFLICT(key) DO UPDATE SET value = value + 1")
test.beforeAll(() =>
  sql((c) => {
    before = c.prepare("SELECT id, status, description, url FROM jobs WHERE id IN (?, ?)").all(job(), ruleJob()) as Before[]
    c.prepare("UPDATE jobs SET status = 'saved' WHERE id IN (?, ?)").run(job(), ruleJob())
    c.prepare("UPDATE jobs SET url = 'https://example.com/jobs/1', description = 'We ask that candidates please refrain from using AI tools during the application process.' WHERE id = ?").run(ruleJob())
    bump(c)
  }),
)
test.afterAll(() =>
  sql((c) => {
    for (const j of before) c.prepare("UPDATE jobs SET status = ?, description = ?, url = ? WHERE id = ?").run(j.status, j.description, j.url, j.id)
    bump(c)
  }),
)
/** Each test starts with no questions, drafts, runs or company site. */
test.beforeEach(() =>
  sql((c) => {
    for (const id of [job(), ruleJob()]) c.prepare("DELETE FROM application_questions WHERE job_id = ?").run(id)
    c.exec("DELETE FROM answer_runs; DELETE FROM company_facts; DELETE FROM company_sites; DELETE FROM app_settings WHERE key IN ('tailor_pause', 'greenhouse_forms')")
  }),
)
test.use({ permissions: ["clipboard-read", "clipboard-write"] })

for (const width of [1280, 390]) {
  test(`draft, give the site, read the sources, copy, and make one yours at ${width}px`, async ({ page }) => {
    ask(job(), "What do you like about our products?", "Tell us about a project you're proud of", "How do you learn?", "Do you have a disability?")
    await page.setViewportSize({ width, height: 700 })
    await page.goto(`/job/${job()}`, { waitUntil: "networkidle" })
    const c = card(page)
    const button = c.getByRole("button", { name: "Draft answers" })
    await expect(c.getByText(/Drafts for 3 questions/)).toBeVisible()
    await scrollTo(page, button)
    await expectHeld(page, {
      control: button,
      anchor: "screen",
      act: () => button.press("Enter"),
      done: async () => {
        await expect(c.getByText(/Starting|Sorting the questions/)).toBeVisible()
        await expect(c.getByText("Writing drafts")).toBeVisible()
        await expect(toast(page, "Ready to read")).toBeVisible({ timeout: 15_000 })
      },
    })
    await expect(row(page, "How do you learn?").getByText(/I haven't used it yet/)).toBeVisible()
    await expect(row(page, "How do you learn?").getByText("Before you send it:")).toBeVisible()
    await expect(row(page, "proud of").getByText(/Your team built it, not you alone\./)).toBeVisible()
    await expect(row(page, "disability").getByText(/\bdraft\b/i)).toHaveCount(0)
    expect(sql((d) => d.prepare("SELECT count(*) AS n FROM answer_drafts d JOIN application_questions q ON q.id = d.question_id WHERE q.text LIKE '%disability%'").get())).toEqual({ n: 0 })
    await noSideScroll(page)

    // No site in the posting: it asks for the link, and says why one can't be used.
    await expect(row(page, "our products").getByText(/needs the company's website/)).toBeVisible()
    const site = c.getByLabel(/own website/)
    await site.fill("linkedin.com/company/acme")
    await c.getByRole("button", { name: "Save link" }).click()
    await expect(c.getByText(/LinkedIn is never opened/)).toBeVisible()
    await site.fill("example.com")
    await site.press("Enter")
    await expect(toast(page, "Saved")).toBeVisible()
    await expect(c.getByText(/example\.com is read the next time you draft/)).toBeVisible()
    await c.getByRole("button", { name: "Draft answers" }).click()
    await expect(row(page, "our products").getByText(/Drafted in run/)).toBeVisible({ timeout: 15_000 })
    await expect(c.getByText(/1 fact from example\.com\. Read/)).toBeVisible()
    await c.getByRole("button", { name: "Show facts" }).click()
    await expect(c.getByRole("link", { name: /example\.com\/rocket/ }).first()).toHaveAttribute("href", "https://example.com/rocket")

    const q = row(page, "How do you learn?")
    await q.getByRole("button", { name: /Show 2 sources/ }).click()
    await expect(q.getByText("Your library: Job Tracker")).toBeVisible()
    await expect(q.getByRole("link", { name: /example\.com\/rocket/ })).toBeVisible()
    await noSideScroll(page)
    await q.getByRole("button", { name: "Copy" }).click()
    expect(await page.evaluate(() => navigator.clipboard.readText())).toMatch(/^Drafted in run \d+\. I haven't used it yet\.$/)

    // Edited, it's yours: drafting again leaves it alone.
    await q.getByRole("button", { name: "Edit" }).click()
    await expect(q.getByRole("textbox")).toHaveValue(/Drafted in run/)
    await q.getByRole("textbox").fill("In my own words.")
    await q.getByRole("button", { name: "Save answer" }).click()
    await expect(q.getByText(/Your answer, saved/)).toBeVisible()
    sql((d) => d.exec("DELETE FROM application_questions WHERE text LIKE '%proud%'"))
    await page.reload({ waitUntil: "networkidle" })
    await c.getByRole("button", { name: "Draft again" }).click()
    await expect(toast(page, "Ready to read")).toContainText("1 question", { timeout: 15_000 })
    await expect(q.getByText("In my own words.")).toBeVisible()
    expect(sql((d) => d.prepare("SELECT e.text FROM answer_edits e JOIN application_questions q ON q.id = e.question_id WHERE q.job_id = ?").all(job()))).toEqual([{ text: "In my own words." }])
  })
}

test("a run that fails says so in plain words and keeps what's there", async ({ page }) => {
  ask(job(), "How do you learn?")
  await page.goto(`/job/${job()}`, { waitUntil: "networkidle" })
  const c = card(page)
  await c.getByRole("button", { name: "Draft answers" }).click()
  await expect(row(page, "How do you learn?").getByText(/Drafted in run/)).toBeVisible({ timeout: 15_000 })
  ask(job(), "Is there a limit to what you'd build?")
  await page.reload({ waitUntil: "networkidle" })
  await c.getByRole("button", { name: "Draft answers" }).click()
  await expect(toast(page, "Drafting didn't finish")).toBeVisible({ timeout: 15_000 })
  await expect(c.getByText(/Claude's answer couldn't be used, twice in a row/)).toBeVisible()
  await expect(row(page, "How do you learn?").getByText(/Drafted in run/)).toBeVisible()
})

test("an employer with an AI rule: the rule and its link, and points with nothing to copy", async ({ page }) => {
  ask(ruleJob(), "Why us?")
  sql((c) => c.prepare("INSERT INTO answer_drafts (question_id, run_id, text, reason, sources, created_at) SELECT id, NULL, 'One fact' || char(10) || 'Another fact', 'points', '[]', '2026-12-20T00:00:00+00:00' FROM application_questions WHERE job_id = ?").run(ruleJob()))
  await page.goto(`/job/${ruleJob()}`, { waitUntil: "networkidle" })
  const c = card(page)
  await expect(c.getByText(/has a rule about using AI/)).toBeVisible()
  await expect(c.getByText(/refrain from using AI tools/)).toBeVisible()
  await expect(c.getByRole("link", { name: /The posting/ })).toHaveAttribute("href", /^https?:/)
  await expect(c.getByRole("button", { name: "Get points again" })).toBeVisible()
  const q = row(page, "Why us?")
  await expect(q.getByText("Another fact")).toBeVisible()
  await expect(q.getByRole("button", { name: "Copy" })).toHaveCount(0)
  await q.getByRole("button", { name: "Write an answer" }).click()
  await expect(q.getByRole("textbox")).toHaveValue("")
})

test("the usage limit holds drafting back and says until when", async ({ page }) => {
  ask(job(), "How do you learn?")
  sql((c) => c.prepare("INSERT INTO app_settings (key, value, updated_at) VALUES ('tailor_pause', ?, '2026-12-20')").run(JSON.stringify({ until: new Date(Date.now() + 3_600_000).toISOString(), known: true })))
  await page.goto(`/job/${job()}`, { waitUntil: "networkidle" })
  await expect(card(page).getByText(/Claude's usage limit was reached. You can draft again after/)).toBeVisible()
  await expect(card(page).getByRole("button", { name: "Draft answers" })).toHaveAttribute("aria-disabled", "true")
})

test("a slow start never reports the run before it, and Escape closes a draft you didn't change", async ({ page }) => {
  ask(job(), "How do you learn?")
  await page.goto(`/job/${job()}`, { waitUntil: "networkidle" })
  const c = card(page)
  await c.getByRole("button", { name: "Draft answers" }).click()
  await expect(toast(page, "Ready to read")).toBeVisible({ timeout: 15_000 })
  const edit = row(page, "How do you learn?").getByRole("button", { name: "Edit" })
  await edit.click()
  // What to change stays in view while you write.
  await expect(row(page, "How do you learn?").getByText("Before you send it:")).toBeVisible()
  await page.keyboard.press("Escape")
  await expect(edit).toBeVisible()
  await page.reload({ waitUntil: "networkidle" })
  await page.route("**/api/drafting", async (route) => {
    if (route.request().method() === "POST") await new Promise((r) => setTimeout(r, 5000))
    await route.continue()
  })
  await c.getByRole("button", { name: "Draft again" }).click()
  await page.waitForTimeout(4000)
  await expect(toast(page, "Ready to read")).toHaveCount(0)
  await expect(c.getByRole("button", { name: "Working…" })).toBeVisible()
  await expect(toast(page, "Ready to read")).toBeVisible({ timeout: 15_000 })
})

test("two tabs: the second follows the run the first one started", async ({ page, context }) => {
  ask(job(), "How do you learn?")
  const other = await context.newPage()
  for (const p of [page, other]) await p.goto(`/job/${job()}`, { waitUntil: "networkidle" })
  await card(page).getByRole("button", { name: "Draft answers" }).click()
  await expect(card(page).getByText("Writing drafts")).toBeVisible()
  await card(other).getByRole("button", { name: "Draft answers" }).click()
  await expect(toast(other, "Ready to read")).toBeVisible({ timeout: 15_000 })
  await expect(row(other, "How do you learn?").getByText(/I haven't used it yet/)).toBeVisible()
  expect(sql((d) => d.prepare("SELECT count(*) AS n FROM answer_runs").get())).toMatchObject({ n: 1 })
})

for (const width of [1280, 390]) {
  test(`Draft answers sits beside Paste questions, and Draft again below the questions, at ${width}px`, async ({ page }) => {
    ask(job(), "How do you learn?", "What do you build?")
    await page.setViewportSize({ width, height: 700 })
    await page.goto(`/job/${job()}`, { waitUntil: "networkidle" })
    const c = card(page)
    const box = async (name: string) => (await c.getByRole("button", { name }).boundingBox())!
    const [paste, draft] = [await box("Paste questions"), await box("Draft answers")]
    expect(Math.abs(paste.y - draft.y)).toBeLessThanOrEqual(1)
    expect(draft.x).toBeGreaterThan(paste.x + paste.width)
    await noSideScroll(page)
    const button = c.getByRole("button", { name: "Draft answers" })
    await scrollTo(page, row(page, "What do you build?").getByRole("button", { name: "Write an answer" }))
    // Everything gets a draft, so the button goes below: what you're looking at stays put.
    await expectHeld(page, { control: row(page, "How do you learn?").getByRole("heading"), anchor: "screen", act: () => button.evaluate((b: HTMLElement) => b.click()), done: () => expect(toast(page, "Ready to read")).toBeVisible({ timeout: 15_000 }) })
    const again = await box("Draft again")
    const last = (await row(page, "What do you build?").boundingBox())!
    expect(again.y).toBeGreaterThanOrEqual(last.y + last.height)
    await noSideScroll(page)
  })

  test(`a Greenhouse form at ${width}px: read it, pick a choice, and what you don't get is a guess`, async ({ page }) => {
    const was = sql((c) => c.prepare("SELECT url FROM jobs WHERE id = ?").get(job())) as { url: string | null }
    sql((c) => {
      c.prepare("UPDATE jobs SET url = 'https://job-boards.greenhouse.io/acme/jobs/12' WHERE id = ?").run(job())
      bump(c)
    })
    try {
      ask(job(), "How do you learn?")
      await page.setViewportSize({ width, height: 700 })
      await page.goto(`/job/${job()}`, { waitUntil: "networkidle" })
      const c = card(page)
      await c.getByRole("button", { name: "Read it now" }).click()
      await expect(toast(page, "Form read")).toBeVisible()
      await expect(c.getByText(/Greenhouse form read/)).toBeVisible()
      const q = row(page, "Which office suits you?")
      await expect(q.getByText("From the form")).toBeVisible()
      await expect(q.getByText("Pick the closest one.")).toBeVisible()
      await expect(q.locator("[aria-pressed=true]")).toHaveCount(0)
      const boston = q.getByRole("button", { name: "Boston" })
      await scrollTo(page, boston)
      await expectHeld(page, { control: boston, anchor: "screen", act: () => boston.press("Enter"), done: () => expect(q.getByText(/Your answer, saved/)).toBeVisible() })
      await expect(boston).toHaveAttribute("aria-pressed", "true")
      await expect(boston).toBeFocused()
      await q.getByRole("button", { name: "Clear" }).click()
      await expect(q.locator("[aria-pressed=true]")).toHaveCount(0)
      const veteran = row(page, "Veteran Status")
      await expect(veteran.getByText("Yours to answer")).toBeVisible()
      await veteran.getByRole("combobox").press("Enter")
      await page.getByRole("option", { name: "Choice 3" }).press("Enter")
      await expect(veteran.getByText(/Your answer, saved/)).toBeVisible()
      await expect(veteran.getByRole("combobox")).toContainText("Choice 3")
      await expect(c.getByText(/Drafts for 1 question,/)).toBeVisible()
      await noSideScroll(page)
    } finally {
      sql((c) => {
        c.prepare("UPDATE jobs SET url = ? WHERE id = ?").run(was.url, job())
        bump(c)
      })
    }
  })
}

test("in line after tailoring: skipping takes it out, and Undo puts it back and drafts it", async ({ page }) => {
  ask(job(), "How do you learn?")
  sql((c) => {
    c.prepare("INSERT INTO status_history (job_id, status, changed_at) VALUES (?, 'saved', '2026-12-28T12:00:00+00:00')").run(job()) // what Undo goes back to
    c.prepare("INSERT INTO answer_runs (job_id, state, queued_at) VALUES (?, 'queued', '2026-12-28T12:00:00+00:00')").run(job())
  })
  await page.goto(`/job/${job()}`, { waitUntil: "networkidle" })
  await expect(card(page).getByText(/In line to be drafted by itself/)).toBeVisible()
  const state = () => sql((c) => c.prepare("SELECT state, error FROM answer_runs ORDER BY id DESC LIMIT 1").get())
  await page.getByRole("button", { name: "Not interested" }).first().click()
  await expect.poll(state).toEqual({ state: "stopped", error: "left" })
  await page.locator("[role=status]").getByRole("button", { name: /Undo/ }).first().click()
  await expect(row(page, "How do you learn?").getByText(/Drafted in run/)).toBeVisible({ timeout: 15_000 })
  expect(state()).toMatchObject({ state: "done" })
})

test("a rule only about interviews: it shows, and drafts are allowed", async ({ page }) => {
  const was = sql((c) => c.prepare("SELECT description FROM jobs WHERE id = ?").get(ruleJob())) as { description: string }
  sql((c) => {
    c.prepare("UPDATE jobs SET description = 'The use of AI tools during interviews is not permitted.' WHERE id = ?").run(ruleJob())
    bump(c)
  })
  ask(ruleJob(), "Why us?")
  await page.goto(`/job/${ruleJob()}`, { waitUntil: "networkidle" })
  const c = card(page)
  await expect(c.getByText(/It covers interviews, not your application/)).toBeVisible()
  await expect(c.getByRole("link", { name: /The posting/ })).toBeVisible()
  await expect(c.getByRole("button", { name: "Draft answers" })).toBeVisible()
  sql((d) => {
    d.prepare("UPDATE jobs SET description = ? WHERE id = ?").run(was.description, ruleJob())
    bump(d)
  })
})

test("Draft answers after tailoring is a switch in Settings, on until you turn it off", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 360 }) // its card is high on the page: far enough down for a jump to show
  await page.goto("/settings", { waitUntil: "networkidle" })
  const control = page.getByRole("switch", { name: "Draft answers after tailoring" })
  await expect(control).toHaveAttribute("aria-checked", "true")
  await scrollTo(page, control)
  await expectHeld(page, { control, anchor: "screen", act: () => control.press("Space"), done: () => expect(toast(page, "Drafting answers off")).toBeVisible() })
  await page.reload({ waitUntil: "networkidle" })
  await expect(control).toHaveAttribute("aria-checked", "false")
  await control.press("Space")
  await expect(toast(page, "Drafting answers on")).toBeVisible()
})
