"""Whether an employer has a rule about candidates using AI: then there's no first draft, only facts and points.

web/lib/ai-rule.ts holds the same patterns, to show the rule on the job page; tests/test_ai_rule.py keeps
them equal and both read tests/fixtures/ai_rules.json. Any rule counts, one only about interviews too.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from job_tracker.dedupe import company_key

KNOWN = ("anthropic",)
"""Employers whose rule is known even when a posting leaves it out (by company_key)."""
AI = r"(?:\bA\.?I\b\.?|\bartificial intelligence\b|\bChatGPT\b|\bLLMs?\b|\bgenerative\b)"
WHO = r"\b(?:candidates?|applicants?|interview(?:s|ing)?|(?:application|hiring|selection|recruitment) process|(?:your|their) (?:job )?applications?|applications? (?:generated|written|created|completed|submitted)|(?:application|these) questions|your (?:answers|responses)|cover letters?|assessments?)\b"
POLICY = (
    r"\b(?:candidates?|applicants?)['’]?s?['’]? (?:A\.?I\.?|artificial intelligence) (?:usage|use|polic|guid)"
    r"|A\.?I\.? (?:usage |use )?(?:policy|policies|guidelines?|guidance)\b.{0,90}\b(?:candidates?|applicants?|interview|(?:application|hiring) process)"
    r"|\binterview\w*\b.{0,30}\bA\.?I\.? (?:policy|guidelines?|guidance)\b"
    r"|\b(?:policy|policies|guidelines?|guidance)\b.{0,30}\b(?:using|use of|usage of) (?:A\.?I\b|artificial intelligence|generative).{0,60}\b(?:candidates?|applicants?|interview|(?:application|hiring) process)"
)
BAN = r"\b(?:prohibit\w*|not (?:permitted|allowed|permit|allow)|refrain\w*|disqualif\w*|without (?:the |any )?(?:use|using|assistance|help|A\.?I)|(?:do |should |must |may |can )?not (?:to )?(?:use|rely)|(?:don|shouldn|can)['’]t use|cannot use|must not|avoid using|(?:be|are) rejected|not be (?:considered|accepted)|grounds for)\b"
NOT_ONE = r"\b(?:we (?:do |do not |don['’]t |never |may |also )?use|AI is used|does not use|human (?:review|oversight)|decision-making|automated decisions?|who (?:do not|don['’]t|cannot|can['’]t))\b"
"""The employer's own use of AI on applications, not a rule for candidates."""

_AI, _WHO, _POLICY, _BAN, _NOT_ONE = (re.compile(p, re.IGNORECASE) for p in (AI, WHO, POLICY, BAN, NOT_ONE))


def rule_sentence(description: str) -> str | None:
    """The posting's own sentence about candidates using AI, or None."""
    for s in re.split(r"(?<=[.!?])\s+|\n+", description):
        if len(s) > 800 or not _AI.search(s):
            continue
        if _POLICY.search(s) or (_BAN.search(s) and _WHO.search(s) and not _NOT_ONE.search(s)):
            return s.strip()
    return None


def has_rule(company: str | None, description: str, questions: Iterable[str] = ()) -> bool:
    """`questions`: every one the job asks, since a form can state its rule in one."""
    return company_key(company) in KNOWN or any(rule_sentence(t) for t in (description, *questions))
