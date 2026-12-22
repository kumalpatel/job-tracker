import { Suspense } from "react"

import { Home } from "@/components/pages/home"
import { getEmail, getFollowups, getToApplyResumes, getTodayTailoring } from "@/lib/data"

export default function Page() {
  // Today's tailoring and the email watcher are read per request, so inside Suspense; Home shows meanwhile without them.
  return (
    <Suspense fallback={<Home batch={null} />}>
      <WithData />
    </Suspense>
  )
}

async function WithData() {
  const [batch, email, followups, resumes] = await Promise.all([getTodayTailoring(), getEmail(), getFollowups(), getToApplyResumes()])
  return <Home batch={batch} emails={email.items} followups={followups} resumes={resumes} />
}
