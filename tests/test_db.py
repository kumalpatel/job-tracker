import json
import sqlite3

import pytest

from job_tracker import db, update_db
from job_tracker.models import NormalizedJob


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "test.db")
    yield c
    c.close()


def job(external_id="1", **kw):
    base = dict(source="greenhouse", ats="greenhouse", external_id=external_id, company="Acme", title="Engineer")
    return NormalizedJob(**{**base, **kw})


def add_company(conn, slug="acme"):
    db.sync_seed_companies(conn, [{"name": "Acme", "ats": "greenhouse", "slug": slug, "tags": ["arizona"]}])
    return conn.execute("SELECT id FROM companies WHERE slug = ?", (slug,)).fetchone()["id"]


def test_schema_and_statuses(conn):
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"statuses", "companies", "runs", "run_sources", "jobs", "status_history"} <= tables
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
    rows = conn.execute("SELECT code, label FROM statuses ORDER BY sort_order").fetchall()
    # Matches web/lib/types.ts Status and DESIGN.md's lifecycle words.
    assert [(r["code"], r["label"]) for r in rows] == [
        ("new", "New"),
        ("saved", "To apply"),
        ("applied", "Applied"),
        ("interviewing", "Interviewing"),
        ("offer", "Offer"),
        ("closed", "Closed"),
        ("skipped", "Skipped"),
    ]


def test_reconnect_is_idempotent(tmp_path):
    path = tmp_path / "x.db"
    db.connect(path).close()
    c = db.connect(path)
    assert c.execute("SELECT COUNT(*) FROM statuses").fetchone()[0] == 7
    c.close()


def test_newer_schema_is_refused(tmp_path):
    path = tmp_path / "x.db"
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA user_version = 99")
    raw.close()
    with pytest.raises(RuntimeError, match="newer"):
        db.connect(path)


def test_seed_sync_adds_missing_and_follows_yaml_for_seed_rows(conn):
    seeds = [{"name": "Acme", "ats": "greenhouse", "slug": "acme", "tags": ["arizona"]}]
    assert db.sync_seed_companies(conn, seeds) == 1
    assert db.sync_seed_companies(conn, [{**seeds[0], "name": "Acme Inc", "tags": []}]) == 0
    (company,) = db.active_companies(conn)
    assert company.name == "Acme Inc" and company.tags == ()
    assert conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0] == 1


def test_seed_sync_never_touches_non_seed_rows(conn):
    conn.execute(
        "INSERT INTO companies (name, ats, slug, added_via, created_at) VALUES ('Mine', 'lever', 'mine', 'manual', 'x')"
    )
    conn.commit()
    db.sync_seed_companies(conn, [{"name": "Seeded", "ats": "lever", "slug": "mine", "tags": ["arizona"]}])
    row = conn.execute("SELECT name, tags, added_via FROM companies").fetchone()
    assert tuple(row) == ("Mine", "[]", "manual")


def test_seed_rows_missing_from_the_yaml_are_reported_not_removed(conn):
    db.sync_seed_companies(
        conn,
        [
            {"name": "Old", "ats": "greenhouse", "slug": "old-slug", "tags": []},
            {"name": "Kept", "ats": "lever", "slug": "kept", "tags": []},
        ],
    )
    now_listed = [{"name": "Kept", "ats": "lever", "slug": "kept", "tags": []}]
    assert db.seed_rows_not_in(conn, now_listed) == [("greenhouse", "old-slug")]
    assert len(db.active_companies(conn)) == 2


def test_inactive_companies_are_not_returned(conn):
    cid = add_company(conn)
    conn.execute("UPDATE companies SET active = 0 WHERE id = ?", (cid,))
    conn.commit()
    assert db.active_companies(conn) == []


def test_insert_job_sets_new_status_and_history(conn):
    cid = add_company(conn)
    run = db.start_run(conn, now="2026-12-19T10:00:00+00:00")
    seen, new = db.upsert_jobs(
        conn,
        [job(locations=("Phoenix, AZ", "Remote"), remote=True, salary_min=90000.0, salary_period="year")],
        run_id=run,
        company_id=cid,
        now="2026-12-19T10:00:05+00:00",
    )
    assert (seen, new) == (1, 1)
    row = conn.execute("SELECT * FROM jobs").fetchone()
    assert row["status"] == "new"
    assert row["first_seen_at"] == row["last_seen_at"] == row["status_changed_at"] == "2026-12-19T10:00:05+00:00"
    assert row["first_seen_run_id"] == row["last_seen_run_id"] == run
    assert json.loads(row["locations"]) == ["Phoenix, AZ", "Remote"]
    assert row["remote"] == 1 and row["company_id"] == cid
    assert row["role_family"] is None
    history = conn.execute("SELECT status, changed_at FROM status_history WHERE job_id = ?", (row["id"],)).fetchall()
    assert [(h["status"], h["changed_at"]) for h in history] == [("new", "2026-12-19T10:00:05+00:00")]


def test_seen_again_refreshes_fields_but_keeps_status_and_history(conn):
    cid = add_company(conn)
    r1 = db.start_run(conn)
    db.upsert_jobs(conn, [job(title="Engineer")], run_id=r1, company_id=cid, now="2026-12-18T10:00:00+00:00")
    job_id = conn.execute("SELECT id FROM jobs").fetchone()["id"]
    # The user saves it, and a later phase sets the role family.
    conn.execute("UPDATE jobs SET status = 'saved', role_family = 'software' WHERE id = ?", (job_id,))
    conn.execute("INSERT INTO status_history (job_id, status, changed_at) VALUES (?, 'saved', 'x')", (job_id,))
    conn.commit()

    r2 = db.start_run(conn)
    seen, new = db.upsert_jobs(
        conn, [job(title="Engineer II")], run_id=r2, company_id=cid, now="2026-12-19T10:00:00+00:00"
    )
    assert (seen, new) == (1, 0)
    row = conn.execute("SELECT * FROM jobs").fetchone()
    assert row["title"] == "Engineer II"
    assert row["status"] == "saved"
    assert row["role_family"] == "software"
    assert row["first_seen_at"] == "2026-12-18T10:00:00+00:00"
    assert row["last_seen_at"] == "2026-12-19T10:00:00+00:00"
    assert (row["first_seen_run_id"], row["last_seen_run_id"]) == (r1, r2)
    assert conn.execute("SELECT COUNT(*) FROM status_history").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1


def test_same_external_id_on_another_source_is_a_different_job(conn):
    run = db.start_run(conn)
    db.upsert_jobs(conn, [job("1"), job("1", source="lever", ats="lever")], run_id=run, company_id=None)
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 2


def test_status_must_be_a_known_value(conn):
    run = db.start_run(conn)
    db.upsert_jobs(conn, [job()], run_id=run, company_id=None)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE jobs SET status = 'archived'")


def test_bad_employment_type_rolls_back_whole_batch(conn):
    run = db.start_run(conn)
    with pytest.raises(sqlite3.IntegrityError):
        db.upsert_jobs(conn, [job("1"), job("2", employment_type="gig")], run_id=run, company_id=None)
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM status_history").fetchone()[0] == 0


def test_run_lifecycle(conn):
    cid = add_company(conn)
    run = db.start_run(conn, now="2026-12-19T10:00:00+00:00")
    new = db.record_board_result(
        conn, run, company_id=cid, source="greenhouse", started_at="2026-12-19T10:00:01+00:00", duration_ms=12,
        jobs=[job("1"), job("2")],
    )
    assert new == 2
    db.finish_run(conn, run, status="ok", companies_checked=1, jobs_found=2, jobs_new=2, errors=0, now="t1")
    r = conn.execute("SELECT * FROM runs").fetchone()
    assert (r["status"], r["finished_at"], r["jobs_found"], r["jobs_new"]) == ("ok", "t1", 2, 2)
    s = conn.execute("SELECT * FROM run_sources").fetchone()
    assert (s["run_id"], s["company_id"], s["ok"], s["jobs_found"], s["jobs_new"]) == (run, cid, 1, 2, 2)
    c = conn.execute("SELECT last_checked_at, last_job_count, last_error FROM companies").fetchone()
    assert tuple(c) == ("2026-12-19T10:00:01+00:00", 2, None)


def test_failed_board_is_recorded_and_keeps_last_job_count(conn):
    cid = add_company(conn)
    run = db.start_run(conn)
    db.record_board_result(conn, run, company_id=cid, source="greenhouse", started_at="a", duration_ms=1, jobs=[job()])
    db.record_board_result(
        conn, run, company_id=cid, source="greenhouse", started_at="b", duration_ms=1, jobs=None,
        http_status=404, error="board not found",
    )
    rows = conn.execute("SELECT ok, jobs_found, http_status FROM run_sources ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [(1, 1, None), (0, 0, 404)]
    c = conn.execute("SELECT last_job_count, last_error FROM companies").fetchone()
    assert tuple(c) == (1, "board not found")


def test_board_result_is_all_or_nothing(conn):
    cid = add_company(conn)
    run = db.start_run(conn)
    with pytest.raises(sqlite3.IntegrityError):
        db.record_board_result(
            conn, run, company_id=cid, source="greenhouse", started_at="a", duration_ms=1,
            jobs=[job("1"), job("2", employment_type="gig")],
        )
    for table in ("jobs", "status_history", "run_sources"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    assert conn.execute("SELECT last_checked_at FROM companies").fetchone()[0] is None


def test_old_running_runs_are_closed_as_abandoned(conn):
    old = db.start_run(conn, now="2026-12-19T06:00:00+00:00")
    recent = db.start_run(conn, now="2026-12-19T09:30:00+00:00")
    db.start_run(conn, now="2026-12-19T10:00:00+00:00")
    rows = {r["id"]: (r["status"], r["error"]) for r in conn.execute("SELECT id, status, error FROM runs")}
    assert rows[old] == ("failed", "abandoned")
    assert rows[recent] == ("running", None)  # may still be going (e.g. cron and Refresh together)


def test_failed_migration_leaves_version_unchanged(tmp_path, monkeypatch):
    path = tmp_path / "m.db"
    db.connect(path).close()
    monkeypatch.setattr(db, "MIGRATIONS", (*db.MIGRATIONS, db.Migration("CREATE TABLE extra (id INTEGER); SELECT * FROM nope;")))
    with pytest.raises(sqlite3.OperationalError):
        update_db.update(path)
    raw = sqlite3.connect(path)
    assert raw.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS) - 1
    assert raw.execute("SELECT COUNT(*) FROM sqlite_master WHERE name = 'extra'").fetchone()[0] == 0
    raw.close()


# ---------------- v3: eleven role families, table rebuild ----------------


def _v2_db(path):
    """A database migrated only up to v2, with one job of each kind and some history."""
    raw = sqlite3.connect(path)
    for target, m in enumerate(db.MIGRATIONS[:2], start=1):
        raw.executescript(f"BEGIN;\n{m.script}\nPRAGMA user_version = {target};\nCOMMIT;")
    raw.executescript(
        """
        INSERT INTO statuses VALUES ('new', 'New', 1), ('applied', 'Applied', 3);
        INSERT INTO companies (id, name, ats, slug, added_via, created_at) VALUES (1, 'Acme', 'greenhouse', 'acme', 'seed', 't');
        INSERT INTO runs (id, started_at, status) VALUES (1, 't', 'ok');
        INSERT INTO jobs (id, source, ats, external_id, company_id, company, title, role_family, first_seen_at,
                          last_seen_at, first_seen_run_id, status, status_changed_at, listing_closed_at, missed_runs)
        VALUES (1, 'greenhouse', 'greenhouse', '1', 1, 'Acme', 'Software Engineer', 'software', 't', 't', 1, 'applied', 't', 'c', 3),
               (2, 'indeed', NULL, 'k1', NULL, 'Acme', 'Data Analyst', 'data', 't', 't', 1, 'new', 't', 'c', 5),
               (3, 'greenhouse', 'greenhouse', '2', 1, 'Acme', 'Web Developer', NULL, 't', 't', 1, 'new', 't', NULL, 0);
        UPDATE jobs SET duplicate_of = 1 WHERE id = 3;
        INSERT INTO status_history (job_id, status, changed_at) VALUES (1, 'new', 't'), (1, 'applied', 't2'), (2, 'new', 't');
        """
    )
    raw.close()


def test_v3_keeps_every_job_and_its_history(tmp_path):
    path = tmp_path / "v2.db"
    _v2_db(path)
    update_db.update(path)
    conn = db.connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
    rows = {r["id"]: r for r in conn.execute("SELECT * FROM jobs")}
    assert set(rows) == {1, 2, 3}
    assert (rows[1]["status"], rows[1]["role_family"], rows[3]["duplicate_of"]) == ("applied", "software", 1)
    assert conn.execute("SELECT COUNT(*) FROM status_history").fetchone()[0] == 3
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    # The view and indexes came back.
    assert conn.execute("SELECT feed_state FROM job_feed_state WHERE id = 3").fetchone()[0] == "duplicate"
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'jobs'")}
    assert {"jobs_status", "jobs_company", "jobs_last_seen_run", "jobs_duplicate_of", "jobs_repost_of"} <= names
    # Deleting a job still cascades into its history (the references point at the new table).
    with conn:
        conn.execute("DELETE FROM jobs WHERE id = 2")
    assert conn.execute("SELECT COUNT(*) FROM status_history WHERE job_id = 2").fetchone()[0] == 0


def test_v3_reopens_indeed_closures_and_labels_board_ones(tmp_path):
    path = tmp_path / "v2.db"
    _v2_db(path)
    update_db.update(path)
    conn = db.connect(path)
    board, indeed = (conn.execute("SELECT * FROM jobs WHERE id = ?", (i,)).fetchone() for i in (1, 2))
    assert (board["listing_closed_at"], board["closed_reason"]) == ("c", "missed_runs")
    assert (indeed["listing_closed_at"], indeed["closed_reason"], indeed["missed_runs"]) == (None, None, 0)


def test_role_family_accepts_every_family_and_nothing_else(conn):
    from job_tracker.models import ROLE_FAMILIES

    run_id = db.start_run(conn)
    db.upsert_jobs(conn, [job()], run_id=run_id, company_id=None)
    for code, _ in ROLE_FAMILIES:
        with conn:
            conn.execute("UPDATE jobs SET role_family = ?", (code,))
    with pytest.raises(sqlite3.IntegrityError), conn:
        conn.execute("UPDATE jobs SET role_family = 'cooking'")
    labels = [r["label"] for r in conn.execute("SELECT label FROM role_families ORDER BY sort_order")]
    assert labels == [label for _, label in ROLE_FAMILIES]


def test_a_broken_reference_stops_the_rebuild(tmp_path):
    path = tmp_path / "v2.db"
    _v2_db(path)
    raw = sqlite3.connect(path)
    raw.execute("INSERT INTO status_history (job_id, status, changed_at) VALUES (999, 'new', 't')")  # orphan
    raw.commit()
    raw.close()
    with pytest.raises(update_db.UpdateError, match="broken references"):
        update_db.update(path)
    raw = sqlite3.connect(path)
    assert raw.execute("PRAGMA user_version").fetchone()[0] == 2
    assert raw.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 3
    raw.close()


def test_role_families_resync_survives_a_removed_family(tmp_path, monkeypatch):
    from job_tracker import models

    path = tmp_path / "f.db"
    db.connect(path).close()
    fewer = tuple(f for f in models.ROLE_FAMILIES if f[0] != "web")
    monkeypatch.setattr(db, "ROLE_FAMILIES", fewer)
    for _ in range(3):  # used to fail from the second connect on (UNIQUE sort_order)
        conn = db.connect(path)
        rows = [r["code"] for r in conn.execute("SELECT code FROM role_families ORDER BY sort_order")]
        conn.close()
    assert rows == [code for code, _ in fewer] + ["web"]  # kept (jobs may use it), listed last


def test_rebuild_refuses_to_run_with_foreign_keys_on(tmp_path, monkeypatch):
    path = tmp_path / "v2.db"
    _v2_db(path)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("BEGIN")  # with a transaction open, PRAGMA foreign_keys = OFF is ignored
    conn.execute("SELECT 1")
    with pytest.raises(RuntimeError, match="foreign keys off"):
        db._apply(conn, db.MIGRATIONS[2], 3)
    conn.rollback()
    assert conn.execute("SELECT COUNT(*) FROM status_history").fetchone()[0] == 3
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
    conn.close()


def test_v1_wal_database_goes_straight_to_v3(tmp_path):
    """Kumal's database is v1, in WAL mode: v1 -> v2 -> v3 in one connect."""
    path = tmp_path / "v1.db"
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA journal_mode = WAL")
    raw.executescript(f"BEGIN;\n{db.MIGRATIONS[0].script}\nPRAGMA user_version = 1;\nCOMMIT;")
    raw.executescript(
        """
        INSERT INTO statuses VALUES ('new', 'New', 1), ('skipped', 'Skipped', 7);
        INSERT INTO runs (id, started_at, status) VALUES (1, 't', 'ok');
        INSERT INTO jobs (id, source, external_id, company, title, role_family, first_seen_at, last_seen_at,
                          first_seen_run_id, status, status_changed_at)
        VALUES (1, 'indeed', 'k1', 'Acme', 'Data Analyst', 'data', 't', 't', 1, 'skipped', 't2'),
               (2, 'indeed', 'k2', 'Acme', 'Web Developer', NULL, 't', 't', 1, 'new', 't');
        INSERT INTO status_history (job_id, status, changed_at) VALUES (1, 'new', 't'), (1, 'skipped', 't2'), (2, 'new', 't');
        """
    )
    raw.close()
    update_db.update(path)
    conn = db.connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert [tuple(r) for r in conn.execute("SELECT id, status, role_family FROM jobs ORDER BY id")] == [
        (1, "skipped", "data"),
        (2, "new", None),
    ]
    assert conn.execute("SELECT COUNT(*) FROM status_history").fetchone()[0] == 3
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    conn.close()
    db.connect(path).close()  # a second connect is a no-op


def test_vacuum_failure_after_the_rebuild_is_only_logged(tmp_path, caplog):
    path = tmp_path / "v2.db"
    _v2_db(path)

    class NoVacuum(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql.strip().upper() == "VACUUM":
                raise sqlite3.OperationalError("database or disk is full")
            return super().execute(sql, *args)

    conn = sqlite3.connect(path, factory=NoVacuum)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    with caplog.at_level("WARNING"):
        db.migrate(conn)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
    assert "VACUUM failed" in caplog.text
    conn.close()


def test_v6_adds_the_dashboard_tables(tmp_path):
    conn = db.connect(tmp_path / "v6.db")
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"app_settings", "posting_opens"} <= tables
    cols = {r[1] for r in conn.execute("PRAGMA table_info(status_history)")}
    assert "action_id" in cols
