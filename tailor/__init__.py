"""Tailor a resume for one job (TAILORING_SPEC.md §4, phase 1: resume only).

    uv run python -m tailor --job <file|url|job-id>

Steps: parse the job, match its requirements to the library, write a picks file, fact-check it,
build it to one page with the resume builder, score keyword match (base vs tailored), and list
questions. The writing steps run Claude Code headless (`claude -p --output-format json`), each
with a JSON schema; every output is validated again here. The library is only read, never written.
"""
