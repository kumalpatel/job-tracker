import type { Metadata } from "next"

import { ToApply } from "@/components/pages/to-apply"

export const metadata: Metadata = { title: "To apply" }

export default function Page() {
  return <ToApply />
}
