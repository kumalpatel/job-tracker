import type { Metadata } from "next"
import { Suspense } from "react"

import { WorthMoving } from "@/components/pages/new-matches"
import { getSettings } from "@/lib/data"

export const metadata: Metadata = { title: "Worth moving for" }

export default function Page() {
  return (
    <Suspense>
      <Moving />
    </Suspense>
  )
}

/** Reads the switch per request: while it's off, the page says so instead of showing an empty list. */
async function Moving() {
  const { filters } = await getSettings()
  return <WorthMoving on={filters.worthMoving} />
}
