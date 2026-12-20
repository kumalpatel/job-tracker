import type { Metadata } from "next"
import { Suspense } from "react"

import { SettingsPage } from "@/components/pages/settings"
import { saveFilters, saveSource } from "@/lib/actions"
import { getResume, getSettings, getSources } from "@/lib/data"

export const metadata: Metadata = { title: "Settings" }

const writes = { saveFilters, saveSource }

export default function Page() {
  // Read per request from the database, so inside Suspense.
  return (
    <Suspense>
      <WithData />
    </Suspense>
  )
}

async function WithData() {
  const [settings, sources, resume] = await Promise.all([getSettings(), getSources(), getResume()])
  return <SettingsPage filters={settings.filters} passing={settings.passing} movingPassing={settings.movingPassing} filtersPending={settings.filtersPending} sources={sources} resume={resume} writes={writes} />
}
