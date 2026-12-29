"use client"

/**
 * One fact About you, as a control: a choice where possible, else a short text or a yearly range. The same
 * one on About you (its choices as chips) and under a question on the job page (as a menu). A choice saves when
 * picked; the rest have Save. `under` (About you) is the line below it, only while it has something to say: an error or
 * a hint takes its place. Once shown it stays ("Not set."), so clearing a fact never shortens the page.
 */
import { Circle, CircleCheck } from "lucide-react"
import { useId, useState } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { cleanFact, factDef, factLabel, type FactKey } from "@/lib/answers-shared"
import { cn } from "@/lib/utils"

import { busyButton, focusRing, press } from "./styles"

const ON_A_DATE = "date"
/** A choice, like the places in Settings. */
export const choiceChip = "rounded-full px-3 text-muted-foreground aria-pressed:border-brand aria-pressed:bg-brand/10 aria-pressed:text-brand aria-pressed:hover:bg-brand/12 dark:aria-pressed:border-brand dark:aria-pressed:bg-brand/10 dark:aria-pressed:hover:bg-brand/12"

export function FactControl({ factKey, value, today, busy, onSave, labelledBy, under }: { factKey: FactKey; value: string | null; today: string; busy: boolean; onSave: (value: string) => void; labelledBy: string; under?: React.ReactNode }) {
  const def = factDef(factKey)
  const chips = under !== undefined
  const [low, high] = def.input === "range" && value ? value.split("-").map((n) => Number(n).toLocaleString("en-US")) : ["", ""]
  const savedDate = value?.startsWith("date:") ? value.slice(5) : ""
  const [first, setFirst] = useState(def.input === "range" ? low : def.input === "text" ? (value ?? "") : savedDate)
  const [second, setSecond] = useState(high)
  const [dating, setDating] = useState(!!savedDate)
  /** On About you the day field keeps its space once it has shown, so closing it never shortens the page. */
  const [dated, setDated] = useState(dating)
  if (dating && !dated) setDated(true)
  const [error, setError] = useState<string | null>(null)
  const lined = !!error || (dating && !savedDate) || !!under
  const [hadLine, setHadLine] = useState(lined)
  if (lined && !hadLine) setHadLine(true)
  const errorId = useId()
  // The saved value changed (saved, cleared, Undo, another tab): show that.
  const [seen, setSeen] = useState(value)
  if (seen !== value) {
    setSeen(value)
    setFirst(def.input === "range" ? low : def.input === "text" ? (value ?? "") : savedDate)
    setSecond(high)
    setDating(!!savedDate)
    setError(null)
  }

  const typed = def.input === "range" ? [first, second].map((s) => s.replace(/[$,\s]/g, "")).join("-") : def.input === "text" ? first : `date:${first}`
  const submit = () => {
    if (busy) return
    const clean = cleanFact(factKey, typed)
    if (!clean || (clean.startsWith("date:") && clean.slice(5) < today)) {
      setError(def.input === "range" ? "Enter two amounts, the lower one first." : def.input === "text" ? "Type your city and state." : "Pick a day from today on.")
      return
    }
    setError(null)
    onSave(clean)
  }
  const type = (set: (v: string) => void, v: string) => {
    set(v)
    setError(null)
  }
  const field = { "aria-invalid": !!error || undefined, "aria-describedby": error ? errorId : undefined, autoComplete: "off" }
  const enter = (e: React.KeyboardEvent) => {
    if (e.key === "Enter") submit()
  }
  const saveButton = (
    <Button variant="outline" onClick={submit} aria-disabled={busy || undefined} className={cn("shrink-0", press, busyButton)}>
      Save
    </Button>
  )

  const chosen = dating ? ON_A_DATE : value && def.options?.some((o) => o.value === value) ? value : null
  const pick = (v: string | null) => {
    if (busy || !v) return
    if (v === ON_A_DATE) return setDating(true)
    setDating(false)
    setError(null)
    if (v !== value) onSave(v)
  }

  return (
    <div className="flex w-full flex-col gap-2">
      {def.options && chips && (
        <div role="group" aria-labelledby={labelledBy} className="flex flex-wrap gap-2">
          {[...def.options, ...(def.dated ? [{ value: ON_A_DATE, label: def.dated }] : [])].map((o) => (
            <Button key={o.value} variant="outline" onClick={() => pick(o.value)} aria-pressed={chosen === o.value} aria-disabled={busy || undefined} className={cn(choiceChip, press)}>
              {/* The same size either way, so choosing one never rewraps the row. */}
              {chosen === o.value ? <CircleCheck aria-hidden /> : <Circle aria-hidden />}
              {o.label}
            </Button>
          ))}
        </div>
      )}
      {def.options && !chips && (
        <Select value={chosen} onValueChange={pick}>
          <SelectTrigger aria-labelledby={labelledBy} aria-disabled={busy || undefined} className={cn("w-full bg-card", focusRing)}>
            <SelectValue>{(v: string | null) => (v === ON_A_DATE ? def.dated : (def.options!.find((o) => o.value === v)?.label ?? <span className="text-muted-foreground">Choose…</span>))}</SelectValue>
          </SelectTrigger>
          <SelectContent align="start" alignItemWithTrigger={false} className="w-auto min-w-48">
            {def.options.map((o) => (
              <SelectItem key={o.value} value={o.value}>
                {o.label}
              </SelectItem>
            ))}
            {def.dated && <SelectItem value={ON_A_DATE}>{def.dated}</SelectItem>}
          </SelectContent>
        </Select>
      )}
      {def.options && (dating || (chips && dated)) && (
        <div className={cn("flex gap-2", !dating && !!value && "invisible")}>
          <Input type="date" min={today} value={first} onChange={(e) => type(setFirst, e.target.value)} onKeyDown={enter} aria-label="Start date" className="min-w-0 flex-1" {...field} />
          {saveButton}
        </div>
      )}
      {def.input === "text" && (
        <div className="flex gap-2">
          <Input value={first} maxLength={100} placeholder={def.placeholder} onChange={(e) => type(setFirst, e.target.value)} onKeyDown={enter} aria-labelledby={labelledBy} className="min-w-0 flex-1" {...field} />
          {saveButton}
        </div>
      )}
      {def.input === "range" && (
        <div className="flex items-center gap-2">
          <Input inputMode="numeric" placeholder="From" value={first} onChange={(e) => type(setFirst, e.target.value)} onKeyDown={enter} aria-label="Lowest yearly salary, in dollars" className="min-w-0 flex-1 tabular-nums" {...field} />
          <Input inputMode="numeric" placeholder="To" value={second} onChange={(e) => type(setSecond, e.target.value)} onKeyDown={enter} aria-label="Highest yearly salary, in dollars" className="min-w-0 flex-1 tabular-nums" {...field} />
          {saveButton}
        </div>
      )}
      {(error || (chips && (lined || hadLine))) && (
        <div className={cn("flex items-center gap-x-1 text-sm", chips && "-mt-1 -mb-2 min-h-8")}>
          {error ? (
            <p id={errorId} role="alert" className="font-semibold text-destructive">
              {error}
            </p>
          ) : dating && !savedDate ? (
            <p className="text-muted-foreground">Pick a day, then Save.</p>
          ) : (
            (under ?? <p className="text-muted-foreground">Not set.</p>)
          )}
        </div>
      )}
    </div>
  )
}

/** What a saved fact's toast names. */
export const factToast = (key: FactKey, value: string) => `${factDef(key).label}: ${factLabel(key, value)}`
