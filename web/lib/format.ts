/** Formatting that's time-zone free, so server and client renders always agree. */

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
const MONTHS_LONG = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
const WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]

const DAY_MS = 86_400_000

/** Days since the Unix epoch for an ISO date ("2026-12-18"). */
export function dayNumber(iso: string): number {
  const [y, m, d] = iso.split("-").map(Number)
  return Math.round(Date.UTC(y, m - 1, d) / DAY_MS)
}

export const isoFromDay = (day: number) => new Date(day * DAY_MS).toISOString().slice(0, 10)

/** Whole days from `iso` to `today` (0 = today). */
export const daysBetween = (iso: string, today: string) => dayNumber(today) - dayNumber(iso)

/** "Dec 18". */
export function formatDate(iso: string): string {
  const [, m, d] = iso.split("-").map(Number)
  return `${MONTHS[m - 1]} ${d}`
}

/** "Friday, December 18". */
export function formatLongDate(iso: string): string {
  const [, m, d] = iso.split("-").map(Number)
  return `${WEEKDAYS[new Date(dayNumber(iso) * DAY_MS).getUTCDay()]}, ${MONTHS_LONG[m - 1]} ${d}`
}

export const monthName = (monthIndex: number) => MONTHS[monthIndex]

/** "today", "yesterday", "3 days ago", or "Oct 6" from two weeks on. */
export function relativeDay(iso: string, today: string): string {
  const d = daysBetween(iso, today)
  if (d === 0) return "today"
  if (d === 1) return "yesterday"
  if (d > 1 && d < 14) return `${d} days ago`
  return formatDate(iso)
}

/** "$110k–$135k", or null when the posting lists no salary. */
export function formatSalary(salary?: [number, number]): string | null {
  return salary ? `$${salary[0]}k–$${salary[1]}k` : null
}

export const salaryText = (salary?: [number, number]) => formatSalary(salary) ?? "No salary listed"

export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

/** The URL if it's a plain web link (http or https), otherwise null. Never open anything else. */
export function safeUrl(url: string | null | undefined): string | null {
  if (!url) return null
  try {
    const u = new URL(url)
    return u.protocol === "https:" || u.protocol === "http:" ? u.href : null
  } catch {
    return null
  }
}
