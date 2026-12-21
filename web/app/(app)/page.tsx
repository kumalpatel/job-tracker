import { Suspense } from "react"

import { Home } from "@/components/pages/home"
import { getEmail, getTailorBatch } from "@/lib/data"

export default function Page() {
  // The latest overnight batch and the email watcher are read per request, so inside Suspense; Home shows meanwhile without them.
  return (
    <Suspense fallback={<Home batch={null} />}>
      <WithData />
    </Suspense>
  )
}

async function WithData() {
  const [{ latest }, email] = await Promise.all([getTailorBatch(), getEmail()])
  return <Home batch={latest} emails={email.items} />
}
