import type { Metadata } from "next"

import { Styleguide } from "@/components/pages/styleguide"

export const metadata: Metadata = { title: "Styleguide" }

export default function Page() {
  return <Styleguide />
}
