"use client"

/**
 * Settings: Email (DESIGN.md, Settings: Email). The Gmail connection (signing in happens in
 * Terminal), the "Check email every hour" switch, how the last check went, and "Check email now".
 */
import { AlertTriangle, Copy, LoaderCircle, Mail, MailSearch } from "lucide-react"
import { useId } from "react"

import { Button } from "@/components/ui/button"
import { Switch } from "@/components/ui/switch"
import { signInExpired } from "@/lib/email-shared"
import { formatDate, relativeDay } from "@/lib/format"
import { cn } from "@/lib/utils"

import { useEmail } from "./email-provider"
import { useLifecycle } from "./lifecycle-provider"
import { useRun } from "./run-provider"
import { busyButton, press } from "./styles"

export const CONNECT_COMMAND = "uv run python -m inbox --connect"

export function EmailSettings() {
  const { state, start, starting, startError, setOn, switching } = useEmail()
  const { schedule } = useRun()
  const { today, notify } = useLifecycle()
  const switchId = useId()
  const nowId = useId()
  const day = (iso: string | null) => {
    if (!iso) return ""
    const d = relativeDay(iso, today)
    return d === "today" || d === "yesterday" ? d : `on ${formatDate(iso)}`
  }

  const last = state.last
  const failed = last?.state === "failed" ? last : null
  const expired = signInExpired(failed)
  const retry = expired ? `Run ${CONNECT_COMMAND} in Terminal to connect again.` : state.on && state.nextTime ? `Tries again at ${state.nextTime}.` : "Tries again on the next check."
  const partly = failed?.failedPart === "claude" && (failed.error ?? "").startsWith("some emails couldn't be sorted")
  // The terminal's hint ("run … --connect again") is said once, in the line after.
  const reason = (failed?.error ?? "it stopped")
    .replace(/^some emails couldn't be sorted \((.*)\); they're tried again on the next check$/, "$1")
    .replace(/: run uv run python -m inbox --connect again$/, "")

  const disabledWhy = !state.connected ? "Connect Gmail first." : state.running ? `A check is going · started at ${state.startedTime ?? ""}`.trim() + "." : null

  const copy = () => {
    navigator.clipboard?.writeText(CONNECT_COMMAND).then(
      () => notify({ kind: "refreshed", headline: "Copied", where: "paste it in Terminal", detail: CONNECT_COMMAND, link: null }),
      () => notify({ kind: "failed", headline: "Couldn't copy", where: "select the command and copy it yourself", detail: CONNECT_COMMAND, link: null }),
    )
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-start gap-3 rounded-2xl border bg-card px-4 py-3">
        <Mail className="mt-0.5 size-5 shrink-0 text-muted-foreground" aria-hidden />
        <div className="min-w-0 flex-1">
          <p className="font-semibold">Gmail</p>
          {state.connected ? (
            <p className="truncate text-sm text-muted-foreground">Connected{state.account ? ` as ${state.account}` : ""} · read-only</p>
          ) : (
            <>
              <p className="text-sm text-muted-foreground">Not connected. Set up Google&apos;s side first (the README&apos;s Email watcher steps), then run this in Terminal:</p>
              <div className="mt-2 flex items-center gap-2">
                <code className="min-w-0 flex-1 rounded-xl bg-muted px-3 py-2 font-mono text-xs wrap-anywhere">{CONNECT_COMMAND}</code>
                <Button variant="ghost" size="icon" onClick={copy} aria-label="Copy command" className={press}>
                  <Copy aria-hidden />
                </Button>
              </div>
            </>
          )}
        </div>
      </div>

      <div className="flex items-center gap-4 rounded-2xl border bg-card px-4 py-3">
        <div className="min-w-0 flex-1">
          <p id={switchId} className="font-semibold">
            Check email every hour
          </p>
          <p className="text-sm text-muted-foreground">
            {!state.connected
              ? "Connect Gmail first."
              : state.on
                ? schedule.on
                  ? "On: every hour while this Mac is awake, and right after the 7:00 AM check. If it's asleep, it checks when it wakes."
                  : "On: every hour while this Mac is awake."
                : "Off: nothing checks on its own. Use Check email now."}
          </p>
        </div>
        <Switch
          checked={state.on}
          disabled={!state.connected && !state.on}
          // Read-only, not disabled, while it saves: focus stays on it.
          readOnly={switching}
          onCheckedChange={(v) => setOn(v)}
          aria-labelledby={switchId}
          className="data-checked:bg-brand"
        />
      </div>

      <div className="flex flex-col gap-3" aria-live="polite">
        {state.running ? (
          <p className="flex items-center gap-2 text-sm text-muted-foreground">
            <LoaderCircle className="size-4 shrink-0 animate-spin motion-reduce:animate-none" aria-hidden />
            Checking your email{state.startedTime ? ` · started at ${state.startedTime}` : ""}
          </p>
        ) : failed ? (
          <>
            {state.lastOk && (
              <p className="text-sm text-muted-foreground">
                Last good check: {day(state.lastOk.day)} at {state.lastOk.time}.
              </p>
            )}
            <p className="flex items-start gap-2 rounded-2xl bg-warning/10 p-3 text-sm">
              <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
              <span>
                <span className="font-bold text-warning">
                  {partly
                    ? `Some emails couldn't be sorted: ${reason}.`
                    : `The ${failed.finishedTime ? `${failed.finishedTime} ` : "last "}check didn't finish: ${reason}.`}
                </span>{" "}
                {partly ? "They're tried again on the next check." : retry}
              </span>
            </p>
          </>
        ) : last ? (
          <p className="text-sm text-muted-foreground">
            Last checked {day(last.finishedDay)} at {last.finishedTime}:{" "}
            {last.found ? (
              <>
                <span className="font-semibold text-foreground">{last.found}</span> new {last.found === 1 ? "email" : "emails"}
                {last.interviews ? (
                  <>
                    , <span className="font-semibold text-foreground">{last.interviews}</span> {last.interviews === 1 ? "interview" : "interviews"}
                  </>
                ) : null}
                .
              </>
            ) : (
              "no new hiring emails."
            )}
          </p>
        ) : (
          <p className="text-sm text-muted-foreground">Not checked yet. The first check reads the last 30 days.</p>
        )}
      </div>

      <div className="flex flex-col gap-1">
        <Button
          variant="outline"
          onClick={start}
          disabled={!!disabledWhy || starting}
          // Stays focusable while it's busy: a disabled button drops focus to the page (DESIGN.md, Scroll and focus).
          focusableWhenDisabled
          aria-describedby={nowId}
          className={cn("w-full sm:w-auto sm:self-start", press, busyButton)}
        >
          <MailSearch aria-hidden />
          {/* As wide as its longest label, so it doesn't jump when the check starts. */}
          <span className="grid">
            <span className={cn("col-start-1 row-start-1", (state.running || starting) && "invisible")} aria-hidden={state.running || starting}>
              Check email now
            </span>
            <span className={cn("col-start-1 row-start-1", !(state.running || starting) && "invisible")} aria-hidden={!(state.running || starting)}>
              Checking…
            </span>
          </span>
        </Button>
        <p id={nowId} className="text-sm text-muted-foreground">
          {disabledWhy ?? "Reads hiring emails since the last check. Home shows what it finds."}
        </p>
        {startError && (
          <p className="flex items-center gap-1.5 text-sm text-warning">
            <AlertTriangle className="size-4 shrink-0" aria-hidden />
            Couldn&apos;t start: {startError}.
          </p>
        )}
      </div>
    </div>
  )
}
