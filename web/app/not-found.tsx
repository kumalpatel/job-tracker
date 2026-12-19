import type { Metadata } from "next"

import { NotFoundView } from "@/components/app/not-found-view"

export const metadata: Metadata = { title: "Not found" }

/** Any URL that isn't an app page, and unknown job links (proxy.ts sends them here, with a 404). */
export default function NotFound() {
  return <NotFoundView />
}
