"""Run Claude Code headless for one step and return its validated structured output.

`claude -p --output-format json --json-schema <schema>` with no tools, no MCP servers, no settings
and no saved session: the model only reads the prompt (job text + library) and answers in JSON.
The prompt goes in on stdin. Every answer is validated against the schema here as well; a step's
own checks (ids, rules) can ask for one retry with the errors spelled out.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from typing import Any, Protocol

import jsonschema


class TailorError(Exception):
    """A step failed in a way that stops the run. The message says what to do."""


class ClaudeUnavailable(TailorError):
    """Claude itself failed, not this job: the command is missing, the plan's usage limit was
    reached, it isn't signed in, or it can't reach Anthropic. Every job would fail the same way, so
    an overnight batch stops at the first one (tailor/batch.py). Any other failure of the command
    (a timeout, "prompt too long", an answer that isn't its JSON) may be this job's alone, so it's a
    plain TailorError."""

    @property
    def reason(self) -> str:
        return plain_reason(str(self))

    @property
    def is_limit(self) -> bool:
        """The plan's usage limit: it goes away by itself, so tailoring pauses (tailor/pause.py)."""
        return _is_limit(str(self))


_LIMIT_RE = re.compile(
    r"usage limit|out of (?:extra usage|usage credits)"
    r"|(?:session|daily|weekly|monthly|\d+-hour|opus|sonnet|haiku|fable|spend) limit reached"
    r"|hit your (?:[\w'-]+ ){0,4}limit"
)
"""The plan's usage limit, in Claude Code's older and newer words ("Claude AI usage limit reached|…",
"You've hit your session limit · resets 3pm"). Not just any "limit reached": a pause depends on it."""
_BUSY = ("not your usage limit", "temporarily limiting", "rate limit", "rate_limit", "overloaded")
"""Anthropic's servers turning requests away for the moment: nothing to do with the plan."""


def _is_limit(message: str) -> bool:
    low = message.lower().replace("\u2019", "'")
    return "not your usage limit" not in low and bool(_LIMIT_RE.search(low))


_AUTH = ("/login", "not logged in", "log in", "api key", "authenticat", "oauth", "unauthorized")
_OFFLINE = ("econnrefused", "enotfound", "etimedout", "connection error", "unable to connect", "network error")


def claude_level(message: str) -> str | None:
    """The plain reason when `message` says Claude itself can't work (for every job), else None."""
    low = message.lower()
    if _is_limit(message):
        return "Claude's usage limit was reached"
    if any(w in low for w in _BUSY):
        return "Claude is too busy right now"
    if any(w in low for w in _AUTH):
        return "Claude Code isn't signed in"
    if "isn't on path" in low:
        return "the claude command isn't installed (or isn't on the daily check's PATH)"
    if any(w in low for w in _OFFLINE):
        return "Claude couldn't be reached"
    return None


def plain_reason(message: str) -> str:
    """Why Claude failed, in words for the dashboard: "Claude's usage limit was reached", "Claude
    Code isn't signed in", or the message's first line."""
    if reason := claude_level(message):
        return reason
    if "didn't answer within" in message.lower():
        return "Claude didn't answer in time"
    first = message.strip().splitlines()[0] if message.strip() else "Claude failed"
    return first.split(": ", 1)[1] if first.startswith(("parse: ", "match: ", "resume: ", "fact check: ")) else first


class Runner(Protocol):
    def __call__(self, step: str, prompt: str, schema: dict) -> Any: ...


def claude_runner(model: str | None = None, timeout: float = 600.0) -> Runner:
    """The real runner: one `claude -p` call per step."""

    def run(step: str, prompt: str, schema: dict) -> Any:
        exe = shutil.which("claude")
        if not exe:
            raise ClaudeUnavailable("the claude command isn't on PATH (install Claude Code)")
        cmd = [
            exe, "-p",
            "--output-format", "json",
            "--json-schema", json.dumps(schema),
            "--tools", "",
            "--strict-mcp-config",
            "--setting-sources", "",
            "--no-session-persistence",
        ]  # fmt: skip
        if model:
            cmd += ["--model", model]
        try:
            # From an empty folder, so no project's CLAUDE.md or settings reach the call.
            with tempfile.TemporaryDirectory(prefix="tailor-claude-") as cwd:
                proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout, cwd=cwd)
        except subprocess.TimeoutExpired:
            raise TailorError(f"{step}: claude didn't answer within {timeout:.0f}s") from None
        if proc.returncode != 0:
            raise _failure(f"{step}: claude exited {proc.returncode}: {_exit_error(proc)}")
        try:
            envelope = json.loads(proc.stdout)
        except json.JSONDecodeError:
            # Never read for a reason: it may be the posting's own words ("rate limit").
            raise TailorError(f"{step}: claude's output wasn't JSON: {proc.stdout[:300]!r}") from None
        if not isinstance(envelope, dict) or envelope.get("is_error"):
            raise _failure(f"{step}: claude reported an error: {_envelope_error(envelope)}")
        if "structured_output" not in envelope:
            raise TailorError(f"{step}: claude's answer had no structured output (subtype {envelope.get('subtype')!r})")
        return envelope["structured_output"]

    return run


def _failure(message: str) -> TailorError:
    """ClaudeUnavailable when the message says Claude itself can't work, else a plain TailorError."""
    return ClaudeUnavailable(message) if claude_level(message) else TailorError(message)


def _exit_error(proc: subprocess.CompletedProcess[str]) -> str:
    """Why the command exited with an error: its JSON envelope's own words when it printed one (a
    warning on stderr mustn't hide them), else stderr, else stdout."""
    try:
        envelope = json.loads(proc.stdout)
    except (TypeError, ValueError):
        envelope = None
    if isinstance(envelope, dict) and isinstance(envelope.get("result"), str) and envelope["result"].strip():
        return _envelope_error(envelope)
    return (proc.stderr or proc.stdout or "").strip()[:500]


def _envelope_error(envelope: object) -> str:
    """The error text of a result envelope ("Claude AI usage limit reached|…"), else the envelope."""
    if isinstance(envelope, dict) and isinstance(envelope.get("result"), str) and envelope["result"].strip():
        return envelope["result"].strip()[:500]
    return str(envelope)[:500]


def schema_errors(value: Any, schema: dict) -> list[str]:
    validator = jsonschema.Draft202012Validator(schema)
    return [
        f"{'/'.join(str(p) for p in e.absolute_path) or '(top)'}: {e.message}"
        for e in sorted(validator.iter_errors(value), key=lambda e: list(e.absolute_path))
    ]


def ask(
    runner: Runner,
    step: str,
    prompt: str,
    schema: dict,
    check: Callable[[Any], list[str]] | None = None,
    retries: int = 1,
) -> Any:
    """Run a step, validate it (schema, then `check`), and retry with the errors up to `retries` times."""
    errors: list[str] = []
    for attempt in range(retries + 1):
        full = prompt
        if errors:
            full += (
                "\n\n# Your previous answer was rejected\nFix every one of these and answer again in full:\n"
                + "\n".join(f"- {e}" for e in errors)
            )
        value = runner(step, full, schema)
        errors = schema_errors(value, schema)
        if not errors and check:
            errors = check(value)
        if not errors:
            return value
    raise TailorError(f"{step}: the answer still failed its checks after {retries + 1} tries:\n  " + "\n  ".join(errors))
