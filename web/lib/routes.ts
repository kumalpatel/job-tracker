/** Every route in the app, in one place. Each home block drills into one of these pages. */
import { FAMILY_LABEL, filterFor, isFamily, isStage, MOVING_PLACE, STATUS_LABEL, type ApplicationStage, type From, type ListFilter } from "./lifecycle"
import type { Family, Status } from "./types"

export const ROUTES = {
  home: "/",
  newMatches: "/new",
  moving: "/moving",
  toApply: "/to-apply",
  applications: "/applications",
  settings: "/settings",
  styleguide: "/styleguide",
} as const

export type StageFilter = ApplicationStage | "closed"

export const applicationsHref = (stage?: StageFilter) => (stage ? `${ROUTES.applications}?stage=${stage}` : ROUTES.applications)
export const newMatchesHref = (family?: Family | null, hash?: string) =>
  `${ROUTES.newMatches}${family ? `?family=${family}` : ""}${hash ? `#${hash}` : ""}`

export const movingHref = (family?: Family | null, hash?: string) =>
  `${ROUTES.moving}${family ? `?family=${family}` : ""}${hash ? `#${hash}` : ""}`

/** A job page, remembering the list it was opened from (and its role family or stage filter). */
export function jobHref(id: string, from?: From | null, filter?: ListFilter | null, opts?: { done?: boolean }) {
  const q = new URLSearchParams()
  const f = from ? filterFor(from, filter) : null
  if (from) q.set("from", from)
  if (f) q.set(isFamily(f) ? "family" : "stage", f)
  if (opts?.done) q.set("done", "1")
  const qs = q.toString()
  return `/job/${encodeURIComponent(id)}${qs ? `?${qs}` : ""}`
}

/** The filter a job page's URL carries for its list: &family= on New matches, &stage= on Applications. */
export function readListFilter(from: From | null, params: { get(name: string): string | null }): ListFilter | null {
  return from ? filterFor(from, params.get(from === "applications" ? "stage" : "family")) : null
}

/** Where a list lives, with its name. The filter is part of the name, so you know what you're stepping through. */
export function fromLink(from: From, filter?: ListFilter | null): { label: string; href: string } {
  const lf = filterFor(from, filter)
  const f = isFamily(lf) ? lf : null
  const suffix = f ? ` · ${FAMILY_LABEL[f]}` : ""
  switch (from) {
    case "new":
      return { label: `New matches${suffix}`, href: newMatchesHref(f) }
    case "older":
      return { label: `Older${suffix}`, href: newMatchesHref(f, "older") }
    case "below":
      return { label: `Below your cutoff${suffix}`, href: newMatchesHref(f, "below") }
    case "skipped":
      return { label: `Skipped${suffix}`, href: newMatchesHref(f, "skipped") }
    case "moving":
      return { label: `${MOVING_PLACE}${suffix}`, href: movingHref(f) }
    case "moving-older":
      return { label: `${MOVING_PLACE} · Older${suffix}`, href: movingHref(f, "older") }
    case "moving-below":
      return { label: `${MOVING_PLACE} · Below your cutoff${suffix}`, href: movingHref(f, "below") }
    case "moving-skipped":
      return { label: `${MOVING_PLACE} · Skipped${suffix}`, href: movingHref(f, "skipped") }
    case "to-apply":
      return { label: "To apply", href: ROUTES.toApply }
    case "applications":
      return isStage(lf)
        ? { label: `Applications · ${STATUS_LABEL[lf]}`, href: applicationsHref(lf) }
        : { label: "Applications", href: ROUTES.applications }
    case "closed":
      return { label: "Closed applications", href: applicationsHref("closed") }
  }
}

/**
 * The page a job lives on for a status, with the words for a link to it. `moving`: a Worth moving
 * for job (Job.moveFor), whose New and Skipped are on /moving.
 */
export function homeOf(status: Status, moving = false): { label: string; href: string } {
  switch (status) {
    case "new":
      return moving ? { label: MOVING_PLACE, href: ROUTES.moving } : { label: "New matches", href: ROUTES.newMatches }
    case "saved":
      return { label: "To apply", href: ROUTES.toApply }
    case "applied":
    case "interviewing":
    case "offer":
      return { label: "Applications", href: applicationsHref(status) }
    case "closed":
      return { label: "Closed applications", href: applicationsHref("closed") }
    case "skipped":
      return { label: "Skipped", href: moving ? movingHref(null, "skipped") : newMatchesHref(null, "skipped") }
  }
}

/** Is `href` the page you're on (ignoring ?query and #hash)? */
export const isCurrentPage = (href: string, pathname: string) => href.split(/[?#]/)[0] === pathname
