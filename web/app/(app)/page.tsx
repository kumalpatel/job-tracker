import { Suspense } from "react"

import { Home } from "@/components/pages/home"
import { getTailorBatch } from "@/lib/data"

export default function Page() {
  // The latest overnight batch is read per request, so inside Suspense; Home shows meanwhile without it.
  return (
    <Suspense fallback={<Home batch={null} />}>
      <WithData />
    </Suspense>
  )
}

async function WithData() {
  const { latest } = await getTailorBatch()
  return <Home batch={latest} />
}
