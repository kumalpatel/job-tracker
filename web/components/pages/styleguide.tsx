"use client"

/**
 * Every design token and core component, in a light panel and a dark panel side by side. A
 * reference only: no colour switcher. The panels force their theme with the .light / .dark
 * classes, whatever the page's own theme is.
 */
import { Bookmark, EllipsisVertical, Globe, Inbox, MapPin, RefreshCw, Sparkles, Sun, type LucideIcon } from "lucide-react"
import { useState } from "react"

import { ToastCard } from "@/components/app/action-toast"
import { CheckInCard, OpenedChip } from "@/components/app/check-in"
import { FlagNote, MatchRow, RepostChip, ToApplyRow } from "@/components/app/job-parts"
import { LifecycleProvider, useLifecycle } from "@/components/app/lifecycle-provider"
import { Block, Empty, MoreLink, PageHeader } from "@/components/app/page-parts"
import { NAV, TopLink } from "@/components/app/shell"
import { useReturnSpot } from "@/components/app/settings-spot"
import { JustMoved, LifecycleSteps, Score, StatusChip, TierChip } from "@/components/app/status"
import { kicker, press, shell, typeScale } from "@/components/app/styles"
import { Timeline } from "@/components/app/timeline"
import { WhereChip } from "@/components/app/where-chip"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Kbd } from "@/components/ui/kbd"
import { Slider } from "@/components/ui/slider"
import { Switch } from "@/components/ui/switch"
import type { Job, Status } from "@/lib/types"
import { cn } from "@/lib/utils"

const COLOURS: { group: string; tokens: { name: string; swatch: string; note: string }[] }[] = [
  {
    group: "Surfaces",
    tokens: [
      { name: "background", swatch: "bg-background", note: "Page" },
      { name: "card", swatch: "bg-card", note: "Blocks and cards" },
      { name: "raised", swatch: "bg-raised", note: "Toast, check-in, menus" },
      { name: "muted", swatch: "bg-muted", note: "Quiet fills, hover" },
      { name: "border", swatch: "bg-border", note: "Lines and dividers" },
      { name: "input", swatch: "bg-input", note: "Field borders" },
    ],
  },
  {
    group: "Text",
    tokens: [
      { name: "foreground", swatch: "bg-foreground", note: "Body text, headings in light" },
      { name: "muted-foreground", swatch: "bg-muted-foreground", note: "Secondary text" },
    ],
  },
  {
    group: "Accent",
    tokens: [
      { name: "brand", swatch: "bg-brand", note: "Primary button, active nav, links, Today, dark headings" },
      { name: "brand-foreground", swatch: "bg-brand-foreground", note: "Text on brand" },
      { name: "ring", swatch: "bg-ring", note: "Focus rings" },
    ],
  },
  {
    group: "Score",
    tokens: [
      { name: "score-strong", swatch: "bg-score-strong", note: "85–100" },
      { name: "score-good", swatch: "bg-score-good", note: "70–84" },
      { name: "score-weak", swatch: "bg-score-weak", note: "Below 70" },
    ],
  },
  {
    group: "Stages",
    tokens: [
      { name: "stage-saved", swatch: "bg-stage-saved", note: "To apply" },
      { name: "stage-applied", swatch: "bg-stage-applied", note: "Applied" },
      { name: "stage-interviewing", swatch: "bg-stage-interviewing", note: "Interviewing" },
      { name: "stage-offer", swatch: "bg-stage-offer", note: "Offer" },
      { name: "stage-closed", swatch: "bg-stage-closed", note: "Closed, Skipped" },
    ],
  },
  {
    group: "Feedback",
    tokens: [
      { name: "success", swatch: "bg-success", note: "Done, just moved" },
      { name: "warning", swatch: "bg-warning", note: "Flags, reposts, reminders" },
      { name: "destructive", swatch: "bg-destructive", note: "Errors" },
    ],
  },
]

const TYPE: { name: string; className: string; sample: string }[] = [
  { name: "Page heading · 4xl → 6xl, black (accent in dark)", className: typeScale.pageHeading, sample: "New matches" },
  { name: "Job title · 4xl → 5xl, black", className: typeScale.jobTitle, sample: "Data Analyst" },
  { name: "Big number · 4xl → 5xl, black", className: typeScale.bigNumber, sample: "53" },
  { name: "Block title · xl → 2xl, black", className: typeScale.blockTitle, sample: "Best new matches" },
  { name: "Section title · lg, black", className: typeScale.sectionTitle, sample: "Older" },
  { name: "Lead · base → lg", className: typeScale.lead, sample: "53 new matches to decide on." },
  { name: "Row title · base, bold", className: "font-bold", sample: "Software Engineer, Full-Stack" },
  { name: "Body · sm", className: "text-sm", sample: "Save moves a job to To apply." },
  { name: "Meta · sm, muted", className: "text-sm text-muted-foreground", sample: "Cinder Labs · Remote (US)" },
  { name: "Caption · xs, muted", className: "text-xs text-muted-foreground", sample: "Found 2 days ago · moves to Older tomorrow" },
  { name: "Kicker · xs, bold, caps", className: kicker, sample: "Match score" },
]

const SPACING: { name: string; className: string }[] = [
  { name: "1 · 4px", className: "w-1" },
  { name: "2 · 8px", className: "w-2" },
  { name: "3 · 12px", className: "w-3" },
  { name: "4 · 16px", className: "w-4" },
  { name: "5 · 20px", className: "w-5" },
  { name: "6 · 24px", className: "w-6" },
  { name: "8 · 32px", className: "w-8" },
  { name: "10 · 40px", className: "w-10" },
]

const RADII: { name: string; className: string; use: string }[] = [
  { name: "lg", className: "rounded-lg", use: "Buttons, nav items" },
  { name: "xl", className: "rounded-xl", use: "Fields, toggles" },
  { name: "2xl", className: "rounded-2xl", use: "Toast, inner cards" },
  { name: "3xl", className: "rounded-3xl", use: "Blocks and cards" },
  { name: "full", className: "rounded-full", use: "Chips, bars" },
]

const STATUSES: Status[] = ["new", "saved", "applied", "interviewing", "offer", "closed", "skipped"]

export function Styleguide() {
  useReturnSpot()
  return (
    <main className={cn(shell, "flex-1 pt-6 pb-16 md:pt-10")}>
      <PageHeader title="Styleguide">
        Every token and core component, light on the left and dark on the right. A reference for building pages; the app uses only these.
      </PageHeader>
      <div className="grid items-start gap-6 xl:grid-cols-2">
        <Panel theme="light" />
        <Panel theme="dark" />
      </div>
    </main>
  )
}

/** Each panel gets its own sandbox store, so trying Save or Skip here never touches your real lists. */
function Panel({ theme }: { theme: "light" | "dark" }) {
  const L = useLifecycle()
  const [initial] = useState(() => L.jobs)
  return (
    <LifecycleProvider jobs={initial} today={L.today} lastRun={L.lastRun} aging={L.aging} cutoff={L.cutoff}>
      <PanelBody theme={theme} />
    </LifecycleProvider>
  )
}

function PanelBody({ theme }: { theme: "light" | "dark" }) {
  const L = useLifecycle()
  const pick = (test: (j: Job) => boolean) => L.jobs.find(test)
  const match = pick((j) => j.status === "new" && j.flags.some((f) => f !== "No salary listed") && !j.repostOf) ?? L.lists.newMatches[0]
  const repost = pick((j) => !!j.repostOf && j.status === "new")
  const saved = L.lists.toApply[0]
  const closed = L.lists.closed[0]
  const apps = L.lists.applications.slice(0, 3)
  const h = (s: string) => `${theme}-${s}`

  return (
    <section aria-labelledby={h("title")} className={cn(theme, "flex min-w-0 flex-col gap-8 rounded-3xl border bg-background p-5 text-foreground md:p-6")}>
      <h2 id={h("title")} className="text-2xl font-black tracking-tight">
        {theme === "light" ? "Light" : "Dark"}
      </h2>

      <Group title="Colour">
        <div className="flex flex-col gap-5">
          {COLOURS.map((g) => (
            <div key={g.group}>
              <p className={kicker}>{g.group}</p>
              <ul className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                {g.tokens.map((t) => (
                  <li key={t.name} className="flex items-center gap-3">
                    <span className={cn("size-10 shrink-0 rounded-xl border", t.swatch)} aria-hidden />
                    <span className="min-w-0">
                      <span className="block truncate font-mono text-xs font-semibold">--{t.name}</span>
                      <span className="block truncate text-xs text-muted-foreground">{t.note}</span>
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </Group>

      <Group title="Type">
        <p className="text-sm text-muted-foreground">One font: Geist. Weights: medium, semibold, bold, black.</p>
        <ul className="mt-3 flex flex-col divide-y rounded-2xl border bg-card">
          {TYPE.map((t) => (
            <li key={t.name} className="flex min-w-0 flex-col gap-1 px-4 py-3">
              <span className="text-xs text-muted-foreground">{t.name}</span>
              <span className={cn("truncate", t.className)}>{t.sample}</span>
            </li>
          ))}
        </ul>
      </Group>

      <Group title="Spacing and radius">
        <div className="grid gap-6 sm:grid-cols-2">
          <ul className="flex flex-col gap-2">
            {SPACING.map((s) => (
              <li key={s.name} className="flex items-center gap-3 text-xs">
                <span className={cn("h-3 rounded-sm bg-brand", s.className)} aria-hidden />
                <span className="font-mono">{s.name}</span>
              </li>
            ))}
          </ul>
          <ul className="flex flex-col gap-2">
            {RADII.map((r) => (
              <li key={r.name} className="flex items-center gap-3 text-xs">
                <span className={cn("size-8 shrink-0 border-2 border-foreground/40 bg-muted", r.className)} aria-hidden />
                <span>
                  <span className="font-mono font-semibold">rounded-{r.name}</span>
                  <span className="block text-muted-foreground">{r.use}</span>
                </span>
              </li>
            ))}
          </ul>
        </div>
      </Group>

      <Group title="Buttons">
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="brand" className={press}>
            Mark as applied
          </Button>
          <Button variant="outline" className={press}>
            Open posting
          </Button>
          <Button variant="ghost" className={press}>
            Skip
          </Button>
          <Button variant="secondary" className={press}>
            Secondary
          </Button>
          <Button variant="destructive" className={press}>
            Destructive
          </Button>
          <Button variant="outline" disabled>
            Disabled
          </Button>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button variant="brand" size="lg" className={press}>
            <Bookmark aria-hidden />
            Save &amp; next
            <Kbd className="ml-1 bg-brand-foreground/20 text-brand-foreground">S</Kbd>
          </Button>
          <Button variant="outline" size="lg" className={press}>
            Large (same as default)
          </Button>
          <Button variant="outline" size="sm" className={press}>
            Small
          </Button>
          <Button variant="outline" size="xs" className={press}>
            Extra small
          </Button>
          <Kbd>⌘K</Kbd>
        </div>
        {/* One control size (36px) for every top-bar control, dropdown, ⋯ menu and field. Row buttons stay compact (sm, xs). */}
        <p className="mt-4 text-xs text-muted-foreground">Controls · all 36px</p>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Button variant="outline" className={cn("bg-card", press)}>
            <RefreshCw aria-hidden />
            Refresh
          </Button>
          <Select defaultValue="all">
            <SelectTrigger aria-label={`Sample dropdown (${theme})`} className={cn("min-w-40 bg-card", press)}>
              <SelectValue>{(v: string | null) => (v === "data" ? "Data" : "All roles")}</SelectValue>
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              <SelectItem value="all">All roles</SelectItem>
              <SelectItem value="data">Data</SelectItem>
            </SelectContent>
          </Select>
          <Input placeholder="Field" aria-label={`Sample field at control size (${theme})`} className="w-40" />
          <Button variant="ghost" size="icon" aria-label={`Sample icon button (${theme})`} className={press}>
            <Sun aria-hidden />
          </Button>
          <Button variant="ghost" size="icon" aria-label={`Sample row menu (${theme})`} className={press}>
            <EllipsisVertical aria-hidden />
          </Button>
        </div>
        <div className="mt-3">
          <MoreLink label="Show all 53" href="#" />
        </div>
      </Group>

      <Group title="Navigation">
        <div className="flex flex-wrap gap-1">
          {NAV.slice(0, 3).map((n, i) => (
            <TopLink key={n.href} href={n.href} label={n.label} icon={n.icon} active={i === 1} />
          ))}
        </div>
        <p className="mt-2 text-xs text-muted-foreground">The active item is filled, in the accent colour. Below 1024px the same five items sit in a bottom tab bar.</p>
      </Group>

      <Group title="Score and status">
        <div className="flex flex-wrap items-end gap-4">
          <Score score={92} size="lg" />
          <Score score={78} />
          <Score score={61} />
          <Score score={61} size="sm" />
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          <TierChip score={92} />
          <TierChip score={78} />
          <TierChip score={61} />
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          {STATUSES.map((s) => (
            <StatusChip key={s} job={{ status: s, history: [{ status: s, date: L.today }] }} />
          ))}
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <JustMoved label="Just saved" />
          {repost && <RepostChip job={repost} />}
          <OpenedChip date={L.today} />
          {match && <FlagNote job={match} />}
        </div>
      </Group>

      <Group title="Progress steps">
        <div className="flex flex-col gap-5 rounded-2xl border bg-card p-4">
          {apps[0] && <LifecycleSteps job={apps[0]} />}
          {closed && <LifecycleSteps job={closed} />}
        </div>
      </Group>

      <Group title="Rows and blocks">
        <div className="flex flex-col gap-4">
          {match && (
            <Block id={h("block")} title="Best new matches" note="A match row. Save and Skip work here, in a sandbox" more={{ label: "Show all", href: "#" }}>
              <ol className="flex flex-col divide-y border-t">
                <MatchRow job={match} from="new" />
              </ol>
            </Block>
          )}
          {saved && (
            <Block id={h("to-apply")} title="To apply" note="A saved job, compact">
              <ul className="flex flex-col divide-y border-t">
                <ToApplyRow job={saved} from="to-apply" />
              </ul>
            </Block>
          )}
          <div className="rounded-3xl border bg-card">
            <Empty icon={Sparkles} title="You're caught up">
              The empty state: an icon, a plain sentence, and what happens next.
            </Empty>
          </div>
        </div>
      </Group>

      <Group title="Timeline">
        {apps.length > 0 ? (
          <div className="overflow-hidden rounded-3xl border bg-card">
            <Timeline jobs={apps} from="applications" />
          </div>
        ) : (
          <Empty icon={Inbox} title="No applications to show" />
        )}
      </Group>

      <Group title="Feedback">
        <div className="flex flex-col gap-3">
          <ToastCard
            action={{ kind: "save", headline: "Saved", where: "moved to To apply", detail: "Data Analyst at Arroyo Health", undoable: true }}
            link={{ label: "Open To apply", href: "#" }}
          />
          <ToastCard action={{ kind: "blocked", headline: "Already applied Nov 20", where: "this is a repost", detail: "Backend Engineer at Fernway", undoable: false }} />
          <CheckInCard job={{ title: "Data Analyst", company: "Arroyo Health" }} when="today" />
        </div>
      </Group>

      <Group title="Fields">
        <div className="flex flex-col gap-3">
          <Input placeholder="Search every job…" aria-label={`Sample text field (${theme})`} />
          <label className="flex items-center gap-3 text-sm">
            <Checkbox defaultChecked /> Software engineering
          </label>
          <ul className="flex flex-wrap items-center gap-2" aria-label={`Sample Where chips (${theme})`}>
            <li>
              <SampleChip initial icon={MapPin}>Phoenix Metro</SampleChip>
            </li>
            <li>
              <SampleChip initial={false} icon={Globe}>Remote (US)</SampleChip>
            </li>
          </ul>
          <label className="flex items-center justify-between gap-3 rounded-xl border bg-card px-4 py-3 text-sm">
            Check every morning
            <Switch className="data-checked:bg-brand" />
          </label>
          <Slider defaultValue={[60]} min={0} max={90} step={5} thumbLabel={`Sample slider (${theme})`} />
        </div>
      </Group>
    </section>
  )
}

function Group({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col">
      <h3 className="mb-3 text-lg font-black tracking-tight">{title}</h3>
      {children}
    </div>
  )
}

/** A Where chip that toggles on its own (Settings' chips save; these don't). */
function SampleChip({ initial, icon, children }: { initial: boolean; icon: LucideIcon; children: React.ReactNode }) {
  const [on, setOn] = useState(initial)
  return (
    <WhereChip on={on} onChange={setOn} icon={icon}>
      {children}
    </WhereChip>
  )
}
