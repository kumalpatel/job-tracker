/**
 * Whether an employer has a rule about candidates using AI: then the job page shows it and gives facts and
 * points, never a first draft. The patterns are answers/ai_rule.py's (tests/test_ai_rule.py keeps them
 * equal, and both read tests/fixtures/ai_rules.json). Pure.
 */
import { companyKey } from "./drafting-shared"

export type AiRule = { quote: string; url: string | null; /** What the link opens. */ link: string }

const AI = String.raw`(?:\bA\.?I\b\.?|\bartificial intelligence\b|\bChatGPT\b|\bLLMs?\b|\bgenerative\b)`
const WHO = String.raw`\b(?:candidates?|applicants?|interview(?:s|ing)?|(?:application|hiring|selection|recruitment) process|(?:your|their) (?:job )?applications?|applications? (?:generated|written|created|completed|submitted)|(?:application|these) questions|your (?:answers|responses)|cover letters?|assessments?)\b`
const POLICY =
  String.raw`\b(?:candidates?|applicants?)['’]?s?['’]? (?:A\.?I\.?|artificial intelligence) (?:usage|use|polic|guid)` +
  String.raw`|A\.?I\.? (?:usage |use )?(?:policy|policies|guidelines?|guidance)\b.{0,90}\b(?:candidates?|applicants?|interview|(?:application|hiring) process)` +
  String.raw`|\binterview\w*\b.{0,30}\bA\.?I\.? (?:policy|guidelines?|guidance)\b` +
  String.raw`|\b(?:policy|policies|guidelines?|guidance)\b.{0,30}\b(?:using|use of|usage of) (?:A\.?I\b|artificial intelligence|generative).{0,60}\b(?:candidates?|applicants?|interview|(?:application|hiring) process)`
const BAN = String.raw`\b(?:prohibit\w*|not (?:permitted|allowed|permit|allow)|refrain\w*|disqualif\w*|without (?:the |any )?(?:use|using|assistance|help|A\.?I)|(?:do |should |must |may |can )?not (?:to )?(?:use|rely)|(?:don|shouldn|can)['’]t use|cannot use|must not|avoid using|(?:be|are) rejected|not be (?:considered|accepted)|grounds for)\b`
const NOT_ONE = String.raw`\b(?:we (?:do |do not |don['’]t |never |may |also )?use|AI is used|does not use|human (?:review|oversight)|decision-making|automated decisions?|who (?:do not|don['’]t|cannot|can['’]t))\b`

/** Employers whose rule is known, in its own words, even when a posting leaves it out (by company key). Read Dec 28, 2026. */
const KNOWN: Record<string, { url: string; quote: string }> = {
  anthropic: { url: "https://www.anthropic.com/candidate-ai-guidance", quote: "Please create your first draft yourself, then use Claude to refine it." },
}
const [ai, who, policy, ban, notOne] = [AI, WHO, POLICY, BAN, NOT_ONE].map((p) => new RegExp(p, "i"))

/** The posting's own sentence about candidates using AI, or null. */
export function ruleSentence(description: string): string | null {
  for (const s of description.split(/(?<=[.!?])\s+|\n+/)) {
    if (s.length > 800 || !ai.test(s)) continue
    if (policy.test(s) || (ban.test(s) && who.test(s) && !notOne.test(s))) return s.trim()
  }
  return null
}

export function aiRule(company: string, description: string, postingUrl: string | null, questions: string[] = []): AiRule | null {
  const known = KNOWN[companyKey(company)]
  if (known) return { ...known, link: `${company}'s rule` }
  const quote = ruleSentence(description)
  if (quote) return { quote, url: postingUrl, link: "The posting" }
  // A form can state its rule in a question.
  const asked = questions.map(ruleSentence).find((s) => s !== null)
  return asked ? { quote: asked, url: null, link: "" } : null
}
