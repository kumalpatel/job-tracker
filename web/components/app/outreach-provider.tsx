"use client"

/**
 * Networking's writes, shared by the job page's Reach out section and Home's Follow-ups due. The
 * app layout passes the server actions in; without them (the /styleguide sandbox, tests) every
 * button that would write is disabled.
 */
import { createContext, useContext } from "react"

import type { ContactStatus, DraftKind, FollowupKind, StartDraftsResult } from "@/lib/outreach-shared"
import type { WroteStatus } from "@/lib/overview-shared"

type Done = { ok: true } | { ok: false; error: string }
type ContactDone = Done & { id?: string; undo?: string }

export type OutreachWrites = {
  startDraftWriting: (jobId: string) => Promise<StartDraftsResult>
  addPerson: (input: { jobId: string; name: string; role?: string; linkedin?: string; fromPost?: boolean; wrote?: { day: string; status: WroteStatus } }) => Promise<ContactDone>
  setPersonStatus: (input: { id: string; status: ContactStatus; version: string }) => Promise<ContactDone>
  removePerson: (input: { id: string }) => Promise<ContactDone>
  restorePerson: (input: { token: string }) => Promise<Done & { id?: string }>
  editDraft: (input: { jobId: string; kind: DraftKind; text: string; version: string }) => Promise<Done & { version?: string }>
  markInterviewedAction: (input: { jobId: string }) => Promise<Done & { id?: string }>
  undoInterviewedAction: (input: { id: string; jobId: string }) => Promise<Done>
  settleFollowupAction: (input: { kind: FollowupKind; refId: string; how: "done" | "skipped" }) => Promise<ContactDone>
  undoFollowupAction: (input: { kind: "check_in" | "thank_you"; refId: string }) => Promise<Done>
}

const Ctx = createContext<OutreachWrites | null>(null)

export const useOutreachWrites = () => useContext(Ctx)

export function OutreachProvider({ writes, children }: { writes?: OutreachWrites; children: React.ReactNode }) {
  return <Ctx.Provider value={writes ?? null}>{children}</Ctx.Provider>
}
