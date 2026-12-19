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


class FakeEmbedder:
    """Bag-of-words vectors hashed into 64 slots: texts sharing words come out similar. No model."""

    name = "fake-embedder"

    def __init__(self):
        self.calls: list[int] = []

    def encode(self, texts):
        import hashlib

        import numpy as np

        self.calls.append(len(texts))
        out = np.zeros((len(texts), 64), dtype=np.float32)
        for i, text in enumerate(texts):
            for word in text.lower().split():
                out[i, int(hashlib.md5(word.strip(".,;:()").encode()).hexdigest(), 16) % 64] += 1.0
            norm = np.linalg.norm(out[i])
            if norm:
                out[i] /= norm
        return out


@pytest.fixture(autouse=True)
def _no_real_model(monkeypatch):
    """Tests never load sentence-transformers: anything asking for the default embedder gets a fake."""
    from job_tracker import resume, resume_sync, score

    monkeypatch.setattr(score, "default_embedder", FakeEmbedder)
    # And the CLI scores against a fixture resume, never data/resume.md (which is local only).
    monkeypatch.setattr(resume, "DEFAULT_RESUME_PATH", FIXTURES / "resume.md")
    # ... and never reads the real LaTeX resume in ~/Projects/resume for the out-of-date check.
    monkeypatch.setattr(resume_sync, "DEFAULT_SOURCE", FIXTURES / "no-latex-resume-here")
