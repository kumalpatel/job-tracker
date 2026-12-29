/**
 * Draft answers and company facts, shared by the server (lib/drafting.ts) and the job page. Pure: no Node,
 * no React. docs/ANSWERS_PLAN.md, steps 6 and 7.
 */
import type { AiRule } from "./ai-rule"
import type { TailorPause } from "./tailor-shared"

/* ---------------- A company and its site (research/site.py) ---------------- */

const COMPANY_SUFFIXES = new Set(["co", "company", "corp", "corporation", "gmbh", "group", "holdings", "inc", "incorporated", "l l c", "limited", "llc", "llp", "lp", "ltd", "pbc", "plc", "the"])

/** The name jobs at one company share (job_tracker/dedupe.py company_key): "Acme, Inc." and "ACME" are "acme". */
export function companyKey(name: string): string {
  const words = name.toLowerCase().replaceAll("&", " and ").replace(/[^a-z0-9]+/g, " ").trim().split(" ").filter(Boolean)
  while (words.length && COMPANY_SUFFIXES.has(words.at(-1)!)) words.pop()
  while (words[0] === "the") words.shift()
  return words.join(" ")
}

const NEVER = ["linkedin.com", "lnkd.in", "licdn.com"]
const NOT_THEIRS = [
  "greenhouse.io", "grnh.se", "lever.co", "ashbyhq.com", "workable.com", "myworkdayjobs.com", "workday.com", "icims.com",
  "smartrecruiters.com", "jobvite.com", "taleo.net", "bamboohr.com", "indeed.com", "glassdoor.com", "ziprecruiter.com", "dice.com",
  "monster.com", "wellfound.com", "builtin.com", "facebook.com", "instagram.com", "twitter.com", "x.com", "youtube.com",
  "tiktok.com", "bit.ly", "t.co", "tinyurl.com",
]
export const SITE_MAX = 300

export const hostOf = (url: string) => {
  try {
    return new URL(url).hostname.replace(/^www\./, "")
  } catch {
    return ""
  }
}

/** A company's site as you typed it, as the https link to read, or why it can't be one. research/site.py checks it again. */
export function cleanSite(typed: string): { ok: true; url: string } | { ok: false; error: string } {
  const text = typed.trim()
  let url: URL
  try {
    url = new URL(/^[a-z]+:\/\//i.test(text) ? text : `https://${text}`)
  } catch {
    return { ok: false, error: "that isn't a web address" }
  }
  const host = url.hostname
  if (text.length > SITE_MAX || !/^https?:$/.test(url.protocol) || url.username || url.password || url.port || !/^(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,24}$/.test(host) || /\.(?:local|localhost|internal|lan|home|arpa)$/.test(host))
    return { ok: false, error: "that isn't a public web address" }
  const under = (d: string) => host === d || host.endsWith(`.${d}`)
  if (NEVER.some(under)) return { ok: false, error: "LinkedIn is never opened; use the company's own site" }
  if (NOT_THEIRS.some(under)) return { ok: false, error: "that's a job board or a social site; use the company's own site" }
  return { ok: true, url: `https://${host}${url.pathname}` }
}

export type SiteState = "read" | "little" | "blocked" | "disallowed" | "failed"
export type CompanyFact = { about: string; sentence: string; url: string }
export type Company = {
  url: string
  givenBy: "posting" | "you"
  /** null: not read yet. */
  state: SiteState | null
  /** The day it was last tried. */
  triedOn: string | null
  /** The day the facts are from. */
  readOn: string | null
  facts: CompanyFact[]
}

/** How reading the site went, in a line. */
export function siteLine(c: Company): string {
  const site = hostOf(c.url)
  const n = `${c.facts.length} ${c.facts.length === 1 ? "fact" : "facts"}`
  const kept = c.facts.length ? ` The ${n} from before ${c.facts.length === 1 ? "is" : "are"} kept.` : ""
  switch (c.state) {
    case null:
      return `${site} is read the next time you draft.`
    case "read":
      return `${n} from ${site}.`
    case "little":
      return c.facts.length ? `${site} says little: ${n}.` : `${site} says too little to use.`
    case "blocked":
      return `${site} turned the reader away, so it stopped.${kept}`
    case "disallowed":
      return `${site} asks not to be read by programs, so it wasn't.${kept}`
    case "failed":
      return `${site} couldn't be read.${kept}`
  }
}

/* ---------------- Drafts ---------------- */

export type Source = { kind: "library"; label: string; text: string } | { kind: "company"; label: string; text: string; url: string; on: string }
export type NoDraft = "personal" | "fact" | "no_site" | "no_facts" | "fact_check"
export type Draft =
  | { kind: "draft" | "points"; text: string; on: string; sources: Source[]; /** What to try before sending it. */ tryFirst: string | null }
  | { kind: "none"; why: NoDraft; on: string; problems: string[] }

export type RunError = "limit" | "signed_out" | "claude" | "timeout" | "answer" | "error" | "crashed" | "busy" | "not_started"
export type DraftStep = "starting" | "sort" | "read" | "draft" | "check"
export type JobName = { jobId: string; title: string; company: string }
export type DraftingState = {
  running: { step: DraftStep; rewrite: number; startedTime: string } | null
  /** This job's last run, once it's over. `made`: drafts it wrote; `none`: questions it left without one. */
  last: { error: RunError | null; made: number; none: number; /** It stopped because you moved the job out of To apply. */ left?: boolean } | null
  /** In line to be drafted by itself: a resume, another job or the usage limit comes first. */
  waiting?: boolean
  /** Another job's drafts are being written. */
  other: JobName | null
  /** The company whose resume is being tailored ("" when it isn't clear which). */
  tailoring: string | null
  /** Claude's usage limit, while it's on. */
  pause: TailorPause | null
}
export type Drafting = DraftingState & { rule: AiRule | null; company: Company | null }

export const stepWords = (s: DraftStep, rewrite: number, points: boolean): string =>
  ({
    starting: "Starting",
    sort: "Sorting the questions",
    read: "Reading the company's website",
    draft: rewrite ? "Rewriting what the checks turned down" : points ? "Finding facts and points" : "Writing drafts",
    check: "Fact-checking each one",
  })[s]

export const ERROR_WORDS: Record<RunError, string> = {
  limit: "Claude's usage limit was reached. Try again once it resets.",
  signed_out: "Claude Code isn't signed in. Open it in the terminal, sign in, and try again.",
  claude: "Claude couldn't be reached or is too busy. Try again in a few minutes.",
  timeout: "Claude didn't answer in time. Try again.",
  answer: "Claude's answer couldn't be used, twice in a row. Try again.",
  error: "Something went wrong. Try again; data/logs/last-answers.log has the type of error.",
  crashed: "It stopped partway. Try again.",
  busy: "A resume was being tailored, or other drafts were being written. Try again when that's done.",
  not_started: "It stopped before it started. Try again; data/logs/last-answers.log has the type of error.",
}
