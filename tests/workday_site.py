"""A pretend Workday careers site behind the real PoliteFetcher: saved sample responses
(fixtures/workday_*.json, trimmed from the public pages in Dec 2026) and a fake clock. No network."""

from __future__ import annotations

import json
from collections.abc import Callable

import httpx

from job_tracker.fetch import PoliteFetcher

# The page Workday's bot check shows (seen Dec 2026), with the visitor's details taken out.
SECURITY_CHECK = """<!DOCTYPE html><html><head><title>Security Check</title></head><body>
<h1>Security Check</h1><p>Enable JavaScript and cookies to continue</p><p>Support ID: 0000</p></body></html>"""
MAINTENANCE = "<!DOCTYPE html><html><script>window.location.href = 'https://community.workday.com/maintenance-page'</script></html>"

Handler = Callable[[httpx.Request], "httpx.Response | None"]


def posting(n: int, title: str = "Forklift Operator", **more) -> dict:
    return {"title": title, "externalPath": f"/job/Phoenix-AZ/Job-{n}_R-{n}", "locationsText": "Phoenix, AZ",
            "postedOn": "Posted Today", "bulletFields": [f"R-{n}"], **more}  # fmt: skip


def page_of(info: dict) -> dict:
    return {"jobPostingInfo": {
        "title": "Software Engineer", "jobDescription": "<p>Build services in Go.</p>", "location": "Phoenix, AZ",
        "startDate": "2026-12-10", "timeType": "Full time", **info}}  # fmt: skip


PHOENIX_FACETS = [{"facetParameter": "locationMainGroup", "values": [
    {"facetParameter": "locations", "values": [{"descriptor": "Phoenix, AZ", "id": "phx", "count": 1}, {"descriptor": "Reno, NV", "id": "rno", "count": 1}]}]}]  # fmt: skip


class Site:
    """Answers one site's robots.txt, searches and postings. `override` sees each request first."""

    def __init__(self, *, rows: list[dict] | None = None, details: dict[str, dict] | None = None, facets: list | None = None,
                 robots: str | None = None, robots_status: int = 200, robots_type: str = "text/plain",
                 override: Handler | None = None):  # fmt: skip
        self.rows = rows if rows is not None else []
        self.details = details or {}
        self.facets = PHOENIX_FACETS if facets is None else facets
        self.robots = "User-agent: *\nAllow: /External/\nDisallow: /refreshFacet/\n" if robots is None else robots
        self.robots_status = robots_status
        self.robots_type = robots_type
        self.override = override
        self.requests: list[httpx.Request] = []
        self.slept: list[float] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.override and (answer := self.override(request)) is not None:
            return answer
        path = request.url.path
        if path == "/robots.txt":
            return httpx.Response(self.robots_status, text=self.robots, headers={"Content-Type": self.robots_type})
        if request.method == "POST":
            body = json.loads(request.content)
            if not body["appliedFacets"]:
                return httpx.Response(200, json={"total": 999, "jobPostings": self.rows[:1], "facets": self.facets})
            rows = self.search(body["appliedFacets"])
            at = body["offset"]
            return httpx.Response(200, json={"total": len(rows) if at == 0 else 0, "jobPostings": rows[at : at + body["limit"]]})
        ext = "/job/" + path.partition("/job/")[2]
        if ext in self.details:
            return httpx.Response(200, json=self.details[ext])
        return httpx.Response(404, json={"errorCode": "HTTP_404"})

    def search(self, facets: dict) -> list[dict]:
        return self.rows

    @property
    def searches(self) -> list[dict]:
        return [json.loads(r.content) for r in self.requests if r.method == "POST"]

    @property
    def opened(self) -> list[str]:
        return [r.url.path for r in self.requests if r.method == "GET" and "/job/" in r.url.path]

    def fetcher(self) -> PoliteFetcher:
        t = [1000.0]

        def sleep(s: float) -> None:
            self.slept.append(s)
            t[0] += s

        return PoliteFetcher(httpx.Client(transport=httpx.MockTransport(self)), clock=lambda: t[0], sleep=sleep, jitter=lambda: 0.0)
