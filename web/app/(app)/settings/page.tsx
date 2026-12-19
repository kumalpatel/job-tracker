import type { Metadata } from "next"

import { SettingsPage } from "@/components/pages/settings"
import { getResume, getSettings, getSources } from "@/lib/data"

export const metadata: Metadata = { title: "Settings" }

export default async function Page() {
  const [settings, sources, resume] = await Promise.all([getSettings(), getSources(), getResume()])
  return <SettingsPage filters={settings.filters} sources={sources} resume={resume} />
}
