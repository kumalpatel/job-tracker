"use client"

/** About you (/about-you): your profile, the facts application forms keep asking for. Opened from the top bar and from a job page. */
import { ArrowLeft } from "lucide-react"
import Link from "next/link"

import { AboutYou, type AboutYouInfo } from "@/components/app/about-you"
import { useLifecycle } from "@/components/app/lifecycle-provider"
import { usePreviousPage } from "@/components/app/nav-history"
import { PageHeader } from "@/components/app/page-parts"
import { goBack, useOpenAtTop } from "@/components/app/settings-spot"
import { focusRing, shell } from "@/components/app/styles"
import { FACTS } from "@/lib/answers-shared"
import { backTo, ROUTES } from "@/lib/routes"
import { cn } from "@/lib/utils"

export function AboutYouPage(info: AboutYouInfo) {
  useOpenAtTop()
  const L = useLifecycle()
  const back = backTo(usePreviousPage(ROUTES.aboutYou), (id) => L.get(id)?.title)
  const set = FACTS.filter((f) => info.facts[f.key]).length
  return (
    <main className={cn(shell, "flex-1 pt-6 pb-16 md:pt-10")}>
      <Link
        href={back.href}
        // Every page puts itself back where you left it (settings-spot.ts).
        scroll={false}
        onClick={goBack}
        className={cn("mb-2 inline-flex min-h-9 items-center gap-1.5 rounded-md text-sm font-semibold text-muted-foreground hover:text-foreground", focusRing)}
      >
        <ArrowLeft className="size-4 shrink-0" aria-hidden />
        <span className="wrap-anywhere">Back to {back.label}</span>
      </Link>
      <PageHeader title="About you">
        Answer once, and it fills in that question on every application. <span className="font-semibold text-foreground tabular-nums">{set}</span> of {FACTS.length} set. Skip any you like.
      </PageHeader>
      <AboutYou {...info} />
    </main>
  )
}
