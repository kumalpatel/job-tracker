/** A calm full-page message (not found, something went wrong). Needs no data, so it works anywhere. */
import { cn } from "@/lib/utils"

import { shell } from "./styles"

export function StatusPage({ icon: Icon, title, children, actions }: { icon: React.ElementType; title: string; children: React.ReactNode; actions: React.ReactNode }) {
  return (
    <main className={cn(shell, "flex flex-1 flex-col items-center justify-center gap-5 py-16 text-center")}>
      <span className="grid size-14 place-items-center rounded-3xl bg-muted text-muted-foreground">
        <Icon className="size-7" aria-hidden />
      </span>
      <div>
        <h1 className="text-4xl font-black tracking-tighter md:text-5xl dark:text-brand">{title}</h1>
        <div className="mt-2 max-w-md text-muted-foreground">{children}</div>
      </div>
      <div className="flex flex-wrap justify-center gap-2">{actions}</div>
    </main>
  )
}
