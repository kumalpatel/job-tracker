# Tailored Resume + Cover Letter — Spec (v1)

Status: SIGNED OFF by Kumal (Dec 20, 2026). Phase 1 (resume) first.

Companion to the Job Tracker SPEC.md. This covers the master profile, the cover letter builder, a change to the existing resume builder, and the tailoring step that ties them together. Fresh start: do not reuse code, prompts or structure from older cover letter builders, jobpilot or job-hunt.

## Problem
For every job worth applying to I want a resume and a cover letter fitted to that job, without rewriting them by hand. My LaTeX resume builder makes a good PDF, but the content is written straight into the .tex file and nothing is tailored. I don't have a cover letter builder.

## Success criteria
- One command (and later one button in the feed) turns a job description into `resume.pdf` and `cover_letter.pdf` in about 2 minutes.
- Every claim in both documents can be traced back to my master profile. Nothing is made up.
- The resume always fits on one page. The cover letter is 250–350 words and fits on one page.
- The two PDFs share a header, fonts and spacing, so they look like a set.
- If the job asks for something my profile doesn't cover, I get a list of questions instead of a guess.
- Running the resume builder with my base content gives the same PDF it gives today.

## Phases (Kumal, Dec 2026)
1. **Resume first:** the library, the resume builder reading it, the tailor step for the resume only, and the Tailor button on the job page. Ship this and use it before phase 2.
2. **Cover letters later:** the cover letter builder, stories in the library, and the cover letter added to the tailor step and the button.

Until phase 2, the tailor step skips step 4 (cover letter) and writes only the resume files; the fact check covers the resume alone.

## Architecture

```
resume/library/ ─────────┐
job description ──────────┼─> tailor (Claude Code headless) ─> resume.yaml ──────> resume-builder ──────> resume.pdf
                          │                                  └> cover_letter.yaml ─> cover-letter ─> cover_letter.pdf
                          └─> questions.md (when something can't be answered)
```

Builders only render: content file in, PDF out, no AI. The tailor step is the only part that writes, and it never runs inside the builders.

### 1. Library — inside the resume project, `~/Projects/resume/library/`
The library lives in the resume project, next to `sections/`, so the base resume and every tailored one draw from the same place. It is laid out like `sections/`, one file per kind of content:

```
resume/
  library/
    experience.yaml   every job, each with an id and all its bullets (more than fit on one page)
    projects.yaml     every project, each with an id, its bullets, tech and links
    skills.yaml       every skill, with how much I've actually used it
    stories.yaml      short stories for cover letters (phase 2)
    rules.yaml        rules for every application: Blue Heron Lines left off tech applications,
                      work authorization, relocation, salary
  base.yaml           which library entries (by id) my normal resume shows, in order
  sections/           the LaTeX that lays them out (same look as today)
  config/ styles/ fonts/   unchanged
```

- Every job, project, bullet and skill has a short name as its id (`ai-chat-assistant`, `team-dashboards`), never a position number, so reordering a list never changes what `base.yaml` or a tailored resume points at. The LaTeX holds no resume text: it's only the layout, and the words all come from the library.
- Each bullet has a result where I have one (a number, an outcome, who it helped). Keywords get past the ATS; specific results are what make a person call. Bullets without a result are fine; nothing is invented to fill the gap.
- Contact info and education stay where they are today (`config/header.tex`, `sections/education.tex`) unless moving them makes the build simpler.
- I maintain the library. No tool overwrites it. The tailor step can suggest additions in its notes, but only I add them (or I ask Claude Code to add one I describe).
- Adding something new: add an entry to the right library file, then put its id in `base.yaml` if my normal resume should show it.

### 2. Resume builder — change to the existing project
- The `sections/*.tex` files become Jinja2 templates (LaTeX-safe delimiters, for example `\VAR{}` and `\BLOCK{}`) that render whatever entries they're given. Escape LaTeX special characters (`& % $ # _ { } ~ ^ \`).
- A resume is a picks file: which library ids, in what order, with any reworded bullets. `base.yaml` is my normal resume; the tailor step writes one per job.
- Regression check: building from `base.yaml` must give the same PDF as today. Compare page count, extracted text and a visual diff.
- CLI: `build --picks base.yaml --out resume.pdf` (and `--picks path/to/job/resume.yaml` for a tailored one).
- The job tracker's `--sync-resume` reads this project to make `data/resume.md`. It must keep working: either it reads the built base resume's text, or it reads `library/` + `base.yaml` directly. Update it in the same step.
- Done on a git branch I make myself. The current version stays on main until the regression check passes.

### 3. Cover letter builder (phase 2) — new project `~/Projects/cover-letter/`
- Same layout as the resume builder: LaTeX template + Jinja2 + build script, compiled with the same engine.
- The header matches the resume exactly (name, contact line, fonts, accent rule), and I can tell it's the same set at a glance.
- Content file fields: date, recipient (company, team or hiring manager if known, location), greeting, paragraphs[], sign-off, name.
- CLI: `build --content cover_letter.yaml --out cover_letter.pdf`.
- Base example content plus a sample PDF so I can review the design before any tailoring exists.

### 4. Tailor — module inside job-tracker (`job-tracker/tailor/`), runnable on its own
- Input: a job description (a pasted text file, a URL, or a job id from the feed DB) plus `~/Projects/resume/library/`.
- Writer: Claude Code in headless mode (`claude -p ... --output-format json`) with a JSON schema for each output. It runs locally on my Claude plan, with no API key and no hosting.
- Steps:
  1. **Parse the job**: top requirements, nice-to-haves, keywords, seniority, and anything asked that needs a direct answer.
  2. **Match**: map each top requirement to profile evidence (ids), or mark it as a gap.
  3. **Resume**: choose and order the job bullets that fit best, reword them toward the job's language only where it's still true, reorder skills, pick and order 2-4 projects (each prints its one-sentence library summary, never bullets, like `base.yaml`), and keep to one page (if the compiled PDF runs over 1 page, drop the weakest bullet and rebuild).
  4. **Cover letter** (phase 2): (a) an opening tied to this company and role, using only what the job post says about them; (b) two proof paragraphs, each linking one of their top requirements to a specific story or result; (c) a gap paragraph that names the main thing I don't know yet and frames it as what I want to learn; (d) a short close. 250–350 words.
  5. **Fact check**: a second, separate headless call compares every claim in both outputs against the profile and fails anything unsupported. A failure means a rewrite (max 2 tries), then it stops and reports.
  6. **Questions**: anything the job asks that the profile can't answer goes into `questions.md`. No guessing, no blanks filled in. The job is marked "needs answers" only when an answer could change the resume, like "Do you have experience with Kubernetes?" (Kumal, Dec 28, 2026). A condition ("Travel less than 10%"), a form question (sponsorship, salary, start date) or a question about the company or its products is for the application: it stays visible on the job page and the resume is Ready. Everything else in `questions.md` (requirements the library doesn't cover, claims the fact check caught and rewrote, keywords I might have, library additions) is a suggestion: a resume with only those is Ready (Kumal, late Dec 2026).
- Style rules for the letter: plain and specific. Banned phrases include "I am writing to express", "passionate", "I believe I would be a great fit", "synergy", "fast-paced environment", "team player". No em-dash flourishes, and no repeating the resume line by line.
- Output: one folder per job inside the job tracker, at `job-tracker/applications/<date>-<company>-<role>/`, holding `resume.yaml`, `resume.pdf`, `cover_letter.yaml`, `cover_letter.pdf`, `match.json` (requirement → evidence or gap) and `questions.md` if needed.
  - The folder is linked to the job's record in the database, so the job page can open it.
  - When I mark a job as applied, that folder is locked as "what I sent". Tailoring again after that makes a new copy and never overwrites the sent one.
  - `applications/` is in `.gitignore`, since it holds personal data.

### 5. Feed hook
- A "Tailor" button on the job page runs the tailor step for that job, shows progress, then links the PDF (both PDFs from phase 2) and shows the match table and any questions.
- Tailoring is on demand, plus every job you save to To apply (the tailor queue, below), with a catch-up each morning; never every job in the feed.
- **Built (phase 1, Dec 2026):** the job page's Tailored resume section (DESIGN.md, Job page: Tailored resume). It starts `python -m tailor --job <id>` in the background like Refresh, with output in `data/logs/last-tailor.log`. The "match table" it shows is the keyword match (base vs tailored, gained, still missing and why) plus the questions; the requirement-by-requirement table stays in `match.json`. The steps shown are the command's own six (parse, match, write, fact check, build to one page, keyword match and questions), since phase 1 has no cover letter step.
  - **One at a time:** the whole run holds `data/tailor.lock`; a second run stops at once with exit code 5. It keeps `data/tailor-progress.json` up to date (job, step, rewrite, and at the end the exit code, the folder, and the error's details: the claims the fact check still rejected and its questions for exit 3, the bullets already dropped for exit 4). A "running" file whose process is gone is a run that crashed. A tailor run may go alongside a Refresh; it waits up to 2 minutes for the database instead of 5 seconds, so another program's write doesn't lose it the work at the last step.
  - **Tailoring again** says first what it will do, worked out the same way as the output step: it replaces the job's unsent resume, or (once you've applied) makes a new copy and leaves the one you sent alone, or replaces a copy made after you applied. When a newer copy exists, the one you sent can still be opened.
  - **Needs answers:** a chip at the top of the job page while the job asks something its newest resume's library can't answer ("Questions the job asks") and the answer could change the resume. Every question is in the job page's Application questions section (Dec 28, 2026; SPEC.md, Application answers). Which is which comes from the question's wording: `tailor/question_kind.py`, mirrored in `web/lib/question-kind.ts` (tests keep them equal). Suggestions never count; they sit in a collapsed "Suggestions (N)" under the questions. The dashboard works the label out from each folder's `questions.md`, not the database's `needs_answers`, so older resumes follow the rule too. The list of blocking sections is `tailor/output.py BLOCKING`, mirrored in `web/lib/tailor-shared.ts BLOCKING_SECTIONS` (a test keeps them equal). `--questions` lists what jobs ask first and suggestions after; `--blocking-only` leaves the suggestions out.
  - The PDF is served by the dashboard from the job's own folder in `applications/` only, to the dashboard itself (not to other sites).

- **Tailoring the To apply list (Kumal, Dec 2026; replaces overnight tailoring of the top new matches):** a job is tailored once you've decided on it, so the plan isn't spent on jobs you end up skipping, and the resume is on To apply, where you apply from.
  - **Saving queues it:** saving a job to To apply adds it to the tailor queue (`tailor_queue`, one row per job), in the same write as the save, and starts `python -m tailor --queue` in the background without waiting for it, so saving stays instant. The worker tailors the queue one job at a time, oldest queued first, with the same tailor step. Only while Settings' switch is on, and only a job that can be tailored (below).
  - **A moment for Undo:** a job waits 15 seconds after it was queued before its turn (the save's toast with its Undo lasts 6), so Undo, a quick Skip or Close takes it out before any of the plan is spent (code review, Dec 2026). The worker waits before taking `tailor.lock`, so a job page's Tailor button isn't held up meanwhile. Jobs a catch-up queues don't wait.
  - **Leaving To apply takes it out:** Skip, Close, Mark as applied, Move back, and Undo of the save remove the job from the queue in the same write. A job already being tailored finishes, and keeps its resume (Kumal, Dec 2026). Undo of a Skip that puts a job back in To apply queues it again. A skipped job is never tailored: each job is checked again just before its turn.
  - **Which jobs can be tailored:** in To apply (status saved), its listing not found closed, never tailored (no `applications` row), and not one a run found it can't tailor because of the fact check or one page. The rule is `tailor/batch.py ELIGIBLE`, mirrored in `web/lib/tailor-batch.ts QUEUE_ELIGIBLE`; a change to one must change the other.
  - **One worker at a time:** `data/tailor-queue.lock`. A second start (another save, the 7:00 run) adds its jobs and leaves them to the worker that's going. The worker waits its turn for `data/tailor.lock` (a job page's Tailor run, say) instead of stopping, then holds it until the queue is empty, so the job page's button waits. After letting go, it looks at the queue once more, so a job saved at that moment isn't left waiting. Then it starts drafting the new resumes' written answers, as its own process (SPEC.md, Application answers); nothing there can change a resume or this run's exit code. Its output is appended to `data/logs/tailor-queue.log`. It never holds the run lock, so Refresh works while it goes, and it never changes a score or a status.
  - **Morning catch-up:** after the daily 7:00 run (SPEC.md, Daily run), whatever the run's result (To apply doesn't depend on the morning's scores), `python -m tailor --batch --trigger daily` queues up to "How many" To apply jobs that can be tailored and aren't queued, oldest saved first, then works the queue. That catches jobs that failed with an error that may go away, were saved while the plan was out or the switch was off, or were in To apply before the queue existed (Kumal, Dec 2026: no backfill; the mornings catch them up). Jobs already queued are tailored too and don't count against "How many". Settings' "Tailor my To apply list now" (`--trigger manual`) does the same whenever no tailor run is going (with "How many" at 0 only while something is queued).
  - **No cap on saves** (Kumal, Dec 2026): ten saves queue ten resumes, about 20 minutes of plan. "How many" only limits the catch-up.
  - **Settings:** `tailor_batch` in `app_settings`, `{"on": bool, "count": 0–15}`, on and 5 by default. "on" decides whether a save queues its job and whether the daily run catches up; turning it off empties the queue (a job being tailored finishes). "Tailor my To apply list now" works either way.
  - **A job failing** is recorded and the queue goes on. The fact check and one page are the job's own problem, so it's never tried again (Kumal, Dec 2026). Any other tailor error (a build that didn't run, a timeout, the database busy) may not be: the job leaves the queue and the next morning catch-up tries it again, and two of those in a row stop the run, because then the setup is broken rather than the jobs (code review, Dec 2026). **Claude itself failing** stops the run at once: `claude` not found, or an error that says the usage limit was reached, it isn't signed in, or it can't reach Anthropic. Any other failure of the command ("prompt too long", a timeout, an answer that isn't its JSON) counts as the job's. A stop records why in plain words ("Claude's usage limit was reached", "Claude Code isn't signed in"), and the job it was on, and the rest, stay queued for the next save or the next morning (after a usage limit, until it resets: below); its total counts them ("Stopped after 1 of 4"). A job tried in a run and saved again while that run goes waits for the next run.
  - **Pause after a usage limit** (Kumal, late Dec 2026; `tailor/pause.py`): any tailor run that Claude's usage limit stops, one job by hand included, records until when to wait in `app_settings` `tailor_pause` (`{"until", "known"}`): the reset time in Claude's message ("…|1766300000", "resets 3pm (America/Phoenix)"), or an hour later when that can't be read (which never replaces a known reset time). A server that's only busy ("not your usage limit") stops the run without a pause. Until then a save queues its job but starts nothing, and the 7:00 catch-up queues its jobs and leaves them. To apply, Home, Settings and the job page say why. Tailoring by hand (a job page's button, "Tailor my To apply list now", `--job`) still runs, and a resume that comes out ends the pause. Once it's over, the dashboard starts the queue again by itself, once, while it's open (it looks every minute) or when it's next opened; with it closed, the next morning does. Not while "Tailor jobs I save" is off: then only starting it by hand does.
  - **Before the first job** it checks that `claude` and `xelatex` can be found, and stops with the reason if not. The daily run's PATH names their folders (SPEC.md, Overnight tailoring).
  - **Records:** each time the worker takes the lock and finds work is a `tailor_batches` row (trigger save, daily or manual; start, end, state: running / done / stopped / failed, how many jobs it took on, which grows as you save more while it runs, and why it stopped) with `tailor_batch_jobs` (each job in order: ready, needs_answers (the job asks something), or failed with the same error details as the progress file; `skipped` is only in runs from before the queue). A daily or manual run with nothing to do is a done row of 0, so Settings can say when it last ran. The progress file keeps "running" for the whole run with a `batch` field (`{"id", "trigger", "index", "total"}`) and the job it's on; it ends naming no job, so no job page takes the run's ending as its own. When it takes the lock straight after a job page's run, it keeps that run's ending as `previous` (until the next run writes the file), so that job's page and toast still hear how it went. A worker whose queue emptied while it waited for the lock writes no progress file at all.
  - **Dashboard:** each To apply card (and Home's To apply rows) shows the job's resume: Ready or Needs answers (with a Resume button that opens the PDF), Tailoring…, Waiting, Couldn't tailor, or No resume yet. Home's Tailored resumes block shows only while a run is going, when today's latest run stopped, or when a job couldn't be tailored today, and a toast says when a run ends (none per job). A job page shows a run's failure until it's tailored again. See DESIGN.md.
  - **Exit codes** (`--queue`, `--batch`): 0 done (however each job went, nothing to tailor, or another worker took the jobs), 1 error, 6 stopped because Claude failed or the setup looks broken.

## Out of scope (v1)
Auto-apply or form filling, company research beyond the job post, multiple resume templates, and emailing or uploading anything.

## Decision log
- **Builders render, tailor writes.** Rejected: putting AI tailoring in each builder (two copies of the same logic that would drift apart).
- **One master profile.** Rejected: each builder keeping its own copy of my history (the resume and letter would end up contradicting each other).
- **Claude Code headless as the writer.** Rejected: the Claude API (pay per job) and local models (weaker writing).
- **Separate fact-check pass.** Rejected: trusting the writer to check itself.
- **The library lives in the resume project** (Kumal, Dec 2026), not its own folder: updating the base resume and the library happen in one place. Entries are picked by short name, not by position.
- **Resume before cover letters** (Kumal, Dec 2026): ship the resume tailoring and use it first.
- **Projects print their summary, never bullets** (Kumal, Dec 2026): a tailored resume shows each project the same way `base.yaml` does, its one-sentence library summary as written.
- **Overnight tailoring of the top matches** (Kumal, Dec 2026; replaced the same month, below): resumes for the best new matches are ready in the morning. Rejected: tailoring every new match (too slow and too much plan usage), retrying a job a batch couldn't tailor (it would fail the same way every morning), and a toast per job.
- **Tailor what you save, not the top matches** (Kumal, Dec 2026): the overnight batch spent the plan on New matches before Kumal had decided on them, and many ended up skipped; the resumes also weren't on To apply, where applying starts. Now saving a job queues it, the 7:00 run only catches up To apply jobs that still have no resume, and To apply shows each resume's status. Kept: one at a time, the same retry rules, one toast per run. Rejected: a cap on saves (what to save is Kumal's call), stopping a run when its job is skipped mid-way (it finishes and keeps the resume), and queueing every To apply job when this shipped (the mornings catch them up).
- **Tailor lives in job-tracker but runs standalone.** Rejected: a fourth repo just for it.

## Open questions
- Exact LaTeX engine the current resume uses (it has `resume.cls` and custom fonts; Claude Code reads the repo to confirm).

## Working rules for Claude Code
Same as SPEC.md: plan first and wait for my go, flag scope creep, ask instead of guessing, and never overwrite library files or delete anything without explicit confirmation.
- **Only questions that could change the resume block** (Kumal, Dec 28, 2026; narrows the next one): most jobs marked Needs answers only stated conditions. No `questions.md` was rewritten and nothing was tailored again: the dashboard sorts the questions each time it reads them. Drafting answers is its own feature (SPEC.md, Application answers); it holds `data/tailor.lock` while it runs, so the queue waits for it.
- **Only education from `rules.yaml` is sent to Claude** (Kumal, Dec 28, 2026): work authorization, sponsorship, relocation and salary stay on the Mac. A question about one of those is left unanswered in `questions.md`, and the job page answers it from About you.
- **Only the job's own questions block** (Kumal, late Dec 2026): 12 of 13 resumes said Needs answers, mostly for suggestions. Rejected: fact-check claims as blockers too (the finished resume no longer has them).
- **Wait out a usage limit** (Kumal, late Dec 2026): each save during one started a run that failed the same way. Rejected: a worker left asleep until the reset (it would hold the queue for hours and die with a restart).
