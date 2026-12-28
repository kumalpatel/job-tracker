import "server-only"

/**
 * A tailored resume's folder in applications/, and whether its questions.md makes it Needs answers.
 * That's worked out from the file each time, not from the database's needs_answers, so resumes from
 * before a change to the rule follow it without being tailored again.
 */
import { existsSync, readFileSync, realpathSync } from "node:fs"
import path from "node:path"

import { projectDir } from "./run"
import { needsAnswers, parseQuestions, type QuestionSection } from "./tailor-shared"

export const applicationsRoot = () => path.join(projectDir(), "applications")

/**
 * A folder as tailor stores it (relative to the project, or absolute), resolved, but only if it's
 * directly inside applications/. Anything else is never read or served.
 */
export function folderPath(stored: string): string | null {
  const root = applicationsRoot()
  const full = path.resolve(root, "..", stored)
  if (path.dirname(full) !== root) return null
  try {
    // Symlinks could point anywhere: the real path must still be inside the real root.
    const real = realpathSync(/*turbopackIgnore: true*/ full)
    return path.dirname(real) === realpathSync(/*turbopackIgnore: true*/ root) ? real : null
  } catch {
    return full // missing on disk: callers check existsSync
  }
}

/**
 * The folder's questions.md in sections: none when the folder has no such file (nothing to ask or
 * suggest), null when it can't be told (the folder is gone, or the file can't be read).
 */
export function readQuestions(dir: string): QuestionSection[] | null {
  try {
    return parseQuestions(readFileSync(/*turbopackIgnore: true*/ path.join(dir, "questions.md"), "utf8"))
  } catch (e) {
    return (e as NodeJS.ErrnoException).code === "ENOENT" && existsSync(/*turbopackIgnore: true*/ dir) ? [] : null
  }
}

/** Needs answers (the job asks something whose answer could change the resume) or Ready, for a resume's stored folder; what the database says (`stored`) only when the file can't tell. */
export function resumeOutcome(folder: string, stored: boolean): "needs_answers" | "ready" {
  const dir = folderPath(folder)
  const questions = dir ? readQuestions(dir) : null
  return (questions ? needsAnswers(questions) : stored) ? "needs_answers" : "ready"
}
