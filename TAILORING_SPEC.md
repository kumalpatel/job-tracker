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
    rules.yaml        rules for every application: Wan Hai Lines left off tech applications,
                      work authorization, willing to relocate: yes, salary left blank
  base.yaml           which library entries (by id) my normal resume shows, in order
  sections/           the LaTeX that lays them out (same look as today)
  config/ styles/ fonts/   unchanged
```

- Every job, project, bullet and skill has a short name as its id (`ai-chat-assistant`, `imp-dashboards`), never a position number, so reordering a list never changes what `base.yaml` or a tailored resume points at. The LaTeX holds no resume text: it's only the layout, and the words all come from the library.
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
  6. **Questions**: anything the job asks that the profile can't answer goes into `questions.md`, and that job is marked "needs answers". No guessing, no blanks filled in.
- Style rules for the letter: plain and specific. Banned phrases include "I am writing to express", "passionate", "I believe I would be a great fit", "synergy", "fast-paced environment", "team player". No em-dash flourishes, and no repeating the resume line by line.
- Output: one folder per job inside the job tracker, at `job-tracker/applications/<date>-<company>-<role>/`, holding `resume.yaml`, `resume.pdf`, `cover_letter.yaml`, `cover_letter.pdf`, `match.json` (requirement → evidence or gap) and `questions.md` if needed.
  - The folder is linked to the job's record in the database, so the job page can open it.
  - When I mark a job as applied, that folder is locked as "what I sent". Tailoring again after that makes a new copy and never overwrites the sent one.
  - `applications/` is in `.gitignore`, since it holds personal data.

### 5. Feed hook
- A "Tailor" button on the job page runs the tailor step for that job, shows progress, then links the PDF (both PDFs from phase 2) and shows the match table and any questions.
- Tailoring is on demand, plus the top few new matches each morning (overnight tailoring, below); never every job in the feed.
- **Built (phase 1, Dec 2026):** the job page's Tailored resume section (DESIGN.md, Job page: Tailored resume). It starts `python -m tailor --job <id>` in the background like Refresh, with output in `data/logs/last-tailor.log`. The "match table" it shows is the keyword match (base vs tailored, gained, still missing and why) plus the questions; the requirement-by-requirement table stays in `match.json`. The steps shown are the command's own six (parse, match, write, fact check, build to one page, keyword match and questions), since phase 1 has no cover letter step.
  - **One at a time:** the whole run holds `data/tailor.lock`; a second run stops at once with exit code 5. It keeps `data/tailor-progress.json` up to date (job, step, rewrite, and at the end the exit code, the folder, and the error's details: the claims the fact check still rejected and its questions for exit 3, the bullets already dropped for exit 4). A "running" file whose process is gone is a run that crashed. A tailor run may go alongside a Refresh; it waits up to 2 minutes for the database instead of 5 seconds, so a collect run's long write doesn't lose it the work at the last step.
  - **Tailoring again** says first what it will do, worked out the same way as the output step: it replaces the job's unsent resume, or (once you've applied) makes a new copy and leaves the one you sent alone, or replaces a copy made after you applied. When a newer copy exists, the one you sent can still be opened.
  - **Needs answers:** a chip at the top of the job page while its newest resume has questions. Kept to the job page.
  - The PDF is served by the dashboard from the job's own folder in `applications/` only, to the dashboard itself (not to other sites).

- **Overnight tailoring (Kumal, Dec 2026):** after the daily 7:00 run (SPEC.md, Daily run), `python -m tailor --batch` tailors the top new matches one at a time, highest score first, with the same tailor step.
  - **Which jobs:** the ones in New matches (an untouched, open, scored feed job that doesn't need a move, at or above the score cutoff, found inside the "older after" window by the Phoenix day), never tailored (no `applications` row), not a repost of a job you applied to or saved, and not one an earlier batch found it can't tailor: the fact check or one page (no retries: Kumal, Dec 2026). Each job is checked again by the same rule just before its turn. Saved and skipped jobs aren't new, so they're never picked; a job you save or skip before its turn is skipped. The rule mirrors the dashboard's lists (`web/lib/lifecycle.ts`); a change to one must change the other.
  - **Settings:** `tailor_batch` in `app_settings`, `{"on": bool, "count": 0–15}`, on and 5 by default (Kumal, Dec 2026). The switch only decides whether the daily run starts a batch; Settings' "Tailor top matches now" (`--trigger manual`) runs one with the count whenever nothing else is tailoring and no check or re-score is going.
  - **A job failing** is recorded and the batch goes on. The fact check and one page are the job's own problem, so later batches leave it out. Any other tailor error (a build that didn't run, a timeout, the database busy) may not be: the job is tried again next time, and two of those in a row stop the batch, because then the setup is broken rather than the jobs (code review, Dec 2026). **Claude itself failing** stops the batch at once: `claude` not found, or an error that says the usage limit was reached, it isn't signed in, or it can't reach Anthropic. Any other failure of the command ("prompt too long", a timeout, an answer that isn't its JSON) counts as the job's. A stop records why in plain words ("Claude's usage limit was reached", "Claude Code isn't signed in"), and the job it was on isn't counted against it.
  - **Before the first job** it checks that `claude` and `xelatex` can be found, and stops with the reason if not. The daily run's PATH names their folders (SPEC.md, Overnight tailoring).
  - **It never changes a score or a status.** It holds `data/tailor.lock` for the whole batch (one tailor run at a time; the job page's button waits), but not the run lock, so Refresh works while it goes.
  - **Records:** `tailor_batches` (trigger, start, end, state: running / done / stopped / failed, how many it picked, why it stopped) and `tailor_batch_jobs` (each job in order: ready, needs_answers, failed with the same error details as the progress file, or skipped). The progress file keeps "running" for the whole batch with a `batch` field (`{"id", "trigger", "index", "total"}`) and the job it's on; it ends naming no job, so no job page takes the batch's ending as its own.
  - **Dashboard:** "Need a look" is a job that couldn't be tailored or was tailored with questions (Kumal, Dec 2026). Home shows the day's batch ("3 resumes ready, 2 need a look", a row per job; "Tailoring 3 of 5" while it runs), one toast when a batch ends (none per job), and a job page shows a batch's failure until it's tailored again. See DESIGN.md.
  - **Exit codes** (`--batch`): 0 done (however each job went, or nothing to tailor), 1 error, 5 another tailor run is going, 6 stopped because Claude failed, 7 a check or re-score is going (manual only).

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
- **Overnight tailoring of the top matches** (Kumal, Dec 2026): resumes for the best new matches are ready in the morning. Rejected: tailoring every new match (too slow and too much plan usage), retrying a job a batch couldn't tailor (it would fail the same way every morning), and a toast per job.
- **Tailor lives in job-tracker but runs standalone.** Rejected: a fourth repo just for it.

## Open questions
- Exact LaTeX engine the current resume uses (it has `resume.cls` and custom fonts; Claude Code reads the repo to confirm).

## Working rules for Claude Code
Same as SPEC.md: plan first and wait for my go, flag scope creep, ask instead of guessing, and never overwrite library files or delete anything without explicit confirmation.
