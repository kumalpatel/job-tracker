"use client"

import { Check, type LucideIcon } from "lucide-react"

import { focusRing, press } from "@/components/app/styles"
import { Toggle } from "@/components/ui/toggle"
import { cn } from "@/lib/utils"

/** One "Where" toggle chip: a place, or Remote (US). On: accent border, tint and text with a check;
 * off: muted text with its own outlined icon. */
export function WhereChip({ on, onChange, icon: Icon, children }: { on: boolean; onChange: (on: boolean) => void; icon: LucideIcon; children: React.ReactNode }) {
  return (
    <Toggle
      variant="outline"
      size="lg"
      pressed={on}
      onPressedChange={onChange}
      className={cn(
        "gap-2 rounded-full px-3 text-muted-foreground aria-pressed:border-brand aria-pressed:bg-brand/10 aria-pressed:text-brand aria-pressed:hover:bg-brand/12",
        focusRing,
        press,
      )}
    >
      {on ? <Check aria-hidden /> : <Icon aria-hidden />}
      {children}
    </Toggle>
  )
}
