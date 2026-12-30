"""Only `python -m job_tracker.update_db` upgrades an existing database, and only if nothing is lost."""

import fcntl
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from inbox import cli as inbox_cli
from inbox import lock as inbox_lock
from job_tracker import db, runlock, update_db
from outreach import cli as outreach_cli
from tailor import batch as tailor_batch
from tailor import cli as tailor_cli
from tailor import progress as tailor_progress

ADD_COLUMNS = db.Migration("ALTER TABLE companies ADD COLUMN next_thing TEXT; ALTER TABLE runs ADD COLUMN next_count INTEGER;")


@pytest.fixture
def path(tmp_path):
    """A database at this code's version, with something in it."""
    p = tmp_path / "job_tracker.db"
    c = db.connect(p)
    db.sync_seed_companies(c, [{"name": "Acme", "ats": "greenhouse", "slug": "acme"}])
    with c:
        c.execute("INSERT INTO app_settings (key, value, updated_at) VALUES ('cutoff', '40', 't')")
    db.start_run(c)
    c.close()
    return p


@pytest.fixture
def newer_code(monkeypatch):
    """Code one version ahead of the database."""

    def install(migration=ADD_COLUMNS):
        monkeypatch.setattr(db, "MIGRATIONS", (*db.MIGRATIONS, migration))

    return install


def dump(path):
    """Everything in the file: its version, tables and rows."""
    c = sqlite3.connect(path)
    try:
        return c.execute("PRAGMA user_version").fetchone()[0], list(c.iterdump())
    finally:
        c.close()


def backups(path):
    return sorted(p.name for p in path.parent.glob("*.backup-*"))


# ---------------- Nothing else upgrades it ----------------


def test_opening_an_older_database_is_refused_and_changes_nothing(path, newer_code):
    before = dump(path)
    newer_code()
    with pytest.raises(db.SchemaOutdated, match="job_tracker.update_db"):
        db.connect(path)
    assert dump(path) == before


def test_every_program_says_so_and_leaves_it_alone(path, newer_code, tmp_path, capsys, caplog):
    import run_feed as cli

    before = dump(path)
    newer_code()
    companies = tmp_path / "companies.yaml"
    companies.write_text("companies: []\n")
    assert cli.main(["--db", str(path), "--companies", str(companies)]) == 2
    assert "job_tracker.update_db" in caplog.text
    assert inbox_cli.main(["--check", "--trigger", "hourly", "--db", str(path)]) == 1
    assert tailor_cli.main(["--job", "1", "--db", str(path)]) == 1
    assert tailor_cli.main(["--queue", "--db", str(path)]) == 1
    assert outreach_cli.main(["--job", "1", "--db", str(path)]) == 1
    assert capsys.readouterr().err.count("job_tracker.update_db") == 4
    assert dump(path) == before


def test_a_file_with_tables_and_no_version_is_refused(tmp_path):
    p = tmp_path / "other.db"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE notes (t)")
    c.close()
    with pytest.raises(db.SchemaOutdated):
        db.connect(p)
    assert update_db.main(["--db", str(p)]) == 1


def test_a_new_database_is_still_built_on_its_own(tmp_path):
    c = db.connect(tmp_path / "new" / "job_tracker.db")
    assert c.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
    c.close()


def test_opening_a_current_database_needs_no_turn_to_write(path):
    busy = sqlite3.connect(path, isolation_level=None)
    busy.execute("BEGIN IMMEDIATE")
    db.connect(path, wait_ms=0).close()  # would be "database is locked"
    busy.execute("ROLLBACK")
    busy.close()


# ---------------- The update ----------------


def test_it_backs_up_updates_and_keeps_every_row(path, newer_code, capsys):
    before = dump(path)
    old = sqlite3.connect(path)
    kept = update_db.contents(old)
    old.close()
    newer_code()
    assert update_db.main(["--db", str(path)]) == 0
    c = db.connect(path)
    assert c.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
    assert c.execute("SELECT name, next_thing FROM companies").fetchone()[:] == ("Acme", None)
    c.row_factory = None
    assert update_db.contents(c, kept) == kept
    c.close()
    (name,) = backups(path)
    assert dump(path.with_name(name)) == before
    assert "compared, nothing lost" in capsys.readouterr().out


def test_up_to_date_means_no_backup_and_no_change(path, capsys):
    before = dump(path)
    assert update_db.main(["--db", str(path)]) == 0
    assert "already up to date" in capsys.readouterr().out
    assert (dump(path), backups(path)) == (before, [])


def test_a_second_backup_the_same_day_never_replaces_the_first(path, newer_code):
    newer_code(db.Migration("SELECT * FROM nope;"))
    assert [update_db.main(["--db", str(path)]) for _ in range(2)] == [1, 1]
    assert len(backups(path)) == 2


@pytest.mark.parametrize(
    ("script", "why"),
    [
        ("ALTER TABLE companies ADD COLUMN x TEXT; SELECT * FROM nope;", "no such table"),
        ("ALTER TABLE companies ADD COLUMN x TEXT; UPDATE companies SET name = 'Other';", "rows in companies would change"),
        ("DELETE FROM app_settings;", "rows and would have 0"),
        ("ALTER TABLE companies DROP COLUMN last_error;", "companies lost last_error"),
        ("INSERT INTO run_sources (run_id, source, started_at, duration_ms, ok) VALUES (99, 'x', 't', 1, 1);", "run_sources had 0 rows"),
        ("CREATE TABLE extra (run_id INTEGER REFERENCES runs(id)); INSERT INTO extra VALUES (99);", "broken references"),
    ],
)
def test_anything_wrong_leaves_the_database_as_it_was(path, newer_code, capsys, script, why):
    before = dump(path)
    newer_code(db.Migration(script))
    assert update_db.main(["--db", str(path)]) == 1
    assert why in capsys.readouterr().err
    assert dump(path) == before


@pytest.mark.parametrize("stage", ["_backup", "_differences"])
def test_stopped_partway_leaves_it_as_it_was(path, newer_code, monkeypatch, stage):
    before = dump(path)
    newer_code()

    def stopped(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(update_db, stage, stopped)
    with pytest.raises(KeyboardInterrupt):
        update_db.update(path)
    assert dump(path) == before


def test_a_backup_that_isnt_the_same_stops_it(path, newer_code, monkeypatch, capsys):
    before = dump(path)
    newer_code()
    real = update_db._backup

    def spoiled(*args):
        copy = real(*args)
        c = sqlite3.connect(copy)
        c.execute("DELETE FROM app_settings")
        c.commit()
        c.close()
        return copy

    monkeypatch.setattr(update_db, "_backup", spoiled)
    assert update_db.main(["--db", str(path)]) == 1
    assert "isn't the same as the database" in capsys.readouterr().err
    assert dump(path) == before
    assert [name.endswith(".db.unchecked") for name in backups(path)] == [True]  # can't be taken for a good one


def test_a_migration_that_saves_itself_is_never_called_unchanged(path, newer_code, capsys):
    newer_code(db.Migration("ALTER TABLE companies ADD COLUMN x TEXT; COMMIT;"))
    assert update_db.main(["--db", str(path)]) == 1
    err = capsys.readouterr().err
    assert "as it was:" not in err and "the database was changed" in err and backups(path)[0] in err


def test_updated_but_not_reopened_says_so(path, newer_code, monkeypatch, capsys):
    newer_code()

    def busy(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(db, "connect", busy)
    assert update_db.main(["--db", str(path)]) == 1
    assert "is at this code's version, but opening it again failed" in capsys.readouterr().err
    assert dump(path)[0] == len(db.MIGRATIONS)


def test_a_table_a_migration_means_to_change_may_change_but_not_shrink(path, newer_code):
    settings = frozenset({"app_settings"})
    newer_code(db.Migration("UPDATE app_settings SET value = '41'; INSERT INTO app_settings VALUES ('new', '1', 't');", changes=settings))
    assert update_db.main(["--db", str(path)]) == 0
    newer_code(db.Migration("DELETE FROM app_settings;", changes=settings))
    assert update_db.main(["--db", str(path)]) == 1


def test_the_database_and_every_backup_are_yours_only(path, newer_code):
    old = path.with_name("job_tracker.backup-v1-2026-12-19.db")
    sqlite3.connect(old).close()
    for f in (path, old):
        f.chmod(0o644)
    newer_code()
    assert update_db.main(["--db", str(path)]) == 0
    files = [p for p in path.parent.iterdir() if ".db" in p.name]
    assert len(files) >= 3 and {p.stat().st_mode & 0o777 for p in files} == {0o600}


def test_v15_adds_the_answer_tables_and_changes_nothing_else(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "MIGRATIONS", db.MIGRATIONS[:16])  # v17 adds columns (test_v17.py)
    p = tmp_path / "job_tracker.db"
    raw = sqlite3.connect(p)
    for target, m in enumerate(db.MIGRATIONS[:14], start=1):
        raw.executescript(f"BEGIN;\n{m.script}\nPRAGMA user_version = {target};\nCOMMIT;")
    raw.row_factory = sqlite3.Row
    db.sync_labels(raw)
    raw.execute("INSERT INTO jobs (id, source, external_id, company, title, status, first_seen_at, last_seen_at, status_changed_at) VALUES (1, 'x', '1', 'A', 'T', 'saved', 't', 't', 't')")
    raw.commit()
    old_tables = {n: s for n, s in raw.execute("SELECT name, sql FROM sqlite_master")}
    raw.row_factory = None
    kept = update_db.contents(raw)
    raw.close()
    assert update_db.main(["--db", str(p)]) == 0
    now = sqlite3.connect(p)
    new_tables = {n: s for n, s in now.execute("SELECT name, sql FROM sqlite_master")}
    assert update_db.contents(now, kept) == kept
    assert {n: new_tables[n] for n in old_tables} == old_tables
    added = {n for n in new_tables if n not in old_tables and not n.startswith("sqlite_") and "_job" not in n and "company_facts_company" != n}
    assert added == {"answer_facts", "application_questions", "answer_edits", "answer_runs", "answer_drafts", "company_facts", "company_sites"}
    now.close()


# ---------------- Never alongside anything else ----------------


def test_the_locks_are_the_ones_those_programs_hold(path):
    names = {runlock.LOCK_NAME, inbox_lock.LOCK_NAME, tailor_batch.QUEUE_LOCK_NAME, tailor_progress.LOCK_NAME, outreach_cli.LOCK_NAME}
    assert {name for name, _ in update_db.LOCKS} == names


@pytest.mark.parametrize("name", [name for name, _ in update_db.LOCKS])
def test_refuses_while_anything_is_going(path, newer_code, name, capsys):
    before = dump(path)
    newer_code()
    with open(path.parent / name, "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert update_db.main(["--db", str(path)]) == update_db.BUSY
    assert "is going" in capsys.readouterr().err
    assert (dump(path), backups(path)) == (before, [])
    assert update_db.main(["--db", str(path)]) == 0  # and it let go of the locks it had taken


def test_the_hourly_check_cant_see_a_half_finished_update(path, newer_code, monkeypatch):
    """Halfway through, a real second process: the email check stops at its lock, and the file still
    reads as the old version with none of the new columns."""
    old_version = len(db.MIGRATIONS)
    newer_code()
    real, seen = update_db._differences, []

    def halfway(*args):
        root = Path(__file__).parents[1]
        check = subprocess.run([sys.executable, "-m", "inbox", "--check", "--trigger", "hourly", "--db", str(path)], cwd=root, capture_output=True, text=True)
        version, statements = dump(path)
        seen.append((check.returncode, version, "next_thing" in "".join(statements)))
        return real(*args)

    monkeypatch.setattr(update_db, "_differences", halfway)
    update_db.update(path)
    assert seen == [(inbox_cli.BUSY, old_version, False)]
    assert dump(path)[0] == old_version + 1
