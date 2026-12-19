from __future__ import annotations

from dataclasses import replace
from urllib.parse import quote

from ..models import CollectorError, NormalizedJob, unique_locations


def slug_path(slug: str) -> str:
    """URL-encode a slug for use as one path segment (so "a/b" can't change the path)."""
    if not isinstance(slug, str) or not slug.strip():
        raise ValueError("company slug is empty")
    return quote(slug.strip(), safe="")


def require_list(data: object, key: str | None, ats: str) -> list:
    if key is None:
        value = data
    elif isinstance(data, dict):
        value = data.get(key)
    else:
        raise CollectorError(f"{ats}: expected an object with '{key}', got {type(data).__name__}")
    if not isinstance(value, list):
        where = f"'{key}'" if key else "top level"
        raise CollectorError(f"{ats}: expected a list at {where}, got {type(value).__name__}")
    return value


def as_str(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return None


def as_number(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def merge_duplicates(jobs: list[NormalizedJob]) -> list[NormalizedJob]:
    """Some boards (Workable) list one posting once per location. Fold entries that share an
    external_id into the first one, keeping every location; remote if any entry is remote."""
    merged: dict[str, NormalizedJob] = {}
    for job in jobs:
        first = merged.get(job.external_id)
        if first is None:
            merged[job.external_id] = job
        else:
            merged[job.external_id] = replace(
                first,
                locations=unique_locations([*first.locations, *job.locations]),
                remote=first.remote or job.remote,
            )
    return list(merged.values())
