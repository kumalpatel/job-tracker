import type { Metadata } from "next"

import { NotFoundView } from "@/components/app/not-found-view"

export const metadata: Metadata = { title: "Not found" }

/** Any URL that isn't an app page. */
export default function NotFound() {
  return <NotFoundView />
}
