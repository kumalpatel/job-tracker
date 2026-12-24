/**
 * What Settings says to look for, and which sources are on: the same shapes and defaults as
 * job_tracker/targeting.py, which every run reads. Safe on the client and the server.
 *
 * Stored in app_settings as JSON, in Python's spelling:
 *   filters: { max_required_years: null | int, places: { phoenix_metro, tucson, prescott, casa_grande_maricopa }, remote, worth_moving }
 *   sources: { greenhouse, lever, ashby, workable, workday, indeed }
 * Missing or unreadable values mean the defaults, which are what the run did before Settings could
 * change it: no years limit, every place, remote, the Worth moving for list on, every source. A place missing from a saved value
 * is on, so a place added later starts on.
 */
import type { Filters, PlaceKey, SourceKey } from "./types"

export const PLACE_KEYS = ["phoenix_metro", "tucson", "prescott", "casa_grande_maricopa"] as const satisfies PlaceKey[]
export const PLACE_LABEL: Record<PlaceKey, string> = {
  phoenix_metro: "Phoenix Metro",
  tucson: "Tucson",
  prescott: "Prescott",
  casa_grande_maricopa: "Casa Grande & Maricopa",
}
/** The remote filter's name, as its Settings chip and the words about it say. */
export const REMOTE_LABEL = "Remote (US)"
export const SOURCE_KEYS = ["greenhouse", "lever", "ashby", "workable", "workday", "indeed"] as const satisfies SourceKey[]

/** The choices for "Most years a job can require", loosest first. null: no limit. */
export const YEAR_LIMITS = [null, 5, 3, 1] as const
export type YearLimit = (typeof YEAR_LIMITS)[number]
export const yearLimitLabel = (n: number | null) => (n === null ? "No limit" : `Up to ${n} ${n === 1 ? "year" : "years"}`)

export const DEFAULT_FILTERS: Filters = {
  maxRequiredYears: null,
  places: Object.fromEntries(PLACE_KEYS.map((k) => [k, true])) as Record<PlaceKey, boolean>,
  remote: true,
  worthMoving: true,
}

const isRecord = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v)
/** Python accepts any whole number from 0 to 30 (a hand edit); the page offers YEAR_LIMITS. */
const isYears = (v: unknown): v is number => typeof v === "number" && Number.isInteger(v) && v >= 0 && v <= 30

/** The stored `filters` value, with the default for anything missing or wrong (as Python reads it). */
export function parseFilters(raw: unknown): Filters {
  if (!isRecord(raw)) return structuredClone(DEFAULT_FILTERS)
  const places = isRecord(raw.places) ? raw.places : {}
  const on = (v: unknown) => (typeof v === "boolean" ? v : true)
  return {
    maxRequiredYears: isYears(raw.max_required_years) ? raw.max_required_years : null,
    places: Object.fromEntries(PLACE_KEYS.map((k) => [k, on(places[k])])) as Record<PlaceKey, boolean>,
    remote: on(raw.remote),
    worthMoving: on(raw.worth_moving),
  }
}

/**
 * Filters as the page sends them, with every place it knows about: a page loaded before a place was
 * added sends one fewer (filled in by withPlacesFrom). Places must be known keys with true/false
 * values, and the years limit one Python accepts (a whole number from 0 to 30, or null). The page
 * offers YEAR_LIMITS, plus a value someone stored by hand, so keeping it doesn't block every other change.
 * `worthMoving` may be missing too (a page loaded before it existed): it keeps its stored value.
 */
export type FiltersInput = Omit<Filters, "places" | "worthMoving"> & { places: Partial<Record<PlaceKey, boolean>>; worthMoving?: boolean }

export function isFiltersInput(v: unknown): v is FiltersInput {
  if (!isRecord(v) || !isRecord(v.places) || typeof v.remote !== "boolean" || !(v.maxRequiredYears === null || isYears(v.maxRequiredYears))) return false
  if (v.worthMoving !== undefined && typeof v.worthMoving !== "boolean") return false
  const places = v.places
  return Object.keys(places).every((k) => (PLACE_KEYS as readonly string[]).includes(k) && typeof places[k] === "boolean")
}

/** The sent filters, with any place (or the Worth moving for switch) the page didn't send kept as it's stored now. */
export const withPlacesFrom = (sent: FiltersInput, stored: Filters): Filters => ({
  ...sent,
  worthMoving: sent.worthMoving ?? stored.worthMoving,
  places: Object.fromEntries(PLACE_KEYS.map((k) => [k, sent.places[k] ?? stored.places[k]])) as Record<PlaceKey, boolean>,
})

/** Filters in Python's spelling, for app_settings. */
export const storedFilters = (f: Filters) => ({
  max_required_years: f.maxRequiredYears,
  places: { ...f.places },
  remote: f.remote,
  worth_moving: f.worthMoving,
})

/**
 * Which sources are on. Every one by default; a value that isn't true/false counts as on. If every
 * one reads as off (a hand edit; the page refuses it), all are on, as Python treats it.
 */
export function parseSources(raw: unknown): Record<SourceKey, boolean> {
  const r = isRecord(raw) ? raw : {}
  const out = Object.fromEntries(SOURCE_KEYS.map((k) => [k, typeof r[k] === "boolean" ? r[k] : true])) as Record<SourceKey, boolean>
  return SOURCE_KEYS.some((k) => out[k]) ? out : (Object.fromEntries(SOURCE_KEYS.map((k) => [k, true])) as Record<SourceKey, boolean>)
}

export const isSourceKey = (v: unknown): v is SourceKey => (SOURCE_KEYS as readonly unknown[]).includes(v)

export const sameFilters = (a: Filters, b: Filters) =>
  a.maxRequiredYears === b.maxRequiredYears &&
  a.remote === b.remote &&
  a.worthMoving === b.worthMoving &&
  PLACE_KEYS.every((k) => a.places[k] === b.places[k])
