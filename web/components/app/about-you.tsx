"use client"

/**
 * The facts on About you, in groups: each is a question and its choices, with the day you set it. Nothing is
 * filled in for you: what your resume library says is offered, and "Use this" confirms it.
 */
import { Lock } from "lucide-react"
import { useId, useLayoutEffect, useRef, useState } from "react"

import { Button } from "@/components/ui/button"
import { factDef, factLabel, FACTS, factSentence, type FactDef, type FactKey, type Facts } from "@/lib/answers-shared"
import { formatDate } from "@/lib/format"
import { cn } from "@/lib/utils"

import { useAnswerSave, useRowFocus } from "./answers-client"
import { FactControl, factToast } from "./fact-control"
import { useLifecycle } from "./lifecycle-provider"
import { press, typeScale } from "./styles"

export type AboutYouInfo = { facts: Facts; suggestions: Partial<Record<FactKey, string>> }

/** Every fact once, in the order they're shown: two columns on wide screens. */
export const FACT_GROUPS: { title: string; keys: FactKey[] }[][] = [
  [
    { title: "Working in the U.S.", keys: ["work_authorization", "sponsorship"] },
    { title: "Home, moving and travel", keys: ["location", "airport", "relocation", "travel"] },
  ],
  [
    { title: "Checks and interviews", keys: ["public_trust", "identity_check", "camera"] },
    // Start date last: its day field opens below its choices.
    { title: "Pay and start", keys: ["salary", "start_date"] },
  ],
]

export function AboutYou({ facts, suggestions }: AboutYouInfo) {
  const set = FACTS.filter((f) => facts[f.key]).length
  return (
    <>
      <p className="mb-4 text-sm">
        <span className="font-semibold tabular-nums">{set}</span> of {FACTS.length} set. Skip any you&apos;d rather answer yourself.
      </p>
      <div className="grid grid-cols-1 items-start gap-4 md:gap-6 lg:grid-cols-2">
        {FACT_GROUPS.map((column) => (
          <div key={column[0].title} className="flex flex-col gap-4 md:gap-6">
            {column.map((g) => (
              <section key={g.title} aria-label={g.title} className="rounded-3xl border bg-card px-5 pt-5 pb-2 md:px-6 md:pt-6">
                <h2 className={typeScale.sectionTitle}>{g.title}</h2>
                <ul className="divide-y">
                  {g.keys.map((k) => (
                    <FactRow key={k} def={factDef(k)} facts={facts} suggestion={suggestions[k] ?? null} />
                  ))}
                </ul>
              </section>
            ))}
          </div>
        ))}
      </div>
      <p className="mt-6 flex items-start gap-2 text-sm text-muted-foreground">
        <Lock className="mt-0.5 size-4 shrink-0" aria-hidden />
        Kept on this Mac. Never sent to Claude or written to a log.
      </p>
    </>
  )
}

/** Saving a fact, with the toast and Undo (which puts the old value and its date back). */
export function useSaveFact() {
  const L = useLifecycle()
  const save = useAnswerSave()
  return async (key: FactKey, value: string | null, detail: string, on?: { saved: (version: string) => void; undone: () => void }): Promise<boolean> => {
    const undo = (before: { value: string; setAt: string } | null, expect: string | undefined) =>
      save({ do: "fact", key, value: before?.value ?? null, setAt: before?.setAt, expect }, "Couldn't undo", () => {
        on?.undone()
        L.notify({ kind: "refreshed", headline: "Undone", where: before ? factToast(key, before.value) : "not set, as before", detail, link: null })
      })
    return save({ do: "fact", key, value }, "Couldn't save", (r) => {
      on?.saved(r.version ?? "")
      L.notify({ kind: "refreshed", headline: value === null ? "Cleared" : "Saved", where: value === null ? "it's no longer filled in" : factToast(key, value), detail, link: null, onUndo: () => void undo(r.was ?? null, r.version) })
    })
  }
}

function FactRow({ def, facts, suggestion }: { def: FactDef; facts: Facts; suggestion: string | null }) {
  const L = useLifecycle()
  const saveFact = useSaveFact()
  const { home, arm, settle } = useRowFocus()
  const titleId = useId()
  /** Picked here and maybe not on the page yet: `over` is the versions it replaces, `version` its own once saved. */
  const [picked, setPicked] = useState<{ value: string | null; over: string[]; version: string | null } | null>(null)
  const [saving, setSaving] = useState(false)
  /** A choice made while one is being saved: the last one wins. */
  const next = useRef<{ value: string | null } | null>(null)
  const running = useRef(false)
  const given = facts[def.key] ?? null
  const onPage = given ? `${given.value}|${given.setAt}` : ""
  const ahead = !!picked && (saving || (onPage !== picked.version && picked.over.includes(onPage)))
  if (picked && !ahead) setPicked(null)
  const fact = ahead ? (picked.value === null ? null : { value: picked.value, setOn: L.today }) : given
  const passed = !!fact && factSentence(def.key, fact.value, L.today) === null
  useLayoutEffect(settle)

  const save = async (value: string | null) => {
    arm()
    // A choice shows at once. What you typed waits for the save, so a failed one doesn't lose it.
    if (value === null || def.options?.some((o) => o.value === value)) setPicked((p) => ({ value, over: [...(p?.over ?? []), p?.version ?? onPage], version: null }))
    if (running.current) {
      next.current = { value }
      return
    }
    running.current = true
    setSaving(true)
    for (let now: { value: string | null } | null = { value }; now; ) {
      const { value: v } = now
      const ok = await saveFact(def.key, v, v === null ? def.label : "Used for every job", {
        saved: (version) => {
          const newer = !!next.current
          setPicked((p) => (newer ? p && { ...p, over: [...p.over, version] } : { value: v, over: p?.over ?? [onPage], version }))
        },
        undone: () => setPicked(null),
      })
      now = next.current
      next.current = null
      if (!ok && !now) setPicked(null)
    }
    running.current = false
    setSaving(false)
  }
  // The keys keep focus from sliding from Clear onto Use this: it goes to the question instead.
  const under = fact ? (
    <>
      <span className={passed ? "font-semibold text-warning" : "text-muted-foreground"}>{passed ? "This day has passed: set a new one" : `Set ${formatDate(fact.setOn)}`}</span>
      <Button key="clear" variant="ghost" size="sm" onClick={() => save(null)} aria-label={`Clear ${def.label}`} className={cn("text-muted-foreground", press)}>
        Clear
      </Button>
    </>
  ) : suggestion ? (
    <>
      <span className="mr-1 min-w-0 truncate text-muted-foreground">
        Your library says <span className="font-semibold text-foreground">{factLabel(def.key, suggestion)}</span>
      </span>
      <Button key="use" variant="outline" size="sm" onClick={() => save(suggestion)} aria-label={`Use this for ${def.label}`} className={cn("shrink-0", press)}>
        Use this
      </Button>
    </>
  ) : null
  return (
    <li data-hold={`fact:${def.key}`} className="pt-4 pb-2">
      <h3 ref={home} id={titleId} tabIndex={-1} className="text-sm font-semibold outline-none">
        {def.question}
      </h3>
      {def.hint && <p className="text-sm text-muted-foreground">{def.hint}</p>}
      <div className="mt-2">
        <FactControl factKey={def.key} value={fact?.value ?? null} today={L.today} busy={false} onSave={save} labelledBy={titleId} under={under} />
      </div>
    </li>
  )
}
