import type { Metadata } from "next"
import { headers } from "next/headers"
import { Suspense } from "react"

import { SettingsPage } from "@/components/pages/settings"
import { resumeCompany, saveFilters, saveSource, saveTailorBatch } from "@/lib/actions"
import { getFactNeeded, getResume, getSettings, getSources, getTailorBatch } from "@/lib/data"
import { onThisComputer } from "@/lib/same-origin"
import { upgradeOutdatedSchedule } from "@/lib/schedule"

export const metadata: Metadata = { title: "Settings" }

const writes = { saveFilters, saveSource, resumeCompany, saveTailorBatch }

export default function Page() {
  // Read per request from the database, so inside Suspense.
  return (
    <Suspense>
      <WithData />
    </Suspense>
  )
}

async function WithData() {
  // A daily-check file from before overnight tailoring is brought up to date in the background,
  // only when Settings is opened on this computer (like the daily-run switch, lib/actions.ts).
  if (onThisComputer(await headers())) void upgradeOutdatedSchedule()
  const [settings, sources, resume, tailorBatch, factNeeded] = await Promise.all([getSettings(), getSources(), getResume(), getTailorBatch(), getFactNeeded()])
  return (
    <SettingsPage
      filters={settings.filters}
      passing={settings.passing}
      movingPassing={settings.movingPassing}
      salesHidden={settings.salesHidden}
      filtersPending={settings.filtersPending}
      sources={sources}
      resume={resume}
      tailorBatch={tailorBatch}
      factNeeded={factNeeded}
      writes={writes}
    />
  )
}
