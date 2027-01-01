# Companies I've applied to and people I've contacted: the plan

Planned and agreed with Kumal on Dec 29, 2026. An overview on the Applications page: every company applied to, everyone contacted, and "have I applied here before?" / "do I know someone here?" on any job.

**Checked** means read from the code or the database on Dec 29, 2026. **Estimated** means not measured. **Proposed** is a design choice.

## Where it stands

- **Steps 1 to 5 are installed** (Dec 29, 2026); step 6 waits.
- **Build copy:** `~/job-tracker-companies-people/` (outside the project, survives a restart). `project/` is the build, `original/` the files as they were, `screenshots/` the screens.
- **Progress:** see Progress notes at the end.

## Decisions (Kumal, Dec 29, 2026)

1. **Layout A:** three views on Applications: Timeline, Companies, People. No new item in the main navigation.
2. **Timeline opens first,** as now. It and Home's links to it work exactly as before.
3. **Closed applications count** as "applied here", with the reason. Skipped and To apply jobs don't.
4. **Unsure names:** show a hint, never merge.
5. **The same person on two jobs** is one row only when the LinkedIn link is the same; otherwise two.
6. **Reply dates and people without a job wait** for step 6 and its database change.
7. **No mockup round.** Kumal sees real screens, with made-up data, before anything is installed.
8. **People aren't in ⌘K search** for now.
9. **All of steps 1 to 5 are built now, in order.**
10. **Wording:** "You know Priya Shah" only when Priya replied (or referred Kumal). Someone who hasn't: "You wrote to Marcus Lee, Dec 15". On the job page and in Companies.
11. **Database order:** the master list's changes ship together as v17, then this plan's is v18.

## Rules

- Only web files and docs in steps 1 to 5. No Python change, no change to the database's structure, nothing that touches the 7:00 run or the hourly email check.
- Made-up data only, never the real database. No run is started; no program someone else started is stopped.
- Names, messages and emails are never logged or sent anywhere. Nothing opens LinkedIn except a link Kumal clicks. Nothing is sent for him.
- Never guess a reply or a date. Something not stored is said plainly.
- Clean page: no blank-looking cards, no redundant buttons, the same look as the other pages.
- Actions, toasts and background refreshes never move the scroll position.
- Works at 390px, in light and dark, and with a keyboard.
- Claude runs no Git commands. Port 3000 (Kumal's dashboard, which runs straight from the project folder) keeps working; tests use another port.
- This file is the only one changed in the project until Kumal has seen the screens.

## What existed before

| Wanted | Already there | New |
|---|---|---|
| Applied jobs, date, stage | Applications: one bar per job, by stage | The same jobs by company |
| Last thing that happened | Stage changes (`status_history`), matched hiring emails (`email_messages`), nudges (`contacts.nudged_at`), check-ins and thank-yous (`followups`), interviews (`interviews`), each on its own | One line with the newest |
| People | Reach out on each job page (`contacts`) | One list across all jobs |
| Follow-up due | 4 days after asking (`nudgeDue`), Home's Follow-ups due | The same rule in the list |
| Applied here before? | Only for a repost of the same job | Any job at that company |
| Know someone here? | Nothing | A line on the job page |
| Add someone already written to | Add a person, always "To message", then dated today | Choose the day |

Everything in this table was checked on Dec 29, 2026.

### Not stored

| Missing | What shows | Smallest way to store it |
|---|---|---|
| The day someone replied | "Replied", no date | One column (step 6) |
| Replies themselves (the email check only looks for hiring mail; LinkedIn is never read) | Only what Kumal marks | Nothing; he marks it |
| A person at a company with no job in the tracker | Can't be added; use Add a job first | The company name on the person (step 6) |
| Who a check-in or thank-you went to | It shows on the job, not the person | Left out |
| An application date before the day it was marked | The day marked, or the confirmation email's date | Left out |
| Applied date of a job that went straight to Interviewing | "Applied date not recorded" | Left out |

## Layout

```
Applications                      [ Timeline | Companies | People ]
3 sent, to 2 companies.

COMPANIES
| Arroyo Health                                 You know Priya Shah
|   Data Analyst   Interviewing  Applied Dec 3   Interview email, Dec 18
|   BI Developer   Closed        Applied Nov 20  Rejected, Dec 1
| Mesa Robotics                     You wrote to Marcus Lee, Dec 15
|   QA Engineer    Applied       Applied Dec 15  You nudged Marcus, Dec 19

PEOPLE                                               [ Add a person ]
| Marcus Lee   Asked     QA Lead · Mesa Robotics                    ...
|              for QA Engineer · wrote Dec 15 · nudge due today
| Priya Shah   Replied   Recruiter · Arroyo Health                  ...
|              for Data Analyst · wrote Dec 4
```

- **Companies:** newest activity first, 10 at a time, then "Show 10 more". A company with many jobs shows 3, then "N more". A row opens the job.
- **People:** something due first, then the most recently written to. The only button on a row is the ⋯ menu that Reach out already has.
- **Find box:** only past 10 rows (proposed). No result says "Nothing in the tracker", never "No".
- **Empty:** one short message per view.
- **Job page:** one line under the title, only when there's something to say: "You applied here: Data Analyst, Dec 3 · Interviewing. You know Priya Shah."

Not picked: one combined list where each company opens in place. It hides due follow-ups inside closed rows and gets long once opened.

## Matching company names

- **Same company:** the tracker's own rule (`company_key` in `job_tracker/dedupe.py`, `companyKey` in `web/lib/drafting-shared.ts`): capitals, punctuation and endings like Inc, LLC, Corp and Group don't count. 1,692 stored names give 1,687 companies, all 5 merges are right, and both versions agree on every name (checked).
- **Unsure:** nearly the same spelling, or one name starts with the other. Never merged: "Similar name: you applied to Verolina on Dec 3. It may be another company." Among the 853 companies visible now there are 6 such pairs, and at least one is two different companies (checked; the names here are made up).
- **Never matched:** a company the posting doesn't name.
- **Not caught:** one company under two unrelated names (RTX and Raytheon).

## Which dates

- **Applied:** the first Applied since the job was last in New, To apply or Skipped.
- **"You wrote to …, Dec 15":** the day first written, not the nudge.
- **Last wrote:** the later of asked and nudged.
- **Follow-up due:** the same rule as Home, and only for jobs in To apply, Applied, Interviewing or Offer.

## Steps, one commit each

| # | Step | Tested with | State |
|---|---|---|---|
| 1 | The job page line | Two spellings, another company, no history, a closed application | Installed Dec 29, 2026 |
| 2 | Companies view and the view switch | Empty, 3 and 60 applications; every kind of last thing; two on one day | Installed Dec 29, 2026 |
| 3 | People view | Due today, overdue, replied, no reply, a closed job, a hidden job | Installed Dec 29, 2026 |
| 4 | Add a person from People: name, job, the day written; role and link optional | Past day, future day refused, already replied, Undo, a double click | Installed Dec 29, 2026 |
| 5 | "Similar name" hints | The 6 real pairs, and names that must not match | Installed Dec 29, 2026 |
| 6 | Reply dates, and people without a job (database v18) | A rehearsal on a made-up database; a forced failure leaves it unchanged | **Waits** |

Steps 1 to 5 also get: 390px, light and dark, keyboard only, the scroll test. Then designer, tester, code-reviewer and security-reviewer, fixes, web and browser tests, types and lint. Then stop before installing.

## Step 6, later

`contacts` gets a reply date and a company name, and its job may be empty. SQLite can't loosen a column in place, so the table is rebuilt the way v14 did it, through `update_db` (backup, full comparison). It comes after the master list's v17, as v18. Only one database change is in progress at a time.

## What could go wrong

| Problem | How it's caught |
|---|---|
| Two companies merged wrongly | A job shows its own company name when it differs; tests use the real pairs |
| "Not applied" when it was outside the tracker | The find box says "Nothing in the tracker" |
| A wrong applied date after moving a job back and forth | The rule above, tested both ways |
| Home and People disagree on what's due | One shared rule, with a test that compares them |
| Someone written to weeks ago is overdue at once | The form says so before saving, and offers Replied or No reply |
| Names leak out | Nothing is logged or sent; the security review checks both |
| The page jumps after a save | The scroll test covers every new action |
| Slow with many jobs | Timed with 60 applications among about 5,000 made-up jobs |

## Documents that change with it

SPEC.md and DESIGN.md say networking lives on the job page and Home only; both change. STATUS.md at the end.

## Progress notes

- Dec 29, 2026: plan saved.
- Dec 29, 2026: steps 1 to 5 built in the copy, with unit and browser tests and the SPEC, DESIGN and STATUS changes. Reviews next. Nothing installed.
- Dec 29, 2026: designer, tester, code-reviewer and security-reviewer done, their findings fixed, all checks run again. Screens in `screenshots/`. Install, check and undo: `scripts/install.sh` in the build copy (rehearsed).
- Dec 29, 2026: Kumal approved the screens; steps 1 to 5 installed.
- Dec 29, 2026: the older gap from the security review closed and installed: every page, data route and action refuses other host names and other websites (SPEC.md, Who may use the dashboard). Known limit: Next's own developer tools in `npm run dev`. Undo with `scripts/install2.sh undo`, then `scripts/install.sh undo`.
