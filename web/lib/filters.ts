/**
 * What Settings says to look for, and which sources are on: the same shapes and defaults as
 * job_tracker/targeting.py, which every run reads. Safe on the client and the server.
 *
 * Stored in app_settings as JSON, in Python's spelling:
 *   filters: { max_required_years: null | int, places: { phoenix_metro, tucson, prescott }, remote }
 *   sources: { greenhouse, lever, ashby, workable, indeed }
 * Missing or unreadable values mean the defaults, which are what the run did before Settings could
 * change it: no years limit, all three places, remote, every source.
 */
import type { Filters, PlaceKey, SourceKey } from "./types"

export const PLACE_KEYS = ["phoenix_metro", "tucson", "prescott"] as const satisfies PlaceKey[]
export const PLACE_LABEL: Record<PlaceKey, string> = { phoenix_metro: "Phoenix metro", tucson: "Tucson", prescott: "Prescott" }
export const SOURCE_KEYS = ["greenhouse", "lever", "ashby", "workable", "indeed"] as const satisfies SourceKey[]

/** The choices for "Most years a job can require", loosest first. null: no limit. */
export const YEAR_LIMITS = [null, 5, 3, 1] as const
export type YearLimit = (typeof YEAR_LIMITS)[number]
export const yearLimitLabel = (n: number | null) => (n === null ? "No limit" : `Up to ${n} ${n === 1 ? "year" : "years"}`)

export const DEFAULT_FILTERS: Filters = { maxRequiredYears: null, places: { phoenix_metro: true, tucson: true, prescott: true }, remote: true }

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
    places: { phoenix_metro: on(places.phoenix_metro), tucson: on(places.tucson), prescott: on(places.prescott) },
    remote: on(raw.remote),
  }
}

/**
 * Filters as the page sends them: exactly the shape, true/false switches, and a years limit Python
 * accepts (a whole number from 0 to 30, or null). The page offers YEAR_LIMITS, plus a value someone
 * stored by hand, so keeping it doesn't block every other change.
 */
export function isFilters(v: unknown): v is Filters {
  if (!isRecord(v) || !isRecord(v.places) || typeof v.remote !== "boolean" || !(v.maxRequiredYears === null || isYears(v.maxRequiredYears))) return false
  const places = v.places
  return Object.keys(places).length === PLACE_KEYS.length && PLACE_KEYS.every((k) => typeof places[k] === "boolean")
}

/** Filters in Python's spelling, for app_settings. */
export const storedFilters = (f: Filters) => ({ max_required_years: f.maxRequiredYears, places: { ...f.places }, remote: f.remote })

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
  a.maxRequiredYears === b.maxRequiredYears && a.remote === b.remote && PLACE_KEYS.every((k) => a.places[k] === b.places[k])
