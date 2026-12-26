from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from urllib.parse import quote

from ..models import CollectorError, NormalizedJob, unique_locations


class BoardJobs(list[NormalizedJob]):
    """A board's jobs, when it may not have been read to the end: `note` then says why, and jobs that
    aren't in it aren't counted as missed. A plain list means the whole board."""

    def __init__(self, jobs: Iterable[NormalizedJob] = (), *, note: str | None = None):
        super().__init__(jobs)
        self.note = note


@dataclass(frozen=True)
class BoardPreview:
    """A quick look at a board, for the link checker (add_company.py): how many jobs a run would read there."""

    jobs: int
    titles: tuple[str, ...]
    name: str | None = None
    """The company's name as the board gives it, if it does."""
    total: int | None = None
    """Workday: every open job on the site; `jobs` counts only the Arizona and remote ones."""
    at_most: bool = False
    """`jobs` may count a posting twice (it's in more than one of the searches)."""


class BoardStopped(Exception):
    """A board failed partway. `jobs` were read before that and are worth keeping; `cause` is what
    went wrong."""

    def __init__(self, cause: Exception, jobs: list[NormalizedJob]):
        super().__init__(str(cause))
        self.cause = cause
        self.jobs = jobs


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
