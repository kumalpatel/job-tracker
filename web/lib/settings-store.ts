import "server-only"

/**
 * Writing the filters, shared by the saveFilters server action and the beacon route that saves the
 * last change as the page unloads (app/api/settings/filters). Checks the input; keeps any place a
 * page loaded before that place existed didn't send; bumps the write counter.
 */
import { bumpWriteCounter, inTransaction, utcNow } from "./db"
import { isFiltersInput, parseFilters, storedFilters, withPlacesFrom } from "./filters"

export type StoreResult = { ok: true } | { ok: false; error: string }

/** Throws if the database can't be written (busy, missing): callers turn that into words. */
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
