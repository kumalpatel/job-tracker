"""python -m tailor --questions: every open question from the jobs' questions.md, in one list.

Read-only: the database is opened read-only, and the library and the resumes are only read. The
one file it writes is the list itself, `open-questions.md` next to the database.

Which questions:
- Each job's newest tailored resume (applications row, newest updated_at), only while it still
  needs answers. Jobs that are skipped or closed are left out.
- Every section of its questions.md. The same question from several jobs becomes one, with the
  jobs that ask it. Keyword questions merge by the keyword (required or preferred alike); the rest
  merge when their text is the same.
- A question the library already answers is dropped. That can only be told for keyword
  questions: the keyword is a skill rated at any level (none counts; unrated doesn't), or, when the
  question said it isn't anywhere in the library, it now shows up in a bullet or a note. Every
  other question is kept, since there's no telling from the library whether it was answered.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from . import keywords, library, output

GROUPS = (
    "Claims the fact check couldn't back",
    "Keywords you might have",
    "Library additions to consider",
    "Questions the job asks",
    "Requirements the library doesn't cover",
)
"""The order they print in. A section heading not listed here prints after these."""

LEFT_OUT = ("skipped", "closed")
OUTPUT_NAME = "open-questions.md"
NONE_OPEN = "No open questions."

_KEYWORD_RE = re.compile(r"^(?P<term>.+?) \((?P<kind>[a-z]+) keyword\) (?P<rest>.+)$")


@dataclass
class OpenJob:
    job_id: int
    company: str
    title: str
    questions_md: Path

    @property
    def label(self) -> str:
        return f"{self.company}: {self.title}" if self.company else self.title


@dataclass
class Question:
    group: str
    text: str
    term: str | None = None
    """The keyword, for a keyword question."""
    in_skills: bool = False
    """A keyword question that said the keyword is in your skills (unrated or weakly rated)."""
    jobs: list[str] = field(default_factory=list)


def open_jobs(db_path: Path) -> list[OpenJob]:
    """Jobs whose newest tailored resume still needs answers, skipped and closed ones left out."""
    conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            f"""SELECT j.id, j.company, j.title, a.folder, a.needs_answers
                FROM jobs j
                JOIN applications a ON a.id = (
                    SELECT a2.id FROM applications a2 WHERE a2.job_id = j.id
                    ORDER BY a2.updated_at DESC, a2.id DESC LIMIT 1)
                WHERE j.status NOT IN ({", ".join("?" for _ in LEFT_OUT)})
                ORDER BY a.updated_at DESC, j.id""",
            LEFT_OUT,
        ).fetchall()
    finally:
        conn.close()
    jobs = []
    for r in rows:
        if not r["needs_answers"]:
            continue
        folder = Path(r["folder"])
        folder = folder if folder.is_absolute() else output.REPO_ROOT / folder
        jobs.append(OpenJob(r["id"], r["company"] or "", r["title"] or "", folder / "questions.md"))
    return jobs


def parse(md: str) -> dict[str, list[str]]:
    """questions.md -> {section heading: its items}. Items are the "- [ ] ..." and "- ..." lines."""
    sections: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in md.splitlines():
        if line.startswith("## "):
            current = sections.setdefault(line[3:].strip(), [])
        elif current is not None and line.startswith("- "):
            item = line[2:].strip()
            item = re.sub(r"^\[[ xX]\]\s*", "", item)
            if item:
                current.append(item)
    return sections


def _question(group: str, item: str) -> Question:
    if group == "Keywords you might have":
        m = _KEYWORD_RE.match(item)
        if m:
            # Without "(required keyword)", so one keyword asked as required and as preferred reads the same.
            return Question(group, f"{m['term']} {m['rest']}", term=m["term"], in_skills=m["rest"].startswith("is in your skills"))
    return Question(group, item)


def _key(q: Question) -> tuple[str, str]:
    if q.term:
        return q.group, "kw:" + keywords.normalize(q.term)
    return q.group, keywords.normalize(q.text).rstrip(" .?!")


@dataclass
class Facts:
    """What the library says, as read for "is this already answered?": every entry, including ones
    tech resumes leave off (they still say what you've done)."""

    rated: list[str]
    """Names of skills rated at any level, none included."""
    text: str
    """Every bullet, note and skill note, normalized."""


def load_facts(resume_dir: Path) -> Facts:
    lib_dir = resume_dir / "library"
    skills = library._read(lib_dir / "skills.yaml").get("skills") or []
    owners = (library._read(lib_dir / "experience.yaml").get("jobs") or []) + (
        library._read(lib_dir / "projects.yaml").get("projects") or []
    )
    parts: list[str] = []
    for o in owners:
        parts += [b.get("text") or "" for b in o.get("bullets") or []]
        notes = o.get("notes") or []
        parts += [notes] if isinstance(notes, str) else [str(n) for n in notes]
    for s in skills:
        parts.append((s.get("usage") or {}).get("note") or "")
    rated = [s["name"] for s in skills if s.get("name") and (s.get("usage") or {}).get("level") is not None]
    return Facts(rated=rated, text=keywords.normalize("\n".join(parts)))


def answered(q: Question, facts: Facts) -> bool:
    if not q.term:
        return False
    forms = keywords.spellings(q.term, [])
    if any(keywords.normalize(name) in forms for name in facts.rated):
        return True
    if q.in_skills:  # it asked for a level; a mention somewhere doesn't give one
        return False
    return any(keywords.contains(facts.text, f) for f in forms)


def collect(jobs: list[OpenJob], facts: Facts, warn=lambda msg: None) -> dict[str, list[Question]]:
    merged: dict[tuple[str, str], Question] = {}
    for job in jobs:
        try:
            md = job.questions_md.read_text(encoding="utf-8")
        except OSError:
            warn(f"tailor: {job.label} needs answers but has no readable {job.questions_md}; left out")
            continue
        for group, items in parse(md).items():
            for item in items:
                q = _question(group, item)
                if answered(q, facts):
                    continue
                kept = merged.setdefault(_key(q), q)
                if job.label not in kept.jobs:
                    kept.jobs.append(job.label)
    order = list(GROUPS) + sorted({g for g, _ in merged} - set(GROUPS))
    grouped: dict[str, list[Question]] = {}
    for g in order:
        qs = [q for (qg, _), q in merged.items() if qg == g]
        if qs:
            # Most-asked first; otherwise in the order they were read (sorted is stable).
            grouped[g] = sorted(qs, key=lambda q: -len(q.jobs))
    return grouped


def render(grouped: dict[str, list[Question]]) -> str:
    if not grouped:
        return NONE_OPEN + "\n"
    total = sum(len(qs) for qs in grouped.values())
    jobs = {j for qs in grouped.values() for q in qs for j in q.jobs}
    lines = [
        "# Open questions",
        "",
        f"{total} question{'s' * (total != 1)} from {len(jobs)} job{'s' * (len(jobs) != 1)}. Answer by number.",
        "",
    ]
    n = 0
    for group, qs in grouped.items():
        lines += [f"## {group}", ""]
        for q in qs:
            n += 1
            lines.append(f"{n}. {q.text}")
            lines.append(f"   ({'; '.join(q.jobs)})")
        lines.append("")
    return "\n".join(lines)


def run(db_path: Path, resume_dir: Path, say=lambda msg: None) -> str:
    """The list as printed; also saved to open-questions.md next to the database."""
    text = render(collect(open_jobs(db_path), load_facts(resume_dir), warn=say))
    (db_path.parent / OUTPUT_NAME).write_text(text, encoding="utf-8")
    return text
