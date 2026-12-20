"""Loading the scoring model: from the local cache without asking the Hub, and quietly unless --verbose."""

from __future__ import annotations

import logging
import sys
import types

import numpy as np
import pytest

from job_tracker import score


class FakeModel:
    calls: list[dict] = []

    def __init__(self, name, **kwargs):
        FakeModel.calls.append(kwargs)
        if kwargs.get("local_files_only") and FakeModel.cached is False:
            raise OSError("not in the cache")

    def encode(self, texts, **_):
        return np.ones((len(texts), 4), dtype=np.float32)

    cached = True


@pytest.fixture
def fake_st(monkeypatch):
    FakeModel.calls = []
    FakeModel.cached = True
    monkeypatch.setitem(sys.modules, "sentence_transformers", types.SimpleNamespace(SentenceTransformer=FakeModel))
    monkeypatch.setattr(score, "_quiet", False)
    levels = {n: logging.getLogger(n).level for n in score._MODEL_LOGGERS}
    yield
    for n, lv in levels.items():
        logging.getLogger(n).setLevel(lv)


def test_cached_model_loads_without_the_hub(fake_st):
    assert score.SentenceTransformerEmbedder().encode(["a", "b"]).shape == (2, 4)
    assert FakeModel.calls == [{"local_files_only": True}]


def test_first_run_downloads_once(fake_st, caplog):
    FakeModel.cached = False
    with caplog.at_level(logging.INFO, logger="job_tracker.score"):
        e = score.SentenceTransformerEmbedder()
        e.encode(["a"])
        e.encode(["b"])  # loaded once
    assert FakeModel.calls == [{"local_files_only": True}, {}]
    assert "downloading the scoring model" in caplog.text


def test_quiet_keeps_the_model_libraries_to_errors(fake_st):
    child = logging.getLogger("huggingface_hub.utils._http")
    child.setLevel(logging.WARNING)  # as the library sets it on import
    try:
        score.quiet_model_logs()
        score.SentenceTransformerEmbedder().encode(["a"])
        for name in score._MODEL_LOGGERS:
            assert logging.getLogger(name).level == logging.ERROR
        assert child.level == logging.ERROR
    finally:
        child.setLevel(logging.NOTSET)


def test_other_load_errors_are_raised_not_downloaded(fake_st, monkeypatch):
    def broken(name, **kwargs):
        FakeModel.calls.append(kwargs)
        raise RuntimeError("MPS backend out of memory")

    monkeypatch.setitem(sys.modules, "sentence_transformers", types.SimpleNamespace(SentenceTransformer=broken))
    with pytest.raises(RuntimeError, match="out of memory"):
        score.SentenceTransformerEmbedder().encode(["a"])
    assert FakeModel.calls == [{"local_files_only": True}]  # never asked the Hub


def test_a_failed_download_names_both_causes(fake_st, monkeypatch):
    def offline(name, **kwargs):
        raise OSError("not in the cache") if kwargs.get("local_files_only") else ConnectionError("offline")

    monkeypatch.setitem(sys.modules, "sentence_transformers", types.SimpleNamespace(SentenceTransformer=offline))
    with pytest.raises(RuntimeError, match=r"not cached \(not in the cache\), and the download failed \(offline\)"):
        score.SentenceTransformerEmbedder().encode(["a"])


def test_verbose_leaves_them_alone(fake_st):
    before = {n: logging.getLogger(n).level for n in score._MODEL_LOGGERS}
    score.SentenceTransformerEmbedder().encode(["a"])
    assert {n: logging.getLogger(n).level for n in score._MODEL_LOGGERS} == before
