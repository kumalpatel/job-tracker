# Automatic master list of companies: the plan

Agreed with Kumal on Dec 26, 2026. The daily run finds companies itself (big ones, startups and new ones), keeps the list growing, reads their jobs through the normal filters, and says which companies it can't read. SPEC.md holds the rules for what's already built; this file holds the plan and the company lists.

**Checked** means read from the database, the logs or the live site on the date given. **Estimated** means worked out from checked numbers.

## Phases

| Phase | What | Companies after it | Status |
|---|---|---|---|
| 1 | robots.txt reader, and the big companies the app can already read | 373 | **Done** (Dec 26, 2026) |
| 2 | Faster runs, daily or less frequent checks, and the rest of the Workday sites | about 442 | Started (Dec 27, 2026) |
| 3 | The Companies page, and ways in for companies the app can't read | the same | Not started |
| 4 | Growing by itself | about 1,500 after 4–6 weeks (estimated) | Not started |
| 5 | Oracle Recruiting reader | +10 (estimated) | Not started |
| 6 | Sitemap reader | +20 (estimated) | Not started |

The 7:00 run adds the phase 1 companies to the database the first time it runs after they're in `data/companies.yaml`. Companies found through Indeed keep coming in on top of these counts.

## To do on Dec 30, 2026: install the faster runs

Phase 2's steps 5 to 7 and Workday care parts 3 and 4 are built and tested, but not installed. Everything is in **`~/job-tracker-faster-runs`**: `project/` is the new code, `original/` the code it was copied from (Dec 29, 2026), `scripts/` the install and the tests, `notes/install-list.txt` the files it changes. Keep the folder until the install has proved itself: the undo needs it.

**Decisions (Kumal, Dec 29, 2026)**

- Install after the 7:00 run of Dec 30 is checked, **even if Workday blocked again**. The new parts are what makes the app stop sooner after blocks.
- **Leave out the 69 extra Workday companies** (step 9) until the blocks stop.

**Steps**

1. Wait until the 7:00 run is over, then check it in `data/logs/daily.log` against "Expected, and what to compare with" below: time, Workday requests, blocks. Write the result in this file only. **Don't change STATUS.md or any other project file before the install:** the check stops when one of the 38 files it replaces isn't as it was.
2. `~/job-tracker-faster-runs/scripts/install.sh check` changes nothing. It has to end with "ok: 38 files to change are as they were, 9 new ones aren't there yet, the database is v16, nothing is going". If it says something is going (an email check, tailoring), wait and run it again. If it names a file, stop and tell Kumal.
3. `~/job-tracker-faster-runs/scripts/install.sh install` does it all: it stops the dashboard, copies the files, updates the database to v17 (with its own backup first), builds the dashboard and starts it again. It takes a minute or two, and the dashboard is off meanwhile. It refuses from 6:40 to 7:01 AM. If a step fails, it puts everything back by itself and says so.
4. It ends with "installed: files, database v17 and dashboard". Then `./dashboard status` should say it's running and up to date. Reload open dashboard tabs. Don't start a run: the next 7:00 run is the first on the new code.
5. Update STATUS.md (it arrives with the install, so only add how the Dec 30 run went and that this is installed) and the status columns in this file. Then Kumal commits.

**Undo:** `~/job-tracker-faster-runs/scripts/install.sh undo` puts back the old files, the database at v16 and the dashboard. What was saved in between stays. If a file was changed since the install (STATUS.md in step 5, for example), it stops and names it. `FORCE=1` in front goes ahead and keeps those changes in an `undone-…` folder. Undo before going back to old code any other way: the old code can't use a v17 database.

**Added on Dec 29, 2026, after the rest was built**

- **"Couldn't save" always shows.** A save that waited 5 seconds for a run failed just as the run's own toast arrived, and that toast replaced it. News now waits behind a failure.
- **Jobs Kumal added himself** aren't asked for at Workday while their company is paused, or while Workday rests or is over for the day. That never closes them, and they're checked again when the company is. A block on one of them counts in later runs that day too.

**Seen while testing, older, not fixed (for Kumal to decide)**

- When a save fails, keyboard focus can fall to the top of the page on Home and New matches (the page itself doesn't move).
- At phone width, marking the last To apply job as applied can move the page, because the page gets shorter.
- Add a job crashes if `resume.md` is missing (`job_tracker/add_job.py`, `SkillMatch((), (), 0.0)` has its values in the wrong order).
- The web test "is running while a run_feed process has that pid" sometimes fails on a busy Mac: its stand-in process loses its name.

## Decisions (Kumal, Dec 26, 2026)

1. **Workday companies can be added automatically** (from phase 4), after a robots.txt check, at most 5 a day. Until then they're only added by hand.
2. **Amazon: on hold.** Its robots.txt allows reading and its public search answers, but the careers site's own terms haven't been found or read.
3. **Google: decide after phase 6.** Only the first results page (20 jobs) of a few narrow searches could ever be read, and it needs its own reader.
4. **Y Combinator's company list: skipped**, because of its terms.
5. **Run time goal: 15 minutes** (it was about 10). Anything left over is checked the next day (from phase 2).
6. **The Companies page opens from Settings**, built straight into the approved design with no mockup round.
7. **Turning a company off is a terminal command**, so the page stays read-only. A company that's off stays off, on every job system.

Rules that hold in every phase: follow robots.txt and each site's terms, stop at a block, never get around bot detection, no logins, nothing logs into or reads LinkedIn. The address allow-list grows only by exact hosts that were checked. No job alert sign-ups.

## Phase 1: big companies the app can already read (done)

- robots.txt is read the standard way: the most specific rule wins, allow wins a tie, `*` and `$` work. It moved here from phase 2, before any company was added. Checked against all 291 companies: no answer changed.
- 82 companies added to `data/companies.yaml` (listed below). No database change.
- The daily run gets longer until phase 2: about 25 minutes (estimated from the timed reads on the copy; it was 14 min 56 s on Dec 26, 2026).
- Every one of the 82 was read once on a copy of the database, and all were read to the end, so none needed the `category` option (NVIDIA 593 nearby or remote jobs, Accenture 608). If a site is ever read only in part, that run closes none of its jobs.

## Phase 2: faster runs

Planned and agreed on Dec 27, 2026. Nine steps. Steps 1 to 4 came first. Step 8 was moved up on Dec 29, 2026; the rest of 5 to 9 waits for Kumal's go.

### Why

- **Workday decides the run time.** Its single line would take 22 to 49 minutes if all 93 sites were read daily (estimated). Even the likely ones may not all fit every day.
- **Workday pushes back.** On Dec 25, 2026, 4 of 9 sites showed a security check and a fifth redirected (checked). The one-second gap is per site address, so there's no gap between one Workday company and the next.
- **Sorting locked the database**, so the dashboard's saves failed meanwhile (it waited 1 second then, 5 since Dec 28, 2026). It took about 80 seconds in the 7:00 run of Dec 26 (from the log). Fixed in step 2.
- **A database change went live as soon as its code was saved**, because any program that opened the database upgraded it, the hourly email check included. Fixed in step 4.

### Decisions (Kumal, Dec 27, 2026)

1. **Companies that aren't likely** are checked every 3 days on Greenhouse, Lever, Ashby and Workable, and weekly on Workday.
2. **Workday gets three protections:** one second between any two Workday requests, across companies; Workday stops for the day after 3 companies block us; a posting already stored isn't opened again unless its title changed (since Dec 29, 2026 each one is opened again every 14 days, so a later edit is noticed; see step 8).
3. **Refresh** reads the likely companies, anything due or left over, and Indeed.
4. **Indeed jobs keep their full descriptions**, whatever the title. Its search covers only the last 7 days, so a lost one may never come back.
5. **The run stays at 15 minutes.** If the likely Workday companies don't all fit in a day, they take turns, so some are read every 2 to 4 days (estimated).

### Side by side

- One line each for Greenhouse, Lever, Ashby, Workable, Workday and Indeed. Boards found through Indeed join their own system's line. Each system still gets one request at a time, spaced as now.
- The lines only read. They hand results to the main program, the only part of the run that writes, one company at a time.
- Email, tailoring and the dashboard still write as they do now. SQLite lets one writer in at a time, so the run's writes are short and it waits up to 2 minutes for its turn.

### What makes a company likely (checked daily)

Any one of these:

- It has an open job that passes the filters: nearby, remote or Worth moving for.
- It had one first seen in the last 60 days.
- Kumal saved, applied to or went further with one of its jobs.

It's worked out again on every run, so it follows the filters. On Dec 26, 2026 it gave 192 likely and 99 others (checked, before the phase 1 companies). Of the 192, only 2 became likely after their first read, over about a week.

### The rest

- Each company gets a fixed day, which spreads them evenly. (Checked for a 7-day spread only: 21 to 27 Greenhouse boards a day if it applied to all of them. The 3-day spread isn't measured yet.)
- **Longest wait for a company with no match yet:** 3 days on Greenhouse, Lever, Ashby and Workable, or 4 if it's left over once; 7 days on Workday, or 8 if it's left over once. Days the Mac is off, or the site doesn't answer, add to that.
- A failed read is tried again the next day.

### The time limit

- Reading stops at 12 minutes, which leaves about 3 for sorting and scoring. The run finishes cleanly.
- A Workday company cut off midway keeps what was read and goes first the next day. Leftovers go in order of longest wait.
- The log and Settings name what was left.

### Closing jobs

- Only a complete read of a company counts towards closing its jobs. Not due, skipped, cut off or failed never counts.
- The rule stays at 3 missed reads, so a weekly company's dead jobs take up to 3 weeks to close. None of those are in Kumal's lists.

### Title only

- New jobs whose title fits none of the role families are stored without their description. They were 76% of the new text in runs 9 to 16 (checked).
- Nothing already stored is deleted or blanked.
- **The filters in Settings never affect these jobs.** Only a change to the role rules in the code does. After one, companies with matching jobs that lack a description are read on the next run, which fills them in. Jobs that have closed don't get theirs back.

### Steps, one commit each

Each is built and tested in a separate copy and moved in between email checks, with no run going. The 7:00 run keeps working after every step.

| # | Step | Run time after it | Status |
|---|---|---|---|
| 1 | Fix the tailor test: keep the stand-in's name stable, and replace fixed sleeps with a signal | same | **Done** (Dec 27, 2026) |
| 2 | Work out sorting first, then save it in one short write | same or a little shorter (sorting took 23 s instead of 92 s on a copy) | **Done** (Dec 27, 2026) |
| 3 | Title-only storage | slightly less (estimated) | **Done** (Dec 27, 2026) |
| 4 | Safe database updates: only a deliberate command can upgrade | same | **Done** (Dec 27, 2026) |
| 5 | The database change | same | **Built** (Dec 29, 2026), waiting to be installed |
| 6 | Read side by side | about 12 min (estimated) | **Built** (Dec 29, 2026), waiting to be installed |
| 7 | Daily or less often, the 12-minute stop, leftovers, Settings text | about 10 to 12 min (estimated) | **Built** (Dec 29, 2026), waiting to be installed |
| 8 | Workday care (decision 2), in four parts, see below | about 23 to 25 min on its own, before steps 5 to 7 (estimated) | Parts 1 and 2 **done**, 3 and 4 **built** (Dec 29, 2026), waiting to be installed after the run of Dec 30 |
| 9 | Recheck robots.txt for the 69, add those that pass, list the rest with reasons | 13 to 15 min, held by the limit (estimated) | Waiting |

**Progress, Dec 29, 2026:** steps 5 to 7 and Workday care parts 3 and 4 are built and tested in a copy, not installed (see "To do on Dec 30, 2026" at the top). What differs from this plan:

- **Four columns, not three:** the fourth is Workday care's (`companies.ask_after`).
- **No fixed day for the less frequent companies.** Each day takes the ones that have waited longest, a third (or a seventh) of them. That's just as even, and it stays even after days the Mac was off.
- **Ten seconds from one Workday company to the next.** They used to be spread among the other systems' companies, and now have a line of their own.
- **A company read weekly** gets a week's worth of its postings opened again, not three days', or a posting's turn would come every 5 weeks instead of every 14 days.
- **Limits against slow sites:** 4 minutes for one company, 2 minutes for one answer. All the numbers are in `job_tracker/limits.py`.

First reads of the 69 are spread at 12 a day, over about 6 days. Before phase 1's companies joined, a run took 15 min 23 s (checked, Dec 26, 2026). The first one with them took 25 min 16 s: 373 companies, 3 blocked, all Workday (checked, Dec 27, 2026).

### Workday care (step 8)

Planned and agreed on Dec 29, 2026, after 8 of 24 Workday companies blocked that morning's run (HTTP 429): Intel, USAA, Boeing, Northrop Grumman and PayPal completely, Republic Services, Vanguard and Microchip partway. Goal: far fewer requests, so Workday keeps letting us read, and a faster run.

**What a run asked before (Dec 29, 2026)**

| Requests in one full run | Number | |
|---|---|---|
| robots.txt | 24 | estimated |
| First search, for the site's filters | 24 | estimated |
| List pages | about 191 | estimated |
| Postings opened | 343, of which 338 already had a stored description | estimated; the 338 is from the database |
| **Total** | **about 582** | estimated |

- **Most:** Accenture 98, RTX 96, NVIDIA 58, Leidos 56, General Dynamics IT 52, CrowdStrike 36, Intel 29; the other 17 got 4 to 15 each (estimated).
- **Time:** Workday took 11 min 50 s on Dec 28 and 10 min 20 s on Dec 29 (checked).
- **Before the blocks:** they came on Dec 25, 27 and 29 and not on Dec 24, 26 and 28 (checked; too few days to say why). Intel, the first Workday company that morning, was blocked within about 2 seconds, so that morning's own total wasn't the cause. Intel, USAA, Boeing and Northrop were asked within 3 seconds, because the one-second gap was per site.
- **Shared servers:** of 17 names looked up, all 7 `wd1` companies share one address and all 6 `wd5` ones another (checked, Dec 29, 2026). All 8 blocks were in those two groups, so a shared total is possible. But Wells Fargo and Avnet were read right after a block on their address (checked), so it isn't the whole story.

**Decisions (Kumal, Dec 29, 2026)**

1. A stored posting is opened again every 14 days.
2. At least 1 second between any two Workday requests, and the companies are spread out. Two seconds only if the blocks go on.
3. Workday stops for the day after 3 blocked companies, and the ones left over go first the next day.
4. A paused company is tried again by itself every 7 days, and one more block pauses it again. The pause after 3 blocked runs in a row stays, counting at most one block a day.
5. Only parts 1 and 2 are live before the 7:00 run of Dec 30.

**The parts**

| Part | What | Database change | Status |
|---|---|---|---|
| 1 | A posting with a stored description and the same title isn't opened again. About 1 in 14 is, each day | No | **Done** (Dec 29, 2026) |
| 2 | The Workday companies are spread among the others, their servers taking turns, with 1 second between any two Workday requests. The log counts the requests and times each block | No | **Done** (Dec 29, 2026) |
| 3 | After a block its server group rests 10 minutes, or as long as Retry-After says if that's longer. A second block ends that group for the day, and 3 blocked companies end Workday for the day. Companies not asked are recorded as "not asked today": nothing closes and it's no block. They go first the next day | No | **Built** (Dec 29, 2026), to install after the run of Dec 30 |
| 4 | A paused company is tried again after 7 days, and a Retry-After that lasts past the next run is remembered | Yes: one column (v17) | **Built** (Dec 29, 2026), to install after the run of Dec 30 |

**How part 1 works**

- **Whose turn:** each posting has one day in 14, worked out from its id, so the turns are spread and never move. On the postings stored now that's 17 to 33 a day (checked).
- **A missed turn** (a block, no run, or a read that wasn't complete) comes on the next complete reads, the longest waiting first, at most 3 days' worth in one read, so there's never one big batch. Nothing new is stored for it: the run history already says on which days a company was read. After an incomplete read a turn comes back once, so one page that stays broken can't hold up the others. A posting whose own page says "not found" on its turn waits for its next one.
- **Always opened:** new postings, a changed title, one with no stored description, one that had closed and is back, and the jobs Kumal added.
- **Listed twice** (once per office): if only one of its pages can be read, a stored posting gets that page's text and keeps its places. A new one is stored with the office that could be read, and gets the other on its turn (up to 14 days).
- **Room for turns:** a company's limit stays 100 postings a run; up to 20 of them are kept for turns.
- **Not opened** still counts as seen, and nothing stored about it changes.

**Expected, and what to compare with after the run of Dec 30, 2026**

| | Before | After parts 1 and 2 |
|---|---|---|
| Workday requests | about 582 (estimated) | about 270 (estimated; 268 in a rehearsal with pretend sites on a copy of the database) |
| Workday time | 10 to 12 min (checked) | 5 to 6 min (estimated) |
| Whole run | about 28 to 30 min (checked) | about 23 to 25 min (estimated) |

The log (`data/logs/daily.log`) has a line per Workday company with its requests, one with the total, and one per block with its time and Retry-After.

**What stays:** the same identity, no proxies, no pretending to be a browser, no retry after a block, and robots.txt is read in every run. A blocked or partial read never closes a job.

**What could go wrong:** the blocks go on, since their cause isn't proven; an edit that keeps the title goes unnoticed for up to two weeks, or longer after blocks; on a day like Dec 29, part 3 could leave up to 21 of the 24 companies unread.

### The database change (step 5)

Three empty columns. No table is rebuilt and nothing is removed.

- **Companies:** when it was last read successfully (filled in from the run history), and when it was left over.
- **Runs:** how many companies were left for tomorrow.

How it's applied:

1. Rehearse on a copy.
2. On the real one, refuse to start if a run, email check, tailoring or drafting is going. Then hold their locks and the database's write lock.
3. Make the backup with SQLite's own backup.
4. Add the columns, then compare every row of every table with before.
5. Save only if everything matches. Otherwise it cancels itself.

An email check sees either the old version or the finished one, never half. For a few seconds the dashboard may say the database is busy.

**Undo:** one command removes the three columns, with the same comparison. Run it before going back to the old code, which refuses a newer database. The backup is the last resort, since restoring it loses anything saved afterwards.

### Risks and their tests

| Risk | Test |
|---|---|
| Two requests at once to one system | A fake server records overlaps and gaps per system |
| Writers clash | Save, skip and check email repeatedly during a run on a copy; no failures, no lock over 1 second |
| Jobs closed wrongly | One case each for not due, skipped, cut off, failed and partly read |
| A company never gets its turn | Simulate 30 days with too much work, missed days and failures; check the longest wait |
| The run hangs or is stopped | Stop it mid-read, and with one site not answering; it must finish cleanly |
| Workday blocks us | Fake blocks on several sites; the rest are left over and not counted as blocked |
| A description is lost | Re-read stored jobs, and change a role rule both ways |
| The database change fails halfway | Force a failure at each stage on a copy; it must be identical afterwards |
| The tailor test still fails at times | 20 repeats alone and 5 full-suite runs |

### Documents that change with it

- **DESIGN.md:** Settings says "all 49 boards answered" and "Each check reads these job boards". Neither will be true once some companies aren't due (step 7), so the wording changes and the designer reviews it.
- **SPEC.md:** the closing rule, the sorting lock and the Workday reading rules.

## Phase 3: the Companies page, and the ones the app can't read

*Dec 28, 2026: adding one job by its link is built on its own (docs/ADD_JOB_PLAN.md) and used schema v16, so this plan's next database change is v17. An added job's board is kept in `added_jobs.board`, for phase 4's waiting list.*

- **A read-only page, opened from Settings → Where jobs come from:** how many companies are covered, which were added in the last 7 days and where each was found, and which big ones can't be read, each with a plain reason and the date it was checked. No add button.
- **Paste a results page:** after a run, list the companies it couldn't read, each with a link to its careers page, already searched for my roles where the site allows that. I open it, copy the whole results page and paste it into the tracker, which picks out the jobs, filters and scores them. The tracker never opens the blocked site itself.
- **Indeed by company name:** daily Indeed searches by company name for those companies, as a backup.
- **Add one job by its link,** for jobs other people send me. It reads the title, company, location and description, scores the job, and always keeps it visible even if my filters would hide it. No duplicates. If the site blocks reading, or it's LinkedIn, I paste the job text instead.
- **No job alert sign-ups.**
- Database: a table for the big companies and why each can't be read, and a mark for jobs added by hand.
- Before building: SPEC.md says the dashboard has no way to add a job or company, and that the feed only asks the job boards' own addresses. Adding a job by its link needs both changed.

## Phase 4: growing by itself

- **Find:** open lists of job boards weekly, Hacker News "Who is hiring" and Common Crawl monthly, Indeed daily. Finds go into a waiting list first.
- **Check:** up to 40 a day get one small look with the link checker's code. The board must answer and have a job. Workday sites need a robots.txt check, at most 5 added a day.
- **No duplicates:** by board address, then by company name. A second board for a known company waits instead of being added (Reddit has one on Greenhouse and one on Ashby).
- **Off stays off,** for the whole company, on every job system.
- **Dead boards:** "not found" on 3 checks over at least 7 days moves a board to a monthly recheck. That never closes its jobs. Blocks, timeouts and server errors don't count.
- Database: the waiting list.

| Source (checked Dec 26, 2026) | Adds | Freshness | Allowed? |
|---|---|---|---|
| [ats-career-boards](https://github.com/7bshiup/ats-career-boards) and [ats-company-slugs](https://github.com/datakit457/ats-company-slugs) | 1,005 boards not in the database | Nov 2026 | Yes: CC BY 4.0 (needs credit) and CC0 |
| Indeed's apply links | 9–22 a day over 3 days | daily | already in use |
| Workday links on Indeed jobs | 156 sites seen, roughly 115 not tested (estimated) | daily | each needs its own robots.txt check |
| Hacker News "Who is hiring" (official API) | 28 boards in December's thread | monthly | robots.txt allows it |
| Common Crawl's index | 74 boards on 1 of 5 Greenhouse pages | about monthly | yes, slowly, one request at a time |
| Y Combinator's list | not used | | no, see Decisions |
| Web search (`duckduckgo_search`) | not used | | no: it depends on a library that imitates a browser |

## Phases 5 and 6: two new readers

- One **Oracle Recruiting** reader, then one **sitemap** reader for SuccessFactors, Phenom and Radancy sites. The companies are listed under "Needs a new reader".
- Each host joins the allow-list one by one, after its robots.txt and its terms have been read. Some companies may drop out there.
- Database: the job systems move out of a fixed list in two tables, with a backup first.

# The companies

## Covered

### Already in the database before phase 1 (291, checked Dec 26, 2026)

**Greenhouse (165):** 6sense, Accenture Federal Services, Affirm, Afresh, Airlock Digital, Airtable, Align, Alpha Financial Markets Consulting, AMAROK, Appian, Appspace, ASSYST, Inc., Atomic Industries, Inc., Axle, Axon, Beacon Biosignals, BetterHelp, BeyondTrust, Bitfocus, Blend Labs, Bluestone Physician Services, Braeburn, C-4 Analytics, C5MI Insight, Cadence Solutions, Cadwell, CareDx, Carvana, CI Azumano, Coforge, Coinbase, Conga, Cordance, Coretelligent, Cybersheath, Databricks, Datadog, DataDome, DeepIntent, Definium Therapeutics, Discord, DistroKid, Doma Technology, DoorDash, Dropbox, Duetto Research, ecoATM LLC, Electrosoft Services Inc, EnergyHub, Everpure, EVERWAY, Evolve vacation rentals, Fairlife, LLC, Fanatics, Fanatics, Fanatics, Figure, First Due, Fivetran, Flex, Flexport, Forge Biologics, FWI (FedWriters, Inc.), GHX, GitLab, GoDaddy, Gradient AI, Grafana Labs, Grove Collaborative, Grüns, Gusto, Health-eCommerce.com, Higher Logic, Horizon Industries Ltd, HUDL, Hungryroot, Huntress Labs, Illumia, Impiricus, Industrial Electric Mfg., Innodata, Instacart, Integrated Specialty Coverages, IPSY, ISPOT, Juno, Justworks, kaléo, Kapitus, Kargo AI, Karman Space & Defense, KEYFACTOR, LaunchDarkly, Litify, Loenbro, Lucid Motors, Machinify, May Mobility, Medallion, Medical Informatics Engineering, Midi Health, Mozilla Corporation, Natera, Neo4j, New Era Technology, Newsela, Newsweek, Nextiva, Nom Nom, Octave, Oddball, Okta, Olsson, ONENERGY, ooma, Opportunity Financial, LLC, Pathward, Patriot Growth Insurance Services, Peak Credit Union, PerfectServe, Ping Identity, Pinterest, Plexus Worldwide, Prendio - BioProcure, PrizePicks, Pyramid Healthcare, RapidSOS, RE Build, Recorded Future, Red Cell Partners, Reddit, Referral Board, Riva Solutions Inc, Roadie, Robots & Pencils, Rocket Lab USA, Samsara, Sigma Computing, Sphinx Defense, Starburst, Steer, Strategic Mission Critical, Stripe, Tebra, Terzo, Toast, Trace3, Transcend Inc., Trase Systems, Treeline Biosciences, TubeScience, tubi, Twilio, Vailexa, Vercel, Verkada, Voyager Technologies, Inc., Waymo, Wikimedia Foundation, WorldStrides, You.com, ZenBusiness, Zeta Global, ZipRecruiter, Zscaler

**Lever (38):** Agile Defense, Agiloft, Ahead, Aledade, Alimentiv, Banner Bank, Clear Capital, CompassX Group, Digital Matter, Distro, Forbright Bank, Gabb Wireless, GoodLeap, Grant Street Group, HHAeXchange, InductiveHealth, Innovative Solutions, Kyverna Therapeutics, Metabase, mo, Model N, Olo, OpenX, PENROD, Planned Parenthood, PointClickCare, Protective, RainFocus, Ro, Seven Starling, Sysdig, True Zero Technologies, TTEC Digital, UltraViolet Cyber, Wealthfront, Woodard & Curran, Xsolla, Zoox

**Ashby (76):** AeroVect, Aevius Labs, Airbyte, Alterra Labs, Apollo Information Systems, ASHBY, Bay AI, Canvas Medical, Checkly, CLERA, ClickHouse, COGENT SECURITY, DDN, Delinea, Flosports, FLOW ENGINEERING, Formation Bio, GameChanger, Gen Digital Inc., Hadrian Automation, Hamsa, Harmonic Security, HARVEY, Headway (NY), Hex, HiveMQ, hudu, Iambic Therapeutics, Inc, IntusCare, Kin Insurance, Latacora, Lazer, Lean Techniques, Linear, LiveKit, Mariana Minerals, Megazone Cloud US, MeridianLink, Neural Earth, Notable, Notion, Onebrief, OpenAI, PAR Technology, Parabolic Surf, Pearl Health, Peek, Perplexity, Plaid, PostHog, Qumulo, Ramp, render, Replit, Revecore, RevenueCat, Sardine, Scan.com, Sentry, SEON, ServiceTitan, Shield, Slide, Spring Health, Supabase, The Voleon Group, Transfr, TRM Labs, van den Boom & Associates, Vanta, Veho, VibeIQ, Virta Health, within, Workhuman, XNRGY Climate Systems

**Workable (3):** Hugging Face, Netguru, RemoFirst

**Workday (9):** Banner Health, Boeing, Intel, Microchip, Northrop Grumman, Republic Services, USAA, Vanguard, Wells Fargo

### Added in phase 1 (82, checked Dec 26, 2026)

Each Greenhouse, Lever and Ashby board was confirmed to belong to the company by its own company name, job links and job texts.

**Greenhouse (48):** Airbnb (`airbnb`), Lyft (`lyft`), Robinhood (`robinhood`), SoFi (`sofi`), Chime (`chime`), Cloudflare (`cloudflare`), MongoDB (`mongodb`), Elastic (`elastic`), Roblox (`roblox`), Figma (`figma`), Asana (`asana`), Anthropic (`anthropic`), SpaceX (`spacex`), Anduril (`andurilindustries`), Scale AI (`scaleai`), HubSpot (`hubspotjobs`), Duolingo (`duolingo`), Squarespace (`squarespace`), Block (`block`), Brex (`brex`), Epic Games (`epicgames`), Riot Games (`riotgames`), Esri (`esri`), Rubrik (`rubrik`), Klaviyo (`klaviyo`), OfferUp (`offerup`), Carta (`carta`), Oscar Health (`oscar`), Upstart (`upstart`), The Trade Desk (`thetradedesk`), Checkr (`checkr`), Lattice (`lattice`), Betterment (`betterment`), Braze (`braze`), Twitch (`twitch`), Peloton (`peloton`), Gemini (`gemini`), FanDuel (`fanduel`), Calm (`calm`), C3 AI (`c3iot`), Intercom (`intercom`), Tripadvisor (`tripadvisor`), CoreWeave (`coreweave`), Neuralink (`neuralink`), Vast (`vast`), StockX (`stockx`), Oura (`oura`), Faire (`faire`)

**Lever (3):** Palantir (`palantir`), Veeva (`veeva`), Outreach (`outreach`)

**Ashby (16):** Snowflake (`snowflake`), Cohere (`cohere`), ElevenLabs (`elevenlabs`), Decagon (`decagon`), Sierra (`sierra`), Lovable (`lovable`), Zapier (`zapier`), 1Password (`1password`), Benchling (`benchling`), Quora (`quora`), Crusoe (`crusoe`), Astronomer (`astronomer`), Docker (`docker`), Lambda (`lambda`), Modal (`modal`), Airwallex (`airwallex`)

**Workday (15):** NVIDIA (`nvidia.wd5/NVIDIAExternalCareerSite`), Accenture (`accenture.wd103/AccentureCareers`), RTX (`globalhr.wd5/REC_RTX_Ext_Gateway`), Leidos (`leidos.wd5/External`), Salesforce (`salesforce.wd12/External_Career_Site`), CrowdStrike (`crowdstrike.wd5/crowdstrikecareers`), Cisco (`cisco.wd5/Cisco_Careers`), Zillow (`zillow.wd5/Zillow_Group_External`), General Dynamics Information Technology (`gdit.wd5/External_Career_Site`), Western Alliance Bank (`westernalliancebank.wd5/WAB`), PayPal (`paypal.wd1/jobs`), Early Warning Services (`earlywarning.wd5/earlywarningcareers`), Capital One (`capitalone.wd12/Capital_One`), Avnet (`avnet.wd1/External`), Choice Hotels (`choicehotels.wd5/External`)

## Readable now, for phase 2 (69 Workday sites, checked Dec 26, 2026)

Each answered one small look, and its robots.txt allowed it.

Adobe (`adobe.wd5/external_experienced`), Mastercard (`mastercard.wd1/CorporateCareers`), Visa (`visa.wd5/Visa`), Target (`target.wd5/targetcareers`), Workday (`workday.wd5/Workday`), HPE (`hpe.wd5/Jobsathpe`), Micron (`micron.wd1/External`), Broadcom (`broadcom.wd1/External_Career`), Applied Materials (`amat.wd1/External`), Booz Allen (`bah.wd1/BAH_Jobs`), AT&T (`att.wd1/ATTGeneral`), Warner Bros. Discovery (`warnerbros.wd5/global`), Fidelity (`fmr.wd1/FidelityCareers`), Morgan Stanley (`ms.wd5/External`), U.S. Bank (`usbank.wd1/US_Bank_Careers`), PNC (`pnc.wd5/External`), Truist (`truist.wd1/Careers`), Bank of America (`ghr.wd1/Lateral-US`), Allstate (`allstate.wd5/allstate_careers`), Travelers (`travelers.wd5/External`), Nationwide (`nationwide.wd1/Nationwide_Career`), GEICO (`geico.wd1/External`), The Hartford (`thehartford.wd5/Careers_External`), CVS Health (`cvshealth.wd1/CVS_Health_Careers`), Cigna (`cigna.wd5/cignacareers`), Elevance Health (`elevancehealth.wd1/ANT`), Humana (`humana.wd5/Humana_External_Career_Site`), Centene (`centene.wd5/Centene_External`), McKesson (`mckesson.wd3/External_Careers`), Pfizer (`pfizer.wd1/PfizerCareers`), Merck (`msd.wd5/SearchJobs`), Abbott (`abbott.wd5/abbottcareers`), Medtronic (`medtronic.wd1/MedtronicCareers`), Stryker (`stryker.wd1/StrykerCareers`), Gilead (`gilead.wd1/gileadcareers`), Amgen (`amgen.wd1/Careers`), 3M (`3m.wd1/Search`), GE Aerospace (`geaerospace.wd5/GE_ExternalSite`), GE HealthCare (`gehc.wd5/GEHC_ExternalSite`), GE Vernova (`gevernova.wd5/Vernova_ExternalSite`), General Motors (`generalmotors.wd5/Careers_GM`), Nordstrom (`nordstrom.wd501/nordstrom_careers`), Motorola Solutions (`motorolasolutions.wd5/Careers`), Marvell (`marvell.wd1/MarvellCareers`), DriveTime (`drivetime.wd1/DriveTime`), HonorHealth (`honorhealth.wd12/HonorHealth_careers`), Cable One (`cableone.wd1/cable_one_external_careers`), Maricopa County (`maricopa.wd1/MC_External`), Shift4 (`shift4payments.wd108/Shift4_External_CareerSite`), Trimble (`trimble.wd1/TrimbleCareers`), Thomson Reuters (`thomsonreuters.wd5/External_Career_Site`), Cardinal Health (`cardinalhealth.wd1/EXT`), KeyBank (`keybank.wd5/External_Career_Site`), M&T Bank (`mtb.wd5/MTB`), Fifth Third (`fifththird.wd5/53careers`), Optiv (`optiv.wd5/Optiv_Careers`), Guidehouse (`guidehouse.wd1/External`), Illumina (`illumina.wd1/illumina-careers`), Genesys (`genesys.wd1/Genesys`), PTC (`ptc.wd1/PTC`), Mass General Brigham (`massgeneralbrigham.wd1/MGBExternal`), PulteGroup (`pultegroup.wd1/PGI`), Tokyo Electron (`tel.wd3/TEL-Careers`), First American (`firstam.wd1/firstamericancareers`), Concentrix (`cnx.wd1/external_global`), Otis (`otis.wd504/REC_Ext_Gateway`), Taylor Morrison (`taylormorrison.wd1/TaylorMorrisonCareers`), Johnson & Johnson (`jj.wd5/JJ`), FIS (`fis.wd5/SearchJobs`)

## Needs a new reader (checked Dec 26, 2026)

| Reader | Companies | Notes |
|---|---|---|
| Oracle Recruiting (phase 5) | Oracle, Texas Instruments, Honeywell, JPMorgan Chase, American Express, Mayo Clinic, Marriott, Hilton, Kroger, onsemi | Oracle's public search answered with no login. JPMorgan's robots.txt gave a redirect, so it may be skipped. onsemi's site asks for 10 seconds between requests |
| Sitemap (phase 6) | SuccessFactors: APS, SRP, American Airlines, EY, Freeport-McMoRan. Phenom: BAE Systems, Southwest, United, UPS, Sprouts, Fiserv. Radancy: Charles Schwab, Progressive, UnitedHealth, CommonSpirit (Dignity Health), L3Harris, Charter, Intuit, Ford, Synchrony | One site of each kind was tried (APS, Cisco, Intuit): a public sitemap of job pages with structured data |
| Own reader (undecided) | Google, Amazon, Qualcomm | See Decisions. Qualcomm's robots.txt allows its public job search, and it answered |
| Avature (not planned) | Deloitte, ServiceNow, Siemens, TSMC, Electronic Arts | No public feed tested |

## Can't be read, and why (checked Dec 26, 2026)

| Why | Companies |
|---|---|
| Their terms don't allow it | Apple ("robot", "spider" or "other automatic device"), Meta (needs written permission) |
| The site refused the one request | Microsoft (429), Netflix (403; its streaming service's terms also bar robots), Tesla (403), eBay (403), Uber (406) |
| Workday site, robots.txt doesn't allow it | Home Depot, Lowe's, Citi, T-Mobile, CACI, Caterpillar, Zoom, Palo Alto Networks, Nike, Arizona State University |
| The job system's robots.txt doesn't allow it (SmartRecruiters) | SAP, Bosch |
| robots.txt couldn't be read at the Workday address tried | Walmart, Dell, Comcast, Eli Lilly (422 each; the address was a guess and may be wrong), U-Haul (500), NXP (checked Dec 23, 2026) |
| No Arizona or remote filter on the site | Autodesk, HP, Disney, BlackRock, Expedia (some of these addresses may not be the main careers site) |
| No location filter at all | KLA |
| The board is empty, so nothing confirms it's theirs | Spotify (`lever/spotify`), Confluent (`ashby/confluent`) |
| No reader for the system | Best Buy (BrassRing), Starbucks (Eightfold) |

## Not worked out yet (tried once on Dec 26, 2026)

- **No answer:** AMD, State Farm, PwC, Delta, Costco, PetSmart, Amkor, Blue Cross Blue Shield of Arizona, Paychex, S&P Global, NCR Atleos.
- **System unclear, or not matched to a reader:** IBM, Goldman Sachs, Liberty Mutual, Lockheed Martin, SAIC, Peraton, Verizon, Cox, Lumen, KPMG, Cognizant, Infosys, FedEx, ADP, Deere, Insight Enterprises, Benchmark Electronics, Knight-Swift, Desert Financial, State of Arizona, City of Phoenix, University of Arizona, Phoenix Children's, PlayStation, TikTok.
