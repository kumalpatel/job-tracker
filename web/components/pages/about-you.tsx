"use client"

/** About you (/settings/about-you): the facts application forms keep asking for. Opened from its row in Settings; not in the nav. */
import { ArrowLeft } from "lucide-react"
import Link from "next/link"

import { AboutYou, type AboutYouInfo } from "@/components/app/about-you"
import { PageHeader } from "@/components/app/page-parts"
import { backToSettings, useOpenAtTop } from "@/components/app/settings-spot"
import { focusRing, shell } from "@/components/app/styles"
import { ROUTES } from "@/lib/routes"
import { cn } from "@/lib/utils"

export function AboutYouPage(info: AboutYouInfo) {
  useOpenAtTop()
  return (
    <main className={cn(shell, "flex-1 pt-6 pb-16 md:pt-10")}>
      <Link
        href={ROUTES.settings}
        // Settings puts itself back where you left it (settings-spot.ts).
        scroll={false}
        onClick={backToSettings}
        className={cn("mb-4 inline-flex items-center gap-1.5 rounded-md text-sm font-semibold text-muted-foreground hover:text-foreground", focusRing)}
      >
        <ArrowLeft className="size-4 shrink-0" aria-hidden />
        Back to Settings
      </Link>
      <PageHeader title="About you">Answer once, and it fills in that question on every application.</PageHeader>
      <AboutYou {...info} />
    </main>
  )
}
