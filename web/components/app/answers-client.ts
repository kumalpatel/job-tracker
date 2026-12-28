"use client"

/** Saving answers and facts from the page (app/api/answers): a toast says what happened, then the page reloads in place. */
import { useCallback, useRef } from "react"

import type { AnswersResult } from "@/lib/answers"

import { useLifecycle } from "./lifecycle-provider"
import { useRefreshInPlace } from "./refresh-in-place"

type Ok = Extract<AnswersResult, { ok: true }>

async function post(body: Record<string, unknown>): Promise<AnswersResult> {
  try {
    const r = await fetch("/api/answers", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) })
    return (await r.json()) as AnswersResult
  } catch {
    return { ok: false, error: "the app didn't answer" }
  }
}

export function useAnswerSave() {
  const L = useLifecycle()
  const { refresh } = useRefreshInPlace()
  return useCallback(
    async (body: Record<string, unknown>, failed: string, onOk: (r: Ok) => void, onFail?: (r: Extract<AnswersResult, { ok: false }>) => unknown): Promise<boolean> => {
      const r = await post(body)
      if (r.ok) {
        onOk(r)
        refresh()
      } else {
        L.notify({ kind: "failed", headline: failed, where: r.error, detail: "Nothing was changed", link: null })
        onFail?.(r)
      }
      return r.ok
    },
    [L, refresh],
  )
}

const ARMED_MS = 5000
/** The row that saved last: only it may take the focus. */
let lastArmed: object | null = null

/**
 * Keeps keyboard focus in a row whose controls change when it saves: if the one you used has gone, focus
 * moves to the row's `home` (its title), without scrolling. Call `arm` as you save; `settle` runs after each render.
 */
export function useRowFocus() {
  const title = useRef<HTMLElement | null>(null)
  const home = useCallback((el: HTMLElement | null) => {
    title.current = el
  }, [])
  /** When it was armed: a row that kept its focus lets go of this after a few seconds. */
  const armed = useRef(0)
  const arm = useCallback(() => {
    armed.current = Date.now()
    lastArmed = title
  }, [])
  const settle = useCallback(() => {
    if (lastArmed !== title || Date.now() - armed.current > ARMED_MS) return
    const a = document.activeElement
    if (a && a !== document.body && document.contains(a)) return
    armed.current = 0
    title.current?.focus({ preventScroll: true })
  }, [])
  return { home, arm, settle }
}

/** After an Undo, focus the question that came back (it shows once the page reloads), unless you moved focus. */
export function focusBack(key: string) {
  let frames = 0
  const at = document.activeElement
  const tick = () => {
    const a = document.activeElement
    if (a && a !== at && a !== document.body && document.contains(a) && !a.closest("[role=status]")) return
    const title = document.querySelector<HTMLElement>(`main [data-hold="question:${CSS.escape(key)}"] h3`)
    if (title) title.focus({ preventScroll: true })
    else if (++frames < 600) requestAnimationFrame(tick)
  }
  requestAnimationFrame(tick)
}
