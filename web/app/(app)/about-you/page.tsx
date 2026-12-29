import type { Metadata } from "next"
import { Suspense } from "react"

import { AboutYouPage } from "@/components/pages/about-you"
import { getAboutYou } from "@/lib/data"

export const metadata: Metadata = { title: "About you" }

export default function Page() {
  // Read per request from the database, so inside Suspense.
  return (
    <Suspense>
      <WithData />
    </Suspense>
  )
}

async function WithData() {
  return <AboutYouPage {...await getAboutYou()} />
}
