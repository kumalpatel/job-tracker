"use client"

/** Search every job, including ones hidden after N days untouched. ⌘K, Ctrl+K or / opens it. */
import { useRouter } from "next/navigation"
import { createContext, useContext, useEffect, useMemo, useState } from "react"

import { Command, CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command"
import { MOVING_PLACE, STATUS_LABEL } from "@/lib/lifecycle"
import { jobHref } from "@/lib/routes"
import type { Job } from "@/lib/types"

import { DegreeNote } from "./job-parts"
import { isTypingTarget } from "./keys"
import { useLifecycle } from "./lifecycle-provider"

const MAX_RESULTS = 40

const Ctx = createContext<{ open: () => void }>({ open: () => {} })
export const useSearch = () => useContext(Ctx)

export function SearchProvider({ children }: { children: React.ReactNode }) {
  const [isOpen, setOpen] = useState(false)
  const [query, setQuery] = useState("")
  const L = useLifecycle()
  const router = useRouter()

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const k = e.key.toLowerCase()
      const combo = (e.metaKey || e.ctrlKey) && k === "k"
      const slash = k === "/" && !e.metaKey && !e.ctrlKey && !e.altKey
      if (!combo && !slash) return
      if (slash && isTypingTarget(e.target)) return
      e.preventDefault()
      setOpen((o) => !o)
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [])

  const results = useMemo(() => L.search(query).slice(0, MAX_RESULTS), [L, query])
  const go = (j: Job) => {
    setOpen(false)
    setQuery("")
    router.push(jobHref(j.id))
  }
  const ctx = useMemo(() => ({ open: () => setOpen(true) }), [])

  return (
    <Ctx.Provider value={ctx}>
      {children}
      <CommandDialog
        open={isOpen}
        onOpenChange={(o) => {
          setOpen(o)
          if (!o) setQuery("")
        }}
        title="Search all jobs"
        description="Title, company or location. Finds every job, including hidden ones."
        className="sm:max-w-2xl"
      >
        <Command shouldFilter={false}>
          <CommandInput value={query} onValueChange={setQuery} placeholder="Search every job by title, company or location…" />
          <CommandList className="max-h-96">
            {query.trim() ? (
              <>
                <CommandEmpty>No job matches “{query}”.</CommandEmpty>
                {results.length > 0 && (
                  <CommandGroup
                    heading={`${results.length === MAX_RESULTS ? `First ${MAX_RESULTS}` : results.length} ${results.length === 1 ? "job" : "jobs"}, best match first`}
                  >
                    {results.map((j) => (
                      <ResultItem key={j.id} job={j} onSelect={() => go(j)} />
                    ))}
                  </CommandGroup>
                )}
              </>
            ) : (
              <CommandGroup heading={`Hidden after ${L.aging.hideAfterDays} days untouched · only search shows these (${L.lists.hidden.length})`}>
                {L.lists.hidden.map((j) => (
                  <ResultItem key={j.id} job={j} onSelect={() => go(j)} />
                ))}
                {L.lists.hidden.length === 0 && <p className="px-2 py-3 text-sm text-muted-foreground">Nothing is hidden right now.</p>}
              </CommandGroup>
            )}
          </CommandList>
        </Command>
      </CommandDialog>
    </Ctx.Provider>
  )
}

function ResultItem({ job, onSelect }: { job: Job; onSelect: () => void }) {
  const { ageNote } = useLifecycle()
  // A Worth moving for job says so, so it's clear it isn't in New matches.
  const where = job.status === "new" ? `${job.moveFor && !job.added ? `${MOVING_PLACE} · ` : ""}${ageNote(job)}` : STATUS_LABEL[job.status]
  return (
    <CommandItem value={job.id} onSelect={onSelect} className="flex-col items-start gap-0.5 py-2">
      <span className="w-full truncate font-semibold">{job.title}</span>
      <span className="w-full truncate text-xs text-muted-foreground">
        {job.company} · {where}
      </span>
      <DegreeNote job={job} />
    </CommandItem>
  )
}
