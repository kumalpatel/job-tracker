# Application answers: the plan

Planned with Kumal on Dec 28, 2026. The tracker finds the questions an application asks, drafts the answers it can, and leaves the rest to Kumal, who reads everything and submits it: the tracker never fills in or sends an application.

**Where it stands:** all nine steps are built (Dec 28, 2026). A job's written questions are drafted by themselves once its first resume is ready, unless the switch in Settings is off.

## Decisions (Kumal, Dec 28, 2026)
1. **"Needs answers"** shows only when a job really asks for a fact Kumal hasn't given. A condition ("Travel less than 10%") isn't a question. The resume itself still says Ready.
2. **A degree Kumal doesn't have** lowers the score by 15, only when the posting really requires it. The job is never hidden for it.
3. **Employers with rules about AI:** show the rule with its link and give facts and points, but no first draft. Once Kumal has written one, the tracker can tighten it if the rule allows that. (Changed the same day: a rule that clearly covers only interviews or live tests still shows, and drafts are allowed. One that covers applications, or is unclear, works as before.)
4. **Greenhouse's public form questions** are read. For other systems Kumal pastes them in.
5. **Public trust:** "I'm willing to go through the process", never "I can obtain it".
6. **Salary:** save a range, but leave the answer blank unless the form requires one.
7. **Kumal's voice:** no samples for now. Answers are short, plain and direct. Later, edited answers can be used as style examples (see Later).
8. **This feature's database change goes before the master list's** (docs/MASTER_LIST_PLAN.md, phase 2).
9. **Also agreed:** stop sending the `rules.yaml` answers to Claude, except education; log only job numbers and error types; limit the database and its backups to Kumal's Mac account.
10. **Autofill stays in STATUS.md under Next up.** This feature doesn't fill in forms. Autofill is planned for later, and Kumal will always review and submit.

## Rules for every answer
- Nothing is made up: no invented facts, numbers, experience or product use. Team work stays team work.
- A question about a product Kumal hasn't used: the draft says only what the company's public pages support, and says what to try first.
- Never drafted, always left to Kumal: race, gender, disability, veteran status, criminal history, legal agreements, and confirming an AI policy.
- An edited answer is never overwritten.
- Actions, toasts and background refreshes never move the scroll position.

## How it will work
1. Kumal saves a job, and it's tailored as now.
2. The tracker collects questions from the posting, from Greenhouse's public form data, and from what's pasted in.
3. Each question is one of three kinds:
   - **A fact about Kumal** (work authorization, sponsorship, relocation, travel, public trust, being on camera, start date, salary range and so on): filled in by code from facts given once, in About you, its own page. A missing one can be answered on the job page.
   - **A written answer:** drafted by Claude.
   - **Kumal's alone:** no draft (see the rules above).
4. **Company research,** before a question about the company is answered: up to 8 pages of the company's own site, named in the posting or its apply link, else Kumal gives the link. Each fact keeps its link and its exact sentence, and code checks the sentence is on the page. It follows robots.txt, stops at the first block, never logs in and never opens LinkedIn. If it finds little, it says so. It's its own piece, so cover letters can use it later.
5. **Fact check:** a separate call compares each draft with the library and the company facts. After two rewrites that still fail, there's no draft, and it says why.
6. The job page's "Application questions" section shows each question with its answer, where it came from, Copy and Edit, and a way to paste more questions.

**When it runs:** after a saved job is tailored, only if there's something to draft; from a Draft answers button; and after questions are pasted. Measured on Dec 28, 2026: 10 seconds for a question that isn't about the company, 30 to 50 with research and a rewrite, and 3 to 7 calls on the Claude plan. Fact answers use none. The usage-limit pause applies.

## What is sent to Claude
| Step | Sent | Not sent |
|---|---|---|
| Sort the questions | The question text, company and job title | Anything about Kumal |
| Pick the company's facts | The text of its public pages, and its name | Anything about Kumal or the job |
| Draft | The written questions, the posting, the library (with its limits), company facts | Saved facts, name, email and phone |
| Fact check | The drafts, the library, company facts | The posting, saved facts |

Pasted questions are sent, unless a word check on the Mac marks them as legal or personal first.

## The database (step 3)
Seven new tables (schema v15): `answer_facts`, `application_questions`, `answer_drafts`, `answer_edits`, `answer_runs`, `company_facts`, and `company_sites` (added while building: which site was read for a company and how that went, so a site that blocks isn't asked again for every job). No existing table changes. Edits have their own table, which the drafting code never writes to. `rules.yaml` and every `questions.md` are only read.

Once the code expects the new version, every program refuses the old database until `python -m job_tracker.update_db` has run, the hourly email check included. So the code and the update go in together, between two checks.

## Built so far (steps 3 to 5, Dec 28, 2026)
- **Questions** come from the newest resume's `questions.md` (read each time) and from what's pasted. A posting's question gets a row only once it's answered or marked, so an answer outlasts tailoring again, even when the wording changes.
- **Which kind** a question is comes from its wording, on the Mac (`web/lib/answers-shared.ts`). Legal and personal wins over everything else, and the net is wide on purpose.
- **Answers from facts** are worked out when the page is shown, never stored, so changing a fact changes every job. Each is a whole true sentence, never a bare Yes or No, because a question can be asked either way round. A fact only fills in ways of asking that its sentence directly answers; a question about the past, another person or another country gets none.
- **Facts:** the ones in How it will work, plus three the real questions showed: where you live, living near an airport, and identity checks.
- **Where:** About you is its own page (`/about-you`), opened from a person icon beside the Settings gear in the top bar. It's a profile, not a setting (Kumal, Dec 28, 2026). The old address, `/settings/about-you`, still works.
- **Saving** goes through one route (`/api/answers`), not a server action: the dev server writes server actions' arguments to its log.
- **Only education** from `rules.yaml` is sent to Claude. The other answers there are offered in About you, to confirm.

## Built so far (steps 6 and 7, Dec 28, 2026)
- **Whose site:** only one the posting or its apply link names, and whose name fits the company's. An email address counts as naming its site. Job boards and social sites never count. Anything less certain is asked for on the job page.
- **Facts** (`research/`) are the page's own sentences, never Claude's words: Claude points at a sentence, and code keeps it only if it's on that page whole, with a product's name only if it's beside it. Kept 30 days, and at most 30 requests and 90 seconds a reading; a site that was down is tried again after a day.
- **Drafting** (`answers/`) uses the tables from step 3 as they are. It holds `tailor.lock`, so it's never beside tailoring, and the tailor queue waits for it.
- **Before the fact check, code refuses** links, claims of having used a product, numbers in neither the library nor the company facts, and stock phrases. A question that names a product must say it hasn't been used yet, and what to try first.
- **"Could change your resume" questions** aren't drafted: their answer belongs in the library.
- **Any employer rule about candidates using AI shows.** The posting's own sentence is quoted; a rule written in one of the form's questions counts too. Anthropic's rule is known without it.
- **A question without a draft says why.** A new try that fails leaves the earlier draft.

## Built so far (steps 8 and 9, Dec 28, 2026)
- **Drafting by itself** (`answers/auto.py`) starts after a saved job's first resume. Tailoring only puts the job in line (an `answer_runs` row, `queued`); the drafting is its own process, started once tailoring has let go of its lock, so it can't slow tailoring or change how it ended. In the 7:00 run it comes last.
- **Tailoring again** never drafts by itself, and neither does a job that already had a resume when this shipped: the button does those.
- **Skip, Applied or Undo of the save** takes the job out of the line; a run going stops before its next call and keeps what it finished. Undo puts it back in line. **The usage limit** leaves it in line until the limit resets. **A job waiting for a resume, or a press of Tailor,** goes first. **A process that dies** partway: the job is tried once more, then marked as not finished.
- **It never picks** a question with an answer, a draft, or a reason there's no draft.
- **The form** (`answers/form.py`) is one GET a job, of Greenhouse's public job data. It's read when a job's drafting starts, in every 7:00 run for the jobs in To apply, and from the job page. Left out: name, contact details, files and links. Self-identification questions are Kumal's.
- **Set choices** are never drafted. One is suggested only for a plain Yes or No, in a question whose whole wording is known, that a fact settles. Kumal still picks it.
- **No doubles:** the same question but for small words is one question, whichever came first ("with React" and "with Angular" are two). When a form changes, a question that left it is hidden, or kept and marked if it has an answer.
- **No database update:** choices and help text are JSON in `application_questions.options`, and when each form was read, with any AI rule on it, is in `app_settings`.

## Steps
Each is small enough to commit on its own.

| # | Step | Tested with | State |
|---|---|---|---|
| 1 | A flag and 15 points off when the posting requires a degree above a bachelor's | Real postings: required, preferred, "or equivalent", "or 3 years", "bachelor's or master's" | Built |
| 2 | Conditions and form questions no longer turn on "Needs answers" | The questions already stored | Built |
| 3 | The database update, and the file limited to Kumal's Mac account | A copy first; every old row compared | Built |
| 4 | The questions section: paste, write, edit, copy | Edits survive reloads and tailoring again; scroll tests; 390px | Built |
| 5 | The About you facts and the answers they fill in | Made-up facts never appear in a log or in anything sent to Claude | Built |
| 6 | Company research with links | Pretend sites: blocked, disallowed, a redirect to LinkedIn, nearly empty | Built |
| 7 | The Draft answers button and the fact check | Traps: a product never used, team work, an invented number | Built |
| 8 | Drafting by itself after tailoring | Skip, Undo and the usage limit partway through | Built |
| 9 | Greenhouse's form questions | A saved copy of a real form | Built |

## What could go wrong
| Problem | How it's caught |
|---|---|
| A draft claims Kumal used a product | Code refuses "I use" and "I've used" unless Kumal has said so |
| A posting or web page holds instructions for Claude | It's data only, the calls have no tools, and links in drafts are refused |
| The wrong company is researched | Only the site the posting or its apply link names; the link is always shown |
| A legal or personal question gets a draft | A word check on the Mac, then Claude's sorting; when unsure, it's Kumal's |
| A fact is out of date | The day it was set shows beside it |
| A degree is flagged wrongly | The job page shows the posting's own sentence |

## Later
- **Style examples:** edited answers, sent with the draft call as examples of how Kumal writes. Only edited answers, only once Kumal turns it on, and never one that holds a saved fact.
- Autofill for application forms (its own feature).
