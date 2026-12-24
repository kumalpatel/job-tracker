"""Load and validate the seed company list (data/companies.yaml)."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from .models import ATS_NAMES

DEFAULT_COMPANIES_PATH = Path(__file__).resolve().parent.parent / "data" / "companies.yaml"

_WORKDAY_FIELDS = {"tenant": re.compile(r"[A-Za-z0-9_-]+"), "wd": re.compile(r"wd\d+"), "site": re.compile(r"[A-Za-z0-9_-]+")}

KNOWN_TAGS = frozenset({"remote-friendly", "arizona"})


class CompaniesFileError(ValueError):
    pass


def load_companies(path: str | Path = DEFAULT_COMPANIES_PATH) -> list[dict]:
    """Return [{name, ats, slug, tags, category}], validated. A Workday entry has tenant, wd and site
    instead of a slug (its slug is "tenant.wdN/site"), and may have a category. Raises CompaniesFileError on any bad entry."""
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise CompaniesFileError(f"company list not found: {path}") from None
    except yaml.YAMLError as exc:
        raise CompaniesFileError(f"{path} is not valid YAML: {exc}") from exc

    entries = data.get("companies") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise CompaniesFileError(f"{path}: expected a top-level 'companies:' list")

    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    problems: list[str] = []
    for i, e in enumerate(entries, start=1):
        if not isinstance(e, dict):
            problems.append(f"entry {i}: not a mapping")
            continue
        name, ats, slug = e.get("name"), e.get("ats"), e.get("slug")
        tags = e.get("tags") or []
        label = f"entry {i} ({name or slug or '?'})"
        category = e.get("category")
        if ats == "workday":
            bad = [k for k, ok in _WORKDAY_FIELDS.items() if not isinstance(e.get(k), str) or not ok.fullmatch(e[k])]
            if bad or slug is not None:
                problems.append(f"{label}: a workday entry needs tenant, wd (like wd5) and site, and no slug (check {', '.join(bad) or 'slug'})")
                continue
            slug = f"{e['tenant']}.{e['wd']}/{e['site']}"
            if category is not None and (not isinstance(category, str) or not category.strip()):
                problems.append(f"{label}: category must be a job category's name on the site")
                category = None
        elif category is not None:
            problems.append(f"{label}: only a workday entry can have a category")
            category = None
        if not isinstance(name, str) or not name.strip():
            problems.append(f"{label}: missing name")
        if ats not in ATS_NAMES:
            problems.append(f"{label}: ats must be one of {', '.join(ATS_NAMES)}")
        if not isinstance(slug, str) or not slug.strip():
            problems.append(f"{label}: missing slug")
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            problems.append(f"{label}: tags must be a list of strings")
            tags = []
        unknown = [t for t in tags if t not in KNOWN_TAGS]
        if unknown:
            problems.append(f"{label}: unknown tags {unknown} (known: {sorted(KNOWN_TAGS)})")
        if isinstance(slug, str) and ats in ATS_NAMES:
            key = (ats, slug.strip())
            if key in seen:
                problems.append(f"{label}: duplicate {ats}/{slug}")
            seen.add(key)
            out.append({"name": str(name).strip(), "ats": ats, "slug": slug.strip(), "tags": list(tags), "category": category.strip() if category else None})
    if problems:
        raise CompaniesFileError(f"{path} has problems:\n  " + "\n  ".join(problems))
    return out
