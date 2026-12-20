# Design decisions

Status: **Direction 1 chosen** (round 5, Dec 2026) and **final**. This file overrides the Layout and Screens sections of SPEC.md.

Built as the real app shell (Dec 2026): routes `/`, `/new`, `/to-apply`, `/job/[id]`, `/applications`, `/settings`, plus `/styleguide` (every token and core component in light and dark, reference only). The tokens live in `web/app/globals.css`; shared components in `web/components/app/`.

## The chosen direction: 1, "Calm home that drills into pages"

Why: it was calm without hiding anything. The home has a handful of blocks, and each block leads to a full page. Kumal preferred whole pages to a side panel. Two fixes made it the pick: "Save & next" stepping on the job page (no more going Back), and Direction 2's Applications page.

**Core principle: calm, not crowded.** Everything is reachable, but not all at once. A page shows the top 5–10 items and a "Show all 53" link. Never dump a full list on the home.

### Layout and pages
| Page | Route | What's on it |
|---|---|---|
| Home | `/` | Date line (the date only; the last-checked time lives by Refresh) + heading + one plain sentence ("53 new matches to decide on, 6 to apply to, and next up: …"). 4 blocks: lifecycle numbers (New matches, To apply, Applied, Interviewing, Offer; each a link); Best new matches (top 5, Save/Skip); To apply (newest 3, Mark as applied); Where your applications stand (timeline, 6 furthest along). |
| New matches | `/new` | List 10 at a time ("Show 10 more"), Role filter in the header (see below). Side column: Older, Below your cutoff and Skipped, three collapsible sections (see below). No line about hidden jobs; search (⌘K) still finds them. |
| To apply | `/to-apply` | Cards (2–3 columns wide, 1 on phones): why it matched, when saved, next step, **Mark as applied** + Open posting; ⋯ menu for "Move back to New matches" / "Not interested · skip it". The Home To apply block's rows have the same ⋯ menu. |
| Applications | `/applications` | From Direction 2 (see below). |
| Job | `/job/<id>?from=<list>` | Full page: step bar, title, status, progress steps, an action card for the current status, Why it matched, Check this first, About the job. |
| Settings | `/settings` | What to look for (filters + score cutoff), Untouched jobs (aging), Where jobs come from, Your resume. Each shows a live "Right now: …" count. |

- **Navigation:** at 1024px and up, a top bar with Home · New matches · To apply · Applications · Settings, plus Refresh, Search (⌘K or /) and the theme toggle. Search looks like a search field ("Search jobs…", ⌘K on the right): a fixed width from 640px, its natural width at 1024px so the nav fits on one line, and wide from 1280px; icon-only below 640px. Below 1024px, a bottom tab bar with the same five items. The active item is filled in the accent colour. Search is 192px wide from 1280px and 288px from 1536px, with its ⌘K hint from 1280px (the nav needs the room at 1024px), so the top bar fits on one line at every width. Icon-only, Refresh and Search are 36px squares, like the theme toggle.
- **Refresh (Dec 2026):** an outline button with an outlined `RefreshCw` icon, just before Search, on every width (the top bar shows at every width; only its nav moves to the bottom tabs below 1024px). It reads "Refresh" from 1536px and is icon-only below that, with the label for screen readers. A tooltip below it says "Refresh · last checked 7:02 AM", or the progress while a run is going. The button keeps its width when "Refresh" becomes "Refreshing…" (it is always as wide as "Refreshing…"), and the icon and label sit together in the middle of it, so there is no empty gap on one side. The "Checked 7:02 AM" text beside it (from 1280px; muted, text-sm, one line, centred on the controls) shows the progress while a run is going. At 1280px the longest stage name ("Adding boards found on Indeed") is cut with "…"; the tooltip has it in full.
  - **While a run is going:** the icon spins (it stays still with reduced motion) and the label reads "Refreshing…". The "Checked…" text (from 1280px) and the tooltip show the stage ("Checking boards · 23 of 79"); below 1280px the spinning icon is what shows a run, with the stage in the tooltip. There's no progress bar. Only that text and the tooltip change during a run; the page below doesn't redraw. Clicking again doesn't start a second run: the toast says "Already refreshing · started at 7:02 AM".
  - **When it ends,** whoever started it (Refresh, the daily run, the terminal), and even if it started and finished while the tab sat open (the app checks every 30s while visible, every 2s during a run, and when you come back to the tab), the lists reload where you are (the job you were looking at stays in the same place on screen, even when new matches land above it; if it left the list, the page keeps its scroll position; scrolling yourself meanwhile always wins) and a toast says how it went: "Refreshed · 12 new matches [Open New matches]" (counting jobs that weren't in the lists before and are now in New matches), "Refreshed · no new matches", or "Re-scored · lists are up to date" after a re-score. A run this tab didn't start (the daily check, the terminal) says "Check finished · …" instead of "Refreshed". The detail line says "Finished at 7:09 AM", or "Some boards didn't answer · see Settings" (with an "Open Settings" link when there are no new matches to link to). A failed run gets a warning toast: "Refresh didn't finish · the run was stopped before it finished" ("The check didn't finish" for one started elsewhere). There's no Undo, because a run can't be undone.
- **Width and density:** full width, compact rows, rounded-3xl cards, generous gaps between blocks, no empty table-like stretches.
- **How detail is revealed:** drill-down only. Every number, block title and "Show all" link opens its page. A "See all" / "Show all" link with a count is hidden when the count is 0 (no "See all 0"); a block with nothing in it also drops its count note ("Your 0 furthest along…"). Every row opens the job page. Applications are filtered through the URL (`?stage=interviewing`).
- **Whole-row click:** a job row or card opens its job page when you click anywhere on it, not just the title (New matches, Older, Below your cutoff, Skipped, Home's Best new matches and To apply, the To apply cards). It's still one link per row, so Tab and screen readers meet the title once; the row's buttons, ⋯ menu and chips work on their own. The row gets the hover tint and the title underlines. The Applications timeline isn't a clickable row (its bars and stage links stay as they are).

### New matches: side column
- Three collapsible sections, in this order: **Older**, **Below your cutoff**, **Skipped**. Each starts collapsed (unless a link points at it, like Back to Older → `#older`).
- The whole header is the toggle: the title, its count as a small badge with a gap before it, and a chevron on the right. The note, the list and any extra (Below your cutoff's "Change cutoff", an outline button) show only when it's open. Older keeps its note ("…They stay here until day 14.").
- Skipped rows have a ⋯ menu with "Move back to New matches" instead of a visible button.

### New matches: Role filter
- Every job has exactly one role family. The filter narrows the list; it never changes the order. The score does the ranking.
- **Control:** a single-select shadcn Select in the page header aside, labelled "Role" for screen readers. The trigger reads "All roles" by default, or the chosen family ("AI & ML"), with an outlined chevron. Compact size, same height as the other header controls. At 390px it sits on its own line under the heading.
- **Options,** in this order, each with its count of new matches on the right in muted text: All roles · Software · Web · Mobile · AI & ML · Data · DevOps & cloud · QA & testing · Security · IT & systems · Solutions & support · Product & platform. A family is hidden only when it has nothing in New matches or the side column, so you can still filter Older or Skipped by it; the count shows new matches and may be 0. The selected one shows a check.
- **URL:** `?family=<key>` (`software`, `web`, `mobile`, `ai_ml`, `data`, `devops_cloud`, `qa`, `security`, `it_systems`, `solutions_support`, `product_platform`). All roles has no `family` value. Choosing an option replaces the URL, it doesn't add a history step.
- **Side column too:** the filter also narrows Older, Below your cutoff and Skipped, and their counts. Stepping from one of them keeps the family (`?from=older&family=data`). The option counts stay counts of new matches.
- **Unknown `?family=` value:** treated as All roles, and dropped from the URL.
- **Known family with no jobs** (e.g. an old link): the trigger still shows that family, and the list says "No new AI & ML matches right now." with a "Show all roles" link (it replaces the URL too).
- **Words with a family chosen:** the header sentence says "12 jobs in AI & ML found today…", the main block "AI & ML roles, best match first", and each side-column note ends "AI & ML roles only."
- **Settings stays out of it.** Families aren't something you can turn on or off, so "What to look for" doesn't list them.

### Job page: working through a list
- The list you came from is in the URL (`from=new|older|below|skipped|to-apply|applications|closed`). The list's order is frozen when you arrive, so after Save or Skip, "next" is still the job that came after this one.
- The Role filter carries into stepping (`&family=ai_ml`): you only step through what you were viewing, the counter says so ("3 of 12 in New matches · AI & ML"), and Back returns to the filtered list.
- The step bar shows "← Back to New matches", then Previous · "**3** of 53 in New matches" · Next. Below 1024px the list's name ("in New matches · AI & ML") sits on a second, smaller line under "3 of 53", so the filter is always named.
- Keys: ← / → or K / J step through the list. On a new job, **Save & next** (S) and **Skip & next** (X). Stepping through To apply, a saved job gets **Mark as applied & next** (A), with the same counter and end-of-list page. The keys are shown on the buttons, never in a legend. Shortcuts never fire while you're typing, in a menu, or in a dialog.
- At the end of the list: a calm "That's all 53" page with a tally and links: Back to the list, Go through the ones left, Go to To apply.

## Lifecycle and words
New → **To apply** → Applied → Interviewing → Offer, or Closed / Skipped. "To apply" is the one word for saved jobs. Section names say exactly what's in them.

- **Every action says what happened and where the job went** in a toast whose icon, text and buttons are centred on one line (they wrap on phones), with Undo (button and ⌘Z), e.g. "Saved · moved to To apply [Open To apply] [Undo]". There's no link after an Undo, because the job is back where you are. After Undo, keyboard focus goes to that job's title (or the toggle of the collapsed section it went back to, or the page heading); with ⌘Z it moves only if focus was lost.
- **Every action is saved** to the database and survives a reload. If a save fails, the job goes back where it was and the toast says so with a warning icon: "Couldn't save · the database is busy with a run · it's back in New matches". No Undo or link on it.
- **Mark as applied** is the filled accent button and is always visible on a saved job.
- **"Did you apply?" check-in:** Open posting remembers the click. When you come back, a card asks "Did you apply to <role> at <company>?" with Yes, applied / Not yet / Ask later. Yes moves the job to Applications, dated today. A job you opened but never answered about keeps an "Opened Dec 18, not marked applied" chip.
- **Aging:** an untouched new job stays in New matches ("found today or in the past 2 days"). After 3 days it moves to Older ("Found 5 days ago · moved to Older"). After 14 days it's hidden; search still finds it. Both numbers are editable in Settings, and the headings follow them.
- **Score cutoff:** one rule. Untouched jobs scoring below 60 are kept out of the lists. Change it in Settings; New matches shows the count and a "Change cutoff" link.
- **Flags** show their actual text, e.g. "Asks for 5+ years of professional experience". "No salary listed" is written in the meta line instead.
- **Reposts** carry a warning chip with what you did and when: "Already applied Nov 20", "Already saved Dec 2" or "Dismissed Dec 3". An applied or saved one can only be skipped (its job page links to the earlier record). A dismissed one can be saved again.
- **About the job** shows the posting's own description as plain paragraphs. "What you'd do" and "What they want" appear only when there's something to list.
- **Settings, What to look for (Dec 2026):** every control works and is saved; there are no "Not used yet" notes. The resume's "Replace" is still disabled, with a muted "Coming later: …" line under it, until resume upload is built.
  - **Most years a job can require:** a shadcn Select in a bordered row (label and a muted line, "Only required years count. Years a job prefers just lower its score."): No limit (default) · Up to 5 years · Up to 3 years · Up to 1 year. From 640px the control stays on the right of the row and the hint wraps (the same for the Untouched day boxes); on phones it sits under the text. A limit stored by hand ("Up to 2 years") shows as an extra choice. It replaced the "0–1 / 1–3 / 3–5 years" chips, which never matched what the run does (Kumal, Dec 2026).
  - **Where:** Phoenix metro, Tucson and Prescott as outline toggle chips (rounded-full, the 36px control size, 8px gap). On: accent border, tint and text with an outlined check, a slightly stronger tint on hover. Off: muted text with the map pin. Below them, **Include remote jobs (US)** with a switch. With every place and remote off, a warning-coloured line says "Nothing can pass these filters: turn on a place or remote jobs."
  - **A change** is saved once the controls have been still for 1 second (or at once when you leave the page: another page in the app saves it normally; a reload, a closed tab or a typed address sends it as a beacon to `/api/settings/filters`, same origin only, and its re-score starts on your next visit), one save at a time, with a toast ("Saved · re-scoring your matches"), then re-filters and re-scores without collecting (after any run that's going), ending with the usual "Re-scored · lists are up to date" toast ("Re-scoring didn't finish" if it fails). A failed save puts the controls back with a warning toast, unless a newer change is already waiting.
  - **Right now:** 12px under the filters (they're one group; Score cutoff follows 24px below), "Right now: **568** untouched jobs pass these filters." While a change is being saved or re-scored, a small spinning icon (still with reduced motion) and "Re-scoring your matches… Before the change, **568** untouched jobs passed." Afterwards, "Right now: **331** untouched jobs pass these filters (was 568)." ("(no change)" if it's the same). If the saved filters still aren't applied (the re-score failed), it adds "That count is from before your last change, which applies on the next check." The cutoff's own "Right now" line stays at the end of the card. While a re-score runs, it and the Untouched jobs line say "Right now: updating once the re-score is done." instead of a count, because the lists are half done until scoring ends. "Re-scoring" is the word for this everywhere (top bar, line, toasts); "check" means collecting.
- **Settings, Untouched jobs:** the aging days are editable (and saved). The day boxes are plain, centred number fields with no spinner arrows that take digits only; ↑ / ↓ step by 1, Home / End jump to the lowest and highest, and phones get the number keypad.
- **Settings, Where jobs come from (Dec 2026):**
  - The sentence at the top says when the last check finished and how many postings it found ("Last checked today at 7:02 AM: 13,185 postings found", plus "(1,112 from the sources that are on)" while some are off), adds a warning sentence if that check didn't finish, and says "Not checked yet" before the first one.
  - Each source row's last line says how it did: a green outlined check with "**412** found · all 49 boards answered" ("the search worked" for Indeed); a warning-coloured outlined triangle with "**380** found · 3 of 49 boards didn't answer" (the count leads in every state) and up to 3 "Board: error" lines below it in muted text, indented to the text past the icon ("and 4 more"). Icons sit at the first line when the text wraps; "None of the 4 boards answered"; or "Not checked on the last run".
  - **Source switches (Dec 2026):** each row's switch works ("Check Lever" for screen readers). Off, the row's last line says "Off: not checked", and a toast says "Lever off · skipped from the next check" (detail "Jobs it already found stay in your lists"); on again, "Lever on · included in the next check" ("Use Refresh to check it now"). No re-score: it changes only what the next check reads. The last source that's on can't be switched off: its switch is disabled, with a muted "Indeed is the only source on, so it stays on." under the list. A board source with no boards says "No boards yet: nothing to check". Indeed's row says which searches the filters leave ("Search: tech roles near Phoenix (remote jobs are off)", or "Not searched: Phoenix metro and remote jobs are both off").
  - **Switches** (every one, Dec 2026): in light mode an off switch's track is muted-foreground at 40%, so it reads against the card (the old input-colour track was too faint).
  - Below the list, a row like the source rows: **Check every morning**, with a working switch and one line under it ("On: at 7:00 AM Arizona time, on this Mac. If it's asleep then, it checks when it wakes." / "Off: nothing checks on its own. Use Refresh to check."). It says "Arizona time" only while the Mac is set to America/Phoenix; otherwise "by this Mac's clock", plus a warning-coloured line naming the Mac's time zone.. Changing it shows a toast ("Daily check on · every morning at 7:00 AM", detail "On this Mac · if it's asleep at 7:00, it checks when it wakes").
  - **No run button in Settings (Dec 2026):** Refresh in the top bar is the one way to start a check. When nothing has been checked yet, the line above the list says "Not checked yet. Use Refresh to find your first jobs."
- **Empty lists** ("You're caught up") end with "The next daily check is at 7:00 AM." when the daily check is on, and "Use Refresh to check for more." when it's off.
- **Pay** is always shown as a yearly range; hourly, daily, weekly or monthly pay is converted (hourly × 2080 hours, daily × 260 days). Decided Dec 2026.
- **Long descriptions** are shown in full, with no "Show more" toggle. Decided Dec 2026.
- **Unknown job links** return a real 404 and show the plain "We couldn't find that page" view, outside the app shell.

## Palette, tokens, taste
- **One fixed palette** (the tokens in `web/app/globals.css`; shown on `/styleguide`), no switcher. One accent (violet), used for primary buttons, the active nav item, links, the Today marker and page headings in dark mode. Page headings use the normal text colour in light mode.
- **Stage colours** (To apply slate, Applied blue, Interviewing amber, Offer green, Closed grey) always appear next to their word. Amber and green are softened in dark mode. Text keeps WCAG AA in both modes.
- **Controls (Dec 2026):** one size for every control: 36px tall, 12px side padding, an 8px gap and 16px icons. That covers top-bar Refresh, Search and the theme toggle, the Role dropdown, the ⋯ row menus, the job page's Close… menu, header and form buttons, and text fields. It's the default (and `lg`) size of the shadcn Button, Select and Input, so new controls get it for free. Square icon buttons are 36×36. Row actions (Save, Skip, Mark as applied, Open posting, the side column's Save / Skip) stay compact on purpose.
- **Menus (Dec 2026):** every dropdown (⋯ row menus, Close…, the Role list) uses the same items: 12px side and 8px top/bottom padding, an 8px gap, 6px padding inside the menu. A menu is as wide as its longest item (at least 224px), so items never wrap.
- **Score in a row** is centred vertically against the row's text (New matches, Home Best new matches, To apply cards).
- **Empty states** are centred, with balanced line breaks so no word sits alone on the last line.
- **Timeline axis:** the start date, month names and Today pill share one centre line, with equal space above and below, so Today never touches the line under the axis.
- **Tokens and shadcn/ui only:** no hex colours, no arbitrary values. Big black headings, soft rounded corners, outlined lucide icons (the active one filled), subtle hover and press motion that respects reduced motion. Light and dark mode, works at 390px.

## Taken from Direction 2
- **The Applications page.**
  - A clickable stage split (Applied · Interviewing · Offer, each sized by its count) sits above the timeline.
  - The timeline is grouped by stage, furthest along first. Closed is collapsed at the bottom.
- **Timeline bar style,** used on the home block too.
  - One bar per application, from the day you applied to Today. Past stages are faded; only the current stage is solid.
  - The timeline ends at Today and always shows the last 6 weeks (no zoom for now). Older bars are clipped and say "Applied since Oct 6".
  - Every bar names its current stage, inside the bar or just before it, never past Today. No legend.

## Rejected
- **Direction 2 (overview + side panel):** a long list in a half-width panel crowds, and you lose your place in a different way. Kumal preferred whole pages.
- **G / H / I:** far too busy; too much on screen at once.
- **F (Briefing):** not picked when Kumal narrowed to D and E in round 3 (put on hold), then deleted in round 4. No specific reason was recorded.
- **D / E:**
  - D's look was the visual standard, but its Today page was table-like with empty stretches.
  - E's applications chart and timeline were the right idea, but E needed a "how to read it" legend and was noisy.
- **A–C:** first-round explorations, replaced by D/E/F.

## Decided (Dec 2026, were open questions)
- **Filter carries into stepping:** the Role filter on New matches carries into Save & next. Stepping stays within what you're viewing.
- **Eleven role families (Dec 2026):** the All / Software / Data toggle became a Role dropdown with eleven families, because twelve options don't fit a toggle at 390px. Single-select, so the URL and stepping rules stay as they were. Kumal confirmed: it narrows the side column too, and choosing a role replaces the URL (no extra Back step).
- **To apply stepping:** yes. A saved job opened from To apply gets "Mark as applied & next" (A), with the same stepping and counter.
- **Timeline window:** the last 6 weeks, fixed. No zoom yet; revisit once there are months of history.
- **UI fixes from Kumal's hands-on check (Dec 2026):** a ⋯ "Move back to New matches" menu on the Home To apply rows and on Skipped rows (the visible Move back button became the menu); toast buttons centred vertically; padding on the Role dropdown's trigger and options; the side column's hidden-jobs line dropped, and its sections are clean collapsibles with count badges; whole job rows clickable (not the Applications timeline); no spinner arrows on the Settings day boxes; a wider search bar.
- **Job titles stay in the normal text colour.** The accent goes only on page headings, and only in dark mode.

- **UI polish from Kumal's second hands-on check (Dec 2026):** one 36px control size; Refresh's icon and label centred; roomier menu items, the same in every menu; scores centred in their rows; the Home empty state's lines balanced; no "See all 0" (and no "Your 0 furthest along" note); the timeline's Today label given clean spacing; the Home date line shows the date only.
- **Refresh and the daily check (Dec 2026):** Kumal chose a working "Check every morning" switch in Settings (as well as `run_feed.py --schedule on|off`), and a toast count of jobs first found in the run that now show in New matches. Built straight into the approved design, with no mockup round.
- **Refresh fixes from Kumal's real-run check (Dec 2026):** the top bar no longer flickers during a run (each 2s check redrew the whole page; now only the progress bits change, and the bar glides between counts; the bar was later removed, see No run bar); the page stays on the jobs you were looking at when the lists reload after a run (it had jumped to the top); "Check all sources now" left Settings, because it did the same as Refresh.
- **No run bar (Dec 2026):** Kumal removed the 2px progress bar along the bottom of the top bar. The spinning Refresh icon, the progress text beside it and the tooltip are enough to show a run is going. He chose to leave it like that below 1280px, where the progress text doesn't show.

## Open questions
- None right now.
