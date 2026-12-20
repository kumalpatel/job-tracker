import "server-only"

/**
 * Writing the filters, shared by the saveFilters server action and the beacon route that saves the
 * last change as the page unloads (app/api/settings/filters). Checks the input; bumps the write counter.
 */
import { bumpWriteCounter, inTransaction, utcNow } from "./db"
import { isFilters, storedFilters } from "./filters"

export type StoreResult = { ok: true } | { ok: false; error: string }

/** Throws if the database can't be written (busy, missing): callers turn that into words. */
export function storeFilters(filters: unknown): StoreResult {
  if (!isFilters(filters)) return { ok: false, error: "the filters weren't valid" }
  inTransaction((conn) => {
    conn
      .prepare("INSERT INTO app_settings (key, value, updated_at) VALUES ('filters', ?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at")
      .run(JSON.stringify(storedFilters(filters)), utcNow())
    bumpWriteCounter(conn)
  })
  return { ok: true }
}
