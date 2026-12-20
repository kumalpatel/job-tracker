import "server-only"

/**
 * Writing Settings, shared by the server actions and the beacon routes that save the last change as
 * the page unloads (app/api/settings/filters and app/api/settings/lists). Each checks its input and
 * bumps the write counter.
 */
import { bumpWriteCounter, inTransaction, utcNow } from "./db"
import { isFiltersInput, parseFilters, storedFilters, withPlacesFrom } from "./filters"
import { clampAging, clampCutoff } from "./lifecycle"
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
  const { aging, cutoff } = (input && typeof input === "object" ? input : {}) as { aging?: Partial<AgingRule>; cutoff?: unknown }
  if (aging !== undefined && (!isNum(aging?.olderAfterDays) || !isNum(aging?.hideAfterDays))) return { ok: false, error: "the days weren't valid" }
  if (cutoff !== undefined && !isNum(cutoff)) return { ok: false, error: "the cutoff wasn't valid" }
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
