"use client"

/**
 * Memory for stepping through a list, kept above the routes. Each /job/<id> is its own page
 * instance, so the frozen order of the list you're working through has to live here, or it would
 * reset on every step.
 *
 * `visit` goes up each time you land on a page that isn't a job page, so arriving at a job from a
 * list always re-reads that list.
 */
import { usePathname } from "next/navigation"
import { createContext, Suspense, useCallback, useContext, useEffect, useMemo, useState } from "react"

export type StepSnapshot = {
  /** Which list (and filter) this is: "new:data". */
  key: string
  /** Job ids in the order the list had on arrival. */
  ids: string[]
  /** The job the snapshot was taken for. */
  forId: string | null
  visit: number
}

type Memory = { visit: number; snap: StepSnapshot | null; setSnap: (s: StepSnapshot) => void }

const Ctx = createContext<Memory>({ visit: 0, snap: null, setSnap: () => {} })
export const useStepMemory = () => useContext(Ctx)

export const isJobPage = (pathname: string) => pathname.startsWith("/job/")

export function StepMemoryProvider({ children }: { children: React.ReactNode }) {
  const [visit, setVisit] = useState<{ path: string | null; n: number }>({ path: null, n: 0 })
  const noteVisit = useCallback(
    (path: string) => setVisit((v) => (v.path === path ? v : { path, n: isJobPage(path) ? v.n : v.n + 1 })),
    [],
  )
  const [snap, setSnap] = useState<StepSnapshot | null>(null)
  const value = useMemo(() => ({ visit: visit.n, snap, setSnap }), [visit.n, snap])
  return (
    <Ctx.Provider value={value}>
      {/* The URL is only known at request time, so its read sits in its own Suspense boundary. */}
      <Suspense>
        <VisitTracker onVisit={noteVisit} />
      </Suspense>
      {children}
    </Ctx.Provider>
  )
}

function VisitTracker({ onVisit }: { onVisit: (path: string) => void }) {
  const pathname = usePathname()
  useEffect(() => onVisit(pathname), [pathname, onVisit])
  return null
}
