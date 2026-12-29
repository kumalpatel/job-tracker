/**
 * The everyday dashboard's log (data/logs/dashboard.log): loaded before Next (`node --import`), it takes
 * everything the server prints and keeps only what can't be about you: the time, where something went wrong,
 * the kind of error and lines of code. The words of an error can hold a name, an email or a link, so they're
 * left out unless they're one of the fixed phrases below. It never grows past MAX_BYTES.
 */
import { appendFileSync, chmodSync, mkdirSync, readFileSync, writeFileSync } from "node:fs"
import path from "node:path"
import { stripVTControlCharacters } from "node:util"
import { isMainThread } from "node:worker_threads"

export const MAX_BYTES = 200_000

/** Phrases that say what went wrong and never anything about a person or a job. */
const SAFE = [
  "database is locked", "no such table", "no such column", "constraint failed", "disk i/o error", "readonly database", "disk image is malformed", "unable to open database file",
  "not from this app", "timed out", "out of memory", "failed to find server action", "address already in use", "spawn uv", "command failed", "cannot find module",
]
/** The app's own words before the colon (its console.error calls; tests/dashboard.test.ts checks none is missing). */
const OWN = [
  "write failed", "the tailor queue didn't start again", "the tailor queue didn't start", "refresh didn't start", "re-score didn't start", "daily run", "tailoring didn't start", "the batch didn't start",
  "the email check didn't start", "email switch", "drafts didn't start", "couldn't check for missing facts", "beacon save failed", "pdf lookup failed", "couldn't open the queue log", "the queue worker didn't start",
  "the worker didn't start", "couldn't update the daily check for overnight tailoring", "save failed", "failed",
]
const TAGS = ["about-you", "actions", "add-job", "answers", "drafting", "schedule", "settings", "tailor"]
const KINDS = ["Error", "TypeError", "RangeError", "SyntaxError", "ReferenceError", "AggregateError", "AbortError", "TimeoutError", "SqliteError"]
const CODES = /\b(?:ENOENT|EACCES|EPERM|EADDRINUSE|EADDRNOTAVAIL|EPIPE|ECONNRESET|ECONNREFUSED|ETIMEDOUT|EMFILE|ENOSPC|EEXIST|ENOTDIR|EBUSY|EAGAIN|SIGTERM|SIGKILL|ERR_[A-Z_]+)\b/g

/** What's safe to keep of an error's words: its kind, its codes and fixed phrases. Null when there's nothing. */
export function reason(text: string): string | null {
  // A kind it doesn't know is only "Error": even that could be made of someone's name.
  const kinds = (text.match(/\b[A-Za-z]*(?:Error|Exception)\b/g) ?? []).map((k) => (KINDS.includes(k) ? k : "Error"))
  const lower = text.toLowerCase()
  const digest = /digest: '(\d+)'/.exec(text)
  const parts = [...kinds, ...(text.match(CODES) ?? []), ...SAFE.filter((p) => lower.includes(p)), ...(digest ? [`digest ${digest[1]}`] : [])]
  return parts.length ? [...new Set(parts)].join(", ") : null
}

/** One printed line as the log keeps it; null to leave it out. */
export function clean(raw: string): string | null {
  const line = stripVTControlCharacters(raw).trimEnd()
  const next = /^\s*(?:▲ Next\.js [\d.]+|✓ Ready in [\d.]+m?s)/.exec(line)
  if (next) return next[0].trim()
  // A line of code: the function and the code file's name, without its folder. Only the app's, its packages' or Node's.
  const frame = /^\s+at (?:(?:async |new )?([\w.$<>]+) .*?)?\(?([^()]*?):(\d+):(\d+)\)?(?: \{)?$/.exec(line)
  if (frame) {
    const [, fn, file, row, col] = frame
    const code = /^node:[a-z_/]+$/.test(file) || (/\/(?:\.next|node_modules|scripts)\/.*\.[cm]?[jt]sx?$/.test(file) && !/^(?!file:)\w+:/.test(file))
    return code ? `    at ${fn ? `${fn} ` : ""}(${path.basename(file).replace(/[^\w.[\]~-]/g, "_").slice(-60)}:${row}:${col})` : null
  }
  // The app's own lines: "[actions] write failed: <words>". What isn't fixed wording goes through reason().
  const own = /^\[([a-z-]+)\] /.exec(line)
  if (own && TAGS.includes(own[1])) {
    const rest = line.slice(own[0].length)
    const words = OWN.find((w) => rest.startsWith(w) || (own[1] === "add-job" && / failed: /.test(rest) && w === "failed"))
    return `[${own[1]}]${words ? ` ${words}` : ""}${reason(rest) ? `: ${reason(rest)}` : " (details left out)"}`
  }
  return reason(line)
}

/** Adds lines to the log, dropping the oldest half when it's full. */
export function append(file: string, lines: string[], max = MAX_BYTES): void {
  if (!lines.length) return
  const text = lines.map((l) => (l.startsWith("    at ") ? l : `${new Date().toISOString().slice(0, 19)}Z ${l}`)).join("\n") + "\n"
  let old = ""
  try {
    old = readFileSync(file, "utf8")
  } catch {}
  if (old && old.length + text.length <= max) return appendFileSync(file, text)
  const keep = old.length + text.length > max ? old.slice(-Math.floor(max / 2)).replace(/^[^\n]*\n/, "") : old
  mkdirSync(path.dirname(file), { recursive: true })
  writeFileSync(file, (keep + text).slice(-max), { mode: 0o600 })
  chmodSync(file, 0o600)
}

function start(file: string) {
  // Logging must never stop the dashboard (say the disk is full).
  const log = (lines: string[]) => {
    try {
      append(file, lines)
    } catch {}
  }
  const take = () => {
    let rest = ""
    return function (chunk: string | Uint8Array, encoding?: unknown, done?: unknown): boolean {
      rest += typeof chunk === "string" ? chunk : Buffer.from(chunk).toString("utf8")
      const lines = rest.split("\n")
      rest = lines.pop()!.slice(-10_000)
      log(lines.map(clean).filter((l) => l !== null))
      const cb = typeof encoding === "function" ? encoding : done
      if (typeof cb === "function") process.nextTick(cb as () => void)
      return true
    }
  }
  process.stdout.write = take()
  process.stderr.write = take()
  process.on("uncaughtExceptionMonitor", (e) => log(["crashed:", ...String(e?.stack ?? e).split("\n")].map((l, i) => (i ? clean(l) : l)).filter((l) => l !== null)))
  process.on("exit", (code) => log([`stopped (exit ${code})`]))
  log([`starting ${path.basename(process.cwd())}`])
}

if (process.env.JOB_TRACKER_DASHBOARD_LOG && isMainThread) start(process.env.JOB_TRACKER_DASHBOARD_LOG)
