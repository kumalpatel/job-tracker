from __future__ import annotations

import json
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from job_tracker import db, due, reading

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def no_real_drafting(monkeypatch):
    """Tailoring starts drafting in its own process when it's over: never for real in a test. Returns the starts."""
    from answers import auto

    started: list[list[str]] = []
    fake = SimpleNamespace(DEVNULL=subprocess.DEVNULL, Popen=lambda command, **kwargs: started.append(command))
    monkeypatch.setattr(auto, "subprocess", fake)
    return started


def load_fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def with_links(payload: Any, field: str) -> Any:
    """The payload with a link on every posting that doesn't mention one. A posting without a link is
    skipped (test_skipped_postings.py), and most samples only spell out what their test is about."""
    rows = payload.get("jobs") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        return payload
    rows = [{field: "https://example.com/job", **r} if isinstance(r, dict) else r for r in rows]
    return {**payload, "jobs": rows} if isinstance(payload, dict) else rows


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


@pytest.fixture(autouse=True)
def _no_real_network(monkeypatch):
    """Safety net: no test may ask a real site. Tests give httpx a MockTransport instead."""

    def refuse(self, request):
        raise AssertionError(f"a test tried to reach {request.url}")

    monkeypatch.setattr("httpx.HTTPTransport.handle_request", refuse)


def every_company(conn, sources, now):
    """For run_feed(pick=…): every company in every run, whether or not it's due (test_due.py tests that)."""
    return due.Picked([c for c in db.active_companies(conn) if c.ats in sources])


class SkippingClock(reading.Clock):
    """Real time, except that a line's wait is over at once and the clock moves on by as much. Tests give
    their fetchers a sleep of their own; this is for the pauses between companies."""

    def __init__(self):
        self.skipped = 0.0
        self._lock = threading.Lock()

    def now(self):
        return super().now() + self.skipped

    def wait(self, seconds, wake):
        with self._lock:
            self.skipped += seconds
        wake.wait(0.0005)


@pytest.fixture(autouse=True)
def _no_real_waiting(monkeypatch):
    monkeypatch.setattr(reading, "CLOCK", SkippingClock())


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


def loosen_one_job(conn) -> int:
    """Make one feed job look like one an older, looser rule let in: Indeed's remote flag, and no
    remote wording anywhere. The current filters exclude it. Returns its id."""
    job_id = conn.execute(
        "SELECT id FROM jobs WHERE excluded_reason IS NULL AND role_family IS NOT NULL LIMIT 1"
    ).fetchone()[0]
    with conn:
        conn.execute(
            "UPDATE jobs SET locations = '[\"Toronto, ON, Canada\"]', remote = 1, title = 'Software Engineer', "
            "description = 'Build services in Go.' WHERE id = ?",
            (job_id,),
        )
    return job_id


def job_state(path, job_id) -> tuple[str | None, int | None]:
    """(excluded_reason, score) for one job, read from a closed database file."""
    from job_tracker import db

    c = db.connect(path)
    try:
        return tuple(
            c.execute(
                "SELECT j.excluded_reason, s.score FROM jobs j LEFT JOIN job_scores s ON s.job_id = j.id WHERE j.id = ?",
                (job_id,),
            ).fetchone()
        )
    finally:
        c.close()


@pytest.fixture(autouse=True)
def _model_logs_left_as_they_were():
    """run_feed.main() without --verbose quiets the scoring model's loggers for the whole process:
    put them back after every test, so one test's run can't hide log lines in another."""
    import logging

    from job_tracker import score

    names = (*score._MODEL_LOGGERS, "huggingface_hub.utils._http")
    levels = {n: logging.getLogger(n).level for n in names}
    quiet = score._quiet
    yield
    score._quiet = quiet
    for n, level in levels.items():
        logging.getLogger(n).setLevel(level)


@pytest.fixture(autouse=True)
def _no_real_email(monkeypatch, tmp_path):
    """Safety net: no test may start a real email check or see the real LaunchAgents folder (so the
    email switch reads as off unless a test turns it on in its own folder), or show a notification."""
    monkeypatch.setenv("JOB_TRACKER_AGENTS_DIR", str(tmp_path / "launch-agents"))

    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to start a real email check")

    monkeypatch.setattr("run_feed._start_email_check", refuse)
    monkeypatch.setattr("inbox.notify.notify", lambda *a, **k: (_ for _ in ()).throw(AssertionError("a test tried to show a notification")))
