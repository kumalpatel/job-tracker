/** Every route in the app, in one place. Each home block drills into one of these pages. */
import { ADDED_PLACE, FAMILY_LABEL, filterFor, isFamily, isStage, MOVING_PLACE, STATUS_LABEL, type ApplicationStage, type From, type ListFilter } from "./lifecycle"
import type { Family, Status } from "./types"

export const ROUTES = {
  home: "/",
  newMatches: "/new",
  moving: "/moving",
  toApply: "/to-apply",
  applications: "/applications",
  settings: "/settings",
  aboutYou: "/about-you",
  styleguide: "/styleguide",
} as const

export type StageFilter = ApplicationStage | "closed"

export const applicationsHref = (stage?: StageFilter) => (stage ? `${ROUTES.applications}?stage=${stage}` : ROUTES.applications)
/** Applications' three views; the timeline is the page itself. */
export type AppView = "timeline" | "companies" | "people"
export const VIEW_LABEL: Record<AppView, string> = { timeline: "Timeline", companies: "Companies", people: "People" }
export const viewHref = (view: AppView) => (view === "timeline" ? ROUTES.applications : `${ROUTES.applications}?view=${view}`)
/** Which one a URL asks for. ?stage= is the timeline's own filter, so with one it's always the timeline. */
export function readView(params: { get(name: string): string | null }): AppView {
  const v = params.get("view")
  return !params.get("stage") && (v === "companies" || v === "people") ? v : "timeline"
}

export const newMatchesHref = (family?: Family | null, hash?: string) =>
  `${ROUTES.newMatches}${family ? `?family=${family}` : ""}${hash ? `#${hash}` : ""}`

export const movingHref = (family?: Family | null, hash?: string) =>
  `${ROUTES.moving}${family ? `?family=${family}` : ""}${hash ? `#${hash}` : ""}`

/**
 * Where a job page was opened from: one of the lists you can step through, or Home (its blocks:
 * Tailored resumes, Follow-ups due, From your email, the interview flag), which has no stepping.
 */
export type Origin = From | "home"

/** A job page, remembering where it was opened from (and its list's role family or stage filter). */
export function jobHref(id: string, from?: Origin | null, filter?: ListFilter | null, opts?: { done?: boolean }) {
  const q = new URLSearchParams()
  const f = from && from !== "home" ? filterFor(from, filter) : null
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

const ADDED_HOME = { label: ADDED_PLACE, href: newMatchesHref(null, "added") }

/** Where a list lives, with its name. The filter is part of the name, so you know what you're stepping through. */
export function fromLink(from: From, filter?: ListFilter | null): { label: string; href: string } {
  const lf = filterFor(from, filter)
  const f = isFamily(lf) ? lf : null
  const suffix = f ? ` · ${FAMILY_LABEL[f]}` : ""
  switch (from) {
    case "new":
      return { label: `New matches${suffix}`, href: newMatchesHref(f) }
    case "added":
      return ADDED_HOME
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
export function homeOf(status: Status, moving = false, added = false): { label: string; href: string } {
  switch (status) {
    case "new":
      if (added) return ADDED_HOME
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

export const HOME_BACK = { label: "Home", href: ROUTES.home } as const

/**
 * The back link for an in-app URL you came from (path and ?query, no #hash), with the page's name:
 * "Applications · Interviewing", "New matches · Data", a job's title. Anything else is Home.
 * `titleOf` names a job page; one it can't name is Home too.
 */
export function backTo(url: string | null, titleOf: (id: string) => string | null | undefined): { label: string; href: string } {
  if (!url || !url.startsWith("/") || url.startsWith("//")) return HOME_BACK
  const u = new URL(url, "http://app.local")
  const family = u.searchParams.get("family")
  const stage = u.searchParams.get("stage")
  const path = u.pathname
  const job = path.match(/^\/job\/([^/]+)$/)
  if (job) {
    const title = titleOf(decodeURIComponent(job[1]))
    return title ? { label: title, href: url } : HOME_BACK
  }
  switch (path) {
    case ROUTES.newMatches:
      return { ...fromLink("new", isFamily(family) ? family : null), href: url }
    case ROUTES.moving:
      return { ...fromLink("moving", isFamily(family) ? family : null), href: url }
    case ROUTES.toApply:
      return { label: "To apply", href: url }
    case ROUTES.applications:
      if (stage === "closed") return { label: "Closed applications", href: url }
      if (readView(u.searchParams) !== "timeline") return { label: `Applications · ${VIEW_LABEL[readView(u.searchParams)]}`, href: url }
      return { ...fromLink("applications", isStage(stage) ? stage : null), href: url }
    case ROUTES.settings:
      return { label: "Settings", href: url }
    case ROUTES.aboutYou:
      return { label: "About you", href: url }
    case ROUTES.styleguide:
      return { label: "Styleguide", href: url }
    default:
      return HOME_BACK
  }
}

/** Is `href` the page you're on (ignoring ?query and #hash)? */
export const isCurrentPage = (href: string, pathname: string) => href.split(/[?#]/)[0] === pathname
