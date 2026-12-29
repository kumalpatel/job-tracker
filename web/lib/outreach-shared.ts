/**
 * Networking (SPEC.md, Networking; DESIGN.md, Reach out): the shapes and pure rules both the server
 * and the browser use. Nothing here sends anything or calls LinkedIn: the people-search links are
 * pages you open yourself, and drafts are text you copy.
 */
import { dayNumber, formatDate, isoFromDay } from "./format"
import type { Family, Status } from "./types"

export type ContactStatus = "to_message" | "asked" | "replied" | "referred" | "no_reply"
export const CONTACT_STATUSES: ContactStatus[] = ["to_message", "asked", "replied", "referred", "no_reply"]
export const CONTACT_LABEL: Record<ContactStatus, string> = { to_message: "To message", asked: "Asked", replied: "Replied", referred: "Referred", no_reply: "No reply" }
export const isContactStatus = (v: unknown): v is ContactStatus => typeof v === "string" && (CONTACT_STATUSES as string[]).includes(v)

export type DraftKind = "connection" | "yes_reply" | "nudge" | "check_in" | "thank_you"
export const DRAFT_KINDS: DraftKind[] = ["connection", "yes_reply", "nudge", "check_in", "thank_you"]
export const DRAFT_LABEL: Record<DraftKind, string> = {
  connection: "Connection note",
  yes_reply: "When they say yes",
  nudge: "Nudge",
  check_in: "Check-in email",
  thank_you: "Thank-you note",
}
export const DRAFT_WHEN: Record<DraftKind, string> = {
  connection: "With your LinkedIn connection request.",
  yes_reply: "When they agree to help. Attach your tailored resume yourself.",
  nudge: "Once, if they haven't replied after 4 days.",
  check_in: "To the recruiter, 7 days after you applied, if nothing came back.",
  thank_you: "The day of an interview, once you mark it.",
}
export const isDraftKind = (v: unknown): v is DraftKind => typeof v === "string" && (DRAFT_KINDS as string[]).includes(v)

/** LinkedIn's limit for a connection note. */
export const CONNECTION_LIMIT = 200
export const NUDGE_AFTER_DAYS = 4
/** After the one nudge, this many days with no reply shows the person as No reply. */
export const NO_REPLY_AFTER_DAYS = 4
export const CHECK_IN_AFTER_DAYS = 7
/** A draft's text may be edited up to this long. */
export const DRAFT_MAX = 1500

/** Jobs that get the Reach out section and follow-ups: saved and further, not closed or skipped. */
export const REACH_OUT_STATUSES: Status[] = ["saved", "applied", "interviewing", "offer"]
export const reachesOut = (s: Status) => REACH_OUT_STATUSES.includes(s)
/** "Mark interviewed" is offered while the job is in Interviewing. */
export const canMarkInterviewed = (s: Status) => s === "interviewing"

export type Contact = {
  id: string
  jobId: string
  name: string
  role: string | null
  linkedinUrl: string | null
  /** As stored. */
  stored: ContactStatus
  /** What to show: Asked becomes No reply 4 days after the one nudge (shownStatus). */
  status: ContactStatus
  askedOn: string | null
  nudgedOn: string | null
  fromPost: boolean
  /** Changes whenever the row does, so a write from a stale page can be refused. */
  version: string
}

/** `version` is when it last changed: an edit from a page that saw an older one is refused. */
export type Draft = { kind: DraftKind; text: string; edited: boolean; version: string }

export type DraftFailure = { kind: "fact_check" | "claude" | "error" | "crashed"; message: string; failures: { claimId: string; text: string; problem: string }[] }

/** The latest "Write drafts" for a job. */
export type DraftRun = { id: number; running: boolean; startedAt: string; startedTime: string; failure: DraftFailure | null }

export type NamedPerson = { name: string; role: "recruiter" | "hiring_manager" }
export const NAMED_ROLE: Record<NamedPerson["role"], string> = { recruiter: "Recruiter", hiring_manager: "Hiring manager" }

export type Interview = { id: string; day: string }

/** Everything the job page's Reach out section shows. */
export type Outreach = {
  contacts: Contact[]
  drafts: Draft[]
  named: NamedPerson | null
  run: DraftRun | null
  /** Another job's drafts are being written (one at a time). */
  busyWith: { jobId: string; title: string; company: string } | null
  /** The school on your resume ("Arizona State University"), for the alumni search. */
  school: string | null
  interviews: Interview[]
}

export type FollowupKind = "nudge" | "check_in" | "thank_you"

/** One row of Home's Follow-ups due. */
export type Followup = {
  /** "nudge:12", "check_in:345", "thank_you:6": unique, stable. */
  key: string
  kind: FollowupKind
  /** The contact (nudge), the job (check-in) or the interview (thank-you). */
  refId: string
  jobId: string
  title: string
  company: string
  /** Who it's to: the contact, else the person the post names, else null. */
  person: string | null
  /** The day it became due, and the day the clock started from (asked, applied, interviewed). */
  dueOn: string
  since: string
  /** The draft to copy, with its placeholders still in; null when no drafts are written yet. */
  draft: string | null
  jobUrl: string | null
}

export const addDays = (day: string, n: number) => isoFromDay(dayNumber(day) + n)

/** Asked becomes No reply once 4 days have passed since the one nudge. */
export function shownStatus(stored: ContactStatus, nudgedOn: string | null, today: string): ContactStatus {
  if (stored === "asked" && nudgedOn && dayNumber(today) >= dayNumber(nudgedOn) + NO_REPLY_AFTER_DAYS) return "no_reply"
  return stored
}

/** The day a contact's nudge is due, or null when none is (not asked, already nudged, replied…). */
export function nudgeDue(c: Pick<Contact, "stored" | "askedOn" | "nudgedOn">): string | null {
  if (c.stored !== "asked" || !c.askedOn || c.nudgedOn) return null
  return addDays(c.askedOn, NUDGE_AFTER_DAYS)
}

/** "due today", "overdue since Dec 24", "due Dec 31". */
export const dueWords = (due: string, today: string) => (due === today ? "due today" : due < today ? `overdue since ${formatDate(due)}` : `due ${formatDate(due)}`)

export const firstName = (name: string | null | undefined) => (name ?? "").trim().split(/\s+/)[0] || null

/** A draft as you'd send it: {first_name} filled (or "there"), {job_link} filled (or left for you to paste). */
export function fill(text: string, { name, jobUrl }: { name: string | null; jobUrl: string | null }): string {
  return text.replaceAll("{first_name}", firstName(name) ?? "there").replaceAll("{job_link}", jobUrl ?? "[paste the job link]")
}

/** LinkedIn people searches, opened in a new tab by you. Keyword searches only: the exact school
 * and company filters need LinkedIn's own ids, which the app never looks up. */
export type SearchKind = "alumni" | "team" | "recruiters"

/** Who does the job's kind of work: `words` go in the LinkedIn search, `label` on its button. */
export const TEAM_SEARCH: Record<Family, { words: string; label: string }> = {
  software: { words: "software engineer", label: "Software engineers" },
  web: { words: "web developer", label: "Web developers" },
  mobile: { words: "mobile developer", label: "Mobile developers" },
  ai_ml: { words: "machine learning engineer", label: "Machine learning engineers" },
  data: { words: "data analyst", label: "Data analysts" },
  devops_cloud: { words: "cloud engineer", label: "Cloud engineers" },
  qa: { words: "QA engineer", label: "QA engineers" },
  security: { words: "security analyst", label: "Security analysts" },
  it_systems: { words: "IT support", label: "IT support staff" },
  networks: { words: "network engineer", label: "Network engineers" },
  hardware: { words: "hardware engineer", label: "Hardware engineers" },
  solutions_support: { words: "support engineer", label: "Support engineers" },
  analysis_projects: { words: "business analyst", label: "Business analysts" },
  ux_writing: { words: "UX designer", label: "UX designers" },
  product_platform: { words: "platform engineer", label: "Platform engineers" },
}

export function peopleSearch(kind: SearchKind, company: string, school: string | null, family: Family): string {
  const q = kind === "alumni" ? `${company} "${school ?? ""}"` : kind === "team" ? `${company} ${TEAM_SEARCH[family].words}` : `${company} recruiter`
  return `https://www.linkedin.com/search/results/people/?keywords=${encodeURIComponent(q.trim())}`
}

/** A pasted LinkedIn profile link, cleaned up ("linkedin.com/in/jane-doe/" → "https://www.linkedin.com/in/jane-doe"), or null if it isn't one. */
export function profileUrl(raw: string): string | null {
  let s = raw.trim()
  if (!s) return null
  if (!/^https?:\/\//i.test(s)) s = `https://${s}`
  try {
    const u = new URL(s)
    if (u.protocol !== "https:" && u.protocol !== "http:") return null
    if (!/^(www\.|[a-z]{2}\.)?linkedin\.com$/i.test(u.hostname)) return null
    const m = u.pathname.match(/^\/in\/([^/?#]+)\/?$/)
    if (!m || m[1].length > 100) return null
    return `https://www.linkedin.com/in/${m[1]}`
  } catch {
    return null
  }
}

/** The connection note's length once a name is in it (what LinkedIn counts). */
export const noteLength = (text: string, name: string | null) => fill(text, { name, jobUrl: null }).length

/** Every column a person's Undo puts back. */
export type ContactSnapshot = { id: string; jobId: string; name: string; role: string | null; linkedinUrl: string | null; status: ContactStatus; askedAt: string | null; nudgedAt: string | null; fromPost: boolean; createdAt: string }

export type StartDraftsResult = { ok: true } | { ok: false; busy: boolean; error: string }

/** "Arizona State University" → "ASU"; a school that's one word stays as it is. */
export function schoolShort(school: string): string {
  const words = school.split(/\s+/).filter((w) => /^[A-Z]/.test(w))
  return words.length >= 2 ? words.map((w) => w[0]).join("") : school
}

const isRecruiterRole = (role: string | null) => !!role && /recruit|talent/i.test(role)

/**
 * Who a draft greets (null: "Hi there"). The connection note, yes reply and nudge go to the person
 * you pick. The check-in goes to the recruiter: the one the post names, else a person whose role says
 * recruiter or talent. The thank-you goes to the hiring manager the post names, else "there" (you know
 * who interviewed you; edit it in). Home's rows use the same rule (lib/outreach.ts).
 */
export function recipientFor(kind: DraftKind, picked: string | null, named: NamedPerson | null, contacts: Pick<Contact, "name" | "role">[]): string | null {
  if (kind === "check_in") return (named?.role === "recruiter" ? named.name : null) ?? contacts.find((c) => isRecruiterRole(c.role))?.name ?? null
  if (kind === "thank_you") return named?.role === "hiring_manager" ? named.name : null
  return picked
}

/** Which draft a job's page opens first: what's due at its stage. */
export function draftForStage(status: Status, contacts: Pick<Contact, "stored" | "askedOn" | "nudgedOn">[], today: string): DraftKind {
  if (status === "interviewing" || status === "offer") return "thank_you"
  if (contacts.some((c) => { const d = nudgeDue(c); return !!d && d <= today })) return "nudge"
  if (status === "applied") return "check_in"
  return "connection"
}

/**
 * What's wrong with the placeholders in an edited draft, or null. Only {first_name} and {job_link}
 * are filled in when you copy; anything else in braces would be pasted as it is. {job_link} belongs
 * in the yes reply and the check-in only (SPEC.md, Networking). The server checks the same.
 */
export function badPlaceholders(text: string, kind: DraftKind): string | null {
  const unknown = [...new Set((text.match(/\{[^{}\s]{1,40}\}/g) ?? []).filter((p) => p !== "{first_name}" && p !== "{job_link}"))]
  if (unknown.length) return `${unknown.join(", ")} won't be filled in. Use {first_name} or {job_link}, or write it out.`
  if (text.includes("{job_link}") && kind !== "yes_reply" && kind !== "check_in") return "{job_link} is only filled in for the yes reply and the check-in. Write it out here instead."
  return null
}
