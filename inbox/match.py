"""Match a sorted email to a job in the tracker, by company and role. Never a guess: when it isn't
exactly one job, the email is unmatched and you pick the job on Home.

- Company: the dedupe step's company key ("Acme, Inc." = "acme"), or a near match of it (a typo,
  "Acme Corp" vs "Acme Corporation"). Only a job's canonical record counts (not a duplicate copy).
- Role named: the jobs at that company whose title matches it (dedupe.titles_match, or the same
  words with a typo; never a title with a word added or left out). One → that job. Several → the one you've acted on (saved or further), if just one.
- No role named: the one job at that company you've saved or applied to (or further), if just one.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from rapidfuzz import fuzz

from job_tracker.dedupe import company_key, title_key, titles_match

ACTED = ("saved", "applied", "interviewing", "offer")
COMPANY_SIMILARITY = 92
TITLE_SIMILARITY = 92


@dataclass(frozen=True)
class Job:
    id: int
    company_key: str
    title_key: str
    status: str


class Jobs:
    """Every canonical job, read once per check."""

    def __init__(self, conn: sqlite3.Connection):
        rows = conn.execute("SELECT id, company, title, status FROM jobs WHERE duplicate_of IS NULL").fetchall()
        self.by_company: dict[str, list[Job]] = {}
        for r in rows:
            key = company_key(r["company"])
            if key:
                self.by_company.setdefault(key, []).append(Job(r["id"], key, title_key(r["title"]), r["status"]))

    def at(self, company: str | None) -> list[Job]:
        key = company_key(company)
        if not key:
            return []
        if key in self.by_company:
            return self.by_company[key]
        near = [k for k in self.by_company if fuzz.ratio(k, key) >= COMPANY_SIMILARITY]
        return self.by_company[near[0]] if len(near) == 1 else []

    def match(self, company: str | None, role: str | None) -> int | None:
        jobs = self.at(company)
        if not jobs:
            return None
        if role and (want := title_key(role)):
            # titles_match treats an added word as another job ("Senior Data Analyst" isn't "Data
            # Analyst"); the plain ratio only forgives a typo, never a word left out.
            same = [j for j in jobs if titles_match(want, j.title_key) or fuzz.ratio(want, j.title_key) >= TITLE_SIMILARITY]
        else:
            same = jobs
        if len(same) == 1 and (role or same[0].status in ACTED):
            return same[0].id
        acted = [j for j in same if j.status in ACTED]
        return acted[0].id if len(acted) == 1 else None
