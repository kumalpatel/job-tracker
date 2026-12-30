"""Schema v17 (faster runs, Workday care): what it adds, and that it can be taken back."""

import sqlite3

import pytest

from job_tracker import db, update_db

NEW = {"companies": ["last_read_at", "left_over_at", "ask_after"], "runs": ["left_over"]}


@pytest.fixture
def v16(tmp_path):
    p = tmp_path / "job_tracker.db"
    c = sqlite3.connect(p)
    for target, m in enumerate(db.MIGRATIONS[:16], start=1):
        c.executescript(f"BEGIN;\n{m.script}\nPRAGMA user_version = {target};\nCOMMIT;")
    c.execute("INSERT INTO runs (id, started_at, finished_at, status) VALUES (1, 'a', 'b', 'ok'), (2, 'c', 'd', 'partial')")
    for i, slug in enumerate(("read", "failed-since", "never"), start=1):
        c.execute("INSERT INTO companies (id, name, ats, slug, added_via, created_at) VALUES (?, ?, 'lever', ?, 'seed', 't')", (i, slug, slug))
    for run, company, at, ok in ((1, 1, "2026-12-01T14:00:00+00:00", 1), (2, 1, "2026-12-02T14:00:00+00:00", 1),
                                 (1, 2, "2026-12-01T14:01:00+00:00", 1), (2, 2, "2026-12-02T14:01:00+00:00", 0), (2, 3, "2026-12-02T14:02:00+00:00", 0)):  # fmt: skip
        c.execute("INSERT INTO run_sources (run_id, company_id, source, started_at, duration_ms, ok) VALUES (?, ?, 'lever', ?, 1, ?)", (run, company, at, ok))
    c.commit()
    c.close()
    return p


def dump(p):
    c = sqlite3.connect(p)
    try:
        return c.execute("PRAGMA user_version").fetchone()[0], list(c.iterdump())
    finally:
        c.close()


def test_it_adds_four_columns_and_fills_one_from_the_history(v16):
    assert update_db.update(v16) == 17
    c = sqlite3.connect(v16)
    assert c.execute("SELECT slug, last_read_at, left_over_at, ask_after FROM companies ORDER BY id").fetchall() == [
        ("read", "2026-12-02T14:00:00+00:00", None, None), ("failed-since", "2026-12-01T14:01:00+00:00", None, None), ("never", None, None, None)]  # fmt: skip
    assert c.execute("SELECT left_over FROM runs").fetchall() == [(0,), (0,)]
    c.close()


def test_undo_takes_only_those_away_and_keeps_what_changed_since(v16, capsys):
    before = dump(v16)
    update_db.update(v16)
    assert update_db.main(["--db", str(v16), "--undo", "16"]) == 0
    assert dump(v16) == before  # to the letter, the tables' own definitions included
    out = capsys.readouterr().out
    assert all(f"{t}.{c}" in out for t, columns in NEW.items() for c in columns)
    update_db.update(v16)
    c = sqlite3.connect(v16)
    c.execute("UPDATE companies SET name = 'Changed since' WHERE id = 1")
    c.commit()
    c.close()
    assert update_db.update(v16, undo_to=16) == 16
    assert sqlite3.connect(v16).execute("SELECT name FROM companies WHERE id = 1").fetchone() == ("Changed since",)
    assert update_db.update(v16, undo_to=16) == 16  # again: nothing to do


@pytest.mark.parametrize("undo", [False, True])
@pytest.mark.parametrize("stage", ["script", "halfway", "compare", "check", "commit"])
def test_a_failure_at_any_stage_leaves_it_as_it_was(v16, monkeypatch, undo, stage):
    if undo:
        update_db.update(v16)
    before = dump(v16)
    real = db.MIGRATIONS[16]
    script = real.undo if undo else real.script
    statements = [s + ";" for s in script.split(";") if s.strip()]
    broken = {"script": "SELECT nope FROM nowhere;" + script, "halfway": "".join(statements[:2]) + "SELECT nope FROM nowhere;",
              "compare": script + "UPDATE companies SET name = 'x';"}.get(stage)  # fmt: skip
    if broken:
        changed = db.Migration(real.script, undo=broken) if undo else db.Migration(broken, undo=real.undo)
        monkeypatch.setattr(db, "MIGRATIONS", (*db.MIGRATIONS[:16], changed))
    else:
        refuse = {"check": "PRAGMA foreign_key_check", "commit": "COMMIT"}[stage]
        real_connect = sqlite3.connect

        class Conn(sqlite3.Connection):
            def execute(self, sql, *a):
                if sql == refuse:
                    raise sqlite3.OperationalError("disk I/O error")
                return super().execute(sql, *a)

        monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: real_connect(*a, **{"factory": Conn, **k}))
    with pytest.raises((update_db.UpdateError, sqlite3.Error)):
        update_db.update(v16, undo_to=16 if undo else None)
    monkeypatch.undo()
    assert dump(v16) == before


def test_undo_refuses_what_it_cannot_do(v16):
    update_db.update(v16)
    before = dump(v16)
    for target in (15, 0, 18):
        with pytest.raises(update_db.UpdateError):
            update_db.update(v16, undo_to=target)
    assert dump(v16) == before
