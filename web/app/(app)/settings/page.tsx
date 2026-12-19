import type { Metadata } from "next"
import { Suspense } from "react"

import { SettingsPage } from "@/components/pages/settings"
import { getResume, getSettings, getSources } from "@/lib/data"

export const metadata: Metadata = { title: "Settings" }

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
  return <SettingsPage filters={settings.filters} sources={sources} resume={resume} />
}
