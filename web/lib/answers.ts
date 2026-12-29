import "server-only"

/**
 * Reading and writing application questions, your answers and the facts About you
 * (job_tracker/db.py v15). Personal: nothing here is cached, logged or sent anywhere. Errors thrown
 * from here never carry a value.
 */
import { randomUUID } from "node:crypto"
import { readFileSync } from "node:fs"
import os from "node:os"
import path from "node:path"

import { ANSWER_MAX, cleanFact, factDef, isFactKey, PASTE_MAX, QUESTION_MAX, QUESTION_SOURCES, questionKey, sameQuestion, type AppQuestion, type FactKey, type Facts, type FormRead, type QuestionSource } from "./answers-shared"
import { db, inTransaction, jobExists, localDay, utcNow } from "./db"
import { isJobId } from "./lifecycle"
import { questionText } from "./question-kind"
import { isBlocking, type QuestionSection } from "./tailor-shared"

export type AnswersResult = { ok: true; added?: number; already?: number; version?: string; was?: { value: string; setAt: string } | null } | { ok: false; error: string; current?: AppQuestion["answer"] }
const no = (error: string): AnswersResult => ({ ok: false, error })
const CHANGED = "it was changed in another tab; reload to see it"

/* ---------------- About you ---------------- */

export function readFacts(): Facts {
  const facts: Facts = {}
  for (const r of db().prepare("SELECT key, value, set_at FROM answer_facts").all() as { key: string; value: string; set_at: string }[])
    if (isFactKey(r.key) && cleanFact(r.key, r.value) === r.value) facts[r.key] = { value: r.value, setOn: localDay(r.set_at), setAt: r.set_at }
  return facts
}

/**
 * null forgets it. Undo sends `setAt`, to put an earlier value back with its own date, and `expect`, the save it
 * undoes: if the fact was set again since, nothing changes.
 */
export function saveFact(key: unknown, raw: unknown, setAt?: unknown, expect?: unknown): AnswersResult {
  if (!isFactKey(key)) return no("that isn't one of the facts")
  // What this replaces, for Undo: the database's, since the page may not have caught up yet.
  const was = (db().prepare("SELECT value, set_at AS setAt FROM answer_facts WHERE key = ?").get(key) as { value: string; setAt: string } | undefined) ?? null
  if (expect !== undefined && (was ? `${was.value}|${was.setAt}` : "") !== expect) return no(CHANGED)
  if (raw === null) {
    db().prepare("DELETE FROM answer_facts WHERE key = ?").run(key)
    return { ok: true, version: "", was }
  }
  const value = cleanFact(key, raw)
  if (!value) return no(factDef(key).input === "range" ? "the range needs two whole yearly amounts, the lower one first" : "that wasn't a valid answer")
  const at = typeof setAt === "string" && /^\d{4}-\d{2}-\d{2}T[\d:]+\+00:00$/.test(setAt) && setAt <= utcNow() ? setAt : null
  // A day already past can only come back through Undo.
  if (!at && value.startsWith("date:") && value.slice(5) < localDay(new Date())) return no("pick a day from today on")
  const when = at ?? utcNow()
  db().prepare("INSERT INTO answer_facts (key, value, set_at) VALUES (?, ?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value, set_at = excluded.set_at").run(key, value, when)
  return { ok: true, version: `${value}|${when}`, was }
}

/**
 * What the resume library already says (library/rules.yaml `answers`), offered on About you to confirm.
 * Only read. It's three plain "key: value" lines, read as such: anything else is no suggestion.
 */
export function librarySuggestions(): Partial<Record<FactKey, string>> {
  const dir = process.env.TAILOR_RESUME_DIR?.replace(/^~(?=\/|$)/, os.homedir()) ?? path.join(os.homedir(), "Projects", "resume")
  let lines: string[]
  try {
    lines = readFileSync(/*turbopackIgnore: true*/ path.join(dir, "library", "rules.yaml"), "utf8").split("\n")
  } catch {
    return {}
  }
  const said: Record<string, string> = {}
  let inside = false
  let group = ""
  for (const line of lines) {
    if (/^\S/.test(line) && !line.startsWith("#")) inside = /^answers:\s*(?:#.*)?$/.test(line)
    if (!inside) continue
    const head = /^ {2}(\w+):\s*(?:#.*)?$/.exec(line)
    if (head) group = head[1]
    const item = /^ {4}(\w+):\s*(.*?)\s*(?:#.*)?$/.exec(line)
    if (item) said[`${group}.${item[1]}`] = item[2].replace(/^(["'])(.*)\1$/, "$2")
  }
  const out: Partial<Record<FactKey, string>> = {}
  const status = said["work_authorization.status"] ?? ""
  if (/^u\.?s\.? citizen$/i.test(status)) out.work_authorization = "citizen"
  else if (/^(?:u\.?s\.? )?permanent resident$/i.test(status)) out.work_authorization = "resident"
  if (said["work_authorization.requires_sponsorship"] === "false") out.sponsorship = "no"
  if (said["relocation.willing"] === "true") out.relocation = "yes"
  else if (said["relocation.willing"] === "false") out.relocation = "no"
  return out
}

/* ---------------- A job's questions ---------------- */

type Options = { help: string | null; choices: string[] | null; many: boolean; mine: boolean; gone: boolean }
/** What a form said about a question (answers/form.py writes it). */
function optionsOf(raw: string | null): Options {
  let o: Record<string, unknown> = {}
  try {
    const v = JSON.parse(raw ?? "{}")
    if (v && typeof v === "object" && !Array.isArray(v)) o = v
  } catch {
    // unreadable: a question with nothing more said about it
  }
  const choices = Array.isArray(o.choices) ? o.choices.filter((c): c is string => typeof c === "string" && !!c) : []
  return { help: typeof o.help === "string" && o.help ? o.help : null, choices: choices.length ? choices : null, many: o.many === true, mine: o.mine === true, gone: o.gone === true }
}

type Row = { id: number; key: string; text: string; source: string; required: number; options: string | null; removed_at: string | null; answer: string | null; version: string | null; updated_at: string | null }

/** The posting's questions (its newest resume's questions.md), its form's and yours, each once, with your answers. answers/questions.py reads the same list. */
export function readQuestions(jobId: string, sections: QuestionSection[]): AppQuestion[] {
  const rows = db()
    .prepare(
      `SELECT q.id, q.key, q.text, q.source, q.required, q.options, q.removed_at, e.text AS answer, e.version, e.updated_at
       FROM application_questions q LEFT JOIN answer_edits e ON e.question_id = q.id WHERE q.job_id = ? ORDER BY q.id`,
    )
    .all(Number(jobId)) as Row[]
  const byKey = new Map(rows.map((r) => [r.key, r]))
  const view = (key: string, text: string, r: Row | undefined, posting: boolean): AppQuestion => ({
    key,
    text,
    ...optionsOf(r?.options ?? null),
    ...(posting && { gone: false }),
    source: posting ? "posting" : isSource(r?.source) ? r.source : "pasted",
    removable: !posting && (r?.source !== "form" || optionsOf(r.options).gone),
    required: !!r?.required,
    answer: r?.answer ? { text: r.answer, version: r.version!, on: localDay(r.updated_at!) } : null,
  })
  // One that has left the form stays only with your answer.
  const form = rows.filter((r) => r.source === "form" && !r.removed_at && (r.answer || !optionsOf(r.options).gone))
  const out = new Map<string, AppQuestion>()
  for (const s of sections.filter(isBlocking))
    for (const item of s.items) {
      const key = questionKey(item)
      // The form asks it in its own words: those are the ones to answer, unless you've answered these.
      if (!byKey.has(key) && form.some((f) => sameQuestion(item, f.text, optionsOf(f.options).help ?? ""))) continue
      if (key && !out.has(key)) out.set(key, view(key, questionText(item), byKey.get(key), true))
    }
  for (const r of rows) {
    if (out.has(r.key) || r.removed_at) continue
    // Tailoring again worded the posting's questions differently: keep the one you answered.
    if (r.source === "posting" && !r.answer) continue
    if (r.source === "form" && !form.includes(r)) continue
    out.set(r.key, view(r.key, r.text, r, false))
  }
  return [...out.values()]
}

type FormEntry = { state?: unknown; read_at?: unknown; rule?: unknown }
function formEntry(jobId: string): FormEntry | undefined {
  const row = db().prepare("SELECT value FROM app_settings WHERE key = 'greenhouse_forms'").get() as { value: string } | undefined
  try {
    return (JSON.parse(row?.value ?? "{}") as Record<string, FormEntry> | null)?.[jobId]
  } catch {
    return undefined // unreadable: as if it was never read
  }
}

/** A rule about AI anywhere on its form, in its own words (answers/form.py rule_in). */
export function formRule(jobId: string): string {
  const rule = formEntry(jobId)?.rule
  return typeof rule === "string" ? rule : ""
}

/** A saved Greenhouse job's form, as last read (answers/form.py), or null when it has none to read. */
export function readForm(jobId: string): FormRead | null {
  const job = db()
    .prepare("SELECT j.ats, j.external_id, j.url, j.apply_url, c.slug FROM jobs j LEFT JOIN companies c ON c.id = j.company_id AND c.ats = 'greenhouse' WHERE j.id = ? AND j.status = 'saved'")
    .get(Number(jobId)) as { ats: string | null; external_id: string; url: string | null; apply_url: string | null; slug: string | null } | undefined
  const onBoard = (url: string | null) => /^https?:\/\/(?:job-)?boards\.greenhouse\.io\/(?:[^/?#]+\/jobs\/\d+|embed\/job_app\?)/i.test(url ?? "")
  if (!job || !(onBoard(job.url) || onBoard(job.apply_url) || (job.ats === "greenhouse" && job.slug && /^\d+$/.test(job.external_id)))) return null
  const read = formEntry(jobId)
  const state = read?.state === "read" || read?.state === "gone" || read?.state === "failed" ? read.state : "unread"
  return { state, on: typeof read?.read_at === "string" ? localDay(read.read_at) : null }
}

/** The jobs in To apply: the ones whose forms you're about to fill in. */
export const savedJobIds = (): string[] => (db().prepare("SELECT id FROM jobs WHERE status = 'saved' ORDER BY id").all() as { id: number }[]).map((r) => String(r.id))

const isSource = (v: unknown): v is QuestionSource => (QUESTION_SOURCES as readonly unknown[]).includes(v)
const isText = (v: unknown, max: number): v is string => typeof v === "string" && v.trim().length > 0 && v.length <= max
const job = (v: unknown): v is string => isJobId(v) && jobExists(v)

/** The stored question for a wording, added if it isn't there yet (a posting's question gets its row when you first touch it). */
function questionId(conn: ReturnType<typeof db>, jobId: string, text: string, source: QuestionSource): number {
  conn
    .prepare("INSERT INTO application_questions (job_id, key, text, source, created_at) VALUES (?, ?, ?, ?, ?) ON CONFLICT(job_id, key) DO NOTHING")
    .run(Number(jobId), questionKey(text), questionText(text), source, utcNow())
  return (conn.prepare("SELECT id FROM application_questions WHERE job_id = ? AND key = ?").get(Number(jobId), questionKey(text)) as { id: number }).id
}

export function addQuestions(jobId: unknown, items: unknown): AnswersResult {
  if (!job(jobId)) return no("this job isn't in the database")
  if (!Array.isArray(items) || !items.length || items.length > PASTE_MAX) return no(`paste between 1 and ${PASTE_MAX} questions`)
  if (!items.every((i) => isText(i?.text, QUESTION_MAX) && questionKey(i.text) && typeof i.required === "boolean")) return no("a question wasn't valid")
  let added = 0
  inTransaction((conn) => {
    const all = conn.prepare("SELECT key, text, source, options, removed_at FROM application_questions WHERE job_id = ?").all(Number(jobId)) as Pick<Row, "key" | "text" | "source" | "options" | "removed_at">[]
    const shown = all.filter((r) => r.source === "form" && !r.removed_at && !optionsOf(r.options).gone)
    for (const { text, required } of items as { text: string; required: boolean }[]) {
      // The form's question in nearly the same words is the same one.
      if (!all.some((r) => r.key === questionKey(text)) && shown.some((f) => sameQuestion(text, f.text, optionsOf(f.options).help ?? ""))) continue
      const before = conn.prepare("SELECT id, removed_at FROM application_questions WHERE job_id = ? AND key = ?").get(Number(jobId), questionKey(text)) as { removed_at: string | null } | undefined
      const id = questionId(conn, jobId, text, "pasted")
      if (!before || before.removed_at) added++
      // The form's own question stays the form's.
      conn.prepare("UPDATE application_questions SET source = CASE source WHEN 'form' THEN 'form' ELSE 'pasted' END, removed_at = NULL, required = max(required, ?) WHERE id = ?").run(required ? 1 : 0, id)
    }
  })
  return { ok: true, added, already: items.length - added }
}

/**
 * Your answer to one question. `version` is the one the page showed (null: none yet); if another tab
 * saved since, nothing is written. An empty answer takes yours off.
 */
export function saveAnswer(jobId: unknown, input: { question?: unknown; source?: unknown; text?: unknown; version?: unknown }): AnswersResult {
  const { question, source, text, version } = input
  if (!job(jobId) || !isText(question, QUESTION_MAX) || !questionKey(question) || !isSource(source)) return no("that question wasn't valid")
  if (typeof text !== "string" || text.length > ANSWER_MAX) return no(`an answer can be up to ${ANSWER_MAX.toLocaleString("en-US")} characters`)
  if (version !== null && typeof version !== "string") return no("that answer wasn't valid")
  const answer = text.trim()
  return inTransaction((conn): AnswersResult => {
    const id = questionId(conn, jobId, question, source)
    const saved = conn.prepare("SELECT text, version, updated_at AS at FROM answer_edits WHERE question_id = ?").get(id) as { text: string; version: string; at: string } | undefined
    if ((saved?.version ?? null) !== version)
      return { ok: false, error: "a different answer was saved meanwhile", current: saved ? { text: saved.text, version: saved.version, on: localDay(saved.at) } : null }
    // Answering a question that was taken off (in another tab, say) brings it back.
    if (answer) conn.prepare("UPDATE application_questions SET removed_at = NULL WHERE id = ?").run(id)
    if (!answer) {
      conn.prepare("DELETE FROM answer_edits WHERE question_id = ?").run(id)
      return { ok: true }
    }
    const next = randomUUID()
    const at = utcNow()
    conn
      .prepare("INSERT INTO answer_edits (question_id, text, version, created_at, updated_at) VALUES (?, ?, ?, ?, ?) ON CONFLICT(question_id) DO UPDATE SET text = excluded.text, version = excluded.version, updated_at = excluded.updated_at")
      .run(id, answer, next, at, at)
    return { ok: true, version: next }
  })
}

/** The stored ids of the questions to draft (python -m answers takes ids, so their words are never on a command line). */
export const draftQuestionIds = (jobId: string, questions: Pick<AppQuestion, "text" | "source">[]): number[] => 
  inTransaction((conn) =>
    questions.map((q) => {
      const id = questionId(conn, jobId, q.text, q.source)
      // Taken off once, but the posting asks it again.
      conn.prepare("UPDATE application_questions SET removed_at = NULL WHERE id = ? AND removed_at IS NOT NULL").run(id)
      return id
    }),
  )

/** Whether the form requires this one (a salary is only filled in then). */
export function setRequired(jobId: unknown, question: unknown, source: unknown, required: unknown): AnswersResult {
  if (!job(jobId) || !isText(question, QUESTION_MAX) || !questionKey(question) || !isSource(source) || typeof required !== "boolean") return no("that question wasn't valid")
  inTransaction((conn) => conn.prepare("UPDATE application_questions SET required = ? WHERE id = ?").run(required ? 1 : 0, questionId(conn, jobId, question, source)))
  return { ok: true }
}

/** Takes a question off the list, or puts it back (Undo). Its answer is kept either way. */
export function setRemoved(jobId: unknown, question: unknown, removed: unknown): AnswersResult {
  if (!job(jobId) || !isText(question, QUESTION_MAX) || typeof removed !== "boolean") return no("that question wasn't valid")
  const done = db().prepare("UPDATE application_questions SET removed_at = ? WHERE job_id = ? AND key = ?").run(removed ? utcNow() : null, Number(jobId), questionKey(question))
  return done.changes ? { ok: true } : no("that question isn't there any more")
}
