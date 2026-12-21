# Job Tracker

A daily, ranked feed of tech jobs to apply to, built for one person and run on your own Mac.

It reads the public job boards of companies that use Greenhouse, Lever, Ashby and Workable, plus Indeed (via JobSpy) for local Phoenix employers that never post on a board. Every posting goes through the same steps: duplicates are merged, your filters are applied (junior to mid level, full-time, Phoenix Metro / Tucson / Prescott / Casa Grande & Maricopa or remote in the US), and each job is scored 0–100 against your resume. A dashboard shows the best new matches and keeps track of what you saved, applied to or skipped. A job you've already acted on never comes back as new, even when it's reposted.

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
cd web
npm run dev                  # the dashboard, at http://127.0.0.1:3000
```

The dashboard listens on 127.0.0.1 only, because it can start runs and change the daily schedule. `npm run build && npm start` runs the production build the same way.

Everything is stored in one SQLite file, `data/job_tracker.db`. The Python side collects and scores; the dashboard reads the same file and saves what you do.

## Refresh and the 7:00 AM daily check

**Refresh** (the circular-arrows button in the top bar) starts a check in the background. While it runs, the icon spins and the text beside it (or its tooltip on smaller screens) shows the stage: "Checking boards · 23 of 79". When it ends, the lists reload where you are and a toast says how it went, for example "Refreshed · 12 new matches". A check takes a few minutes. Only one check runs at a time: a second Refresh tells you one is already going.

**The daily check** runs the same thing at 7:00 AM by your Mac's clock (Arizona time while the Mac is set to America/Phoenix). If the Mac is asleep at 7, it runs when it wakes; if the Mac is off, that day is skipped. Turn it on or off either way:

- In the dashboard: **Settings → Where jobs come from → Check every morning**.
- In a terminal:

  ```bash
  uv run python run_feed.py --schedule on       # install the LaunchAgent
  uv run python run_feed.py --schedule off      # remove it
  uv run python run_feed.py --schedule status   # is it on?
  ```

It's a launchd LaunchAgent at `~/Library/LaunchAgents/local.job-tracker.daily.plist`, the only file it writes or removes (the email watcher's hourly check has its own file, below). It runs `run_feed.py --daily`: a check, an email check if that's on, then overnight tailoring (below). Its PATH includes the folders `claude` and `xelatex` were in when it was turned on, since overnight tailoring needs both (if you move either, turn it off and on again). A file set up before overnight tailoring existed has no `--daily`; opening Settings updates it by itself, keeping its database (`--schedule status` says when it's out of date, and `--schedule upgrade` updates it). It won't be changed while a check or tailoring is going, since that would stop it.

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

  Changing a filter re-scores your stored jobs ("Re-scoring your matches…") without checking the boards again. The "Right now" line shows how many jobs pass before and after.
- **Untouched jobs:** how many days a new job stays in New matches before it moves to **Older**, and when it's hidden (search still finds it).
- **Where jobs come from:** a switch for each source (Greenhouse, Lever, Ashby, Workable, Indeed). A source that's off is skipped from the next check on; the jobs it already found stay in your lists. The last source that's on can't be turned off. Each row says how the last check went (how many found, which boards didn't answer). Indeed's row says which searches your filters leave: Phoenix (its 50 miles reach Casa Grande and Maricopa), remote US, or both.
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

**From the dashboard:** open a job and use **Tailor resume** in its Tailored resume section. It runs the command below in the background (about 2 minutes), shows which of the 6 steps it's on, and keeps going if you leave the page; a toast says when it's done. Then the section shows the PDF (it opens in a new tab), the keyword match base vs tailored, and the questions from `questions.md`; a **Needs answers** chip at the top of the page marks a job whose resume has questions. Before you tailor again it says whether that replaces the current resume or, because you already applied, makes a new copy and leaves the one you sent alone. Only one tailor run goes at a time (it can run alongside a Refresh), and there's no Stop button.

**From the terminal:**

```bash
uv run python -m tailor --job 10765                 # a job id from the feed
uv run python -m tailor --job https://…/jobs/123    # a posting URL (linked to the job if the URL is in the feed)
uv run python -m tailor --job posting.txt           # a pasted description
```

`uv run python -m tailor --questions` lists every open question from the jobs' `questions.md` in one numbered list (duplicates merged, with the jobs that ask each; skipped and closed jobs and anything the library already answers left out) and saves it to `data/open-questions.md`. It changes nothing else.

Phase 1 of [TAILORING_SPEC.md](TAILORING_SPEC.md): the resume only, no cover letter yet. It takes about 2 minutes and runs Claude Code headless (`claude -p`) on your Claude plan: four calls (parse the job, match its requirements to your library, write the resume, and a separate fact check), each answering in JSON that's checked against a schema. Then it builds the PDF with the resume project's `build` command.

- **Nothing is made up.** Everything comes from `~/Projects/resume/library/`, which is only read. Job bullets can be reworded toward the job's language, but each keeps the id of the library bullet it came from. Projects always print their one-sentence library summary as written, never bullets. The fact check sees only the library and the finished claims; anything it can't back is rewritten (at most 2 times), and if it still fails nothing is written.
- **One page, always.** If the PDF runs over, the weakest bullet goes and it builds again. Fonts and spacing never shrink, every Work Experience job keeps at least one bullet, and Additional Experience and projects stay. If it still won't fit, it stops and asks you what to cut (exit code 4).
- **Keyword match** (0–100): how many of the job's skills, tools and title words appear in the text pulled out of the PDF, with required ones counting double. Your base resume and the tailored one are scored against the same job. The writer never sees the score: a keyword you might have becomes a question, and one your library says you've never used stays missing.
- **Questions** go in `questions.md` and the job is marked as needing answers: things the job asks that the library can't answer, requirements it doesn't cover, claims the fact check couldn't back, and keywords you might have.

Each job gets `applications/<date>-<company>-<role>/` (kept out of Git): `resume.yaml` (the picks file), `resume.pdf`, `match.json` (each requirement → evidence or gap, and what the fact check caught), `keyword_match.json` (base vs tailored) and `questions.md` when needed. The folder is linked to the job's record (the `applications` table). Tailoring the same job again replaces its folder, until you mark the job applied: from then on that folder is what you sent and is never touched, and tailoring makes a new one.

Exit codes: 0 done, 1 error, 2 bad arguments, 3 the fact check still failed after 2 rewrites, 4 won't fit on one page, 5 another tailor run is already going. A run holds `data/tailor.lock` the whole time and keeps `data/tailor-progress.json` up to date (the step, and how it ended with what the fact check caught or what was dropped), which is how the dashboard follows it, whoever started it. The LaTeX for each build is in `~/Projects/resume/build/tailor-<folder>/`.

## Overnight tailoring

After the daily check has collected and scored, it tailors resumes for your best new matches, one at a time, highest score first, so they're ready when you wake up. Only jobs in New matches that have never been tailored are picked; saved and skipped jobs aren't. It never changes a score or a status, and it never runs after Refresh or a re-score, only after the daily check (Refresh still works while it tailors).

- **Settings → Overnight tailoring:** the switch (on by default) and how many to tailor (default 5, 0 to 15). Each one takes about 2 minutes and uses your Claude plan. **Tailor top matches now** runs the same batch straight away (not while a check or re-score is going: the scores aren't final until it ends).
- **Home** shows how it went that day: "3 resumes ready, 2 need a look", with a row per job that opens its Tailored resume section. "Need a look" means it couldn't be tailored, or it was tailored with questions to answer. While it runs, the block says "Tailoring 3 of 5". One toast when the batch ends, none per job.
- **When one job fails,** the batch notes it and moves on. If it was the fact check or it won't fit on one page, later batches leave that job out; tailor it from its job page when you're ready. Any other error is tried again next time, and two in a row stop the batch. **When Claude itself fails** (usage limit, not signed in, not installed, can't be reached), the batch stops and says why; the jobs it didn't reach are picked up next time.

From a terminal:

```bash
uv run python -m tailor --batch                    # what Settings says
uv run python -m tailor --batch --count 2          # just the top 2
uv run python run_feed.py --daily                  # a check, then the batch (what 7:00 AM runs)
```

Batch exit codes: 0 done (however each job went, or nothing to tailor), 1 error, 5 another tailor run is going, 6 stopped because Claude failed, 7 a check or re-score is going (only when started by hand). Each batch is recorded in the database (`tailor_batches`, `tailor_batch_jobs`).

## Email watcher

When a hiring email lands in your Gmail, the tracker notices, so you never miss an interview. It reads Gmail **read-only** (the `gmail.readonly` permission): it never sends, deletes, labels or changes an email.

- **What it reads:** only likely hiring mail: senders on an applicant tracking system (Greenhouse, Lever, Workday, Ashby, Workable, iCIMS, SmartRecruiters and similar), or a subject with words like application, interview, offer or "next steps". Only mail since where the last check got to; the first check reads the last 30 days, at most 300 new emails a check (the next carries on).
- **Sorting:** Claude sorts each email (the same `claude -p` + JSON schema setup the tailor uses, with no tools) as a confirmation, interview, rejection, offer or other, with the company, the role if it names one, and a one-line summary.
- **Matching:** by company and role. When it isn't sure, it doesn't guess: the email shows on Home as one to match, and you pick the job.
- **What happens:** a confirmation from an applicant tracking system marks a New or To apply job Applied (with an Undo on Home and the job page); from any other sender it's a suggestion. An interview, rejection or offer never changes a status by itself: Home and the job page show a one-click "Move to Interviewing" (Offer, Closed). An interview also gets a big flag at the top of Home and a Mac notification.
- **What's kept:** sender, subject, date, the summary, company, role and the Gmail message id (for the "Open in Gmail" link). Never the email itself. An email sorted as "other" keeps only its ids, so it isn't read twice.
- **When:** every hour while the Mac is awake (a second LaunchAgent, `~/Library/LaunchAgents/local.job-tracker.email.plist`), right after the 7:00 AM check, and from **Check email now** in Settings. The switch in Settings → Email turns the hourly check and the one after the morning check on or off (off until Gmail is connected).
- **When something fails** (Gmail's sign-in expired, no internet, Claude's usage limit), Settings → Email says why, and the next hour tries again; nothing it missed is skipped. The daily job check is never affected.

### Setting it up (once)

You do the clicks in Google Cloud; it takes about 10 minutes.

1. **Make a project.** Open [console.cloud.google.com](https://console.cloud.google.com), sign in with the Gmail account you job hunt from, and create a project (top bar → project picker → **New project**, name it "Job tracker").
2. **Turn on the Gmail API.** **APIs & Services → Library**, search "Gmail API", open it, **Enable**.
3. **Set up the sign-in screen.** **APIs & Services → OAuth consent screen** (it may be called **Google Auth Platform**) → **Get started**. App name "Job tracker", your address as the support email, **Audience: External**, your address as the contact email, agree, **Create**.
4. **Add the one permission.** **Data Access → Add or remove scopes**, tick `.../auth/gmail.readonly` (filter for "gmail.readonly"), **Update**, **Save**. Add nothing else.
5. **Let yourself in.** **Audience → Test users → Add users**, add your Gmail address.
6. **Keep the sign-in from expiring weekly.** While the app is in "Testing", Google ends the sign-in after 7 days. On **Audience**, choose **Publish app** → **In production**. You don't need Google's verification for an app only you use; sign-in shows a "Google hasn't verified this app" warning instead (step 9). If Google won't let you publish, leave it in Testing and run step 8 again each week.
7. **Make the client.** **Clients → Create client**, **Application type: Desktop app**, name it "Job tracker", **Create**, then **Download JSON**. Save that file as `data/gmail-client-secret.json` in this project. (`data/` is kept out of Git, and so is everything in it.)
8. **Sign in.** In this folder:

   ```bash
   uv run python -m inbox --connect
   ```

   Your browser opens Google's sign-in.
9. **Allow read-only access.** Choose your account. On "Google hasn't verified this app", choose **Advanced → Go to Job tracker**. Google lists what it may do: "Read all your email" with nothing else. Allow it. The terminal says "Connected to Gmail as …" and saves `data/gmail-token.json` (only you can read it).
10. **Turn it on.** Settings → Email → **Check email every hour** (or `uv run python -m inbox --schedule on`), then **Check email now** for the first 30 days.
11. **Notifications:** the first interview notification may need allowing: System Settings → Notifications → **Script Editor** → Allow notifications (macOS sends them through it).

To disconnect: delete `data/gmail-token.json`, and remove the app at [myaccount.google.com/permissions](https://myaccount.google.com/permissions).

From a terminal:

```bash
uv run python -m inbox --check                 # check now (what Check email now runs)
uv run python -m inbox --schedule on|off|status  # the hourly check (and the one after 7:00 AM)
```

Exit codes for `--check`: 0 done, 1 failed (Settings and the output say why), 2 bad arguments, 5 another check is going. Checks are recorded in the database (`email_checks`) and so are the emails' summaries (`email_messages`).

## Networking: referrals and follow-ups

For jobs in To apply and further, the job page has a **Reach out** section. The app never logs into, scrapes or calls LinkedIn, and never sends anything: it builds links you open and text you copy.

1. **Find people:** the buttons open LinkedIn people searches in a new tab: your school's alumni at the company first (alumni answer most; the school comes from the Education section of `data/resume.md`), then engineers, then recruiters. If the job post names a recruiter or hiring manager, they're shown first as the best person to message (this appears once drafts are written).
2. **Add the person** you'll message: name, role, and their LinkedIn profile link if you like (only `linkedin.com/in/…` links are accepted).
3. **Write drafts** (about a minute, on your Claude plan): a connection note under 200 characters, a reply for when they say yes, one nudge, a recruiter check-in email and a thank-you note. They use only facts from your library, with the same rules and a separate fact check as tailoring. Pick who you're writing to, then **Copy**; the first name and the job link are filled in. **Edit** changes a draft; writing again replaces all five.
4. **Mark asked** once you've sent the note. Home's **Follow-ups due** then reminds you: a nudge 4 days later; a check-in with the recruiter 7 days after you applied if no interview, offer or rejection email came back; and a thank-you note the day you use **Mark interviewed** (on a job in Interviewing). Each row copies its draft in one click; **Done** or **Skip** clears it. After the one nudge, 4 more days with no reply marks the person No reply and the reminders stop.

**From the terminal:**

```bash
uv run python -m outreach --job 10765
```

Exit codes: 0 done, 1 error, 3 the fact check still failed after 2 rewrites (your old drafts stay), 5 drafts are already being written for another job, 6 Claude itself failed (usage limit, not signed in). One run at a time (`data/outreach.lock`); each is recorded in `outreach_runs`, which is how the job page follows it.

## Adding companies

The list of company job boards grows by itself: when an Indeed result's apply link points at a Greenhouse, Lever, Ashby or Workable board, that company's board is added, up to 25 new boards per check.

To add one by hand, put it in `data/companies.yaml`:

```yaml
companies:
  - { name: Acme, ats: greenhouse, slug: acme, tags: [arizona] }
```

- `ats` is `greenhouse`, `lever`, `ashby` or `workable`.
- The `slug` is the board's name in its URL: `boards.greenhouse.io/acme`, `jobs.lever.co/acme`, `jobs.ashbyhq.com/acme` or `apply.workable.com/acme`.
- `tags` are optional notes (`arizona`, `remote-friendly`).

The next check adds any company that isn't in the database yet. Editing a company that's already there changes nothing, because the database becomes the record once a board is in it.

Not built yet: adding a company from the dashboard, and the web-search discovery script described in SPEC.md.

## Logs

All in `data/logs/`:

| File | What's in it |
|---|---|
| `last-refresh.log` | The last check started from Refresh. Overwritten each time. |
| `last-rescore.log` | The last re-score started by a Settings change. Overwritten each time. |
| `daily.log` | Every 7:00 AM daily check, its email check and its overnight tailoring, appended. |
| `last-tailor.log` | The last tailor run started from a job page. Overwritten each time. |
| `last-tailor-batch.log` | The last "Tailor top matches now" from Settings. Overwritten each time. |
| `email.log` | Every hourly email check, appended. (The check after 7:00 AM is in `daily.log`.) |
| `last-email-check.log` | The last "Check email now" from Settings. Overwritten each time. |
| `last-outreach.log` | The last "Write drafts" from a job page. Overwritten each time. |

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
