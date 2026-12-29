import "server-only"

/**
 * Reads for the Applications page's Companies and People views and the job page's "You applied here"
 * line (docs/COMPANIES_PEOPLE_PLAN.md). Everything comes from what's stored already; nothing is written,
 * and names are never logged.
 */
import { db, localDay, VISIBLE } from "./db"
import { EMAIL_KINDS, type EmailKind } from "./email-shared"
import { isStatus } from "./lifecycle"
import { contactOf, type ContactRow } from "./outreach"
import { maybeSameCompany, sameCompanyKey, stageWords, type Happening, type Overview, type Person } from "./overview-shared"
import type { Status } from "./types"

type PersonRow = ContactRow & { title: string; company: string; job_status: string; open: number }

/** Everyone you've added, on any job, with their job. */
export function readPeople(today = localDay(new Date())): Person[] {
  const rows = db()
    .prepare(
      `SELECT c.*, j.title, j.company, j.status AS job_status, ${VISIBLE} AS open
       FROM contacts c JOIN jobs j ON j.id = c.job_id LEFT JOIN job_scores s ON s.job_id = j.id ORDER BY c.id`,
    )
    .all() as PersonRow[]
  return rows.map((r) => ({ ...contactOf(r, today), title: r.title, company: r.company, jobStatus: isStatus(r.job_status) ? r.job_status : ("new" as Status), open: r.open === 1 }))
}

/** The people a job's page may name: at its company, or at one with nearly the same name. */
export function readPeopleNear(jobId: string): Person[] {
  const job = db().prepare("SELECT company FROM jobs WHERE id = ?").get(Number(jobId)) as { company: string } | undefined
  const key = sameCompanyKey(job?.company ?? "")
  if (!key) return []
  return readPeople().filter((p) => {
    const theirs = sameCompanyKey(p.company)
    return theirs === key || maybeSameCompany(key, theirs)
  })
}

const EMAIL_WORDS: Record<EmailKind, string> = { confirmation: "Confirmation email", interview: "Interview email", rejection: "Rejection email", offer: "Offer email" }
const FOLLOWUP_WORDS: Record<string, string> = { check_in: "You sent a check-in", thank_you: "You sent a thank-you" }

/**
 * The newest thing that happened with each application: a stage change, a hiring email matched to it (not one
 * you dismissed or undid), a
 * message you sent, or an interview you marked. What was stored at the same moment as a stage change (the
 * email that made it) wins over the change itself.
 */
export function readLatest(): Record<string, Happening> {
  const conn = db()
  const out: Record<string, Happening> = {}
  // Timestamps are UTC in one of two forms ("…Z" and "…+00:00"): compared as moments, kept in one form.
  const add = (jobId: number, at: string | null, what: string, extra: { stage?: true; day?: string } = {}) => {
    const t = Date.parse(at ?? "")
    if (Number.isNaN(t)) return
    const id = String(jobId)
    const iso = new Date(t).toISOString()
    if (out[id] && out[id].at > iso) return
    if (out[id] && out[id].at === iso && extra.stage) return
    out[id] = { jobId: id, at: iso, day: extra.day ?? localDay(iso), what, ...(extra.stage && { stage: true }) }
  }
  const SENT = "j.status IN ('applied', 'interviewing', 'offer', 'closed')"
  const stages = conn
    .prepare(`SELECT h.job_id, h.status, h.changed_at, h.note FROM status_history h JOIN jobs j ON j.id = h.job_id WHERE ${SENT} ORDER BY h.changed_at, h.id`)
    .all() as { job_id: number; status: string; changed_at: string; note: string | null }[]
  // Only the last stage change of each job: two in the same second keep their order.
  const last = new Map(stages.map((r) => [r.job_id, r]))
  for (const r of last.values()) if (isStatus(r.status)) add(r.job_id, r.changed_at, stageWords(r.status, r.note), { stage: true })
  const emails = conn
    .prepare(`SELECT e.job_id, e.kind, e.received_at FROM email_messages e JOIN jobs j ON j.id = e.job_id WHERE ${SENT} AND e.kind != 'other' AND e.outcome NOT IN ('not_tracked', 'dismissed', 'undone')`)
    .all() as { job_id: number; kind: string; received_at: string }[]
  for (const r of emails) if ((EMAIL_KINDS as readonly string[]).includes(r.kind)) add(r.job_id, r.received_at, EMAIL_WORDS[r.kind as EmailKind])
  const written = conn
    .prepare(`SELECT c.job_id, c.name, c.asked_at, c.nudged_at FROM contacts c JOIN jobs j ON j.id = c.job_id WHERE ${SENT}`)
    .all() as { job_id: number; name: string; asked_at: string | null; nudged_at: string | null }[]
  for (const r of written) {
    add(r.job_id, r.asked_at, `You wrote to ${r.name}`)
    add(r.job_id, r.nudged_at, `You nudged ${r.name}`)
  }
  const sent = conn.prepare(`SELECT f.job_id, f.kind, f.at FROM followups f JOIN jobs j ON j.id = f.job_id WHERE ${SENT} AND f.how = 'done'`).all() as { job_id: number; kind: string; at: string }[]
  for (const r of sent) if (FOLLOWUP_WORDS[r.kind]) add(r.job_id, r.at, FOLLOWUP_WORDS[r.kind])
  const interviews = conn.prepare(`SELECT i.job_id, i.day, i.created_at FROM interviews i JOIN jobs j ON j.id = i.job_id WHERE ${SENT}`).all() as { job_id: number; day: string; created_at: string }[]
  for (const r of interviews) add(r.job_id, r.created_at, "Interviewed", { day: r.day })
  return out
}

export const readOverview = (): Overview => ({ people: readPeople(), latest: readLatest() })
