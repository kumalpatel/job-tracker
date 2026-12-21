import { Suspense } from "react"

import { LifecycleProvider } from "@/components/app/lifecycle-provider"
import { RunProvider } from "@/components/app/run-provider"
import { Shell } from "@/components/app/shell"
import { TailorProvider } from "@/components/app/tailor-provider"
import { saveNotYet, saveOpened, saveSettings, saveStatus, setDailyRun, startRefresh, startRescore, startTailoring, startTopMatches, undoActions } from "@/lib/actions"
import { getJobs, getLastRun, getOpened, getSchedule, getSettings, getToday } from "@/lib/data"

const writes = { saveStatus, undoActions, saveOpened, saveNotYet, saveSettings }
const runWrites = { startRefresh, startRescore, setDailyRun }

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
  const [jobs, settings, today, lastRun, opened, schedule] = await Promise.all([getJobs(), getSettings(), getToday(), getLastRun(), getOpened(), getSchedule()])
  return (
    <LifecycleProvider jobs={jobs} today={today} lastRun={lastRun} aging={settings.aging} cutoff={settings.cutoff} opened={opened} writes={writes}>
      <RunProvider schedule={schedule} jobs={jobs} writes={runWrites} filtersPending={settings.filtersPending}>
        <TailorProvider start={startTailoring} startBatch={startTopMatches}>
          <Shell moving={settings.filters.worthMoving}>{children}</Shell>
        </TailorProvider>
      </RunProvider>
    </LifecycleProvider>
  )
}
