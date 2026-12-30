# Job Tracker

A daily, ranked feed of tech jobs to apply to, built for one person and run on your own Mac.

It reads the public job boards of companies that use Greenhouse, Lever, Ashby, Workable and Workday (Arizona and remote jobs only), plus Indeed (via JobSpy) for local Phoenix employers that never post on a board. Every posting goes through the same steps: duplicates are merged, your filters are applied (junior to mid level, full-time, Phoenix Metro / Tucson / Prescott / Casa Grande & Maricopa or remote in the US), and each job is scored 0–100 against your resume. A dashboard shows the best new matches and keeps track of what you saved, applied to or skipped. A job you've already acted on never comes back as new, even when it's reposted.

No logins, no paid APIs, no LinkedIn. The full rules are in [SPEC.md](SPEC.md); the design is in [DESIGN.md](DESIGN.md).

## Install

You need [uv](https://docs.astral.sh/uv/) (Python 3.12+) and Node.js 22.18 or newer.

```bash
cd ~/Projects/job-tracker
uv sync                      # Python packages
cd web && npm install        # dashboard packages
```

The first run that scores jobs downloads the scoring model (`all-MiniLM-L6-v2`, about 90 MB) into `~/.cache/huggingface`. After that it loads from the cache without contacting the Hugging Face Hub. If the cache is ever cleared, the next run downloads it again.

## Run it

```bash
./dashboard update           # build it and start it, at http://127.0.0.1:3000
```

After that it starts by itself when you log in and comes back if it crashes; no terminal tab stays open. From the project folder:

| Command | What it does |
| --- | --- |
| `./dashboard update` | Builds the code as it is now, then switches over. If the build fails, the old version keeps running and it says why. If the new one doesn't start, it goes back to the last one that worked. |
| `./dashboard status` | Is it running, which version, and has the code changed since it was built |
| `./dashboard stop` | Stops it until you start it or log in again |
| `./dashboard start` | Starts it |
| `./dashboard off` | Doesn't start it when you log in any more (`on` turns that back on) |

**Every change to `web/` ends with `./dashboard update`.** Until then the dashboard keeps running the version it was built from. Reload any open tab afterwards: a tab from the old version can't save, and says so. A check, tailoring or drafting that's going carries on through an update or a stop.

It's a launchd LaunchAgent, `~/Library/LaunchAgents/local.job-tracker.dashboard.plist`, separate from the 7:00 AM run's and the email check's. Each version is a full copy of the code and its packages in `~/Library/Application Support/job-tracker/dashboard`, where the last two are kept. If you install `uv`, `claude` or `xelatex` somewhere else, run `./dashboard update` again: it notes where they are.

It listens on 127.0.0.1 only, because it can start runs and change the daily schedule.

To work on the dashboard itself, `cd web && npm run dev` runs the code as you edit it, at http://127.0.0.1:3001, with your real database. Next.js's developer tools are on there and check less than the everyday dashboard, so stop it when you're done.

Everything is stored in one SQLite file, `data/job_tracker.db`. The Python side collects and scores; the dashboard reads the same file and saves what you do.

Nothing upgrades that file by itself. When new code needs a newer version, every program says so and changes nothing until you run this once:

```bash
uv run python -m job_tracker.update_db
```

It makes a backup next to the database, compares every row before and after, and leaves the database as it was if anything differs. If a check, an email check or tailoring is going, it asks you to try again later.

## Refresh and the 7:00 AM daily check

**Refresh** (the circular-arrows button in the top bar) starts a check in the background. While it runs, the icon spins and the text beside it (or its tooltip on smaller screens) shows the stage: "Checking boards · 23 of 79". When it ends, the lists reload where you are and a toast says how it went, for example "Refreshed · 12 new matches". A check takes about 10 minutes, and stops reading after 12: what's left goes first in the next one. Only one check runs at a time: a second Refresh tells you one is already going.

**The daily check** runs the same thing at 7:00 AM by your Mac's clock (Arizona time while the Mac is set to America/Phoenix). If the Mac is asleep at 7, it runs when it wakes; if the Mac is off, that day is skipped. Turn it on or off either way:

- In the dashboard: **Settings → Where jobs come from → Check every morning**.
- In a terminal:

  ```bash
  uv run python run_feed.py --schedule on       # install the LaunchAgent
  uv run python run_feed.py --schedule off      # remove it
  uv run python run_feed.py --schedule status   # is it on?
  ```

It's a launchd LaunchAgent at `~/Library/LaunchAgents/local.job-tracker.daily.plist`, the only file it writes or removes (the email watcher's hourly check has its own file, below). It runs `run_feed.py --daily`: a check, an email check if that's on, then the morning catch-up of your To apply list (below). Its PATH includes the folders `claude` and `xelatex` were in when it was turned on, since tailoring needs both (if you move either, turn it off and on again). A file set up before overnight tailoring existed has no `--daily`; opening Settings updates it by itself, keeping its database (`--schedule status` says when it's out of date, and `--schedule upgrade` updates it). It won't be changed while a check or tailoring is going, since that would stop it.

You can also run a check straight from the terminal (the dashboard notices it and reloads when it ends):

```bash
uv run python run_feed.py                     # a full check of every source that's on
uv run python run_feed.py --sources indeed    # only some sources, whatever Settings says
uv run python run_feed.py --dry-run           # collect and count, write nothing
```

## Settings

Everything in Settings is saved as you change it. The filters, the day boxes and the score cutoff save once the controls are still for a moment, and still save if you reload or close the tab right after a change. The switches save as you flip them.

- **What to look for**
  - **Most years a job can require:** No limit (the default: a job that asks for many years just scores lower), up to 5, up to 3 or up to 1. With a limit, a job that *requires* more is dropped. Years a job only prefers never drop it.
  - **Where:** Phoenix Metro, Tucson, Prescott and Casa Grande & Maricopa can each be turned on or off, plus **Remote (US)**, a fifth chip after them. A job passes if it's in a place that's on, or it's remote in the US while Remote (US) is on.
  - **Score cutoff:** untouched jobs scoring below it stay out of the lists. They wait in **Below your cutoff** on New matches, and search still finds them.

  - **Sales roles hidden:** selling jobs (Account Executive, Account Manager, BDR and similar; not Sales Engineer) never reach your lists, unless you'd already saved, skipped or applied to them. **See titles** lists what's hidden. The rule is `is_sales_role` in `job_tracker/filters.py`; after changing it, run `--score-only`.

  Changing a filter re-scores your stored jobs ("Re-scoring your matches…") without checking the boards again. The "Right now" line shows how many jobs pass before and after.
- **Untouched jobs:** how many days a new job stays in New matches before it moves to **Older**, and when it's hidden (search still finds it).
- **Where jobs come from:** a switch for each source (Greenhouse, Lever, Ashby, Workable, Workday, Indeed). A source that's off is skipped from the next check on; the jobs it already found stay in your lists. The last source that's on can't be turned off. Each row says how the last check went (how many found, which boards didn't answer). Not every company is read in every check: the ones likely to have a job for you are, the others every 3 days (weekly on Workday). A Workday company whose site blocks 3 checks in a row is paused and tried again after a week; **Turn back on** does it in the next check. Indeed's row says which searches your filters leave: Phoenix (its 50 miles reach Casa Grande and Maricopa), remote US, or both.
- **Your resume:** the skills the score uses. Replacing it from the dashboard is coming later; see `--sync-resume` below.

## Re-scoring and the resume

```bash
uv run python run_feed.py --score-only            # re-apply the filters and re-score the stored jobs; collects nothing
uv run python run_feed.py --score-only --report   # ...and print the top 10 per role and the top 20 overall
uv run python run_feed.py --sync-resume           # rebuild data/resume.md from your LaTeX resume, then re-score
```

- **`--score-only`** is what Settings runs after a filter change. Use it yourself after changing a rule in the code, or after a re-score failed.
- **`--sync-resume`** reads your base resume's LaTeX in `~/Projects/resume/build/base` (`main.tex` and the files it inputs; `--resume-source` points elsewhere) without changing it. That folder is written by the resume project's build (`uv run build --picks base.yaml --out <file.pdf>` in `~/Projects/resume`), so build there first. It rebuilds `data/resume.md`, shows the difference and asks before saving. The old file is kept as `data/resume.md.bak`. Then it re-applies the filters and re-scores every job. If nothing changed, it says so and stops. Don't edit `data/resume.md` by hand. Every other run warns in one line when your LaTeX resume is newer than `resume.md`.

Add `-v` / `--verbose` to any command for debug logging, including the scoring model's own lines (Hugging Face requests and warnings), which are hidden otherwise.

## Tailoring a resume for one job

**From the dashboard:** open a job and use **Tailor resume** in its Tailored resume section. It runs the command below in the background (about 2 minutes), shows which of the 6 steps it's on, and keeps going if you leave the page; a toast says when it's done. Then the section shows the PDF (it opens in a new tab), the keyword match base vs tailored, what the job asks that your library can't answer, and a collapsed **Suggestions** list; a **Needs answers** chip at the top of the page marks a job that asks something your answer could change the resume for. Conditions, form questions and questions about the company are listed under **For your application**, and the resume is Ready. Before you tailor again it says whether that replaces the current resume or, because you already applied, makes a new copy and leaves the one you sent alone. Only one tailor run goes at a time (it can run alongside a Refresh), and there's no Stop button.

**From the terminal:**

```bash
uv run python -m tailor --job 12345                 # a job id from the feed
uv run python -m tailor --job https://…/jobs/123    # a posting URL (linked to the job if the URL is in the feed)
uv run python -m tailor --job posting.txt           # a pasted description
```

`uv run python -m tailor --questions` lists every open question from the jobs' `questions.md` in one numbered list, what jobs ask first and suggestions after (duplicates merged, with the jobs that ask each; skipped and closed jobs and anything the library already answers left out) and saves it to `data/open-questions.md`. It changes nothing else. Add `--blocking-only` to print just what jobs ask (the saved file keeps everything).

Phase 1 of [TAILORING_SPEC.md](TAILORING_SPEC.md): the resume only, no cover letter yet. It takes about 2 minutes and runs Claude Code headless (`claude -p`) on your Claude plan: four calls (parse the job, match its requirements to your library, write the resume, and a separate fact check), each answering in JSON that's checked against a schema. Then it builds the PDF with the resume project's `build` command.

- **Nothing is made up.** Everything comes from `~/Projects/resume/library/`, which is only read. Job bullets can be reworded toward the job's language, but each keeps the id of the library bullet it came from. Projects always print their one-sentence library summary as written, never bullets. The fact check sees only the library and the finished claims; anything it can't back is rewritten (at most 2 times), and if it still fails nothing is written.
- **One page, always.** If the PDF runs over, the weakest bullet goes and it builds again. Fonts and spacing never shrink, every Work Experience job keeps at least one bullet, and Additional Experience and projects stay. If it still won't fit, it stops and asks you what to cut (exit code 4).
- **Keyword match** (0–100): how many of the job's skills, tools and title words appear in the text pulled out of the PDF, with required ones counting double. Your base resume and the tailored one are scored against the same job. The writer never sees the score: a keyword you might have becomes a question, and one your library says you've never used stays missing.
- **Questions** go in `questions.md`. Only things the job itself asks that the library can't answer, and that could change the resume, mark it as needing answers. They're all in the job page's Application questions, where you write and copy your answers, or press **Draft answers** for fact-checked drafts with their sources (it reads the company's own website; `python -m answers`). The rest are suggestions: requirements the library doesn't cover, claims the fact check caught (already rewritten or dropped), keywords you might have, and library additions.

**Application questions** (job page): the posting's questions, a saved Greenhouse job's public form questions (read only; `uv run python -m answers --form <job id>`), plus any you paste, one a line. **About you** (the person icon in the top bar) holds the facts forms keep asking (work authorization, travel, start date…); set each once and it fills in matching questions on every job. These stay in the database, which only your Mac account can read, and are never logged or sent to Claude.

Each job gets `applications/<date>-<company>-<role>/` (kept out of Git): `resume.yaml` (the picks file), `resume.pdf`, `match.json` (each requirement → evidence or gap, and what the fact check caught), `keyword_match.json` (base vs tailored) and `questions.md` when needed. The folder is linked to the job's record (the `applications` table). Tailoring the same job again replaces its folder, until you mark the job applied: from then on that folder is what you sent and is never touched, and tailoring makes a new one.

Exit codes: 0 done, 1 error, 2 bad arguments, 3 the fact check still failed after 2 rewrites, 4 won't fit on one page, 5 another tailor run is already going. A run holds `data/tailor.lock` the whole time and keeps `data/tailor-progress.json` up to date (the step, and how it ended with what the fact check caught or what was dropped), which is how the dashboard follows it, whoever started it. The LaTeX for each build is in `~/Projects/resume/build/tailor-<folder>/`.

## Adding one job yourself

On To apply, press **Add a job** and paste its link. The tracker shows what it read; fix anything, then **Add to To apply** or **Keep for later**. For LinkedIn, Indeed or a site that can't be read, paste the posting's text instead (only the posting: it's what tailoring sends to Claude later). To only look at a link in Terminal, saving nothing:

```bash
uv run python -m job_tracker.add_job --link "https://jobs.lever.co/acme/..."
```

## Tailoring your To apply list

Every job you save to To apply is tailored in the background (after 15 seconds, so Undo can still take it back), one at a time, oldest first, so its resume is ready on To apply when you go to apply. Saving stays instant; if another tailor run is going, the job waits its turn. Undo, Skip, Close or Applied take it out of the queue (one already being tailored finishes). A skipped job is never tailored, and New matches are never tailored on their own. It never changes a score or a status, and Refresh still works while it tailors.

- **To apply** shows each job's resume: Ready or Needs answers (with a **Resume** button that opens the PDF), Tailoring…, Waiting, Couldn't tailor, or No resume yet.
- **Each morning,** after the 7:00 AM check, it catches up on To apply jobs that still have no resume (ones that failed with an error that may go away, or were saved while the plan was out or the switch was off), oldest saved first, up to **Morning catch-up** in Settings.
- **Settings → Resume tailoring:** the switch (on by default; off means saving doesn't tailor and the morning doesn't catch up) and the morning catch-up (default 5, 0 to 15). Each resume takes about 2 minutes and uses your Claude plan. There's no cap on saves. **Tailor my To apply list now** does the morning catch-up straight away. **Draft answers after tailoring** (on by default) drafts a saved job's written questions once its first resume is ready, after all tailoring is done (`uv run python -m answers --waiting`; one at a time, `data/answers-queue.lock`).
- **Home** shows a Tailored resumes block only while a run is going, or when it needs you: today's latest run stopped, or a job couldn't be tailored today (a row each, opening its Tailored resume section). One toast when a run ends, none per job, saying how many are ready, need answers and couldn't be tailored.
- **When one job fails,** it's noted and the queue moves on. If it was the fact check or it won't fit on one page, it's never tried again; tailor it from its job page when you're ready. Any other error is tried again the next morning, and two in a row stop the run. **When Claude itself fails** (usage limit, not signed in, not installed, can't be reached), it stops and says why; the rest stay queued for the next save or the next morning.
- **After a usage limit,** saved jobs wait until it resets (or an hour, when Claude doesn't say when), and To apply says so. The 7:00 AM catch-up waits too. The dashboard starts them again by itself once it resets, while it's open or when you next open it. Tailoring by hand still works, though it may hit the limit too; a resume that comes out ends the wait.

From a terminal:

```bash
uv run python -m tailor --queue                    # tailor what's waiting in the queue
uv run python -m tailor --batch                    # catch up To apply (Settings' count), then the queue
uv run python -m tailor --batch --count 2          # catch up just the oldest 2
uv run python run_feed.py --daily                  # a check, then the catch-up (what 7:00 AM runs)
```

Exit codes: 0 done (however each job went, nothing to tailor, or another worker took the jobs), 1 error, 6 stopped because Claude failed or the setup looks broken. Only one worker runs at a time (`data/tailor-queue.lock`), and it waits for a job page's run instead of stopping. Each run is recorded in the database (`tailor_batches`, `tailor_batch_jobs`); the queue is `tailor_queue`.

To add a Workday company, copy its line in `data/companies.yaml` from the careers page's address, `https://{tenant}.{wd}.myworkdayjobs.com/{site}`: `{ name: Intel, ats: workday, tenant: intel, wd: wd1, site: External, tags: [arizona] }`. Only its Arizona and remote jobs are read; an optional `category: Information Technology` narrows the Arizona ones to that job category. A site whose robots.txt keeps crawlers out is skipped.

How often companies are read, how long a run may take and how careful it is with Workday are all numbers in `job_tracker/limits.py`.

Which big companies are covered, which can't be read and why, and the plan for finding companies automatically: [docs/MASTER_LIST_PLAN.md](docs/MASTER_LIST_PLAN.md).

To see what board a link leads to, and roughly what a run would find there: `uv run python -m job_tracker.add_company --url=<link>`. It takes a board or job link on Greenhouse, Lever, Ashby, Workable or Workday, takes one small look (a few requests for Workday), and saves nothing.


## Logs

All in `data/logs/`:

| File | What's in it |
|---|---|
| `last-refresh.log` | The last check started from Refresh. Overwritten each time. |
| `last-rescore.log` | The last re-score started by a Settings change. Overwritten each time. |
| `daily.log` | Every 7:00 AM daily check, its email check and its morning catch-up of To apply, appended. |
| `last-tailor.log` | The last tailor run started from a job page. Overwritten each time. |
| `last-tailor-batch.log` | The last "Tailor my To apply list now" from Settings. Overwritten each time. |
| `tailor-queue.log` | The tailor queue's worker, started by saving a job to To apply. Appended. |
| `email.log` | Every hourly email check, appended. (The check after 7:00 AM is in `daily.log`.) |
| `last-email-check.log` | The last "Check email now" from Settings. Overwritten each time. |
| `dashboard.log` | The dashboard itself: when it started and stopped, and errors (what kind and where in the code, never their words). At most 200 KB. |
| `last-outreach.log` | The last "Write drafts" from a job page. Overwritten each time. |
| `last-answers.log` | Drafting answers: job numbers, steps and error types only. A press of "Draft answers" starts it over; drafting after tailoring adds to it. The 7:00 run's is in `daily.log`. |

Each check ends with a table per source: found, after dedupe, after filters and new. Each check is also recorded in the database (`runs`, `run_sources`), which is where Settings gets "Last checked…" and each source's status.

## Tests

```bash
uv run pytest                     # Python
cd web && npm test                # dashboard (Vitest)
cd web && npm run test:e2e        # dashboard in Chromium: actions and refreshes never move the page (Playwright)
cd web && npm run lint && npm run typecheck
cd web && npm run screenshots     # every page, light and dark, 1440px and 390px, into web/screenshots/
```

The tests never touch `data/job_tracker.db`: they build their own databases, and runs are faked. `test:e2e` builds the app into `web/.next-e2e` and starts it on port 3217 against a throwaway database, with the email check, Refresh, tailoring and Write drafts played by `web/e2e/fake-uv.mjs`, so it runs alongside `npm run dev`. The first time, Playwright may need `npx playwright install chromium`.
