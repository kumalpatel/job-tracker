"""One collector per ATS. Each is `collect(slug, fetcher, company_name=None) -> list[NormalizedJob]`.
Workday's also takes a job `category` to narrow to."""

from __future__ import annotations

from typing import Protocol

from ..fetch import Fetcher
from ..models import NormalizedJob
from . import ashby, greenhouse, lever, workable, workday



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
    ats: str, slug: str, fetcher: Fetcher, company_name: str | None = None, category: str | None = None
) -> list[NormalizedJob]:
    try:
        collector = COLLECTORS[ats]
    except KeyError:
        raise ValueError(f"unknown ATS {ats!r}") from None
    if category:
        if ats != "workday":
            raise ValueError(f"only a Workday company can have a category (got {ats})")
        return workday.collect(slug, fetcher, company_name, category=category)  # type: ignore[arg-type]
    return collector(slug, fetcher, company_name=company_name)
