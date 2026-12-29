"""One collector per ATS. Each is `collect(slug, fetcher, company_name=None) -> list[NormalizedJob]`.
Workday's also takes a job `category` to narrow to, and the postings already `stored`."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from ..fetch import Fetcher
from ..models import NormalizedJob, StoredPosting
from . import ashby, greenhouse, lever, workable, workday
from ._common import BoardPreview


class Collector(Protocol):
    def __call__(self, slug: str, fetcher: Fetcher, *, company_name: str | None = None) -> list[NormalizedJob]: ...


COLLECTORS: dict[str, Collector] = {
    "greenhouse": greenhouse.collect,
    "lever": lever.collect,
    "ashby": ashby.collect,
    "workable": workable.collect,
    "workday": workday.collect,
}


def collect(
    ats: str,
    slug: str,
    fetcher: Fetcher,
    company_name: str | None = None,
    category: str | None = None,
    stored: Mapping[str, StoredPosting] | None = None,
) -> list[NormalizedJob]:
    try:
        collector = COLLECTORS[ats]
    except KeyError:
        raise ValueError(f"unknown ATS {ats!r}") from None
    if category and ats != "workday":
        raise ValueError(f"only a Workday company can have a category (got {ats})")
    if ats == "workday":
        return workday.collect(slug, fetcher, company_name, category=category, stored=stored)  # type: ignore[arg-type]
    return collector(slug, fetcher, company_name=company_name)


SAMPLE_TITLES = 5


def preview(ats: str, slug: str, fetcher: Fetcher, *, category: str | None = None) -> BoardPreview:
    """What a run would find on this board, with as few requests as it takes. Every board but
    Workday answers in one request, so this is `collect` itself. A full Workday read can take minutes:
    workday.preview does its first steps only, with the same code."""
    if ats == "workday":
        return workday.preview(slug, fetcher, titles=SAMPLE_TITLES, category=category)  # type: ignore[arg-type]
    jobs = collect(ats, slug, fetcher)
    # With no name of its own to give, a collector falls back to the slug.
    name = next((j.company for j in jobs if j.company.lower() != slug.lower()), None)
    return BoardPreview(jobs=len(jobs), titles=tuple(dict.fromkeys(j.title for j in jobs))[:SAMPLE_TITLES], name=name)
