import type { Metadata } from "next"
import { Suspense } from "react"

import { NewMatches } from "@/components/pages/new-matches"

export const metadata: Metadata = { title: "New matches" }

export default function Page() {
  return (
    <Suspense>
      <NewMatches />
    </Suspense>
  )
}
