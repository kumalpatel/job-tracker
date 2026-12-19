"""Read data/resume.md into what scoring needs: the text to compare jobs with, and Kumal's skills.

The resume is plain Markdown: a `# Name` line, a contact line, then `## Section` headings.

- Text: every section, in reading order, without the name and contact line.
- Skills: every vocabulary skill named anywhere in it (Skills, projects and experience; Kumal, Dec
  2026), plus any item listed under Skills that the vocabulary doesn't know, matched by name.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

from . import skills

log = logging.getLogger(__name__)

DEFAULT_RESUME_PATH = Path(__file__).resolve().parent.parent / "data" / "resume.md"


class ResumeError(Exception):
    pass


@dataclass(frozen=True)
class Resume:
    text: str
    skills: tuple[str, ...]
    """Canonical skill names, in order of first mention."""
    vocabulary: tuple[skills.Skill, ...]
    """The skill vocabulary plus any Skills item it didn't know, for reading jobs the same way."""


_CONTACT = re.compile(r"@|\(\d{3}\)|\d{3}[-.\s]\d{3}[-.\s]\d{4}|linkedin|github\.com", re.IGNORECASE)


def parse(markdown: str) -> Resume:
    lines = markdown.splitlines()
    if not any(line.startswith("## ") for line in lines):
        raise ResumeError("the resume has no '## ' section headings")

    kept: list[str] = []
    in_header = True
    section = ""
    skill_items: list[str] = []
    for line in lines:
        if line.startswith("## "):
            in_header = False
            section = line[3:].strip().lower()
        elif in_header and (line.startswith("# ") or _CONTACT.search(line)):
            continue  # the name and contact line: no use for matching, and private
        if "skills" in section and line.lstrip().startswith(("-", "*")):
            items = re.sub(r"[()\[\]]", ",", line.split(":", 1)[-1])  # "Python (Pandas, NumPy)" -> three items
            skill_items += [i.strip(" *") for i in items.split(",") if i.strip(" *")]
        kept.append(_plain(line))
    text = "\n".join(t for t in kept if t).strip()

    vocabulary = list(skills.VOCABULARY)
    for item in skill_items:
        if not skills.known(item):
            log.warning("resume skill %r isn't in the skill vocabulary; matching it by its exact name", item)
            vocabulary.append(skills.literal(item))
    found = skills.find_skills(text, vocabulary)
    if not found:
        raise ResumeError("no skills found in the resume")
    return Resume(text=text, skills=tuple(found), vocabulary=tuple(vocabulary))


def load(path: str | Path = DEFAULT_RESUME_PATH) -> Resume:
    try:
        markdown = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ResumeError(f"can't read the resume at {path} (it must be a UTF-8 Markdown file): {exc}") from exc
    return parse(markdown)


def _plain(line: str) -> str:
    """Markdown markers off: headings, bullets, bold."""
    line = re.sub(r"^\s*#+\s*", "", line)
    line = re.sub(r"^\s*[-*]\s+", "", line)
    return line.replace("**", "").strip()
