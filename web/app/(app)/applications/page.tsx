import type { Metadata } from "next"
import { Suspense } from "react"

import { Applications } from "@/components/pages/applications"

export const metadata: Metadata = { title: "Applications" }

export default function Page() {
  return (
    <Suspense>
      <Applications />
    </Suspense>
  )
}
