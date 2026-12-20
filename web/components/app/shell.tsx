"use client"

/**
 * Top bar (1024px and up), bottom tab bar (below 1024px), the "Did you apply?" check-in and the
 * action toast. Same on every page.
 */
import { Bookmark, ChartNoAxesGantt, House, RefreshCw, Search, Settings, Sparkles, type LucideIcon } from "lucide-react"
import Link from "next/link"
import { usePathname } from "next/navigation"
import { Suspense } from "react"

import { ThemeToggle } from "@/components/theme-toggle"
import { Button } from "@/components/ui/button"
import { Kbd } from "@/components/ui/kbd"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { ProgressIndicator, ProgressRoot, ProgressTrack } from "@/components/ui/progress"
import { homeOf, isCurrentPage, ROUTES } from "@/lib/routes"
import { cn } from "@/lib/utils"

import { ActionToast } from "./action-toast"
import { CheckInPrompt } from "./check-in"
import { useLifecycle } from "./lifecycle-provider"
import { useRun, useRunProgress } from "./run-provider"
import { SearchProvider, useSearch } from "./search"
import { StepMemoryProvider } from "./step-memory"
import { focusRing, press, runBarFill, shell } from "./styles"

export const NAV: { href: string; label: string; short: string; icon: LucideIcon }[] = [
  { href: ROUTES.home, label: "Home", short: "Home", icon: House },
  { href: ROUTES.newMatches, label: "New matches", short: "New", icon: Sparkles },
  { href: ROUTES.toApply, label: "To apply", short: "To apply", icon: Bookmark },
  { href: ROUTES.applications, label: "Applications", short: "Applications", icon: ChartNoAxesGantt },
  { href: ROUTES.settings, label: "Settings", short: "Settings", icon: Settings },
]

export function Shell({ children }: { children: React.ReactNode }) {
  return (
    <StepMemoryProvider>
      <SearchProvider>
        <TopBar />
        <div className={cn(shell, "empty:hidden")}>
          <CheckInPrompt className="mt-4" />
        </div>
        <div className="flex flex-1 flex-col pb-24 lg:pb-0">{children}</div>
        {/* Each piece that reads the URL sits in its own Suspense boundary, so the rest prerenders. */}
        <Suspense fallback={<BottomTabs pathname={null} />}>
          <WithPathname>{(p) => <BottomTabs pathname={p} />}</WithPathname>
        </Suspense>
        <Suspense>
          <WithPathname>{(p) => <Toast pathname={p} />}</WithPathname>
        </Suspense>
      </SearchProvider>
    </StepMemoryProvider>
  )
}

function WithPathname({ children }: { children: (pathname: string) => React.ReactNode }) {
  return children(usePathname())
}

function Toast({ pathname }: { pathname: string }) {
  return (
    <ActionToast
      // Above the phone tab bar; never over the step bar at the top of a job page.
      className="bottom-20 lg:bottom-6"
      link={(a) => {
        if (a.link) return isCurrentPage(a.link.href, pathname) ? null : a.link
        // Only after a real move: an Undo puts the job back where you just saw it.
        if (!a.undoable) return null
        const to = homeOf(a.to)
        return isCurrentPage(to.href, pathname) ? null : { label: `Open ${to.label}`, href: to.href }
      }}
    />
  )
}

const isActive = (href: string, pathname: string | null) => !!pathname && (href === ROUTES.home ? pathname === href : pathname.startsWith(href))

function TopBar() {
  const { open } = useSearch()
  return (
    <header className="sticky top-0 z-30 border-b bg-background/85 backdrop-blur">
      <div className={cn(shell, "flex h-14 items-center gap-3")}>
        <Link href={ROUTES.home} className={cn("rounded-md text-lg font-black tracking-tight whitespace-nowrap", focusRing)}>
          Job Tracker
        </Link>
        <Suspense fallback={<TopNav pathname={null} />}>
          <WithPathname>{(p) => <TopNav pathname={p} />}</WithPathname>
        </Suspense>
        <div className="ml-auto flex min-w-0 items-center gap-1">
          {/* From 1280px. One line, centred on the controls; a long run stage is cut with "…" at 1280–1535px (the tooltip has it all). */}
          <RunLabel />
          <RefreshButton />
          {/* Looks like a search field; opens the search dialog. 192px from 1280px and 288px from 1536px, natural width at 1024px so the nav fits, icon-only on small phones. */}
          <Button
            variant="outline"
            onClick={open}
            className={cn("ml-2 w-9 bg-card px-0 font-normal text-muted-foreground sm:w-48 sm:justify-start sm:px-3 lg:w-auto xl:w-48 2xl:w-72", press)}
            aria-keyshortcuts="Meta+K Control+K /"
          >
            <Search aria-hidden />
            <span className="hidden flex-1 text-left sm:inline">Search jobs…</span>
            <span className="sr-only sm:hidden">Search all jobs</span>
            {/* From 1280px only: at 1024px the nav needs the room. */}
            <Kbd className="hidden xl:inline-flex">⌘K</Kbd>
          </Button>
          <ThemeToggle />
        </div>
      </div>
      <RunBar />
    </header>
  )
}

/** "Checked 7:02 AM", or the run's stage while one is going. The only top-bar text that changes on each poll. */
function RunLabel() {
  const { lastRun } = useLifecycle()
  const { running, starting } = useRun()
  const { progressText } = useRunProgress()
  return (
    <span className="hidden min-w-0 truncate text-sm text-muted-foreground tabular-nums xl:block">
      {running || starting ? (progressText ?? "Starting the check") : `Checked ${lastRun.time}`}
    </span>
  )
}

/** The Refresh tooltip's words: where a run is, or when the last check was. */
function RefreshTip({ busy }: { busy: boolean }) {
  const { lastRun } = useLifecycle()
  const { progressText } = useRunProgress()
  return <>{busy ? (progressText ?? "Refreshing") : `Refresh · last checked ${lastRun.time}`}</>
}

/** Runs run_feed.py in the background; while a run is going it spins, and a click says so. */
function RefreshButton() {
  const { running, starting, start } = useRun()
  const busy = running || starting
  return (
    <>
      {/* Icon-only below 1536px, so the tooltip names it and shows where a run is. */}
      <Tooltip>
        <TooltipTrigger
          render={
            <Button variant="outline" onClick={start} className={cn("ml-2 w-9 bg-card px-0 2xl:w-auto 2xl:px-3", press)} aria-label={busy ? "Refreshing" : "Refresh: check all sources now"} />
          }
        >
          {/*
            The button is always as wide as "Refreshing…" (an invisible copy sizes it), so it keeps its
            width when the label changes; the icon and label sit together in the middle of it.
          */}
          <span className="grid place-items-center">
            <span className="invisible col-start-1 row-start-1 hidden items-center gap-2 2xl:inline-flex" aria-hidden>
              <RefreshCw />
              Refreshing…
            </span>
            <span className="col-start-1 row-start-1 inline-flex items-center gap-2">
              <RefreshCw className={cn(busy && "animate-spin motion-reduce:animate-none")} aria-hidden />
              <span className="hidden 2xl:inline">{busy ? "Refreshing…" : "Refresh"}</span>
            </span>
          </span>
        </TooltipTrigger>
        <TooltipContent side="bottom">
          <RefreshTip busy={busy} />
        </TooltipContent>
      </Tooltip>
      {/* Says once that it started; the toast says how it ended. */}
      <span aria-live="polite" className="sr-only">
        {busy ? "Refreshing. The lists update when it's done." : ""}
      </span>
    </>
  )
}

/**
 * A thin bar along the bottom of the top bar while a run is going: how many boards are done, or a
 * slow pulse. The fill glides to each new count over one poll, so it fills steadily instead of
 * jumping every 2s. Counting and pulsing are separate fills (keyed), so switching between them never
 * slides the bar backwards.
 */
function RunBar() {
  const { running } = useRun()
  const { percent, progressText } = useRunProgress()
  if (!running) return null
  return (
    <ProgressRoot value={percent} aria-label={progressText ?? "Refreshing"} className="absolute inset-x-0 -bottom-px">
      <ProgressTrack className="h-0.5 rounded-none bg-transparent">
        <ProgressIndicator key={percent === null ? "pulse" : "count"} className={runBarFill} />
      </ProgressTrack>
    </ProgressRoot>
  )
}

function TopNav({ pathname }: { pathname: string | null }) {
  return (
    <nav aria-label="Main" className="ml-4 hidden items-center gap-1 lg:flex">
      {NAV.map((n) => (
        <TopLink key={n.href} {...n} active={isActive(n.href, pathname)} />
      ))}
    </nav>
  )
}

/** A top-bar nav item. The active one is filled, in the accent colour. */
export function TopLink({ href, label, icon: Icon, active }: { href: string; label: string; icon: LucideIcon; active: boolean }) {
  return (
    <Link
      href={href}
      aria-current={active ? "page" : undefined}
      className={cn(
        "inline-flex items-center gap-2 rounded-lg px-3 py-1.5 text-sm font-semibold whitespace-nowrap transition-colors hover:bg-muted",
        focusRing,
        press,
        active ? "bg-brand/10 text-brand hover:bg-brand/10" : "text-muted-foreground hover:text-foreground",
      )}
    >
      <Icon className={cn("size-4", active && "fill-brand/25")} aria-hidden />
      {label}
    </Link>
  )
}

function BottomTabs({ pathname }: { pathname: string | null }) {
  return (
    <nav aria-label="Main" className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t bg-background/95 px-1 pt-1 pb-2 backdrop-blur lg:hidden">
      {NAV.map(({ href, short, icon: Icon }) => {
        const active = isActive(href, pathname)
        return (
          <Link
            key={href}
            href={href}
            aria-current={active ? "page" : undefined}
            className={cn("flex min-w-0 flex-col items-center gap-0.5 rounded-lg py-1.5 text-xs font-semibold", focusRing, press, active ? "text-brand" : "text-muted-foreground")}
          >
            <Icon className={cn("size-5", active && "fill-brand/25")} aria-hidden />
            <span className="w-full truncate text-center">{short}</span>
          </Link>
        )
      })}
    </nav>
  )
}
