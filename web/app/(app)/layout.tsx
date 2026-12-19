import { Suspense } from "react"

import { LifecycleProvider } from "@/components/app/lifecycle-provider"
import { Shell } from "@/components/app/shell"
import { saveNotYet, saveOpened, saveSettings, saveStatus, undoActions } from "@/lib/actions"
import { getJobs, getLastRun, getOpened, getSettings, getToday } from "@/lib/data"

const writes = { saveStatus, undoActions, saveOpened, saveNotYet, saveSettings }

/** Every app page shares one lifecycle store, so actions carry across pages. */
export default function AppLayout({ children }: LayoutProps<"/">) {
  // The data is read per request (today's date, the database), so it sits inside Suspense.
  return (
    <Suspense>
      <WithData>{children}</WithData>
    </Suspense>
  )
}

async function WithData({ children }: { children: React.ReactNode }) {
  const [jobs, settings, today, lastRun, opened] = await Promise.all([getJobs(), getSettings(), getToday(), getLastRun(), getOpened()])
  return (
    <LifecycleProvider jobs={jobs} today={today} lastRun={lastRun} aging={settings.aging} cutoff={settings.cutoff} opened={opened} writes={writes}>
      <Shell>{children}</Shell>
    </LifecycleProvider>
  )
}
