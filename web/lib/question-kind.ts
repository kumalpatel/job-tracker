/**
 * What kind of question a job asks, from its wording. The same patterns as tailor/question_kind.py,
 * which says why; tests keep the two equal. Only a "resume" question makes a resume Needs answers.
 */
export type QuestionKind = "resume" | "written" | "condition"

export const PREFIX = String.raw`^The job asks:\s*`
export const WRITTEN =
  String.raw`^(?:why|how would|how do you|describe|explain|tell (?:us|me)|share|walk (?:us|me)|in \d+ words|` +
  String.raw`what (?:excites|interests|draws|motivates|attracts|makes you|project))\b` +
  String.raw`|\bour (?:\w+ )?(?:products?|company|mission|values|platform|team|customers?|apps?|website|culture|work)\b`
/** Topics that are never about the resume, whatever else the question says. */
export const CONDITION =
  String.raw`\btravel|\brelocat|\bremote|\bon[- ]?site\b|\bhybrid\b|\bin[- ](?:the[- ])?office\b|\bcommut|\bschedules?\b|\bshifts?\b|\bweekends?\b|\bovertime\b|\bon[- ]call\b` +
  String.raw`|\bcamera\b|\bsalary|\bcompensation\b|\bbackground check|\bdrug\b|\bpolic(?:y|ies)\b|\bveteran|\benglish\b|\bwith us\b|\bthis application\b|\b(?:willing|able) to\b`
export const RESUME =
  String.raw`\bexperience (?:with|in|using|\w+ing)\b` +
  String.raw`|\bdo you have (?:[\w+#./-]+ ){1,4}experience\b` +
  String.raw`|\byears?['’]? (?:of )?(?:[\w/+#.-]+ ){0,4}experience\b` +
  String.raw`|\bhow many years (?:of\b|have you (?!lived|been living|resided))` +
  String.raw`|\bdo you have \d+\+? years? of\b` +
  String.raw`|\bhave you (?:(?:ever|previously|recently) )?(?:used|built|led|managed|shipped|written|deployed|designed|worked with)\b` +
  String.raw`|\bdo you know (?!any|some|how|who|if|about|that)|\b(?:comfortable|familiar) with\b|\bproficien(?:t|cy)\b` +
  String.raw`|\bcertifications?\b|\bcertified in\b|\bare you (?:[\w+-]+ ){1,3}certified\b|\bprogramming languages?\b`

const prefix = new RegExp(PREFIX, "i")
const written = new RegExp(WRITTEN, "i")
const condition = new RegExp(CONDITION, "i")
const resume = new RegExp(RESUME, "i")

/** The question without "The job asks:", which its heading already says. */
export const questionText = (question: string) => question.trim().replace(/\s+/g, " ").replace(prefix, "")

export function questionKind(question: string): QuestionKind {
  const text = questionText(question)
  if (written.test(text)) return "written"
  return resume.test(text) && !condition.test(text) ? "resume" : "condition"
}
