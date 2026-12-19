from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FakeFetcher:
    """Returns canned JSON by URL (or one payload for any URL) and records every URL asked for."""

    def __init__(self, payload: Any = None, *, by_url: dict[str, Any] | None = None, error: Exception | None = None):
        self.payload = payload
        self.by_url = by_url or {}
        self.error = error
        self.urls: list[str] = []

    def get_json(self, url: str) -> Any:
        self.urls.append(url)
        if self.error:
            raise self.error
        if url in self.by_url:
            value = self.by_url[url]
            if isinstance(value, Exception):
                raise value
            return value
        return self.payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None


@pytest.fixture
def fixture():
    return load_fixture


@pytest.fixture(autouse=True)
def _no_real_indeed(monkeypatch):
    """Safety net: no test may reach Indeed. Tests pass a fake `scrape_fn` / `indeed_fn` instead."""

    def refuse(**kwargs):
        raise AssertionError("a test tried to call the real JobSpy")

    monkeypatch.setattr("job_tracker.collectors.indeed._real_scrape", refuse)
