import type { Metadata } from "next"
import { Suspense } from "react"

import { ToApply } from "@/components/pages/to-apply"
import { getToApplyResumes } from "@/lib/data"

export const metadata: Metadata = { title: "To apply" }

export default function Page() {
  // Each job's resume is read per request (the tailor queue changes outside the dashboard), so inside Suspense; the cards show meanwhile without it.
  return (
    <Suspense fallback={<ToApply />}>
      <WithResumes />
    </Suspense>
  )
}

async function WithResumes() {
  return <ToApply resumes={await getToApplyResumes()} />
}
