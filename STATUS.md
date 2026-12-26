# Job Tracker: where things stand (Dec 24, 2026)

Updated at the end of every feature, so any new session knows the current state.

## Repos (both on GitHub, branch main)
- **~/Projects/job-tracker**: Python 3.12 + uv backend (run_feed.py, job_tracker/, tailor/, inbox/, outreach/, SQLite at data/job_tracker.db) and a Next.js 16 / React 19 / TypeScript / Tailwind 4 / shadcn dashboard in web/ (npm run dev, port 3000). Docs: SPEC.md, TAILORING_SPEC.md, DESIGN.md, README.md, CLAUDE.md.
- **~/Projects/resume**: the resume library (library/experience, projects, skills, rules, stories YAML) and base.yaml, built to a one-page LaTeX PDF. Repo email is the GitHub no-reply address. After any library change, first build the base resume there with `uv run build --picks base.yaml --out ~/Downloads/resume.pdf`, then run `uv run python run_feed.py --sync-resume` in job-tracker (answer y).

## Built and working
- Daily 7:00 AM run (launchd) pulls jobs from company boards, Workday career sites and Indeed, then filters and scores them. Scoring uses embeddings plus skill overlap, boosts and penalties, with no LLM.
- Places: Indeed searches the Phoenix area plus remote; the filters also cover Tucson, Prescott, and Casa Grande & Maricopa. Worth moving for is a separate list of jobs elsewhere in the US that pass every filter except location.
- Workday source: reads the public career sites of 9 employers (Intel, USAA, Boeing, Republic Services, Northrop Grumman, Vanguard, Wells Fargo, Microchip, Banner Health), Arizona and remote jobs only. Banner Health is IT and remote only. It follows robots.txt, stops at a block, and pauses a company after 3 blocked runs in a row; Settings can turn it back on. Jobs are only marked closed after complete reads. NXP is left out because its robots.txt returns an error, and ASU because its robots.txt doesn't allow it. To run it alone: `uv run python run_feed.py --sources workday`.
- Sales roles (Sales Engineer, Account Executive, SDR and so on) are hidden by title; Settings shows the count and the list. IT, data and the other tech families stay on.
- Tailoring: saving a job to To apply queues a tailored resume (claude -p, fact check, one-page build, keyword match). The 7:00 run tailors up to 5 To apply jobs with no resume by default; Settings can change that from 0 to 15. To apply shows each job's resume status. "Needs answers" only when the job's own application asks something; everything else is collapsed Suggestions. Usage-limit pause: saves wait until the limit resets. `uv run python -m tailor --questions` lists open questions.
- Email watcher: Gmail read-only, matches hiring emails to jobs, auto-marks Applied for ATS confirmations, interview flag and Mac notification. The Google app is in Testing, so Gmail needs reconnecting every 7 days.
- Networking: LinkedIn search links (ASU alumni first) and drafted messages and follow-ups. Nothing is sent by the app.
- The job page's back link returns where you came from. Toasts wrap their reason.

## Next up
1. Add a company from the dashboard (today it means editing data/companies.yaml).
2. Autofill for application forms (I still submit myself).
- On hold: cover letters (phase 2).
- Later: publish the Google OAuth app (needs a privacy page) to stop weekly reconnects; an answer bank for application questions.
