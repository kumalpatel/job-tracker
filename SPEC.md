# Job Tracker — Spec (v1)

Put this file in the root of the new repo. Every Claude Code prompt refers back to it.

## Problem
I need a large, fresh, relevant daily feed of jobs to apply to, without fighting LinkedIn/Indeed-style blocking and without paid job APIs. Previous attempts were built differently and I wasn't happy with the results — this is a clean start. Do not reuse code or approaches from older job-hunt / jobpilot projects.

## Success criteria
- One click (or one scheduled run) pulls new jobs from all sources in under ~10 minutes.
- The feed shows only jobs that pass my filters, ranked by fit to my resume, with the newest matches clearly marked.
- No duplicates: the same job found on Indeed and on a company's Greenhouse board appears once, and a job I've already applied to or dismissed never comes back as new (reposts included).
- The company list grows over time without me hand-adding every company.
- The UI looks like a professional designer made it (see Design).

## Who it's for / targeting
- **Role families (tracked separately, each scored on its own):** all tech roles, one family per job (Dec 2026; was Software and Data only).
  1. Software — software engineer/developer, full-stack, backend, Python, Java, .NET, Go and similar.
  2. Web — frontend, web developer, UI engineer.
  3. Mobile — iOS, Android, React Native, Flutter.
  4. AI & ML — ML engineer, AI engineer, MLOps.
  5. Data — data analyst, data engineer, data scientist, analytics engineer, BI.
  6. DevOps & cloud — DevOps, SRE, cloud engineer, infrastructure engineer.
  7. QA & testing — QA engineer/analyst, SDET, test automation.
  8. Security — security engineer, security analyst, SOC analyst.
  9. IT & systems — IT support, IT specialist, IT analyst, IT technician, help desk, systems administrator, network engineer, systems engineer.
  10. Solutions & support — solutions engineer, sales engineer, technical support engineer, implementation engineer.
  11. Product & platform — product engineer, platform engineer.
  - Excluded: embedded and firmware roles; and hardware or non-software versions of titles that are shared with other work ("Mechanical Systems Engineer", "Sales Engineer – HVAC", "Physical Security Analyst"), unless the title also says something that makes it software ("Sales Engineer – Solar Software"). A title gets the first family that matches, in the order QA, Security, AI & ML, Data, DevOps & cloud, Mobile, full-stack (Software), Web, Product & platform, Solutions & support, IT & systems, Software; the part of the title before a comma, dash, bracket or | decides first. "Systems Engineer" counts as IT & systems (Kumal, Dec 2026). The family narrows the feed; the score does the ranking.
- **Level:** junior to mid (roughly 0–3 years). Exclude titles containing Senior, Sr., Staff, Principal, Lead, Manager, Supervisor, Director, Head of, VP, Architect, and levels III and up ("Engineer III", "Technician 4", "Tier 3"). Lead and Manager count in the title's head or as a part on their own ("Software Engineer (Lead)"), not as a team or product name ("Data Analyst – Lead Generation"). Company levels like "L3" are not read (Google's L3 is entry level). Flag (don't drop) postings that ask for 5+ years.
  - **Most years a job can require (Settings, Dec 2026):** No limit (the default: years only flag and lower the score, as above), up to 5, up to 3 or up to 1. With a limit, a job that *requires* more is dropped ("requires 4+ years (your limit in Settings is 3)"). Only required asks count: preferred years never drop a job, a range counts by its low end, and years in lieu of a degree don't count.
- **Location:** Phoenix Metro (Phoenix, Gilbert, Mesa, Tempe, Chandler, Scottsdale, Glendale, Peoria, Goodyear, Avondale, Surprise, Buckeye, Queen Creek, Paradise Valley, Tolleson) plus Tucson, Prescott, and Casa Grande & Maricopa; OR fully remote within the US.
  - **Town names (Dec 2026):** a city whose name is also a place elsewhere, a company or a word counts only when the location also says AZ or Arizona: Glendale, Peoria, Mesa, Goodyear, Avondale, Surprise, Buckeye, Paradise Valley and Maricopa. The rest count on their own ("Chandler", "Casa Grande"), unless the location names another state or country. "Maricopa County" is not the city of Maricopa. Such a name with no state also doesn't count as Arizona when checking a remote job's state limits.
  - **In Settings (Dec 2026):** Phoenix Metro, Tucson, Prescott, Casa Grande & Maricopa and Remote (US) (a fifth chip after the places, Dec 2026) can each be turned off (all on by default; a place added later starts on, even with filters already saved, and a Settings tab opened before it was added keeps its stored value when it saves). A job passes if one of its locations is in a place that's on, or it's remote within the US while remote is on; otherwise its reason names the setting ("Tucson is off in Settings (Tucson, AZ)", "Remote (US) is off in Settings"). A job in none of the places and not remote names the places that are on: "not in Phoenix Metro, Tucson, Prescott or Casa Grande & Maricopa, and not remote (Denver, CO)", fewer when some are off, and "not remote (Denver, CO)" with every place off. With remote off it leaves out "and not remote" ("not in Phoenix Metro (Seattle, WA)"), and with everything off it says "every place and Remote (US) are off in Settings (…)" (Dec 2026). Only an office in a place that's on counts as local, so with the Phoenix Metro off, "remote" with 3 days a week in the Phoenix office is tied to an office. The score's +5 follows the same switches: "Local: Tucson" only while Tucson is on, "Remote (US)" only while remote is on. Turning everything off is allowed; Settings warns that nothing can pass.
  - **Remote within the US (Dec 2026):** the posting itself has to say remote. Either a location entry says remote, or the source's remote flag is set and the title or description says remote too ("remote support" or "remote desktop" IT work doesn't count).
  - It must not be tied to another country or to a region that is wider than the US ("EMEA", "AMER", "Americas", "North America"). Global remote ("Remote - Global", "Global Remote") does count as US remote (Kumal, Dec 2026).
  - It must not be limited to US states other than Arizona, whether the location says so ("Remote - Massachusetts, USA", "Colorado, USA, Remote") or the title or description does ("must reside in MA, NH, RI…", "Remote From Anywhere In Colorado"). A state list counts even after "the United States" ("Must reside in the United States within one of the states listed below: …"), and so does a list on the following lines.
    - These still pass: a US-wide marker in the entry ("…, Chicago, US-Remote", "Remote in US; HQ Austin, TX"), a state marked "preferred" ("Atlanta, GA preferred, Remote"), the whole US with exceptions ("anywhere in the US except Hawaii and Alaska"), and a limit that also allows remote ("New York or remote").
    - These aren't limits: pay-range notes, privacy notices, benefits and leave notes, offices, invitations ("… encouraged to apply", "strong consideration"), time zones, "for candidates living within 35 miles of an office", "… preferred" and "unable to hire in …" (Dec 2026).
    - Known gap: Georgia is read only as "GA", because the name is also a country.
  - It must not be tied to an office in the description ("This role is hybrid", "This role is based in our SF office", "3 days a week in the office"), unless the office is in a place that's on in Settings or the description also offers remote within the US.
  - Company boilerplate ("we operate as a hybrid workplace") doesn't tie a role to an office.
  - The same rule decides the feed and the "Remote (US)" boost. Jobs that fail are kept, with an exclusion reason.
  - **Worth moving for (Dec 2026):** Kumal is open to moving anywhere in the US for the right job, so a job that passes everything else (role family, level, full-time, the years limit) and fails only on location because it's somewhere else in the US goes into its own **Worth moving for** list instead of being dropped. The daily feed stays nearby and remote.
    - **Counts:** on-site or hybrid elsewhere in the US; a remote flag the posting doesn't back up (it's on-site where it says); tied to an office elsewhere (a location entry has to say where; "Remote - US" plus "3 days a week in the office" doesn't); and remote limited to another state ("Remote - CO", "must reside in Ohio"), because moving there makes you eligible.
    - **Doesn't count:** anything in Arizona (it's another *state* that needs a move; a Phoenix-area town missing from the city list, like Apache Junction or Litchfield Park, or Flagstaff isn't shown as somewhere to move to), anything outside the US (a country code that's also a state code doesn't count next to that country's places: "Hyderabad, IN", "Medellín, CO", "Toronto, Ontario, CA"), a job with no location, a place you turned off in Settings (a Tucson job while Tucson is off, an office in Casa Grande while it's off), and a US-remote job while Remote (US) is off (it isn't on-site anywhere).
    - **The US has to be named:** a US state (name, ", CO" or "- CO"), "US" / "USA" / "United States", or a big US city that postings often give with no state (San Francisco, Seattle, New York / NYC, Boston, Austin and so on). A place the filters don't know ("Baku", "Malmö") isn't the US, and "CA" after a Canadian province ("Toronto, ON, CA") is Canada.
    - **Stored** as `jobs.move_for`: the place you'd move to, without how you'd work there ("Hybrid - San Francisco" → "San Francisco", "Haddonfield, NJ, USA" → "Haddonfield, NJ", "Remote - CO" → "Colorado", "must reside in Ohio" → "Ohio", more than three states → "one of 6 states", only "United States" → "somewhere in the US"). Saved and skipped jobs keep it while the switch is off. `excluded_reason` stays empty: these jobs pass, so dedupe and the repost rules treat them like any other. When a daily-feed copy and a Worth moving for copy are the same job, the daily copy is kept.
    - **Switch (Settings, on by default):** `worth_moving` in the `filters` setting. Off, these jobs are excluded again, with the location reason plus " · Worth moving for is off in Settings". Jobs you already saved, applied to or skipped keep their status.
    - **Scored** the same way, without the +5 local or remote boost, and with the same score cutoff. Each is ranked against the daily feed's jobs in its family without joining them, so turning the list on never moves a daily job's score.
    - **Counted apart:** the run's per-source counts (after filters, new) and the `--report` list are the daily feed's only.
- **Type:** full-time only. Exclude contract, contract-to-hire, part-time, internship, temporary.

## Sources
1. **Company career boards (main feed).** Public job-board endpoints for Greenhouse, Lever, Ashby and Workable. No login, no scraping of rendered pages where a public JSON endpoint exists. Workday is a later phase (messier).
2. **Indeed via JobSpy (secondary).** Use the open-source `python-jobspy` library, Indeed only, to catch local Phoenix employers that never post on an ATS board. Do NOT use LinkedIn, ZipRecruiter or Glassdoor in v1 (they block hard and need proxies).
3. **Company discovery (how the board list grows):**
   - Seed list of known companies per ATS (start with a hand-curated list in `data/companies.yaml`).
   - Harvest: whenever an Indeed result's apply URL points at a Greenhouse/Lever/Ashby/Workable board, add that company to the list automatically. Greenhouse short links (`grnh.se`) are looked up once each (where they redirect) and read the same way.
   - Search discovery: a script that runs web searches (e.g. via the `duckduckgo_search` library) for queries like `site:boards.greenhouse.io "software engineer" remote` and extracts board slugs.
   - Manual add from the UI. *Not built yet (Dec 2026):* for now a company is added in `data/companies.yaml` (see README). The search-discovery script above isn't built yet either; harvest is how the list grows today.

Be polite: rate-limit requests, set a real User-Agent, respect robots.txt, cache responses during a run.

**Source switches (Settings, Dec 2026):** Greenhouse, Lever, Ashby, Workable and Indeed can each be switched off (all on by default; the last one that's on can't be). A source that's off is skipped from the next run on, and no boards are added for an ATS that's off. The jobs it already found stay in the lists: they aren't refreshed, and board jobs aren't closed by missed runs, while it's off (Indeed jobs still close at 30 days old, as always). `run_feed.py --sources …` still picks the sources for that one run, whatever the switches say; the place and remote filters still trim Indeed's searches then. Indeed runs only the searches that are still wanted: the Phoenix search while Phoenix Metro or Casa Grande & Maricopa is on, the Remote (US) one while Remote (US) is on, and none when neither is wanted (Settings' Indeed row says which). The Phoenix search's 50 miles reach Casa Grande and Maricopa (checked against Indeed in Dec 2026: it returned jobs posted in both towns). Tucson and Prescott have no Indeed search of their own (they're outside those 50 miles).

## Pipeline (one run)
collect → normalize → dedupe → filter → score → store → mark new

- **Normalize** every job to one schema: id, source, company, title, role_family, location(s), remote flag, employment type, salary min/max (if given), posted_at, first_seen_at, last_seen_at, url, apply_url, description (plain text), ats.
- **Dedupe** on normalized company + normalized title + location, falling back to fuzzy title match (e.g. `rapidfuzz`) within the same company. Keep the ATS version over the Indeed version when both exist.
- **Never show a job twice, and never apply twice.** Every job gets one record for its whole life. A job you've saved, applied to or dismissed never comes back to the Feed as new, even when it shows up again on a later run or from another source. Reposts count too: if the same company posts a very similar title (fuzzy match) within 90 days of one you applied to or dismissed, it's linked to the earlier record and shown with an "Already applied <date>" or "Dismissed <date>" label instead of being treated as new.
- **Track staleness:** a board job not seen for 3 consecutive runs (where its board was checked in full) is marked closed and hidden by default. Indeed results are a search, not a full list, so Indeed jobs are not closed by missed runs: an Indeed job closes when it is 30 days old (from its posted date, else when first seen), or when the ATS copy it is linked to closes. Closing never changes your status.
- **Confirmed rules (Dec 2026):** a new copy from another source, found after the listing you acted on has closed, is shown as a repost with its label, not hidden. Indeed's remote flag counts only when the title or description says remote too and the role isn't tied to an office (Dec 2026; it used to be trusted on its own).
- **Score** 0–100 against my resume (`data/resume.md`, built from my LaTeX resume; see Resume sync below):
  - semantic similarity between resume and description (local embeddings, e.g. `sentence-transformers`; free, no API),
  - skill overlap from a skills list extracted from the resume,
  - small boosts for remote / Phoenix-metro, posted in last 3 days, salary disclosed,
  - penalty for years-of-experience mismatch.
  - Store the top 3 "why it matched" reasons and any red flags for display.
  - **Confirmed rules (Dec 2026):** jobs are scored within their role family: the family percentile is blended 50/50 with the absolute fit (fit = 0.6 similarity + 0.4 skill overlap), worth up to 85 points. Skills from projects and experience count, not only the Skills section. Boosts: +5 local (Phoenix Metro, Tucson, Prescott, Casa Grande & Maricopa; "Local: Queen Creek") or remote US, +5 posted in the last 3 days, +3 salary listed, +2 entry-level wording. Penalties: one for years, the biggest that applies, scaled by the years asked (a range counts by its low end). Required: −5 for 3–4 years, −15 for 5–7, −25 for 8–9, −35 for 10+. Preferred (only as a nice-to-have), about half: −5 for 3–4, −8 for 5–7, −13 for 8–9, −18 for 10+ (Dec 2026). Plus −10 for security clearance. A company's or team's history ("For over 25 years, we've…", "our employees average 20+ years") isn't an ask. "Preferred" counts only when it's about the ask itself ("5+ years preferred", "6+ years of experience, preferred", "Ideally 5+ years", "Preferred: minimum 5 years", a "Preferred qualifications" heading). It doesn't count when it belongs to something nearby: "Bachelor's Degree preferred with 5-8 years", "…, preferably within the HR domain", a bracketed aside, or the next section's heading run into the text with no colon or line break. Just before the ask, the last label wins: in "Required: Python, Preferred: 5+ years" the years are preferred. "Minimum 5 years" at the ask beats a heading far back on the same run-on line, but not a heading line just above it. Years that stand in for a degree ("in lieu of a degree") don't count. Red flags without points: "May be contract", "Missing skills: …". A missing job type is not flagged. Score 0–100 after clamping.
- **Resume sync (Dec 2026):** `data/resume.md` is rebuilt from my LaTeX resume, never edited by hand. The resume project builds from `library/` + a picks file and writes the LaTeX to `build/<picks name>/`; the sync reads `~/Projects/resume/build/base` (`main.tex` and the files it inputs), so the base resume is built there first.
  - `run_feed.py --sync-resume` reads that folder without changing anything in it and rebuilds `resume.md` in the same format: contact, summary, experience, projects, skills, education. Additional Experience is left out (not tech work).
  - No LaTeX may be left in the result. Anything it can't convert (an unknown command, math, a heading whose argument count changed) stops the sync with an error, and nothing is written.
  - It shows a diff against the current `resume.md` and asks before overwriting. With no terminal to answer from, it refuses. The old file is kept as `data/resume.md.bak` (one copy). Then the filters and dedupe links are re-applied, as with `--score-only`, and every feed job is re-scored. If nothing changed, it doesn't ask, re-filter or re-score. A rebuilt resume that couldn't be scored is never written. If the re-filter or re-score fails after the file is written, the error says to run `--score-only`, because a second sync would find the resume up to date.
  - Every other run warns in one line when a LaTeX file is newer than `resume.md` and the rebuilt text differs. It never syncs on its own.

## Storage & runtime
- Runs on my computer for now (no hosting cost). Built as one Python entry point (`run_feed.py`) so it can move to the cloud later without rewrites.
- SQLite database (one file). Run log table: start/end time, jobs found per source, errors.
- **Settings the run reads (Dec 2026):** the filters (most years a job can require, places, remote, Worth moving for) and the source switches are saved in `app_settings` (`filters`, `sources`, as JSON) and read by every run, `--score-only` and `--sync-resume` included (`job_tracker/targeting.py`). A missing or unreadable value means the default, which is the rule as it was before Settings could change it, so nothing changes until a setting does. A filter changed in Settings starts `--score-only` (after any run that's going), so the lists follow it without collecting. Every re-filter records which `filters` text it used (`filters_applied`); while that differs from the saved filters (the tab that saved them closed before its re-score could start, say), the dashboard starts the re-score itself once nothing is running, once per change. That also covers a change sent as the page unloads (a reload or a closed tab), which the dashboard saves with a beacon. A re-score's output goes to `data/logs/last-rescore.log`, so the last Refresh's log is kept. `--score-only` works the filters and dedupe out first and writes them in one short transaction, so the dashboard's saves aren't blocked while it runs (a collect run still holds its write for the whole sorting step).
- `run_feed.py --score-only` re-applies the filters and dedupe links to every stored job before scoring, so a changed rule takes effect without collecting. It checks that the resume loads first, so a failed run changes nothing. It doesn't count misses or close listings; only a collect run does that (Dec 2026).
- **The run's log (Dec 2026):** the scoring model loads from the local cache without asking the Hugging Face Hub (only the first run ever downloads it, and says so in one line). Its own lines (the Hub's request lines, the "unauthenticated requests" warning, the device and loading lines, the weights progress bar) show only with `--verbose`.
- Daily schedule via the OS scheduler (cron or launchd), plus a **Refresh** button in the UI that triggers a run and shows progress.
- **Refresh and the daily run (Dec 2026):**
  - **One at a time.** Every command that writes (a collect run, `--score-only`, `--sync-resume`) holds a lock (`data/run.lock`) while it runs. A second one stops at once with exit code 3 and "a run is already going (started 7:02 AM)". `--dry-run` writes nothing and needs no lock. `--sync-resume` takes the lock only after you've answered its question, so a prompt left open never blocks Refresh or the daily run. The OS frees the lock when the process ends, however it ends.
  - **Progress.** While it holds the lock, a run keeps `data/run-progress.json` up to date: the stage (boards "23 of 79", Indeed, boards found on Indeed, sorting and filtering, scoring), when it started and its pid. When it ends, the file says how (exit code, run id). The dashboard reads that file; a "running" file whose process is gone (or whose pid now belongs to something other than `run_feed.py`) is a run that crashed.
  - **Refresh** (in the top bar; Settings has no run button of its own since Dec 2026) starts `run_feed.py` in the background, with its output in `data/logs/last-refresh.log` (overwritten each time). When a run ends, whoever started it, the lists reload (keeping your scroll position) and a toast says how it went. If a run is already going, Refresh says so instead of starting another. There's no Stop button. The dashboard listens on 127.0.0.1 only (`npm run dev` / `npm start`), because it can start runs and change the schedule.
  - **Daily run:** a launchd LaunchAgent (`~/Library/LaunchAgents/local.job-tracker.daily.plist`) runs `run_feed.py --db <the database>` at 7:00 by the Mac's clock, which is Arizona time while the Mac is set to America/Phoenix (turning it on warns otherwise). If the Mac is asleep at 7, it runs when it wakes; if it's off, that day is skipped. Output is appended to `data/logs/daily.log`. Turn it on or off with `run_feed.py --schedule on|off` (`status` shows it), or with the switch in Settings, which runs the same command. Only that one file is ever written or removed. Turning it on again with the same file changes nothing; if loading a new one fails, the old one stays. `uv` is named by its PATH entry, so a Homebrew upgrade doesn't break it. With `JOB_TRACKER_AGENTS_DIR` set (tests), the file goes there and launchd is never told.
  - **Overnight tailoring (Dec 2026):** the plist runs `run_feed.py --daily`. After the collect run has let go of the run lock, and only if it exited 0 (some boards not answering still counts), `--daily` starts `python -m tailor --batch --trigger daily` when Settings' `tailor_batch` (`{"on": bool, "count": 0–15}`, on and 5 by default) says so. Refresh, `--score-only` and `--sync-resume` never tailor. A daily run that failed, or stopped because another run was going at 7 (exit 3), tailors nothing and logs why. launchd starts it with a bare PATH, so the plist's PATH also names the folders `claude` and `xelatex` were in when it was written (turning it on warns if either is missing). A plist from before this has no `--daily`: `--schedule status` says it's out of date, and `--schedule upgrade` rewrites it, keeping its `--db`; the dashboard's Settings page runs that by itself, once per server start. Writing or removing the plist (on, off, upgrade, the Settings switch) is refused while a check or a tailor run is going, because unloading it would stop that run. The batch is specified in TAILORING_SPEC.md §5.
  - **Last run per source:** Settings shows when the last run finished and, for each source, whether it worked, how many of its boards didn't answer (naming up to 3, with the error), or that it wasn't checked. A source switched off says "Off: not checked".

## App (dashboard)
- Next.js + TypeScript + Tailwind + shadcn/ui, reading the same SQLite DB.
- Python handles collection/scoring; Next.js handles UI and kicks off runs.

### Layout (superseded: see DESIGN.md)
> **Final design decisions live in [`DESIGN.md`](DESIGN.md), and they override this Layout section and the Screens section below.** The app uses Direction 1 (a calm home that drills into full pages, top bar / bottom tabs, no side panel and no kanban). The text below is the original starting proposal, kept for history only.

Build the layout shell and design first, using placeholder data. Then connect each page one at a time.
- Slim left sidebar (Linear/Notion style) with **Feed**, **Pipeline**, **Settings**. A top bar with search, Refresh and the theme toggle.
- Clicking a job opens a side panel from the right, so the list stays visible. Score, status and the primary action go at the top of the panel. Later, it will also show the tailored resume and cover letter.
- No analytics or charts page in v1.

### Screens (superseded: see DESIGN.md)
> Overridden by [`DESIGN.md`](DESIGN.md): the screens are Home, New matches, Worth moving for (Dec 2026), To apply, Applications, the Job page and Settings. Original proposal below, for history only.

1. **Feed.** Works like an inbox: a ranked list with arrow keys to move, S to save and X to skip. It has a New badge, Software / Data / All filters, remote vs local, posted within, min score, source, and search.
2. **Pipeline.** A kanban board (Saved, Applied, Interviewing, Offer, Closed) with the applied date recorded.
3. **Settings.** Sources (the company list, ATS, jobs found, last checked, errors, add/remove, run history, pending discovered boards), Filters and Resume.

## Review team (Claude Code subagents)
Three subagents live in `.claude/agents/`, and the rules are in `CLAUDE.md`: **designer** (proposes 3 layout directions as clickable mockups before UI is built, records Kumal's pick in `DESIGN.md`, then reviews every UI change against it), **tester** (tests and clicking through the app) and **code-reviewer** (diff review for bugs, maintainability and security). The tester and code reviewer only report problems. The designer writes only mockups and DESIGN.md. Kumal has final say on design. Every step goes build → review → fix → report → wait for Kumal.

## Design
Goal: looks like a professional product designer made it — clean, neat, consistent.
- **Light and dark mode** with a toggle; default follows the system.
- Dark: near-black background, one bold accent colour for headings/highlights/active states. Light: white/off-white background, same accent used sparingly (no loud colour blocks on white).
- **Compact** density (it's a dashboard for scanning many jobs), but clear spacing between groups.
- **Big, bold page headings** with strong contrast against body text (Apple App Store "Today" style).
- Soft, rounded corners on cards and buttons.
- Outlined icons (e.g. `lucide-react`); active nav item filled / in accent colour.
- Subtle motion only: hover states and a small scale on button press. Nothing flashy.
- **Design system before screens:** one font (Geist or Inter), a fixed spacing scale, a type scale, a small palette defined as CSS variables/tokens. Every screen uses only these tokens and shadcn/ui components. No one-off colours or magic numbers.
- Build a `/styleguide` page showing tokens and components in both modes.
- Accessible: WCAG AA contrast in both modes, keyboard navigable, visible focus rings.

## Out of scope (v1)
- Auto-apply of any kind.
- Resume tailoring and cover letters: specified separately in [TAILORING_SPEC.md](TAILORING_SPEC.md). Phase 1 (the resume, `python -m tailor`, the job page's Tailor button, and overnight tailoring of the top new matches) is built (Dec 2026); cover letters are phase 2.
- LinkedIn, ZipRecruiter, Glassdoor.
- Cloud hosting, accounts/login, mobile app.
- Weekly email summary (later).

## Open questions
- Resume file: `data/resume.md`, the tech version (Markdown), rebuilt from the LaTeX resume with `--sync-resume` (see Pipeline → Resume sync).
- Accent colour: chosen from 3 candidates shown on `/styleguide`; stored as a single token so it's easy to change.
- Project folder: `~/Projects/job-tracker` (separate from the old `~/Projects/job-hunt`).
- Workday support: phase 2, after v1 is solid.

## Working rules for Claude Code
- Before each phase, read this spec, propose a short plan, and wait for my "go".
- Flag scope creep immediately instead of quietly expanding.
- Ask me rather than guessing on anything ambiguous; state assumptions.
- Never delete data or the database without explicit confirmation.