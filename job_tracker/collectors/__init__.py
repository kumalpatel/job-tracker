"""One collector per ATS. Each is `collect(slug, fetcher, company_name=None) -> list[NormalizedJob]`."""

from __future__ import annotations

from typing import Protocol

from ..fetch import Fetcher
from ..models import NormalizedJob
from . import ashby, greenhouse, lever, workable



class Collector(Protocol):
    def __call__(self, slug: str, fetcher: Fetcher, *, company_name: str | None = None) -> list[NormalizedJob]: ...



COLLECTORS: dict[str, Collector] = {
    "greenhouse": greenhouse.collect,
    "lever": lever.collect,
    "ashby": ashby.collect,
    "workable": workable.collect,
}


def collect(ats: str, slug: str, fetcher: Fetcher, company_name: str | None = None) -> list[NormalizedJob]:
    try:
        collector = COLLECTORS[ats]
    except KeyError:
        raise ValueError(f"unknown ATS {ats!r}") from None
    return collector(slug, fetcher, company_name=company_name)
