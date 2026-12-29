/** Page and section frames: the big heading, the rounded block, "Show all" links and empty states. */
import { ArrowRight } from "lucide-react"
import Link from "next/link"

import { cn } from "@/lib/utils"

import { focusRing, typeScale } from "./styles"

/** Big, bold page heading. Normal text colour in light mode, the accent in dark mode. */
export function PageHeader({
  title,
  children,
  aside,
  beside,
  eyebrow,
  className,
}: {
  title: string
  children?: React.ReactNode
  aside?: React.ReactNode
  /** On the title's own line, at the right, on every width. */
  beside?: React.ReactNode
  eyebrow?: React.ReactNode
  /** Pass "pb-0" when the page already spaces its sections with a gap. */
  className?: string
}) {
  return (
    <header className={cn("flex flex-wrap items-end justify-between gap-4 pb-6 md:pb-8", className)}>
      <div className={cn("min-w-0", !!beside && "w-full")}>
        {eyebrow && <p className="mb-1 text-sm text-muted-foreground">{eyebrow}</p>}
        <div className="flex items-center justify-between gap-4">
          <h1 tabIndex={-1} className={cn(typeScale.pageHeading, "outline-none")}>
            {title}
          </h1>
          {beside}
        </div>
        {children && <div className={cn("mt-2 max-w-3xl", typeScale.lead)}>{children}</div>}
      </div>
      {aside}
    </header>
  )
}

/** A rounded card with a heading row: title, a plain-words note, and one "see all" link. */
export function Block({
  id,
  title,
  note,
  more,
  children,
  className,
}: {
  id: string
  title: string
  note?: React.ReactNode
  more?: { label: string; href: string }
  children: React.ReactNode
  className?: string
}) {
  return (
    <section aria-labelledby={id} className={cn("flex min-w-0 flex-col rounded-3xl border bg-card", className)}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-5 pt-5 pb-3 md:px-6">
        <div className="min-w-0">
          <h2 id={id} tabIndex={-1} className={cn(typeScale.blockTitle, "scroll-mt-20 outline-none")}>
            {title}
          </h2>
          {note && <p className="text-sm text-muted-foreground">{note}</p>}
        </div>
        {more && <MoreLink {...more} />}
      </div>
      {children}
    </section>
  )
}

export function MoreLink({ label, href, className }: { label: string; href: string; className?: string }) {
  return (
    <Link
      href={href}
      className={cn("group inline-flex shrink-0 items-center gap-1 rounded-md text-sm font-semibold text-brand hover:underline", focusRing, className)}
    >
      {label}
      <ArrowRight className="size-4 transition-transform group-hover:translate-x-0.5 motion-reduce:transition-none" aria-hidden />
    </Link>
  )
}

export function Empty({ icon: Icon, title, children }: { icon: React.ElementType; title: string; children?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 px-6 py-10 text-center">
      <span className="grid size-11 place-items-center rounded-2xl bg-muted text-muted-foreground">
        <Icon className="size-5" aria-hidden />
      </span>
      <p className="font-bold text-balance">{title}</p>
      {children && <div className="max-w-sm text-sm text-balance text-muted-foreground">{children}</div>}
    </div>
  )
}

/**
 * After a row leaves its list (Save, Skip, Mark as applied), its button is gone and focus would
 * drop to the page. Call with the row that's leaving: focus moves to the row that takes its place,
 * or to the section heading (its toggle button in a collapsible section), or, when the whole
 * section goes, to the next block's heading (blockAfter), and only then the page heading.
 * Focus moves without scrolling (DESIGN.md, Scroll and focus): the page heading is at the top.
 */
/**
 * After Undo, the job is back where you are: focus its title link (marked `data-job-link`), or the
 * toggle of the collapsed section it went back to (marked `data-job-ids`), or the page heading.
 * `toast` is set when Undo came from the toast (its Undo button just went away): focus moves unless
 * you moved it after pressing Undo. (A click in Safari doesn't focus the button, so focus may still
 * be on the row it was on; that counts as unmoved.) From ⌘Z it moves only if focus was lost.
 */
export function focusRestoredJob(jobId: string, toast: Element | null) {
  const atUndo = document.activeElement
  const free = () => {
    const active = document.activeElement
    if (!active || active === document.body || !document.contains(active)) return true
    return !!toast && (toast.contains(active) || active === atUndo)
  }
  // Two frames: the restored row renders on the next commit.
  requestAnimationFrame(() =>
    requestAnimationFrame(() => {
      if (!free()) return
      const id = CSS.escape(jobId)
      const visible = (sel: string) => Array.from(document.querySelectorAll<HTMLElement>(sel)).find((el) => el.getClientRects().length > 0)
      const target =
        visible(`main [data-job-link="${id}"]`) ??
        visible(`main [data-job-ids~="${id}"] h2 button`) ??
        document.querySelector<HTMLElement>("main h1[tabindex]")
      target?.focus({ preventScroll: true })
    }),
  )
}

/**
 * Where focus goes if `block` leaves the page: the next block's heading, or else the one before it
 * (DESIGN.md, Scroll and focus), so the next Tab carries on from about where you were instead of
 * from the top. Worked out now, while `block` is still there to say what's next; call the result
 * once it has gone. A heading that can't take focus is given tabIndex -1, as Block's headings have.
 */
export function blockAfter(block: Element | null): () => HTMLElement | null {
  if (!block) return () => null
  const others = Array.from(document.querySelectorAll("main section")).filter((s) => !s.contains(block) && !block.contains(s))
  const after = others.filter((s) => block.compareDocumentPosition(s) & Node.DOCUMENT_POSITION_FOLLOWING)
  const before = others.filter((s) => block.compareDocumentPosition(s) & Node.DOCUMENT_POSITION_PRECEDING).reverse()
  return () => {
    for (const s of [...after, ...before]) {
      if (!s.isConnected || s.getClientRects().length === 0) continue
      const target = s.querySelector<HTMLElement>("h2 button") ?? s.querySelector<HTMLElement>("h2")
      if (!target) continue
      if (target.tagName === "H2" && !target.hasAttribute("tabindex")) target.tabIndex = -1
      return target
    }
    return null
  }
}

export function keepFocusAfter(row: Element | null | undefined) {
  const list = row?.parentElement
  if (!row || !list) return
  const index = Array.from(list.children).indexOf(row)
  const section = row.closest("section")
  const neighbour = blockAfter(section)
  requestAnimationFrame(() => {
    const active = document.activeElement
    if (active && active !== document.body && document.contains(active)) return
    const rows = Array.from(list.isConnected ? list.children : [])
    const next = rows[Math.min(index, rows.length - 1)]?.querySelector<HTMLElement>("a[href], button:not([disabled])")
    const fallback = section?.isConnected ? section.querySelector<HTMLElement>("h2 button, h2[tabindex]") : null
    ;(next ?? fallback ?? neighbour() ?? document.querySelector<HTMLElement>("main h1"))?.focus({ preventScroll: true })
  })
}
