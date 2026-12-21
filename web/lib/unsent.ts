/**
 * A Settings change sent as a beacon while the page unloaded (a reload, a typed address), kept in
 * this tab's sessionStorage for the page that loads next. The beacon and the reload's own request
 * leave together, so the server can render the new page before the beacon has written: that page
 * then shows the old value. It takes the remembered change instead and saves it the normal way
 * (saving the same value twice is harmless). A closed tab drops it with the tab; the beacon saved it.
 */
const KEY = "job-tracker:unsent"
/** Older than this, a remembered change is the past: the page it would fix has long loaded. */
const FRESH_MS = 60_000

type Kind = "filters" | "lists" | "tailor"
type Stored = Partial<Record<Kind, { value: unknown; at: number }>>

function read(): Stored {
  try {
    const v: unknown = JSON.parse(sessionStorage.getItem(KEY) ?? "{}")
    return v && typeof v === "object" ? (v as Stored) : {}
  } catch {
    return {}
  }
}

function write(all: Stored) {
  try {
    if (Object.keys(all).length) sessionStorage.setItem(KEY, JSON.stringify(all))
    else sessionStorage.removeItem(KEY)
  } catch {
    // Storage off or full: the beacon still saved it; the next load after that shows it.
  }
}

export function rememberUnsent(kind: Kind, value: unknown) {
  write({ ...read(), [kind]: { value, at: Date.now() } })
}

/** The change remembered for `kind`, once: it's forgotten as it's taken. */
export function takeUnsent(kind: Kind): unknown {
  const all = read()
  const entry = all[kind]
  if (!entry) return undefined
  delete all[kind]
  write(all)
  const age = Date.now() - entry.at
  // A time in the future (the clock moved back) or a missing one isn't trusted.
  return typeof entry.at === "number" && age >= 0 && age <= FRESH_MS ? entry.value : undefined
}

/** Drops what's remembered for `kind`: a newer change was made since. */
export function forgetUnsent(kind: Kind) {
  const all = read()
  if (!all[kind]) return
  delete all[kind]
  write(all)
}
