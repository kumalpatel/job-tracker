import type { Metadata } from "next"
import { Suspense } from "react"

import { Applications } from "@/components/pages/applications"
import { getOverview } from "@/lib/data"
import { NO_OVERVIEW } from "@/lib/overview-shared"
import { readView } from "@/lib/routes"

export const metadata: Metadata = { title: "Applications" }

export default function Page({ searchParams }: PageProps<"/applications">) {
  // Not awaited, and read only for Companies and People: the timeline never waits for it, or carries anyone's name.
  const overview = searchParams.then((q) => {
    const one = (v: string | string[] | undefined) => (typeof v === "string" ? v : null)
    return readView({ get: (name) => one(q[name]) }) === "timeline" ? NO_OVERVIEW : getOverview()
  })
  return (
    <Suspense>
      <Applications overview={overview} />
    </Suspense>
  )
}
