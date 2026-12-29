/** Add a job: what the page asks and what comes back (job_tracker/add_job.py), and the words for each answer. */

export type AddFields = { title: string; company: string; location: string; pay: string; description: string }
export type AddField = keyof AddFields

export type AddRequest =
  | { do: "look"; link: string; text?: string }
  | { do: "add"; draft: unknown; fields: AddFields; anyway?: number }
  | { do: "score"; id: number }

export type CantRead = "not_a_link" | "linkedin" | "indeed" | "whole_board" | "refused" | "no_data" | "gone" | "no_answer" | "too_short"

export type Found = {
  state: "found"
  fields: AddFields
  flags: string[]
  /** Why the filters would hide it, or null. */
  hidden: string | null
  /** Fields worked out from the link, not read. */
  guessed: string[]
  /** A new posting of a job you skipped or closed. */
  repost: boolean
  /** A job you can see that looks the same (company, title, place): open it, or add this one anyway. */
  similar: number | null
  /** Handed back as it is when you add it. */
  draft: unknown
}

export type AddAnswer =
  | Found
  | { state: "have" | "similar" | "added"; id: number }
  | { state: "cant"; why: CantRead }
  | { state: "invalid"; field: AddField | "link"; message: string }
  | { state: "scored"; score: number }
  | { state: "busy" | "error" }

/** The same words as CANT in job_tracker/add_job.py (a test compares them). */
export const CANT: Record<CantRead, string> = {
  not_a_link: "That doesn't look like a link.",
  linkedin: "The tracker doesn't open LinkedIn. Paste the job's text instead.",
  indeed: "The tracker doesn't open Indeed. Paste the job's text instead.",
  whole_board: "That's a company's whole job list. Paste the link to one job.",
  refused: "This site doesn't allow reading. Paste the job's text instead.",
  no_data: "Couldn't find the job's details on this page. Paste the text instead.",
  gone: "This posting isn't there any more.",
  no_answer: "The site didn't answer. Try again, or paste the text.",
  too_short: "That's too short to tailor from. Paste the whole posting.",
}
/** The link can't be read, whatever you do: the dialog goes to the text box by itself. */
export const NEEDS_TEXT: CantRead[] = ["linkedin", "indeed", "refused", "no_data"]
