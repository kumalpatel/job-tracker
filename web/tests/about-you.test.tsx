import { expect, it } from "vitest"

import { FACT_GROUPS } from "@/components/app/about-you"
import { FACT_KEYS } from "@/lib/answers-shared"

it("About you shows every fact exactly once", () => {
  expect(FACT_GROUPS.flat().flatMap((g) => g.keys).sort()).toEqual([...FACT_KEYS].sort())
})
