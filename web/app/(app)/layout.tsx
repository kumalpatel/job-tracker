import { LifecycleProvider } from "@/components/app/lifecycle-provider"
import { Shell } from "@/components/app/shell"
import { getJobs, getLastRun, getSettings, getToday } from "@/lib/data"

/** Every app page shares one lifecycle store, so actions carry across pages. */
export default async function AppLayout({ children }: LayoutProps<"/">) {
  const [jobs, settings, today, lastRun] = await Promise.all([getJobs(), getSettings(), getToday(), getLastRun()])
  return (
    <LifecycleProvider jobs={jobs} today={today} lastRun={lastRun} aging={settings.aging} cutoff={settings.cutoff}>
      <Shell>{children}</Shell>
    </LifecycleProvider>
  )
}
