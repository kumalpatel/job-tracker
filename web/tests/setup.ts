import "@testing-library/jest-dom/vitest"

import { cleanup } from "@testing-library/react"
import { afterEach } from "vitest"

// Vitest runs without globals, so Testing Library can't clean up between tests by itself.
afterEach(cleanup)
// A Settings change sent as the page unloaded is remembered here for the next load (lib/unsent):
// one test's mustn't reach the next.
afterEach(() => {
  if (typeof sessionStorage !== "undefined") sessionStorage.clear()
})
