"""Run Claude Code headless for one step and return its validated structured output.

`claude -p --output-format json --json-schema <schema>` with no tools, no MCP servers, no settings
and no saved session: the model only reads the prompt (job text + library) and answers in JSON.
The prompt goes in on stdin. Every answer is validated against the schema here as well; a step's
own checks (ids, rules) can ask for one retry with the errors spelled out.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from typing import Any, Protocol

import jsonschema


class TailorError(Exception):
    """A step failed in a way that stops the run. The message says what to do."""


class Runner(Protocol):
    def __call__(self, step: str, prompt: str, schema: dict) -> Any: ...


def claude_runner(model: str | None = None, timeout: float = 600.0) -> Runner:
    """The real runner: one `claude -p` call per step."""

    def run(step: str, prompt: str, schema: dict) -> Any:
        exe = shutil.which("claude")
        if not exe:
            raise TailorError("the claude command isn't on PATH (install Claude Code)")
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
            raise TailorError(f"{step}: claude exited {proc.returncode}: {(proc.stderr or proc.stdout).strip()[:500]}")
        try:
            envelope = json.loads(proc.stdout)
        except json.JSONDecodeError:
            raise TailorError(f"{step}: claude's output wasn't JSON: {proc.stdout[:300]!r}") from None
        if not isinstance(envelope, dict) or envelope.get("is_error"):
            raise TailorError(f"{step}: claude reported an error: {str(envelope)[:500]}")
        if "structured_output" not in envelope:
            raise TailorError(f"{step}: claude's answer had no structured output (subtype {envelope.get('subtype')!r})")
        return envelope["structured_output"]

    return run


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
