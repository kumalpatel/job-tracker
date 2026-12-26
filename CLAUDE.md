# Job Tracker

## Project
The job tracker described in `SPEC.md` (read it before every phase). This is a fresh start: never touch `~/Projects/job-hunt` and never reuse its code or approaches.

## Stack
- **Python** — collection, normalizing, dedupe, scoring (`run_feed.py` entry point).
- **Next.js + TypeScript + Tailwind + shadcn/ui** — dashboard, in `/web`.
- **SQLite** — single database file, in `/data`.

## Workflow (every task)
1. **Plan first** and wait for Kumal's "go". Before planning any step, list every SPEC.md and DESIGN.md item the step touches, and flag anything the prompt leaves out or contradicts. Treat SPEC.md and DESIGN.md as the source of truth, not the prompt.
2. **Build in small steps.**
3. **Run the review team:** `designer` (anything visual), `tester` and `code-reviewer`.
4. **Fix what they find.**
5. **Report back:** what changed, how to run it, what to look at, anything you weren't sure about. Then stop — don't start the next step until Kumal says so.

## Design rules
- Use only the design tokens and shadcn/ui components. No one-off colours, spacing or font sizes.
- Support light and dark mode.
- Compact density, big bold page headings, soft rounded corners.
- Outlined lucide icons; the active item is filled or in the accent colour.
- Subtle motion only: hover states, small scale on press.

## Ground rules
- Always ask instead of guessing; state assumptions.
- Flag scope creep immediately instead of quietly expanding.
- Never delete data or files without Kumal's explicit confirmation.
- At the end of every feature, before suggesting commits, update STATUS.md: change the date, describe what shipped under Built and working, and bring Next up in line. Keep it short and factual, and include it in the feature's docs commit. Small fixes only need an update if they make a line in STATUS.md wrong. Never put the companies I'm applying to or skipping, or other personal job search details, in STATUS.md. Naming companies as job sources is fine.
- Git: never run git init, add, commit, push, branch, reset or any command that changes Git history or the remote. Kumal does all Git himself. At the end of every step, list the files changed and suggest one or more conventional commit messages (feat:, fix:, chore:, docs:, test:, refactor:) with which files belong in each.

## Speed
- Parallel designers: when the designer is asked for several directions, start one designer subagent per direction, all running at the same time in the background. Give each the same brief plus its own direction letter and folder. Each one builds only its own mockup. When they're all done, have one designer pass compare the set and write the combined recommendation.
- Run reviewers in parallel: start the tester and code-reviewer together in the background, never one after the other.
- Light checks for mockups: mockups are throwaway, so the tester does a quick pass only (page loads, no console errors, main flow works, no horizontal scroll at 390px, plus the first-time-user walkthrough). Skip edge cases and deep keyboard testing, and skip the code-reviewer for mockup-only changes. Full testing and code review are for real app code.
- Replace, don't accumulate: when Kumal asks for revisions, replace the previous mockups. Don't keep old versions next to new ones; only the current round's mockups should exist (git keeps the history).
- Don't rebuild things that already exist: reuse the shared palette and UI components across mockups instead of each direction writing its own.
