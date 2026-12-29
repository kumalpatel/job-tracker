/**
 * Whether an employer has a rule about candidates using AI, and whether it covers applying. The job page shows
 * any rule. One that plainly covers only interviews or live tests still allows drafts; any other means facts
 * and points, never a first draft. The patterns are answers/ai_rule.py's (tests/test_ai_rule.py keeps them
 * equal, and both read tests/fixtures/ai_rules.json). Pure.
 */
import { companyKey } from "./drafting-shared"

export type AiRule = { quote: string; /** Plainly only about interviews or live tests: drafts are allowed. */ interviewsOnly: boolean; url: string | null; /** What the link opens. */ link: string }

const AI = String.raw`(?:\bA\.?I\b\.?|\bartificial intelligence\b|\bChatGPT\b|\bLLMs?\b|\bgenerative\b)`
const WHO = String.raw`\b(?:candidates?|applicants?|interview(?:s|ing)?|(?:application|hiring|selection|recruitment) process|(?:your|their) (?:job )?applications?|applications? (?:generated|written|created|completed|submitted)|(?:application|these) questions|your (?:answers|responses)|cover letters?|assessments?)\b`
const POLICY =
  String.raw`\b(?:candidates?|applicants?)['’]?s?['’]? (?:A\.?I\.?|artificial intelligence) (?:usage|use|polic|guid)` +
  String.raw`|A\.?I\.? (?:usage |use )?(?:policy|policies|guidelines?|guidance)\b.{0,90}\b(?:candidates?|applicants?|interview|(?:application|hiring) process)` +
  String.raw`|\binterview\w*\b.{0,30}\bA\.?I\.? (?:policy|guidelines?|guidance)\b` +
  String.raw`|\b(?:policy|policies|guidelines?|guidance)\b.{0,30}\b(?:using|use of|usage of) (?:A\.?I\b|artificial intelligence|generative).{0,60}\b(?:candidates?|applicants?|interview|(?:application|hiring) process)`
const BAN = String.raw`\b(?:prohibit\w*|not (?:permitted|allowed|permit|allow)|refrain\w*|disqualif\w*|without (?:the |any |real-time )?(?:use|using|assistance|help|A\.?I)|(?:do |should |must |may |can )?not (?:to )?(?:use|rely)|(?:don|shouldn|can)['’]t use|cannot use|must not|avoid using|(?:be|are) rejected|not be (?:considered|accepted)|grounds for)\b`
const NOT_ONE = String.raw`\b(?:we (?:do |do not |don['’]t |never |may |also )?use|AI is used|does not use|human (?:review|oversight)|decision-making|automated decisions?|who (?:do not|don['’]t|cannot|can['’]t))\b`
/** Says where the rule holds: during interviews or live tests, and nothing joined to them. */
const INTERVIEWS = String.raw`\b(?:(?:during|in|into|join|at|for) (?:(?!application|hiring|recruit|selection|process)[\w-]+ ){0,2}(?:interviews?|(?:live|real-time) (?:(?:coding|technical) )?(?:coding|interviews?|tests?|assessments?|exercises?|sessions?))\b(?=\W*$| (?:is|are|isn['’]t|aren['’]t|unless|to|so|with|without|because)\b|, (?:so|as|to|because|unless|since|which|without|candidates|applicants|you)\b| ?[(—–-] ?(?:whether|virtual|in[- ]person|live|on[- ]camera|unless))|interviews? and assessments? on your own, without real-time AI\b)`
/** Reaches past interviews. */
const APPLYING = String.raw`\b(?:appl(?:y|ying|ications?)|cover letters?|resumes?|written (?:answers|responses|questions|assessments?|tests?|exercises?|samples?|work)|essays?|questionnaires?|(?:screening|application) questions|(?:work|writing|code) samples?|case stud(?:y|ies)|homework|assignments?|submi(?:t|ts|tted|ssions?)|own words|take-?home|(?:any|every|all) (?:stages?|parts?|steps?|areas?)|(?:hiring|recruit(?:ing|ment)|selection|interview(?:ing)?) process|candidate journey)\b`
/** Why there's a rule, or what breaking it costs: not where it holds. */
const WHY_OR_ELSE = String.raw`\b(?:disqualif\w*|removal|removed|rejection|withdrawal|exclusion) from (?:the |our |this )?(?:\w+ )?(?:process|consideration)\b|\b(?:security|fairness|integrity|authenticity)(?: and \w+)? of (?:the|our) (?:\w+ )?process\b`
/** Applying, in a sentence that isn't a rule by its own words. */
const ASIDE = String.raw`\b(?:(?:application|hiring|recruit(?:ing|ment)|selection|interview(?:ing)?)(?: and \w+)? process|(?:your|their|job) (?:job )?applications?|cover letters?|written (?:answers|responses)|essays?|questionnaires?|screening questions|work samples?|take-?home|candidate journey|(?:any|every|all) stages?)\b`
const USE = String.raw`\b(?:use|using|usage) (?:of )?(?:any |the )?(?:generative |artificial |A\.?I\b)|\bA\.?I\.?[- ](?:use|usage|tools?|assistance|assisted|generated)\b`
/** Their AI reading your application, not yours writing it. */
const THEIRS = String.raw`\bopt(?:ing)?[- ]out\b|\b(?:assessed|reviewed|screened|evaluated) (?:using|by|with)\b`
/** Lets candidates use AI there. */
const WELCOME = String.raw`\b(?:welcome|encouraged?|free|fine|okay|happy for you) to use\b|\b(?:may|can) use\b(?!.{0,60}\bonly\b)`
/** Names interviews as one of several places, or as an example. */
const OTHER = String.raw`\b(?:at any (?:point|time)|(?:and|or|nor|including|especially|particularly|even|both|as well as) (?:(?:during|in|for|at) )?(?:\w+ ){0,2}(?:interviews?|live)\b(?! (?:assistants?|tools?|help))|(?:when|while) (?:answering|writing|completing|filling|preparing)|(?:these|those|the|our|any) questions|not (?:just|only)|also)\b`
/** Said close to an interview rule, it may reach past interviews without naming AI again. */
const OWN = String.raw`\b(?:your own|(?:their|the candidate['’]s) own (?:work|words)|(?:the )?same (?:applies|goes|rules?|is true|holds)|likewise|(?:anything|everything|material|materials|work) (?:else )?(?:that )?you (?:submit|send|share|write)|what you (?:submit|send|share|write)|submissions?|without (?:any )?(?:outside )?(?:assistance|help)|(?:also|this) (?:applies|covers|includes|extends|goes)|essays?|written (?:work|answers|responses))\b`
const CLOSE = 3

/** Employers whose rule is known, in its own words, even when a posting leaves it out (by company key). Read Dec 28, 2026. */
const KNOWN: Record<string, { url: string; quote: string }> = {
  anthropic: { url: "https://www.anthropic.com/candidate-ai-guidance", quote: "Please create your first draft yourself, then use Claude to refine it." },
}
const [ai, who, policy, ban, notOne, interviews, applying, aside, use, theirs, welcome, elsewhere, own] = [AI, WHO, POLICY, BAN, NOT_ONE, INTERVIEWS, APPLYING, ASIDE, USE, THEIRS, WELCOME, OTHER, OWN].map((p) => new RegExp(p, "i"))
const whyOrElse = new RegExp(WHY_OR_ELSE, "gi")

const isRule = (s: string) => s.length <= 800 && ai.test(s) && (policy.test(s) || (ban.test(s) && who.test(s) && !notOne.test(s)))
const bare = (s: string) => s.replace(whyOrElse, "")
const isInterviewsOnly = (s: string) => ban.test(s) && interviews.test(s) && !applying.test(bare(s)) && !elsewhere.test(s)

/** The employer's rule in its own words, or null. One that covers applying, or doesn't say, wins over one about interviews. */
export function findRule(text: string): { quote: string; interviewsOnly: boolean } | null {
  const sentences = text
    .split(/(?<=[.!?])\s+|\n+/)
    .map((s) => s.trim())
    .filter(Boolean)
  let aboutInterviews: string | null = null
  const titles: string[] = []
  for (const [n, s] of sentences.entries()) {
    if (!isRule(s)) continue
    const next = sentences[n + 1]
    if (isInterviewsOnly(s)) aboutInterviews ??= s
    // A title or an opening line ("Candidate AI Usage Policy: we want a fair process") that the next sentence spells out.
    else if (!ban.test(s) && next && isRule(next) && isInterviewsOnly(next)) titles.push(s)
    // What breaking the interview rule costs isn't a second rule.
    else if (!(aboutInterviews && bare(s) !== s && /interviewer/i.test(s) && !applying.test(bare(s)))) return { quote: s, interviewsOnly: false }
  }
  if (aboutInterviews === null) return null
  // Beside an interview rule, anything else said about AI and applying makes it unclear, unless it allows it.
  const other = sentences.find((s) => s.length <= 800 && use.test(s) && aside.test(bare(s)) && !titles.includes(s) && ![notOne, theirs, welcome].some((r) => r.test(s)) && !isInterviewsOnly(s))
  if (other) return { quote: other, interviewsOnly: false }
  const at = sentences.indexOf(aboutInterviews)
  const near = sentences.slice(Math.max(0, at - CLOSE), at + CLOSE + 1).find((s) => s !== aboutInterviews && !titles.includes(s) && own.test(s))
  return near ? { quote: `${aboutInterviews} ${near}`, interviewsOnly: false } : { quote: aboutInterviews, interviewsOnly: true }
}

export function aiRule(company: string, description: string, postingUrl: string | null, questions: string[] = []): AiRule | null {
  const known = KNOWN[companyKey(company)]
  if (known) return { ...known, interviewsOnly: false, link: `${company}'s rule` }
  const posting = findRule(description)
  // A form can state its rule in a question.
  const asked = questions.map(findRule).filter((r) => r !== null)
  const strict = asked.find((r) => !r.interviewsOnly)
  if (posting && (!posting.interviewsOnly || !strict)) return { ...posting, url: postingUrl, link: "The posting" }
  const form = strict ?? asked[0]
  return form ? { ...form, url: null, link: "" } : null
}
