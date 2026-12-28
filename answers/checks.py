"""The code's own checks of a draft, before the separate fact check sees it: links, claims of having used a
product, numbers nothing backs, stock phrases, length."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable

from tailor import checks
from tailor.library import Library, prompt_view

MAX_CHARS = 1200
BANNED = (
    "i am writing to", "passionate", "great fit", "perfect fit", "synergy", "fast-paced", "team player", "rockstar", "results-driven",
    "leverage", "delve", "resonates", "aligns perfectly", "thrilled", "deeply", "cutting-edge",
)  # fmt: skip
LINKISH = re.compile(r"https?://|www\.|[\w.+-]+@[\w-]+\.[\w.-]+|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}\b", re.IGNORECASE)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_USED = re.compile(
    r"\b(?:I|we)(?:['’](?:ve|m|d been))?(?: (?:have|had|am|been|also|often|always|already|regularly|currently|recently|personally|really|actually|just|started|began|love|loved|like|liked|enjoy|enjoyed))*"
    r" (?:use|used|using|tried|trying|try|tested|testing|played|playing|downloaded|installed|rely|relied|enjoyed)\b"
    r"|\bas an? (?:[\w-]+ ){0,2}(?:user|customer)\b|\b(?:in|from) my (?:own )?(?:use|experience (?:with|using)|time (?:with|using))\b",
    re.IGNORECASE,
)
_THEIRS = re.compile(r"\b(?:your|yours|the (?:product|demo|trial|free version))\b", re.IGNORECASE)
_IT = re.compile(r"\s*(?:it|them|this|these)\b", re.IGNORECASE)
"""Right after the verb: "I tried it". It's the product when the sentence before names one, or there is none."""
FIRST_PERSON = re.compile(r"\bI\b(?!/)|\b[Mm](?:y|e|yself)\b")
NOT_USED = re.compile(r"\b(?:haven['’]t|have not|have never|haven['’]t yet|never|not yet)\b[^.!?]{0,60}\b(?:used|tried|played|opened|worked with)\b", re.IGNORECASE)


def _names(text: str, names: Iterable[str]) -> list[str]:
    return [n for n in names if n and re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text, re.IGNORECASE)]


def _says_used(sentence: str, before: str, foreign: list[str], known: list[str]) -> bool:
    """Whether a sentence says or implies using the company's product. What Kumal did with his own work isn't
    that, and the separate fact check judges what's too vague for this."""
    if NOT_USED.search(sentence):
        return False
    named = _names(sentence, foreign)
    for n in map(re.escape, named):
        uses = (
            rf"(?<!\w){n} (?:user|customer|fan)\b", rf"(?:^|[,;] ?)using {n}(?!\w)", rf"(?<!\w){n} (?:is|has been) my\b(?! favou?rite)",
            rf"\bI (?:\w+ )?(?:built|made|created|wrote|worked)\b.*\b(?:with|on|in) {n}(?!\w)",
        )  # fmt: skip
        if any(re.search(p, sentence, re.IGNORECASE) for p in uses):
            return True
    m = _USED.search(sentence)
    if not m:
        return False
    rest = sentence[m.end() :]
    return bool(named or ((_THEIRS.search(rest) or (_IT.match(rest) and (not before or _names(before, foreign)))) and not _names(sentence, known)))


def library_text(lib: Library) -> str:
    return json.dumps(prompt_view(lib), ensure_ascii=False)


def used_terms(lib: Library) -> list[str]:
    """What the library shows Kumal has worked with."""
    out = [s["name"] for s in lib.skills.values() if lib.printable(s["id"])]
    out += [p["name"] for p in lib.projects.values()]
    for p in lib.projects.values():
        tech = p.get("tech") or []
        out += [tech] if isinstance(tech, str) else [t for t in tech if isinstance(t, str)]
    return out


def text_errors(text: str, lib: Library, *, theirs: Iterable[str], backing: str, limit: int = MAX_CHARS) -> list[str]:
    """`theirs`: the company's and its products' names. `backing`: what a number may come from, besides the library."""
    errors: list[str] = []
    known, theirs = library_text(lib), list(theirs)
    unnamed = text
    for n in filter(None, theirs):  # a name can look like an address: Monday.com
        unnamed = re.sub(rf"(?<![\w./@-]){re.escape(n)}(?![\w/@-]|\.\w)", " ", unnamed, flags=re.IGNORECASE)
    if any(m[0].lower() not in known.lower() for m in LINKISH.finditer(unnamed)):
        errors.append("has a link, a web address or an email address; take it out")
    foreign = [n for n in theirs if not _names(known, [n])]
    before = ""
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
        if _says_used(sentence, before, foreign, used_terms(lib)):
            errors.append(f"says or implies the candidate has used something the library doesn't show: {sentence!r}")
        before = sentence
    allowed = set(_NUMBER.findall(known)) | set(_NUMBER.findall(backing))
    errors += [f"the number {n} isn't in the library or the company facts" for n in dict.fromkeys(_NUMBER.findall(text)) if n not in allowed]
    if "—" in text or " – " in text:
        errors.append("has an em dash; use a comma or a full stop")
    errors += [f"uses the stock phrase {b!r}" for b in BANNED if re.search(rf"\b{re.escape(b)}\b", text.lower())]
    if len(text) > limit:
        errors.append(f"is {len(text)} characters; keep it under {limit}")
    return errors + [e.split(": ", 1)[1] for e in checks.text_errors({"draft": text}, lib)]
