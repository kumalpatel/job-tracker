import { Suspense } from "react"

import { EmailProvider } from "@/components/app/email-provider"
import { LifecycleProvider } from "@/components/app/lifecycle-provider"
import { OutreachProvider } from "@/components/app/outreach-provider"
import { RunProvider } from "@/components/app/run-provider"
import { Shell } from "@/components/app/shell"
import { TailorProvider } from "@/components/app/tailor-provider"
import { addPerson, editDraft, markInterviewedAction, removePerson, restorePerson, setPersonStatus, settleFollowupAction, startDraftWriting, undoFollowupAction, undoInterviewedAction, saveNotYet, saveOpened, saveSettings, saveStatus, pickEmailJob, putAwayEmail, revertEmailAction, setDailyRun, setEmailOn, startEmail, undoEmailApplied, startRefresh, startRescore, restartTailoring, startTailoring, startTopMatches, undoActions } from "@/lib/actions"
import { getEmailState, getFactNeeded, getJobs, getLastRun, getOpened, getSchedule, getSettings, getToday } from "@/lib/data"

const writes = { saveStatus, undoActions, saveOpened, saveNotYet, saveSettings }
const runWrites = { startRefresh, startRescore, setDailyRun }
const outreachWrites = { startDraftWriting, addPerson, setPersonStatus, removePerson, restorePerson, editDraft, markInterviewedAction, undoInterviewedAction, settleFollowupAction, undoFollowupAction }
const emailWrites = { startEmail, setEmailOn, pickEmailJob, putAwayEmail, undoEmailApplied, revertEmailAction }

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
  const [jobs, settings, today, lastRun, opened, schedule, email, factNeeded] = await Promise.all([getJobs(), getSettings(), getToday(), getLastRun(), getOpened(), getSchedule(), getEmailState(), getFactNeeded()])
  return (
    <LifecycleProvider jobs={jobs} today={today} lastRun={lastRun} aging={settings.aging} cutoff={settings.cutoff} opened={opened} writes={writes}>
      <RunProvider schedule={schedule} jobs={jobs} writes={runWrites} filtersPending={settings.filtersPending}>
        <TailorProvider start={startTailoring} startBatch={startTopMatches} restart={restartTailoring}>
          <EmailProvider initial={email} writes={emailWrites}>
            <OutreachProvider writes={outreachWrites}>
              <Shell moving={settings.filters.worthMoving} factNeeded={{ needed: factNeeded }}>
                {children}
              </Shell>
            </OutreachProvider>
          </EmailProvider>
        </TailorProvider>
      </RunProvider>
    </LifecycleProvider>
  )
}
