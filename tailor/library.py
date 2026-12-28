"""Read the resume project's library/ and base.yaml (never written: TAILORING_SPEC.md §1).

The tailor step targets tech roles, so `rules.yaml` exclusions for `tech` (Blue Heron Lines) are
applied here, before anything reaches a prompt: an excluded entry can't be picked, matched or used.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .claude import TailorError

DEFAULT_RESUME_DIR = Path(os.environ.get("TAILOR_RESUME_DIR", "~/Projects/resume")).expanduser()
ROLE_FAMILY = "tech"

PRINTABLE_LEVELS = ("professional", "project", "coursework")
"""Skills that may print. familiar, none and unrated (null) never do (the plan, Dec 20 2026)."""


SENT_ANSWERS = ("education",)
"""The rules.yaml answers Claude sees (Kumal, Dec 28, 2026). The rest are personal facts: questions about
them are answered on the job page, by code, from About you in Settings."""


@dataclass
class Library:
    folder: Path
    jobs: dict[str, dict]
    projects: dict[str, dict]
    skills: dict[str, dict]
    groups: list[dict]
    answers: dict
    base: dict
    """base.yaml, as read."""
    excluded: set[str] = field(default_factory=set)
    """Entries rules.yaml leaves off tech resumes (ids or "owner/bullet")."""
    excluded_names: list[str] = field(default_factory=list)
    """Display names of excluded jobs and projects ("Blue Heron Lines (America) Ltd."), so free text
    can be checked for them too."""

    def unprintable_names(self) -> list[str]:
        """Names of skills that may not print (Docker, MySQL, Excel...)."""
        return [s["name"] for s in self.skills.values() if not self.printable(s["id"])]

    def bullet(self, ref: str) -> dict | None:
        """"owner/bullet" -> the bullet, for a job or a project."""
        owner, _, b_id = ref.partition("/")
        parent = self.jobs.get(owner) or self.projects.get(owner)
        if not parent:
            return None
        return next((b for b in parent.get("bullets") or [] if b["id"] == b_id), None)

    def exists(self, ref: str) -> bool:
        if "/" in ref:
            return self.bullet(ref) is not None
        return ref in self.jobs or ref in self.projects or ref in self.skills

    def printable(self, skill_id: str) -> bool:
        """Rated professional, project or coursework, and not shown only by excluded entries
        (Excel's only evidence is Blue Heron, which tech resumes leave off). A skill with no
        evidence listed (Java) still prints, as on the base resume."""
        skill = self.skills.get(skill_id)
        if not skill:
            return False
        usage = skill.get("usage") or {}
        evidence = usage.get("evidence") or []
        if evidence and all(e in self.excluded for e in evidence):
            return False
        return usage.get("level") in PRINTABLE_LEVELS

    def primary_jobs(self) -> list[str]:
        """Work Experience jobs, in the base resume's order (then any others in file order)."""
        primary = [j for j, job in self.jobs.items() if job.get("category") == "primary"]
        order = [e["job"] for e in self.base.get("experience") or []]
        return [j for j in order if j in primary] + [j for j in primary if j not in order]

    def all_text(self) -> str:
        """Every printable word in the library (for "is this keyword anywhere in it?")."""
        parts: list[str] = []
        for job in self.jobs.values():
            parts += [job.get("title") or "", job.get("company") or ""]
            parts += [b["text"] for b in job.get("bullets") or []]
        for p in self.projects.values():
            parts += [p.get("name") or "", p.get("summary") or ""]
            parts += [b["text"] for b in p.get("bullets") or []]
        parts += [s["name"] for s in self.skills.values() if self.printable(s["id"])]
        parts.append(self.base.get("summary") or "")
        return "\n".join(parts)


def _read(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise TailorError(f"missing library file: {path}") from None
    except yaml.YAMLError as exc:
        raise TailorError(f"{path}: not valid YAML: {exc}") from None
    if not isinstance(data, dict):
        raise TailorError(f"{path}: expected a mapping at the top level")
    return data


def load(resume_dir: Path = DEFAULT_RESUME_DIR) -> Library:
    lib_dir = resume_dir / "library"
    rules = _read(lib_dir / "rules.yaml")
    excluded = {
        r["entry"]
        for r in rules.get("exclusions") or []
        if ROLE_FAMILY in ((r.get("when") or {}).get("role_family") or [])
    }

    def keep(id_: str) -> bool:
        return id_ not in excluded

    all_jobs = _read(lib_dir / "experience.yaml").get("jobs") or []
    all_projects = _read(lib_dir / "projects.yaml").get("projects") or []
    excluded_names = [j["company"] for j in all_jobs if not keep(j["id"])]
    excluded_names += [p["name"] for p in all_projects if not keep(p["id"])]
    jobs = {j["id"]: j for j in all_jobs if keep(j["id"])}
    projects = {p["id"]: p for p in all_projects if keep(p["id"])}
    skills_file = _read(lib_dir / "skills.yaml")
    skills = {s["id"]: s for s in skills_file.get("skills") or [] if keep(s["id"])}
    for owner in (*jobs.values(), *projects.values()):
        owner["bullets"] = [b for b in owner.get("bullets") or [] if keep(f"{owner['id']}/{b['id']}")]
    return Library(
        folder=lib_dir,
        jobs=jobs,
        projects=projects,
        skills=skills,
        groups=skills_file.get("groups") or [],
        answers=rules.get("answers") or {},
        base=_read(resume_dir / "base.yaml"),
        excluded=excluded,
        excluded_names=excluded_names,
    )


def sent_answers(lib: Library) -> dict:
    return {k: lib.answers[k] for k in SENT_ANSWERS if k in lib.answers}


def prompt_view(lib: Library) -> dict:
    """The library as the writer and the fact check see it: everything true and pickable, with
    each skill's level and whether it may print. Each entry's `notes:` come through as `limits`:
    they only say what must NOT be claimed and never back a claim (Kumal, Dec 20 2026)."""

    def limits(entry: dict) -> dict:
        return {"limits": entry["notes"]} if entry.get("notes") else {}

    def bullets(owner: dict) -> list[dict]:
        return [
            {k: b.get(k) for k in ("id", "text", "skills", "result") if b.get(k) is not None}
            for b in owner.get("bullets") or []
        ]

    return {
        "jobs": [
            {
                **{k: j.get(k) for k in ("id", "company", "title", "employment", "start", "end", "category")},
                **limits(j),
                "bullets": bullets(j),
            }
            for j in lib.jobs.values()
        ],
        "projects": [
            {
                **{k: p.get(k) for k in ("id", "name", "status", "summary", "tech")},
                **limits(p),
                "bullets": bullets(p),
            }
            for p in lib.projects.values()
        ],
        "skill_groups": [{"id": g["id"], "label": g["label"]} for g in lib.groups],
        "skills": [
            {
                "id": s["id"],
                "name": s["name"],
                "group": s["group"],
                "level": (s.get("usage") or {}).get("level"),
                "evidence": [e for e in (s.get("usage") or {}).get("evidence") or [] if e not in lib.excluded],
                "note": (s.get("usage") or {}).get("note"),
                "may_print": lib.printable(s["id"]),
            }
            for s in lib.skills.values()
            if not _only_excluded(lib, s)  # Excel: only Blue Heron shows it, and Blue Heron stays off
        ],
        "application_answers": sent_answers(lib),
        "education": lib.base.get("education") or [],
        "base_summary": lib.base.get("summary"),
    }


_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slug(text: str, limit: int = 40) -> str:
    """Kebab-case, at most `limit` characters, cut at a word boundary where there is one."""
    s = _SLUG_RE.sub("-", text.lower()).strip("-")
    if len(s) > limit:
        cut = s[: limit + 1]
        s = cut[: cut.rfind("-")] if "-" in cut else s[:limit]
    return s.rstrip("-") or "unknown"


def _only_excluded(lib: Library, skill: dict) -> bool:
    evidence = (skill.get("usage") or {}).get("evidence") or []
    return bool(evidence) and all(e in lib.excluded for e in evidence)
