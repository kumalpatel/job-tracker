# Add a job by its link: the plan

Planned and agreed with Kumal on Dec 28, 2026. Kumal pastes the link to a job someone sent, sees what the tracker read, fixes anything wrong, and adds it. This is for single jobs only: adding companies by hand stays out.

**Checked** means read from the code, the database or the logs, or run, on Dec 28, 2026. **Estimated** means not measured.

## Where it stands

- **Installed in the project on Dec 29, 2026**, with the database at v16. All 7 steps are done.
- **Build copy:** `~/job-tracker-add-job/` (outside the project). It also holds what `undo` needs, in `saved/`.
- **Progress:** see the table under Steps, and Progress notes at the end.

## Decisions (Kumal, Dec 28, 2026)

1. **The button** is in To apply's header only ("Add a job", outline), where New matches has its Role filter. Not in the top bar.
2. **Jobs kept for later** go in a small "Added by you" block at the top of New matches, shown only while there is one.
3. **Pasted text** is read by simple rules on the Mac; Kumal fills in what they can't. Nothing goes to Claude.
4. **Closed** means "not found" on 3 different days (or an end date on the page that has passed).
5. **The "Posting closed" chip** is for added jobs only, for now.
6. **The company** isn't added to the daily list, and nothing asks. Its board stays with the job, for phase 4 of the master list (its waiting list).
7. **Order:** this database change (v16) goes before the master list's, which becomes v17.
8. **No mockup round:** built straight into the approved design, with a designer review.
9. **A job marked "Posting closed" stays closed** unless a daily run sees it again (Dec 29, 2026).

## Rules

- On a job system the tracker reads (Greenhouse, Lever, Ashby, Workable, Workday), it uses the same public data. Elsewhere it reads the page's public job data (the `JobPosting` block), if there is any.
- It follows robots.txt, stops at a block, never logs in and never gets around bot detection. LinkedIn and Indeed links are never opened.
- An added job is scored and flagged like any other, but always stays visible, and says why it would have been hidden.
- It goes to To apply, so tailoring and draft answers start as usual, unless Kumal picks "Keep for later".
- No duplicates. Nothing is ever deleted.
- The daily run keeps its own rule: it only asks the job boards' own addresses. This feature has its own separate reader.
- Actions, toasts and background refreshes never move the scroll position.

## How it works

1. On To apply, press **Add a job** and paste the link.
2. Before opening anything, the tracker checks whether the job is already there: by the job system's own number, by the same link, by the `gh_jid` number in a company-site link (19,122 stored Greenhouse links have one, checked), and by the number in an Indeed link (all 2,815 stored Indeed jobs have it, checked).
3. If it's new, it reads it and shows the title, company, location, pay, flags, and whether the filters would hide it. **Edit** fixes anything. Company, title and location are then compared with the stored jobs.
4. **Add to To apply** saves it, and tailoring starts as usual. **Keep for later** only saves it.
5. The score follows about 10 seconds later, mostly from loading the scoring model (8.4 s, checked). The one-job method matched the stored scores within 1 point on 40 of 40 jobs (checked).

| Case | What Kumal sees |
|---|---|
| Already there | Its job page opens: "You already have this · in Skipped since Dec 3" |
| Stored, but hidden by the filters (41,160 jobs, checked) | The normal preview. Adding uses the stored record, so there's no second copy |
| A repost of one applied to or saved | The earlier job opens. A repost of a skipped one can still be added, with its label |
| LinkedIn or Indeed | "The tracker doesn't open LinkedIn. Paste the job's text instead." |
| Blocked, or robots.txt says no | "This site doesn't allow reading. Paste the job's text instead." No retry |
| No job data on the page, or a sign-in page | "Couldn't find the job's details on this page. Paste the text instead." |
| The posting is gone | "This posting isn't there any more." The text can still be pasted |
| No answer | "The site didn't answer. Try again, or paste the text." |
| Text under 200 characters (tailoring's minimum, checked) | "That's too short to tailor from. Paste the whole posting." |
| Database busy | "Couldn't save." The dialog keeps everything typed |

- **Pasted text:** the title, company, location and pay are filled in only when they're clear. The link is kept for Open posting.
- **Always visible:** a kept job ignores filters, the score cutoff and aging. 4,193 of the 4,918 open matches score under 60 (checked).
- **Undo** of an add moves the job to Added by you. Skip takes it out.
- **When the 7:00 run finds it later:** the same posting updates the record; a copy from another source is hidden behind it. Status, answers, resume and corrections stay.

## Knowing when it's really closed

Added jobs never count as missed in the daily lists. Instead, after the 7:00 run:

- If the run saw the job, it's open.
- If not, its own posting is asked once, for jobs in To apply or kept for later.
- It's closed only after "not found" on 3 different days, or when its page gives an end date that has passed.
- Blocks, timeouts, errors and pages without job data never count.
- LinkedIn, Indeed and link-less jobs can't be checked. The job page says so, and Kumal closes them.

A closed posting shows a "Posting closed" chip. The job keeps its place and status, but isn't tailored by itself.

## Design

One outline button in To apply's header, one dialog, one small block.

```
DESKTOP
To apply                                             [ + Add a job ]
6 jobs you saved and haven't sent yet, newest first.

      ┌ Add a job ─────────────────────────────── × ┐
      │ [ Paste the job's link                    ] │
      │ Paste the text instead          [ Look up ] │
      └─────────────────────────────────────────────┘
      ┌ Add a job ─────────────────────────────── × ┐
      │ Senior Data Analyst                    Edit │
      │ Acme · Tempe, AZ · $85k–$105k               │
      │ ⚠ Asks for 5+ years                         │
      │ Your filters would hide this: senior title. │
      │ It stays visible because you're adding it.  │
      │        Keep for later   [ Add to To apply ] │
      └─────────────────────────────────────────────┘

390px: the button sits under the heading; the dialog's buttons are full width, one above the other.
```

Values show as text; boxes appear only after Edit, or for something missing. Closing the dialog returns focus to the button. The new card arrives through the in-place reload.

## What is sent to Claude

**Adding sends nothing.** Reading, flags, scoring and duplicate checks run on the Mac. Afterwards tailoring and draft answers send the posting's text, as for any saved job, so only the posting should be pasted, not a friend's message around it.

## The database (v16)

One small new table, `added_jobs`: which job, when, the link, how it was read, the corrected fields, and the last check. No existing table changes.

- Rehearsed on a copy first.
- On the real one: about 15 to 50 minutes past an hour (email checks run at about 9 past and take a second, checked), never between 6 and 9 AM, and only with Kumal's go. Done Dec 29, 2026, 1:32 PM.
- `update_db` refuses if anything is running, makes a backup (about 400 MB; 124 GB is free, checked), compares every row, and cancels itself on any difference.
- The code and the update go in together, because every program refuses an older database.

## Steps, one commit each

| # | Step | Tested with | State |
|---|---|---|---|
| 1 | Look up a link in Terminal; saves nothing | Saved copies of each job system; fake sites that block, redirect to LinkedIn or have no data; a few real links | Installed Dec 29, 2026 |
| 2 | The new table | A rehearsal on a copy; a forced failure partway | Installed Dec 29, 2026 |
| 3 | Save and score one job, with all protections in the daily run | On a copy: add before, during and after a run; corrections survive | Installed Dec 29, 2026 |
| 4 | Always visible: the Added by you block, and the reason it would be hidden | A senior job, a low score, a 15-day-old job, a non-tech title | Installed Dec 29, 2026 |
| 5 | The Add a job dialog, for links | Every row of the table above; scroll and focus tests; 390px; light and dark | Installed Dec 29, 2026 |
| 6 | Paste the text | LinkedIn and Indeed text, short text, missing fields | Installed Dec 29, 2026 |
| 7 | The closing check and chip | Fake answers over several days: gone, blocked, down, back again | Installed Dec 29, 2026 |

Until step 7, added jobs simply never close. Then: designer, tester and code-reviewer together, fixes, every test suite, doc updates.

## What could go wrong

| Problem | How it's caught |
|---|---|
| Adding during a run crashes its sorting: `_Sorting.work_out` in `db.py` raises KeyError for a job it hasn't read (checked) | Fixed in step 3, with a test that adds mid-sort |
| The next run overwrites corrections: `_upsert_jobs` (checked) | Corrected fields are locked; tested with a second read |
| A followed company's list closes the job after 3 runs (checked). Workday lists cover only Arizona and remote | Added jobs are left out of that count |
| Scoring blanks the score of a New job that isn't in its pool | Added jobs are in the pool, ranked without moving anyone else's score |
| A kept job is hidden behind another copy | The added copy always wins; tested in both orders |
| A wrong company name lets a duplicate through | The link and number are checked first; the preview shows the company |
| Two different openings look the same | The preview says it looks like one you have: open it, or add this one anyway (changed after the code review) |
| A title that fits no role type can't be ranked in one | Ranked against all daily jobs |
| A page's text holds instructions | Treated as data only |

**To confirm in step 1:** Lever's single-job address, and what Workday answers for a closed job.

## Progress notes

- Dec 28, 2026: plan saved.
- Live answers (checked): Lever's single-job address works, and a closed job answers 404. **A closed Workday job answers 403, the same as a block**, so its address is never used to decide "closed": the job number is looked up in the site's own public search instead (an unknown number gives an empty list).
- In the copy, `project/` is the build, `original/` the code as it was, `notes/` the logs and live answers, `scripts/check.sh` runs all checks but the browser ones.
- Python side of steps 1, 2, 3 and 7 written (`job_tracker/posting.py`, `add_job.py`, `added.py`, plus changes in `db.py`, `dedupe.py`, `score.py`, `run_feed.py`). Database update rehearsed on a copy of the real one: 13 s, 117,229 rows compared, nothing lost; a forced failure partway left it at v15, unchanged.
- Dec 28, 2026, evening: **all 7 steps are built and tested in the copy, and reviewed. Nothing is installed.** Waiting for Kumal's go.
  - Tests on the finished copy: 3,230 Python, 685 web and 72 browser tests pass, with types and lint clean.
  - The most important case was run start to finish on a copy of the real database: a link and pasted text, each added, scored, in To apply, and unchanged by a simulated daily run. Tailoring was a stand-in.
  - Live look-ups, two open and one closed posting per job system: all five read correctly. Workday's closed one was checked with an unknown number, through its search.
  - Changed after the reviews: a look-alike is a choice instead of opening by itself; an added job counts as open for 30 days when looking for copies; a hidden copy the run saw keeps an added job open; leaving the page while adding still finishes it.
  - Doc updates (SPEC, DESIGN, README, STATUS, MASTER_LIST_PLAN) are ready in the copy.
  - Screenshots: `~/job-tracker-add-job/screenshots/`.
  - To install: `~/job-tracker-add-job/scripts/install.sh check`, then `install`; `undo` puts it back. Rehearsed on a copy: 14 s to install, under 1 s to undo. The list of files is `notes/install-list.txt`.
- Dec 29, 2026: **installed**, with Kumal's go. A separate backup first, then 40 files and the database update: v15 to v16 in 22 s, 33 tables and 120,975 rows compared, nothing lost. Saved and skipped jobs and About you facts are unchanged. One real Greenhouse link was looked up in the installed app and nothing was saved.
  - To undo: `~/job-tracker-add-job/scripts/install.sh undo`. It puts the old files back and sets the database version to 15; what was done since stays.
