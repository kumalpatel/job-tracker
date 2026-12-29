"""Whether an employer has a rule about candidates using AI, and whether it covers the application.

A rule that plainly covers only interviews or live tests still allows drafts. Any other, or one that isn't
clear about what it covers, means no first draft, only facts and points. web/lib/ai-rule.ts holds the same
patterns, to show the rule on the job page; tests/test_ai_rule.py keeps them equal and both read
tests/fixtures/ai_rules.json.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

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
BAN = r"\b(?:prohibit\w*|not (?:permitted|allowed|permit|allow)|refrain\w*|disqualif\w*|without (?:the |any |real-time )?(?:use|using|assistance|help|A\.?I)|(?:do |should |must |may |can )?not (?:to )?(?:use|rely)|(?:don|shouldn|can)['’]t use|cannot use|must not|avoid using|(?:be|are) rejected|not be (?:considered|accepted)|grounds for)\b"
NOT_ONE = r"\b(?:we (?:do |do not |don['’]t |never |may |also )?use|AI is used|does not use|human (?:review|oversight)|decision-making|automated decisions?|who (?:do not|don['’]t|cannot|can['’]t))\b"
"""The employer's own use of AI on applications, not a rule for candidates."""

INTERVIEWS = r"\b(?:(?:during|in|into|join|at|for) (?:(?!application|hiring|recruit|selection|process)[\w-]+ ){0,2}(?:interviews?|(?:live|real-time) (?:(?:coding|technical) )?(?:coding|interviews?|tests?|assessments?|exercises?|sessions?))\b(?=\W*$| (?:is|are|isn['’]t|aren['’]t|unless|to|so|with|without|because)\b|, (?:so|as|to|because|unless|since|which|without|candidates|applicants|you)\b| ?[(—–-] ?(?:whether|virtual|in[- ]person|live|on[- ]camera|unless))|interviews? and assessments? on your own, without real-time AI\b)"
"""Says where the rule holds: during interviews or live tests, then the sentence ends or goes on in a way known
to add no other place ("interviews and assessments" may be a take-home, "interview process" may be all of it)."""
APPLYING = r"\b(?:appl(?:y|ying|ications?)|cover letters?|resumes?|written (?:answers|responses|questions|assessments?|tests?|exercises?|samples?|work)|essays?|questionnaires?|(?:screening|application) questions|(?:work|writing|code) samples?|case stud(?:y|ies)|homework|assignments?|submi(?:t|ts|tted|ssions?)|own words|take-?home|(?:any|every|all) (?:stages?|parts?|steps?|areas?)|(?:hiring|recruit(?:ing|ment)|selection|interview(?:ing)?) process|candidate journey)\b"
"""Reaches past interviews."""
WHY_OR_ELSE = r"\b(?:disqualif\w*|removal|removed|rejection|withdrawal|exclusion) from (?:the |our |this )?(?:\w+ )?(?:process|consideration)\b|\b(?:security|fairness|integrity|authenticity)(?: and \w+)? of (?:the|our) (?:\w+ )?process\b"
"""Why there's a rule, or what breaking it costs: not where it holds."""
ASIDE = r"\b(?:(?:application|hiring|recruit(?:ing|ment)|selection|interview(?:ing)?)(?: and \w+)? process|(?:your|their|job) (?:job )?applications?|cover letters?|written (?:answers|responses)|essays?|questionnaires?|screening questions|work samples?|take-?home|candidate journey|(?:any|every|all) stages?)\b"
"""Applying, in a sentence that isn't a rule by its own words. Narrower: postings also "apply AI" and build "AI applications"."""
USE = r"\b(?:use|using|usage) (?:of )?(?:any |the )?(?:generative |artificial |A\.?I\b)|\bA\.?I\.?[- ](?:use|usage|tools?|assistance|assisted|generated)\b"
THEIRS = r"\bopt(?:ing)?[- ]out\b|\b(?:assessed|reviewed|screened|evaluated) (?:using|by|with)\b"
"""Their AI reading your application, not yours writing it."""
WELCOME = r"\b(?:welcome|encouraged?|free|fine|okay|happy for you) to use\b|\b(?:may|can) use\b(?!.{0,60}\bonly\b)"
"""Lets candidates use AI there."""
OTHER = r"\b(?:at any (?:point|time)|(?:and|or|nor|including|especially|particularly|even|both|as well as) (?:(?:during|in|for|at) )?(?:\w+ ){0,2}(?:interviews?|live)\b(?! (?:assistants?|tools?|help))|(?:when|while) (?:answering|writing|completing|filling|preparing)|(?:these|those|the|our|any) questions|not (?:just|only)|also)\b"
"""Names interviews as one of several places, or as an example."""
OWN = r"\b(?:your own|(?:their|the candidate['’]s) own (?:work|words)|(?:the )?same (?:applies|goes|rules?|is true|holds)|likewise|(?:anything|everything|material|materials|work) (?:else )?(?:that )?you (?:submit|send|share|write)|what you (?:submit|send|share|write)|submissions?|without (?:any )?(?:outside )?(?:assistance|help)|(?:also|this) (?:applies|covers|includes|extends|goes)|essays?|written (?:work|answers|responses))\b"
"""Said close to an interview rule, it may reach past interviews without naming AI again."""
CLOSE = 3
"""Sentences either side."""

_AI, _WHO, _POLICY, _BAN, _NOT_ONE = (re.compile(p, re.IGNORECASE) for p in (AI, WHO, POLICY, BAN, NOT_ONE))
_INTERVIEWS, _APPLYING, _WHY_OR_ELSE, _ASIDE, _USE, _THEIRS, _WELCOME, _OTHER, _OWN = (re.compile(p, re.IGNORECASE | re.ASCII) for p in (INTERVIEWS, APPLYING, WHY_OR_ELSE, ASIDE, USE, THEIRS, WELCOME, OTHER, OWN))


@dataclass(frozen=True)
class Rule:
    quote: str
    interviews_only: bool
    """Plainly only about interviews or live tests: drafts are allowed."""


def _is_rule(s: str) -> bool:
    return len(s) <= 800 and bool(_AI.search(s)) and bool(_POLICY.search(s) or (_BAN.search(s) and _WHO.search(s) and not _NOT_ONE.search(s)))


def _reaches_applying(s: str) -> bool:
    return bool(_APPLYING.search(_WHY_OR_ELSE.sub("", s)))


def _interviews_only(s: str) -> bool:
    return bool(_BAN.search(s) and _INTERVIEWS.search(s)) and not _reaches_applying(s) and not _OTHER.search(s)


def find_rule(text: str) -> Rule | None:
    """The employer's rule in its own words. One that covers applying, or doesn't say, wins over one about interviews."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]
    about_interviews: str | None = None
    titles: list[str] = []
    for n, s in enumerate(sentences):
        if not _is_rule(s):
            continue
        if _interviews_only(s):
            about_interviews = about_interviews or s
            continue
        # A title or an opening line ("Candidate AI Usage Policy: we want a fair process") that the next sentence spells out.
        if not _BAN.search(s) and n + 1 < len(sentences) and _is_rule(sentences[n + 1]) and _interviews_only(sentences[n + 1]):
            titles.append(s)
            continue
        # What breaking the interview rule costs isn't a second rule.
        if about_interviews and _WHY_OR_ELSE.search(s) and "interviewer" in s.lower() and not _reaches_applying(s):
            continue
        return Rule(s, False)
    if about_interviews is None:
        return None
    # Beside an interview rule, anything else said about AI and applying makes it unclear, unless it allows it.
    for s in sentences:
        if len(s) <= 800 and _USE.search(s) and _ASIDE.search(_WHY_OR_ELSE.sub("", s)) and s not in titles and not any(p.search(s) for p in (_NOT_ONE, _THEIRS, _WELCOME)) and not _interviews_only(s):
            return Rule(s, False)
    at = sentences.index(about_interviews)
    for s in sentences[max(0, at - CLOSE) : at + CLOSE + 1]:
        if s != about_interviews and s not in titles and _OWN.search(s):
            return Rule(f"{about_interviews} {s}", False)
    return Rule(about_interviews, True)


def points_only(company: str | None, description: str, questions: Iterable[str] = ()) -> bool:
    """No first draft here. `questions`: every one the job asks, since a form can state its rule in one."""
    if company_key(company) in KNOWN:
        return True
    return any(r is not None and not r.interviews_only for r in map(find_rule, (description, *questions)))
