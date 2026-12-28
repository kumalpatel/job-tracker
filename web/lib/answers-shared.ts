/**
 * Application questions and the facts "About you", shared by the server (lib/answers.ts), the job page
 * and Settings. Pure: no Node, no React. docs/ANSWERS_PLAN.md has the rules.
 *
 * Every answer here is a whole true sentence about you ("I don't need visa sponsorship…"), never a
 * bare Yes or No: a question can be asked either way round ("Can you work without sponsorship?").
 */
import type { Draft, Drafting } from "./drafting-shared"
import { questionKind, questionText } from "./question-kind"

/* ---------------- About you ---------------- */

export const FACT_KEYS = ["work_authorization", "sponsorship", "relocation", "travel", "location", "airport", "public_trust", "identity_check", "camera", "start_date", "salary"] as const
export type FactKey = (typeof FACT_KEYS)[number]
export type Fact = { value: string; /** ISO day you set it. */ setOn: string; /** The moment, for Undo. */ setAt: string }
export type Facts = Partial<Record<FactKey, Fact>>

type Option = { value: string; label: string; says: string }
export type FactDef = {
  key: FactKey
  label: string
  /** Asks it, in Settings and under a job's question. */
  question: string
  /** More, for Settings only. */
  hint?: string
  placeholder?: string
  /** Multiple choice. Without options: a text, or a yearly range. */
  options?: Option[]
  input?: "text" | "range"
  /** The choice that asks for a day too (the value is then "date:2027-01-15"). */
  dated?: string
}

export const FACTS: FactDef[] = [
  {
    key: "work_authorization",
    label: "Work authorization",
    question: "What lets you work in the United States?",
    options: [
      { value: "citizen", label: "U.S. citizen", says: "I'm a U.S. citizen and can work in the United States for any employer." },
      { value: "resident", label: "Permanent resident", says: "I'm a permanent resident and can work in the United States for any employer." },
      { value: "permit", label: "Visa or work permit", says: "I have a visa or work permit that lets me work in the United States." },
      { value: "none", label: "Not authorized yet", says: "I'm not authorized to work in the United States yet." },
    ],
  },
  {
    key: "sponsorship",
    label: "Visa sponsorship",
    question: "Do you need a company to sponsor your visa?",
    options: [
      { value: "no", label: "No, now or later", says: "I don't need visa sponsorship, now or in the future." },
      { value: "later", label: "Not now, but later", says: "I don't need visa sponsorship now, but I will in the future." },
      { value: "now", label: "Yes, now", says: "I need visa sponsorship now." },
    ],
  },
  {
    key: "relocation",
    label: "Relocation",
    question: "Are you willing to move for a job?",
    options: [
      { value: "yes", label: "Yes", says: "I'm willing to relocate." },
      { value: "no", label: "No", says: "I'm not able to relocate." },
    ],
  },
  {
    key: "travel",
    label: "Travel for work",
    question: "What's the most you'd travel?",
    options: [
      { value: "0", label: "No travel", says: "I'm not able to travel for work." },
      ...["10", "25", "50", "75"].map((n) => ({ value: n, label: `Up to ${n}%`, says: `I'm able to travel up to ${n}% of the time.` })),
      { value: "100", label: "Any amount", says: "I'm able to travel as much as the job needs." },
    ],
  },
  { key: "location", label: "Where you live", question: "Which city and state do you live in?", placeholder: "City, state", input: "text" },
  {
    key: "airport",
    label: "Near an airport",
    question: "Do you live near an international airport?",
    options: [
      { value: "yes", label: "Yes", says: "I live near an international airport." },
      { value: "no", label: "No", says: "I don't live near an international airport." },
    ],
  },
  {
    key: "public_trust",
    label: "Public trust check",
    question: "Are you willing to go through a government public trust background check?",
    options: [
      { value: "yes", label: "Yes", says: "I'm willing to go through the process." },
      { value: "no", label: "No", says: "I'm not willing to go through a public trust check." },
    ],
  },
  {
    key: "identity_check",
    label: "Identity check",
    question: "Are you willing to verify your identity with a face or fingerprint scan?",
    options: [
      { value: "yes", label: "Yes", says: "I'm willing to verify my identity, biometrics included." },
      { value: "no", label: "No", says: "I'm not willing to do a biometric identity check." },
    ],
  },
  {
    key: "camera",
    label: "Being on camera",
    question: "Are you willing to be on camera in video interviews?",
    options: [
      { value: "yes", label: "Yes", says: "I'm willing to be on camera in interviews." },
      { value: "no", label: "No", says: "I'm not willing to be on camera in interviews." },
    ],
  },
  {
    key: "start_date",
    label: "Start date",
    question: "How soon can you start?",
    options: [
      { value: "now", label: "Right away", says: "I can start right away." },
      { value: "2w", label: "2 weeks after an offer", says: "I can start two weeks after an offer." },
      { value: "1m", label: "A month after an offer", says: "I can start a month after an offer." },
    ],
    dated: "On a date",
  },
  { key: "salary", label: "Salary range", question: "What yearly salary would you accept?", hint: "Only filled in when a form requires it.", input: "range" },
]
export const factDef = (key: FactKey): FactDef => FACTS.find((f) => f.key === key)!
export const isFactKey = (v: unknown): v is FactKey => typeof v === "string" && (FACT_KEYS as readonly string[]).includes(v)

const MONEY_MAX = 9_999_999
const isDate = (s: string) => /^\d{4}-\d{2}-\d{2}$/.test(s) && !Number.isNaN(Date.parse(`${s}T12:00:00Z`)) && new Date(`${s}T12:00:00Z`).toISOString().startsWith(s)
const longDate = (s: string) => new Intl.DateTimeFormat("en-US", { timeZone: "UTC", year: "numeric", month: "long", day: "numeric" }).format(new Date(`${s}T12:00:00Z`))
const money = (n: number) => `$${n.toLocaleString("en-US")}`

/** A value as it's stored, or null if it isn't one for this fact. */
export function cleanFact(key: FactKey, raw: unknown): string | null {
  if (typeof raw !== "string") return null
  const value = raw.replace(/\s+/g, " ").trim()
  const def = factDef(key)
  if (def.options?.some((o) => o.value === value)) return value
  if (def.dated && value.startsWith("date:")) return isDate(value.slice(5)) ? value : null
  if (def.input === "text") return value && value.length <= 100 ? value : null
  if (def.input === "range") {
    const [low, high] = /^(\d{1,7})-(\d{1,7})$/.exec(value)?.slice(1).map(Number) ?? []
    return low > 0 && high >= low && high <= MONEY_MAX ? `${low}-${high}` : null
  }
  return null
}

/** What it says in Settings: "U.S. citizen", "January 15, 2027", "$90,000 to $110,000". */
export function factLabel(key: FactKey, value: string): string {
  if (value.startsWith("date:")) return longDate(value.slice(5))
  const def = factDef(key)
  if (def.input === "range") return value.split("-").map((n) => money(Number(n))).join(" to ")
  return def.options?.find((o) => o.value === value)?.label ?? value
}

/** The sentence for a form, or null when it can't be said any more (a start day that has passed). */
export function factSentence(key: FactKey, value: string, today: string): string | null {
  if (cleanFact(key, value) !== value) return null
  if (value.startsWith("date:")) return value.slice(5) >= today ? `I can start on ${longDate(value.slice(5))}.` : null
  if (key === "location") return `I live in ${value}.`
  if (key === "salary") {
    const [low, high] = value.split("-").map((n) => money(Number(n)))
    return low === high ? `I'm looking for ${low} a year.` : `I'm looking for ${low} to ${high} a year.`
  }
  return factDef(key).options?.find((o) => o.value === value)?.says ?? null
}

/* ---------------- What a question is ---------------- */

/**
 * mine: legal or personal, always yours · fact: answered from About you · resume: its answer could
 * change the resume · other: yours to write.
 */
export type AskKind = "mine" | "fact" | "resume" | "other"

/** Legal and personal questions. Wide on purpose: when unsure, it's yours. */
const MINE = new RegExp(
  [
    String.raw`\b(?:gender|transgender|sexual orientation|lgbt\w*|pronouns?|race(?! conditions?| to\b)|racial|ethnic\w*|hispanic|latin[oax]|national origin|foreign (?:nationals?|contacts?)|religio\w*|marital|spouse|family members?|relatives?|(?:have|any) children|pregnan\w*|disabilit\w*|disabled|neurodiver\w*|(?:medical|health) conditions?|physical limitations?|(?:reasonable )?accommodations?|identify (?:as|yourself)|do you identify|social security)\b`,
    String.raw`\bbeen (?:fired|terminated|dismissed|let go|sued)\b|\basked to (?:resign|leave)\b|\blawsuits?\b|\b(?:smoke|smoker|nicotine|tobacco|tattoos?|piercings?)\b|\brelated to (?:any(?:one|body)?|some(?:one|body)|a current)\b|\badjustments?\b.{0,30}\b(?:interview|hiring|application|recruitment)\b`,
    String.raw`\b(?:veterans?|armed forces|military|selective service|(?:date|year|place) of birth|birth ?(?:date|year|day)|born|how old|your age|sex|(?:at least|over|are you) (?:18|21)|(?:18|21) (?:years|or older|or over))\b`,
    String.raw`\b(?:convict\w*|felon\w*|misdemeanou?rs?|criminal|crimes?|plea(?:d|ded)?|pled|guilty|arrested|background (?:checks?|investigations?|screening)|in your background|drugs?|marijuana|cannabis|polygraph|credit (?:checks?|history|report)|debar\w*|security clearances?|denied|revoked|renounced?|dual citizen\w*|citizens? of (?:any|another|a country)|(?:countries|other) (?:of )?citizenships?)\b`,
    String.raw`\b(?:agree|acknowledge|attest|consent|permission|certify|signature|sign an?|e-?sign|bound by|terms (?:of|and)|privacy (?:policy|notice)|non-?compete|non-?disclosure|non-?solicit\w*|nda|arbitration|export controls?|itar|u\.?s\.? persons?|restrictive covenants?|conflicts? of interest|government officials?|true and (?:complete|accurate|correct))\b`,
    String.raw`\bnot (?:be )?us(?:e|ing) (?:any )?(?:ai|chatgpt|generative)\b`,
    String.raw`\brecord(?:ed|ing)?\b.{0,40}\binterviews?\b|\binterviews?\b.{0,40}\brecord(?:ed|ing)?\b`,
    String.raw`\b(?:ai|a\.i\.|artificial intelligence|chatgpt|claude|copilot|generative|llms?)\b.{0,120}\b(?:polic\w+|guidelines?|rules?|assist\w*|interview\w*|(?:this|your|our|the|these) (?:application|hiring|recruiting|form|answers?|responses?|resume|cover letter)|(?:write|writing|complet\w+|answer\w*) (?:this|these|it))\b`,
    String.raw`\b(?:polic\w+|guidelines?|rules?|interview\w*|assisted|(?:this|your|our|the|these) (?:application|form|answers?|responses?|resume|cover letter))\b.{0,120}\b(?:ai|artificial intelligence|chatgpt|generative|llms?)\b`,
  ].join("|"),
  "i",
)
const PUBLIC_TRUST = /\bpublic trust\b/i

/** Asks what you'd do or could do ("Are you willing to…", "Able to…", "Can you…"): what the facts answer. */
const CAN = String.raw`\b(?:willing|able|ability|open|comfortable|available|prepared|ready|eligible|(?:can|could|would|will) you|who can)\b`
const can = (what: string) => new RegExp(`${CAN}[^?]*${what}`, "i")
/**
 * What each fact answers: only the ways of asking that its sentence is a true, direct answer to. A question asked
 * some other way is left to you, which is better than an answer that doesn't fit it. FACT_KEYS order; a
 * question may need more than one.
 */
const TOPICS: Record<FactKey, { asks: RegExp[]; not?: RegExp }> = {
  work_authorization: {
    asks: [
      /\b(?:authori[sz]ed|eligible|permitted|allowed|right|legally able) to (?:legally |lawfully )?work(?: (?:in|within|for any)\b|,|$| (?:lawfully|legally|without)\b)/i,
      /\bcan you (?:legally|lawfully) work\b/i,
      /^(?:(?:what is )?your |current |u\.?s\.? )*(?:work authori[sz]ation|citizenship)(?: status)?$/i,
      /\b(?:are you|must be) an? (?:u\.?s\.?|united states|american) citizen\b/i,
      /\bpermanent resident\b/i,
    ],
    not: /\b(?:nights?|weekends?|shifts?|overtime|second job|office|remote(?:ly)?|hybrid|on-?site|teams?|environment)\b/i,
  },
  sponsorship: {
    asks: [/\b(?:requir\w+|need\w*|without)\b[^?]*\bsponsor(?:ship|ed)?\b/i, /^(?:visa |immigration )?sponsorship(?: (?:required|needed|status))?$/i, /\b(?:require|need) (?:an? )?(?:work |employment |h-?1b )?visa\b/i],
    not: /\b(?:clearance|events?|licen[sc]e\w*|certif\w*|finra)\b/i,
  },
  relocation: { asks: [can(String.raw`\brelocat(?:e|ing|ion)\b`)], not: /\b(?:assist\w*|help|packages?|expenses?|costs?|reimburse\w*|support|benefits?|without|need|require\w*|when)\b/i },
  travel: {
    asks: [can(String.raw`\btravel\b`), /^travel\s*[:(]/i, /\d\s*%[^?]*\btravel\b/i, /\btravel (?:is )?(?:required|anticipated|expected)\b/i],
    not: /\binternational(?:ly)?\b|\babroad\b|\boverseas\b|\bpassport\b|\bplans?\b|\blicen[sc]e\b|\btransport\w*|\b(?:the|our) office\b|\bdaily\b|\bcommut\w+|\b(?:limit|restrict)\w*|\btravel (?:agen\w+|industry|management|booking|compan\w+|reimburse\w*|expenses?)\b|\breimburse\w*/i,
  },
  location: {
    asks: [
      /^(?:your )?(?:current )?(?:location|city|residence|city(?:,| and| &|\/) ?state)(?: \([\w ,/&]+\))?$/i,
      /\bwhere (?:do|are) you (?:currently )?(?:live|living|located|based|resid\w+)\b/i,
      /\b(?:do you (?:currently )?(?:live|reside)|are you (?:currently )?(?:located|based|living|residing)) (?:in|within|near)\b/i,
      /\bwhat (?:city|state)[^?]*\b(?:do you (?:currently )?(?:live|reside)|are you (?:currently )?(?:located|based|living|residing))\b/i,
      /\bwork remotely from (?:within|anywhere in|inside) (?:the )?(?:u\.?s\.?a?\b|united states)/i,
    ],
    not: /\bairport\b|\bhow (?:long|many)\b/i,
  },
  airport: { asks: [/\b(?:live|reside|located|based|living)\b[^?]*\bairport\b/i] },
  public_trust: { asks: [can(String.raw`\bpublic trust\b`)], not: /\b(?:active|level|completed|granted|determination|when)\b/i },
  identity_check: { asks: [can(String.raw`(?:\bbiometric|\bverify your identity\b|\bidentity verification\b)`)], not: /\b(?:systems?|time ?clocks?|software|login|products?|build\w*|implement\w*|develop\w*|design\w*|integrat\w*|test\w*)\b/i },
  camera: { asks: [can(String.raw`(?:\bon[- ]camera\b|\bcameras? on\b|\bvideo (?:interviews?|calls?)\b)`)], not: /\b(?:edit\w*|creat\w*|content|channel|produc\w*|build\w*|host\w*|social)\b/i },
  start_date: {
    asks: [
      /^(?:what is )?(?:your )?(?:(?:desired|earliest|available|expected|possible|preferred|target|anticipated) )+(?:start(?:ing)? date|date to start)\b/i,
      /^(?:what is )?your start date\b|^(?:date available|availability date)\b/i,
      /\b(?:when|how soon) (?:can|could|would|will|are) you (?:be )?(?:able to |available to )?(?:start|begin|join)\b/i,
      /\b(?:are you )?(?:available|able|ready) to (?:start|begin)(?: work)?(?: (?:immediately|right away|in|on|by|within)\b|$)/i,
      /\bcan you (?:start|begin) (?:immediately|right away|in|on|by|within)\b/i,
      /\bnotice period\b/i,
      /\band (?:your )?(?:(?:earliest|available|desired|expected) )?start date$/i,
    ],
    not: /\b(?:interview\w*|assessments?|exercises?|calls?|meetings?|tests?)\b|\b\d{1,2}(?::\d\d)? ?[ap]\.?m\b|\b(?:shifts?|school|degree|project)\b/i,
  },
  salary: {
    asks: [/\b(?:salary|pay|compensation)\b[^?]*\b(?:expectations?|requirements?)\b/i, /\b(?:desired|expected|expect|target|expectations?|looking for)\b[^?]*\b(?:salary|pay|compensation)\b/i],
    not: /\b(?:hour\w*|month\w*|daily|day|week\w*|now|chf|aud|nzd|sgd|hkd|jpy|sek|nok|dkk|pln|brl|mxn|euros?|pounds?|rupees?|negotiat\w+|equity|eur|gbp|cad|inr)\b|[€£₹]/i,
  },
}
/** About the past, someone else, or a paper: no fact answers it, however it's put. */
const NOT_NOW =
  /\b(?:ever|previous(?:ly)?|past|last|prior|recent(?:ly)?|former(?:ly)?|(?:has|did|was|were) |have you|do you (?:have|hold|possess)|held|(?:current|present) (?:base |annual )?(?:salary|pay|compensation|job|role|position|employer|company)|employ(?:ed|ee)s?|with any(?:one)?|sanction\w*|expir\w*|documents?|prove|prevent\w*|spouse|world|countries|if your)\b/i
const US = /^(?:u\.?s\.?a?\.?|united states|america|alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new (?:hampshire|jersey|mexico|york)|north (?:carolina|dakota)|ohio|oklahoma|oregon|pennsylvania|rhode island|south (?:carolina|dakota)|tennessee|texas|utah|vermont|virginia|washington|west virginia|wisconsin|wyoming|puerto rico|atlanta|austin|baltimore|boston|boulder|charlotte|chicago|cincinnati|cleveland|columbus|dallas|denver|detroit|houston|indianapolis|kansas city|las vegas|los angeles|mesa|miami|milwaukee|minneapolis|nashville|new orleans|nyc|oakland|orlando|philadelphia|phoenix|pittsburgh|raleigh|sacramento|salt lake city|san (?:antonio|diego|francisco|jose|mateo)|scottsdale|seattle|silicon valley|tampa|tempe|tucson|bay area)\b/i
const NOT_A_PLACE = /^(?:the|a|an|our|your|this|work|relocate|travel|start|begin|be|do|full|part|january|february|march|april|may|june|july|august|september|october|november|december|and|or|q[1-4])\b/i
/** Names a place that isn't plainly in the United States ("in Costa Rica", "to Bangalore"): those facts are about the US. */
function namesElsewhere(text: string): boolean {
  if (/\b(?:any other|another|other than|outside)\b/i.test(text)) return true
  for (const m of text.matchAll(/\b(?:[Ii]n|[Tt]o|[Ww]ithin|[Ff]rom|[Ff]or) (?:(?:[Tt]he|[Oo]ur|[Yy]our|an?) )?([A-Z][\w.'-]*(?: [A-Z][\w.'-]*)*)(,? [A-Z]{2}\b)?/g))
    if (!US.test(m[1]) && !NOT_A_PLACE.test(m[1]) && !m[2]) return true
  return /\b(?:canada|mexico|united kingdom|u\.k\.|uk|e\.?u\.?|europe|india|ireland|germany)\b/i.test(text)
}
const ABOUT_THE_US: ReadonlySet<FactKey> = new Set(["work_authorization", "sponsorship", "relocation", "travel"])
/** Asks for your own words, whatever it's about ("Tell us about a time you had to travel"). */
const OPEN_ENDED = /^(?:why|how would|how do you|how did|describe|explain|tell (?:us|me) (?:about|why|how)|walk (?:us|me)|in \d+ words|give an example|what (?:excites|interests|motivates|draws|attracts|makes))\b/i

export type Ask = { kind: AskKind; facts: FactKey[] }

export function askOf(question: string): Ask {
  const text = questionText(question)
    .slice(0, QUESTION_MAX)
    .replace(/[\s?.!:*]+$/, "")
  // The background check in a public trust question is the thing the fact is about.
  if (MINE.test(PUBLIC_TRUST.test(text) ? text.replace(/\bbackground (?:checks?|investigations?|screening)\b/gi, "") : text)) return { kind: "mine", facts: [] }
  if (questionKind(text) === "resume") return { kind: "resume", facts: [] }
  if (OPEN_ENDED.test(text) || NOT_NOW.test(text)) return { kind: "other", facts: [] }
  const elsewhere = namesElsewhere(text)
  const facts = FACT_KEYS.filter((k) => TOPICS[k].asks.some((a) => a.test(text)) && !TOPICS[k].not?.test(text) && !(elsewhere && ABOUT_THE_US.has(k)))
  return facts.length ? { kind: "fact", facts } : { kind: "other", facts: [] }
}

/** The answer About you gives, or what it still needs. Salary is left out unless the form requires it. */
export function answerFromFacts(facts: FactKey[], known: Facts, required: boolean, today: string): { text: string | null; missing: FactKey[]; used: FactKey[]; salaryHeld: boolean } {
  const salaryHeld = facts.includes("salary") && !required
  const wanted = facts.filter((k) => k !== "salary" || required)
  const said = wanted.map((k) => ({ k, says: known[k] ? factSentence(k, known[k].value, today) : null }))
  const missing = said.filter((s) => !s.says).map((s) => s.k)
  return { text: wanted.length && !missing.length ? said.map((s) => s.says).join(" ") : null, missing, used: wanted, salaryHeld }
}

/* ---------------- A job's questions ---------------- */

export const QUESTION_MAX = 1000
export const ANSWER_MAX = 5000
export const PASTE_MAX = 50

export type AppQuestion = {
  /** The wording without case or end punctuation: the same question asked twice is one. */
  key: string
  text: string
  source: "posting" | "pasted"
  /** You pasted it, or the posting's newest resume no longer lists it: it can be taken off. */
  removable: boolean
  required: boolean
  /** Your own answer, which nothing else writes over. */
  answer: { text: string; version: string; on: string } | null
  /** What drafting wrote for it, or why it didn't. Shown only while there's no answer of yours. */
  draft?: Draft | null
}
export type Application = { questions: AppQuestion[]; facts: Facts; drafting: Drafting | null }

/** Whether a question may be sent to Claude for a draft: never a legal or personal one, or one About you answers. */
export const canDraft = (text: string) => askOf(text).kind === "other"

export const questionKey = (text: string) =>
  questionText(text)
    .toLowerCase()
    .replace(/[\s?.!:*]+$/, "")

const REQUIRED = /\s*(?:\*{1,3}|\((?:required|obligatory)\)\*?)$/i
/** A form's choices and placeholders, not questions. */
const NOT_A_QUESTION = /^(?:yes|no|n\/a|(?:please )?(?:select|choose|pick)(?: (?:an?|one)(?: option| answer)?| all that apply)?\s*[.…]*|(?:i )?(?:prefer|choose|do not wish|don't wish) (?:not )?to (?:say|answer|disclose|self-identify).*|optional|required|\W*)$/i
const LINE_START = /^(?:[-•*·–☐☑☒□■○●◯◦▪]\s+|[☐☑☒□■○●◯◦▪]|\(?\d{1,2}[.)]\s+|\*(?=\S))/

/** What you pasted, one question a line, without the form's bullets, numbers and "*" (which means required). */
export function parsePasted(raw: string): { text: string; required: boolean }[] {
  const out = new Map<string, { text: string; required: boolean }>()
  for (const line of raw.split(/\r?\n/)) {
    // Cut first: nothing below sees a line longer than a question can be.
    const bare = line.trim().slice(0, QUESTION_MAX + 20).replace(/\s+/g, " ").replace(/^\*\*([^*]+)\*\*/, "$1").replace(LINE_START, "").trim()
    const required = REQUIRED.test(bare)
    const text = questionText(bare.replace(REQUIRED, "")).slice(0, QUESTION_MAX)
    if (NOT_A_QUESTION.test(text)) continue
    const key = questionKey(text)
    if (key) out.set(key, { text: out.get(key)?.text ?? text, required: required || !!out.get(key)?.required })
  }
  return [...out.values()]
}
