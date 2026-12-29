import "server-only"

/**
 * Writing Settings, shared by the server actions and the beacon routes that save the last change as
 * the page unloads (app/api/settings/filters and app/api/settings/lists). Each checks its input and
 * bumps the write counter.
 */
import { bumpWriteCounter, inTransaction, utcNow } from "./db"
import { clearLine } from "./drafting-queue"
import { isFiltersInput, parseFilters, storedFilters, withPlacesFrom } from "./filters"
import { clampAging, clampCutoff } from "./lifecycle"
import { clearQueue, parseBatchSettings } from "./tailor-batch"
import { clampBatchCount } from "./tailor-shared"
import type { AgingRule } from "./types"

export type StoreResult = { ok: true } | { ok: false; error: string }

/**
 * The filters. Keeps any place a page loaded before that place existed didn't send.
 * Throws if the database can't be written (busy, missing): callers turn that into words. */
export function storeFilters(filters: unknown): StoreResult {
  if (!isFiltersInput(filters)) return { ok: false, error: "the filters weren't valid" }
  inTransaction((conn) => {
    const row = conn.prepare("SELECT value FROM app_settings WHERE key = 'filters'").get() as { value: string } | undefined
    let stored: unknown = null
    try {
      stored = row ? JSON.parse(row.value) : null
    } catch {
      stored = null // unreadable: the defaults, as Python reads it
    }
    const full = withPlacesFrom(filters, parseFilters(stored))
    conn
      .prepare("INSERT INTO app_settings (key, value, updated_at) VALUES ('filters', ?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at")
      .run(JSON.stringify(storedFilters(full)), utcNow())
    bumpWriteCounter(conn)
  })
  return { ok: true }
}

const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v)

/**
 * The aging rule and the score cutoff (Settings' Untouched jobs and Score cutoff), kept sane the
 * same way the page does. Either may be left out. Throws if the database can't be written.
 */
export function storeLists(input: unknown): StoreResult {
  const { aging, cutoff, tailor } = (input && typeof input === "object" ? input : {}) as { aging?: Partial<AgingRule>; cutoff?: unknown; tailor?: unknown }
  if (aging !== undefined && (!isNum(aging?.olderAfterDays) || !isNum(aging?.hideAfterDays))) return { ok: false, error: "the days weren't valid" }
  if (cutoff !== undefined && !isNum(cutoff)) return { ok: false, error: "the cutoff wasn't valid" }
  if (tailor !== undefined) {
    const result = storeTailorBatch(tailor)
    if (!result.ok || (aging === undefined && cutoff === undefined)) return result
  }
  if (aging === undefined && cutoff === undefined) return { ok: true }
  inTransaction((conn) => {
    const put = conn.prepare(
      "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
    )
    const now = utcNow()
    if (aging) {
      const rule = { olderAfterDays: aging.olderAfterDays as number, hideAfterDays: aging.hideAfterDays as number }
      put.run("aging", JSON.stringify(clampAging(rule, rule)), now)
    }
    if (cutoff !== undefined) put.run("cutoff", JSON.stringify(clampCutoff(cutoff as number)), now)
    bumpWriteCounter(conn)
  })
  return { ok: true }
}

/**
 * Tailoring the To apply list (`tailor_batch`): its switch and how many a morning catch-up adds (0
 * to 15), and drafting answers after a resume. Any may be left out; the rest keep their saved values. Turning it off empties the queue
 * (nothing is tailored on its own); a job being tailored right now finishes. Throws if the
 * database can't be written.
 */
export function storeTailorBatch(input: unknown): StoreResult {
  const { on, count, draft } = (input && typeof input === "object" && !Array.isArray(input) ? input : {}) as { on?: unknown; count?: unknown; draft?: unknown }
  if ((on !== undefined && typeof on !== "boolean") || (draft !== undefined && typeof draft !== "boolean")) return { ok: false, error: "the switch wasn't valid" }
  if (count !== undefined && !isNum(count)) return { ok: false, error: "the number wasn't valid" }
  if (on === undefined && count === undefined && draft === undefined) return { ok: false, error: "nothing to save" }
  inTransaction((conn) => {
    const row = conn.prepare("SELECT value FROM app_settings WHERE key = 'tailor_batch'").get() as { value: string } | undefined
    let stored: unknown
    try {
      stored = row ? JSON.parse(row.value) : undefined
    } catch {
      stored = undefined // unreadable: the defaults, as Python reads it
    }
    const current = parseBatchSettings(stored)
    const next = { on: on === undefined ? current.on : on, count: count === undefined ? current.count : clampBatchCount(count as number), draft: draft === undefined ? current.draft : draft }
    conn
      .prepare("INSERT INTO app_settings (key, value, updated_at) VALUES ('tailor_batch', ?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at")
      .run(JSON.stringify(next), utcNow())
    if (!next.on) clearQueue(conn)
    if (!next.draft) clearLine(conn)
    bumpWriteCounter(conn)
  })
  return { ok: true }
}
