import "server-only"

/**
 * The one door to the app's data. Pages and layouts call these; nothing else imports the data
 * source. Today they return fake data (lib/fake-data.ts). In a later step they'll read the SQLite
 * file in /data, with the same names and return types, so no page has to change.
 *
 * Writes (save, skip, mark applied, settings) still live in the browser for the session; see
 * components/app/lifecycle-provider.tsx for where they'll call the database instead.
 */
import { safeUrl } from "./format"
import { FAKE_JOBS, FAKE_RESUME, FAKE_RUN, FAKE_SETTINGS, FAKE_SOURCES, FAKE_TODAY } from "./fake-data"
import type { Job, Resume, RunInfo, Settings, SourceInfo } from "./types"

/** Today's date (ISO). Fixed while the data is fake, so the fake dates stay meaningful. */
export async function getToday(): Promise<string> {
  return FAKE_TODAY
}

/** A copy the caller can't use to change the source, with only safe posting links. */
const clean = (j: Job): Job => ({ ...structuredClone(j), url: safeUrl(j.url) })

/** Every job, in every status, best match first. */
export async function getJobs(): Promise<Job[]> {
  return FAKE_JOBS.map(clean).sort((a, b) => b.score - a.score)
}

export async function getJob(id: string): Promise<Job | null> {
  const job = FAKE_JOBS.find((j) => j.id === id)
  return job ? clean(job) : null
}

/** Aging rule, score cutoff and the filters every new job is checked against. */
export async function getSettings(): Promise<Settings> {
  return structuredClone(FAKE_SETTINGS)
}

/** The job boards the daily run reads, with what the last run found. */
export async function getSources(): Promise<SourceInfo[]> {
  return structuredClone(FAKE_SOURCES)
}

export async function getResume(): Promise<Resume> {
  return structuredClone(FAKE_RESUME)
}

/** When the daily run last finished. */
export async function getLastRun(): Promise<RunInfo> {
  return { ...FAKE_RUN }
}
