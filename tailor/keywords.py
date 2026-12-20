"""Keyword match: how many of the job's keywords the built PDF's text contains, 0-100.

Like ATS keyword matching: the parse step lists the job's required skills, preferred skills and
title words (each with its usual spellings); this counts which appear in the text pulled out of
the PDF (not the YAML, so it also checks the PDF reads cleanly). Required keywords count double:

    score = 100 * (2 * required hit + preferred hit + title hit) / (2 * required + preferred + title)

The writer never sees this score. A missing keyword is never added to the resume because of it;
it can only become a question (see `classify_missing`).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from pypdf import PdfReader

from .library import Library

WEIGHTS = {"required": 2, "preferred": 1, "title": 1}
_LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "’": "'", "–": "-", "—": "-"}


def pdf_text(pdf: Path) -> str:
    return "\n".join(page.extract_text() or "" for page in PdfReader(pdf).pages)


def normalize(text: str) -> str:
    """Lowercase, ligatures split, words broken across lines re-joined, whitespace collapsed."""
    text = unicodedata.normalize("NFKC", text)
    for a, b in _LIGATURES.items():
        text = text.replace(a, b)
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    return " ".join(text.lower().split())


def spellings(term: str, variants: list[str]) -> list[str]:
    """The term and its variants, plus each with dots, hyphens and slashes read as spaces or
    nothing ("Node.js" also matches "node js" and "nodejs")."""
    out: list[str] = []
    for s in [term, *variants]:
        s = normalize(s)
        if not s:
            continue
        for form in (s, re.sub(r"[.\-/]", " ", s), re.sub(r"[.\-/ ]", "", s)):
            form = " ".join(form.split())
            # Singular and plural count alike ("REST API" / "REST APIs"), for words of 3+ letters.
            for f in (form, form[:-1] if form.endswith("s") and len(form) > 3 else form + "s" if len(form) >= 3 and form[-1].isalpha() else form):
                if f and f not in out:
                    out.append(f)
    return out


def contains(text: str, phrase: str) -> bool:
    """`phrase` as whole words in normalized `text` ("java" doesn't match "javascript")."""
    return re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9+#])", text) is not None


@dataclass
class Keyword:
    term: str
    kind: str
    variants: list[str] = field(default_factory=list)


@dataclass
class Score:
    score: int
    hit: list[Keyword]
    missed: list[Keyword]

    def as_json(self) -> dict:
        return {
            "score": self.score,
            "hit": [{"term": k.term, "kind": k.kind} for k in self.hit],
            "missed": [{"term": k.term, "kind": k.kind} for k in self.missed],
        }


def keywords_from_parse(parsed: dict) -> list[Keyword]:
    """The parse step's keywords, each term once (the strongest kind wins)."""
    rank = {"required": 0, "title": 1, "preferred": 2}
    out: dict[str, Keyword] = {}
    for k in parsed["keywords"]:
        key = normalize(k["term"])
        if not key:
            continue
        if key not in out:
            out[key] = Keyword(k["term"].strip(), k["kind"], list(k["variants"]))
            continue
        if rank[k["kind"]] < rank[out[key].kind]:
            out[key].kind = k["kind"]
        out[key].variants += [v for v in k["variants"] if v not in out[key].variants]
    return list(out.values())


def score(text: str, keywords: list[Keyword]) -> Score:
    norm = normalize(text)
    hit, missed = [], []
    for k in keywords:
        (hit if any(contains(norm, s) for s in spellings(k.term, k.variants)) else missed).append(k)
    total = sum(WEIGHTS[k.kind] for k in keywords)
    got = sum(WEIGHTS[k.kind] for k in hit)
    return Score(score=round(100 * got / total) if total else 0, hit=hit, missed=missed)


def score_pdf(pdf: Path, keywords: list[Keyword]) -> Score:
    return score(pdf_text(pdf), keywords)


def classify_missing(missed: list[Keyword], lib: Library) -> list[dict]:
    """What each keyword the tailored resume still misses means (the plan's rules, Dec 20 2026):

    - "never_used": a library skill rated none. Stays missing, no question.
    - "ask": a library skill rated familiar or unrated, or a required keyword that's nowhere in
      the library. A question for Kumal.
    - "not_in_library": a preferred or title keyword that's nowhere in the library. Stays missing.
    - "left_off": a skill only entries left off tech resumes show (Excel, from Blue Heron). No question.
    - "in_library": the library backs it but it didn't make this page (space, or the writer
      judged it weaker). No question.
    """
    library_text = normalize(lib.all_text())
    out = []
    for k in missed:
        forms = spellings(k.term, k.variants)
        skill = next(
            (s for s in lib.skills.values() if normalize(s["name"]) in forms or normalize(s["id"]) in forms), None
        )
        level = (skill.get("usage") or {}).get("level") if skill else None
        evidence = (skill.get("usage") or {}).get("evidence") or [] if skill else []
        if skill and level == "none":
            status = "never_used"
        elif skill and evidence and all(e in lib.excluded for e in evidence):
            status = "left_off"  # only shown by entries tech resumes leave off (Excel at Blue Heron)
        elif skill and not lib.printable(skill["id"]):
            status = "ask"
        elif skill or any(contains(library_text, f) for f in forms):
            status = "in_library"
        else:
            status = "ask" if k.kind == "required" else "not_in_library"
        out.append({"term": k.term, "kind": k.kind, "status": status, "skill": skill["id"] if skill else None, "level": level})
    return out
