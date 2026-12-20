/** Class names shared across the app. All built from the design tokens in app/globals.css. */
import type { Tier } from "@/lib/lifecycle"
import type { Status } from "@/lib/types"

/** Page gutters: full width, compact on phones, roomier on big screens. */
export const shell = "w-full px-4 md:px-8 2xl:px-12"
export const focusRing = "outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
/**
 * The run's progress bar fill: solid accent while boards are counted; a lighter, gently pulsing
 * full line during stages with no count, so it can't be mistaken for "done". The fill glides to
 * each new count over one poll: duration-2000 matches POLL_MS in run-provider.tsx.
 */
export const runBarFill =
  "bg-brand duration-2000 ease-linear data-indeterminate:w-full data-indeterminate:bg-brand/40 data-indeterminate:animate-pulse data-indeterminate:transition-none motion-reduce:animate-none motion-reduce:transition-none motion-reduce:data-indeterminate:animate-none"
/** Small scale on press. Respects reduced motion. */
export const press = "transition-transform active:scale-95 motion-reduce:active:scale-100"
/**
 * Whole-row click: the title link's hit area stretches over its row (which must be `relative`),
 * so the row opens the job page while there's still one link to Tab to and hear.
 */
export const stretchedLink = "after:absolute after:inset-0"
/** Buttons, menus and chips inside a clickable row sit above the stretched link. */
export const aboveRowLink = "relative z-10"
/** A clickable row: positions the stretched link; tinted on hover and while something in it has keyboard focus. */
export const clickableRow = "relative cursor-pointer transition-colors hover:bg-muted/40 has-focus-visible:bg-muted/40"
/** The same for a card: keeps the card's own fill and shows the state on its border instead. */
export const clickableCard = "relative cursor-pointer transition-colors hover:border-ring/60 has-focus-visible:border-ring/60"
/** Small uppercase label above a value ("MATCH SCORE"). */
export const kicker = "text-xs font-bold tracking-widest uppercase text-muted-foreground"
/** Type scale, shared by the components and /styleguide so they can't drift apart. */
export const typeScale = {
  /** Big, bold page heading. Accent only in dark mode. */
  pageHeading: "text-4xl font-black tracking-tighter md:text-6xl dark:text-brand",
  /** A job's title on its page. Always the normal text colour. */
  jobTitle: "text-4xl leading-none font-black tracking-tighter text-balance md:text-5xl",
  bigNumber: "text-4xl leading-none font-black tracking-tighter tabular-nums md:text-5xl",
  blockTitle: "text-xl font-black tracking-tight md:text-2xl",
  sectionTitle: "text-lg font-black tracking-tight",
  lead: "text-base text-muted-foreground md:text-lg",
} as const

/** A soft pill: status words, score tiers, reminders. */
export const chip = "inline-flex h-6 w-fit shrink-0 items-center gap-1.5 rounded-full px-2.5 text-xs font-semibold whitespace-nowrap"

type Swatch = { text: string; fill: string; soft: string }

/** Stage colours. Every one always appears next to its word, so nothing needs a legend. */
export const STATUS_STYLE: Record<Status, Swatch> = {
  new: { text: "text-brand", fill: "bg-brand", soft: "bg-brand/10" },
  saved: { text: "text-stage-saved", fill: "bg-stage-saved", soft: "bg-stage-saved/15" },
  applied: { text: "text-stage-applied", fill: "bg-stage-applied", soft: "bg-stage-applied/15" },
  interviewing: { text: "text-stage-interviewing", fill: "bg-stage-interviewing", soft: "bg-stage-interviewing/15" },
  offer: { text: "text-stage-offer", fill: "bg-stage-offer", soft: "bg-stage-offer/15" },
  closed: { text: "text-stage-closed", fill: "bg-stage-closed", soft: "bg-stage-closed/15" },
  skipped: { text: "text-stage-closed", fill: "bg-stage-closed", soft: "bg-stage-closed/15" },
}

export const TIER_STYLE: Record<Tier, Swatch> = {
  strong: { text: "text-score-strong", fill: "bg-score-strong", soft: "bg-score-strong/15" },
  good: { text: "text-score-good", fill: "bg-score-good", soft: "bg-score-good/15" },
  weak: { text: "text-score-weak", fill: "bg-score-weak", soft: "bg-score-weak/15" },
}
