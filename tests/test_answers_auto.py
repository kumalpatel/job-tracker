"""Drafting by itself after tailoring (answers/auto.py): what gets in line, what's picked, and Skip, Undo, the usage
limit and tailoring getting in its way. Claude and the network are faked."""

from __future__ import annotations

import fcntl
import threading
from contextlib import nullcontext
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from answers import auto, questions
from job_tracker import db
from research.facts import Company
from tailor import batch, library, pause
from tailor.claude import ClaudeUnavailable, TailorError
from tailor.progress import lock_path
from tests.conftest import FakeFetcher, load_fixture
from tests.test_answers import FACTS, Claude
from tests.test_outreach import make_lib
from tests.test_tailor_batch import add_job, set_setting

PROUD = "Tell us about a project you're proud of"
LEARN = "How do you learn?"
LIMIT = ClaudeUnavailable("You've hit your session limit", "Claude's usage limit was reached")


@pytest.fixture
def auto_run(tmp_path, monkeypatch):
    path = tmp_path / "job_tracker.db"
    conn = db.connect(path)
    monkeypatch.setattr(library, "load", lambda folder: make_lib())
    add_job(conn, 7)

    def ask(text, job=7):
        with conn:
            return conn.execute("INSERT INTO application_questions (job_id, key, text, source, created_at) VALUES (?, ?, ?, 'pasted', '2026-12-28')", (job, text.lower().rstrip("?"), text)).lastrowid

    def run(claude=None, fetcher=None, **kw):
        kw.setdefault("sleep", lambda s: None)
        return auto.run(path, tmp_path, claude or Claude(), fetcher_factory=lambda: nullcontext(fetcher or FakeFetcher(error=AssertionError("no network"))), research_facts=lambda *a, **k: Company("acme.com", "read", FACTS), **kw)

    yield SimpleNamespace(conn=conn, path=path, ask=ask, run=run)
    conn.close()


def runs(conn):
    return [(r["job_id"], r["state"], r["error"]) for r in conn.execute("SELECT * FROM answer_runs ORDER BY id")]


def drafted(conn):
    return [r[0] for r in conn.execute("SELECT question_id FROM answer_drafts WHERE text IS NOT NULL ORDER BY question_id")]


def test_a_saved_job_gets_in_line_once_and_only_when_on(auto_run):
    conn = auto_run.conn
    assert auto.enqueue(conn, 7) and not auto.enqueue(conn, 7)
    add_job(conn, 8, status="skipped")
    assert auto.enqueue(conn, 8)  # skipped while it was tailored: noted, for an Undo
    set_setting(conn, "tailor_batch", {"on": True, "count": 5, "draft": False})
    add_job(conn, 9)
    assert not auto.enqueue(conn, 9)
    assert runs(conn) == [(7, "queued", None), (8, "stopped", "left")]


def test_it_drafts_what_nobody_has_answered_or_drafted(auto_run):
    conn, ask = auto_run.conn, auto_run.ask
    answered, tried, personal, new = ask("Why us?"), ask(LEARN), ask("Do you have a disability?"), ask(PROUD)
    conn.execute("INSERT INTO answer_edits VALUES (?, 'Mine.', 'v1', '2026-12-28', '2026-12-28')", (answered,))
    conn.execute("INSERT INTO answer_drafts VALUES (?, NULL, 'Old draft.', NULL, '[]', '2026-12-28')", (tried,))
    auto.enqueue(conn, 7)
    claude = Claude()
    assert auto_run.run(claude) == 0
    assert runs(conn) == [(7, "done", None)] and drafted(conn) == [tried, new]
    assert conn.execute("SELECT text FROM answer_drafts WHERE question_id = ?", (tried,)).fetchone()[0] == "Old draft."
    assert conn.execute("SELECT text FROM answer_edits").fetchone()[0] == "Mine."
    sent = " ".join(p for _, p in claude.prompts)
    assert "have a disability" not in sent and PROUD in sent and personal not in drafted(conn)


def test_nothing_to_draft_never_calls_claude(auto_run):
    auto_run.ask("Do you have a disability?")
    auto.enqueue(auto_run.conn, 7)
    claude = Claude()
    auto_run.run(claude)
    assert claude.prompts == [] and runs(auto_run.conn) == [(7, "done", None)]


def test_the_postings_questions_come_from_the_newest_resume(auto_run, tmp_path):
    folder = tmp_path / "2026-12-28-co"
    folder.mkdir()
    (folder / "questions.md").write_text("# Questions\n\n## Questions the job asks\n\n- [ ] The job asks: Why this team?\n- [ ] The job asks: Do you need sponsorship?\n", encoding="utf-8")
    auto_run.conn.execute("INSERT INTO applications (job_id, folder, created_at, updated_at) VALUES (7, ?, '2026-12-28', '2026-12-28')", (str(folder),))
    auto_run.conn.commit()
    auto.enqueue(auto_run.conn, 7)
    auto_run.run()
    assert [tuple(r) for r in auto_run.conn.execute("SELECT text, source FROM application_questions")] == [("Why this team?", "posting")]
    assert len(drafted(auto_run.conn)) == 1


@pytest.mark.parametrize("status", ["skipped", "new", "applied"])
def test_leaving_to_apply_before_or_partway_stops_it(auto_run, status):
    conn = auto_run.conn
    auto_run.ask(PROUD)
    auto.enqueue(conn, 7)

    class Leaves(Claude):
        def __call__(self, step, prompt, schema):
            if step == "draft":
                with conn:
                    conn.execute("UPDATE jobs SET status = ? WHERE id = 7", (status,))
            return super().__call__(step, prompt, schema)

    claude = Leaves()
    assert auto_run.run(claude) == 0
    assert claude.steps() == ["sort", "draft"]  # nothing more is sent
    assert runs(conn) == [(7, "stopped", "left")] and drafted(conn) == []
    conn.execute("UPDATE answer_runs SET state = 'queued'")
    conn.commit()
    auto_run.run(claude)
    assert claude.steps() == ["sort", "draft"] and runs(conn) == [(7, "stopped", "left")]


def test_a_skip_undone_between_two_steps_changes_nothing(auto_run):
    conn = auto_run.conn
    auto_run.ask(PROUD)
    auto.enqueue(conn, 7)
    conn.execute("UPDATE jobs SET status = 'skipped'")
    conn.execute("UPDATE jobs SET status = 'saved'")
    conn.commit()
    auto_run.run()
    assert runs(conn) == [(7, "done", None)] and len(drafted(conn)) == 1


def test_the_usage_limit_partway_keeps_whats_done_and_waits(auto_run):
    conn = auto_run.conn
    first, second = auto_run.ask(PROUD), auto_run.ask(LEARN)
    add_job(conn, 8)
    auto_run.ask(PROUD, job=8)
    auto.enqueue(conn, 7)
    auto.enqueue(conn, 8)
    # The first try passes one draft; the rewrite of the other hits the limit.
    claude = Claude(verdicts=[(f"q{second}",)], raises={"draft": (2, LIMIT)})
    assert auto_run.run(claude) == 0
    assert drafted(conn) == [first]
    assert runs(conn) == [(7, "queued", "limit"), (8, "queued", None)]
    assert pause.active(conn, datetime.now(UTC))
    again = Claude()
    auto_run.run(again)
    assert again.prompts == []  # still paused
    pause.clear(conn)
    auto_run.run(again)
    assert runs(conn) == [(7, "done", None), (8, "done", None)]
    assert LEARN in again.prompts[0][1] and PROUD not in again.prompts[0][1].split("<questions>")[-1]


def test_a_failure_is_the_jobs_own_and_the_next_one_goes_on(auto_run, capsys):
    conn = auto_run.conn
    auto_run.ask(PROUD)
    add_job(conn, 8)
    auto_run.ask(PROUD, job=8)
    auto.enqueue(conn, 7)
    auto.enqueue(conn, 8)
    claude = Claude()
    calls = iter([TailorError("secret words")])

    def flaky(step, prompt, schema):
        if exc := next(calls, None):
            raise exc
        return claude(step, prompt, schema)

    auto_run.run(flaky)
    assert runs(conn) == [(7, "failed", "answer"), (8, "done", None)]
    out = capsys.readouterr().out
    assert "secret" not in out and PROUD not in out


def test_tailoring_goes_first(auto_run):
    conn = auto_run.conn
    auto_run.ask(PROUD)
    auto.enqueue(conn, 7)

    class Saves(Claude):
        def __call__(self, step, prompt, schema):
            if step == "sort":
                add_job(conn, 8, queue=1)
            return super().__call__(step, prompt, schema)

    claude = Saves()
    with open(batch.queue_lock_path(auto_run.path), "w") as worker:
        fcntl.flock(worker, fcntl.LOCK_EX)
        auto_run.run(claude)
        assert claude.steps() == ["sort"] and runs(conn) == [(7, "queued", None)]
        auto_run.run(claude)
        assert claude.steps() == ["sort"]
    auto_run.run()  # nobody works on that queue (a setup error, say): it holds nothing up
    assert runs(conn) == [(7, "done", None)]


def test_a_press_of_tailor_goes_first(auto_run):
    auto_run.ask(PROUD)
    auto.enqueue(auto_run.conn, 7)
    asked: list = []

    class Pressed(Claude):
        def __call__(self, step, prompt, schema):
            assert auto.drafting(auto_run.conn, auto_run.path)
            asked.append(auto.ahead(auto_run.path))
            asked[-1].__enter__()
            return super().__call__(step, prompt, schema)

    claude = Pressed()
    auto_run.run(claude)
    assert claude.steps() == ["sort"] and runs(auto_run.conn) == [(7, "queued", None)]
    assert not auto.drafting(auto_run.conn, auto_run.path)
    asked[0].__exit__(None, None, None)
    auto_run.run()
    assert runs(auto_run.conn) == [(7, "done", None)]


def test_a_run_whose_process_died_is_tried_once_more(auto_run):
    conn = auto_run.conn
    auto_run.ask(PROUD)

    class Killed(BaseException):
        pass

    def die(*a):
        raise Killed

    auto.enqueue(conn, 7)
    for left in ("auto", "again"):
        with pytest.raises(Killed):
            auto_run.run(die)
        assert runs(conn) == [(7, "running", left)]
    conn.execute("INSERT INTO answer_runs (job_id, state, pid, queued_at) VALUES (7, 'running', 1, '2026-12-28')")  # a press of Draft answers: not its own
    conn.commit()
    auto_run.run(die)
    assert runs(conn) == [(7, "failed", "crashed"), (7, "running", None)]


def test_a_questions_file_that_isnt_text_doesnt_block_the_line(auto_run, tmp_path):
    folder = tmp_path / "bad"
    folder.mkdir()
    (folder / "questions.md").write_bytes(b"\xff\xfe\xfa")
    auto_run.conn.execute("INSERT INTO applications (job_id, folder, created_at, updated_at) VALUES (7, ?, '2026-12-28', '2026-12-28')", (str(folder),))
    auto_run.conn.commit()
    auto.enqueue(auto_run.conn, 7)
    auto_run.run()
    assert runs(auto_run.conn) == [(7, "done", None)]


def test_it_waits_for_the_lock_and_gives_up_without_losing_its_place(auto_run):
    conn = auto_run.conn
    auto_run.ask(PROUD)
    auto.enqueue(conn, 7)
    slept: list[float] = []
    with open(lock_path(auto_run.path), "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        auto_run.run(sleep=slept.append)
        assert sum(slept) == pytest.approx(auto.WAIT_S) and runs(conn) == [(7, "queued", None)]
        auto_run.run(sleep=lambda s: fcntl.flock(held, fcntl.LOCK_UN))
    assert runs(conn) == [(7, "done", None)]


def test_turned_off_while_it_waits(auto_run):
    auto_run.ask(PROUD)
    auto.enqueue(auto_run.conn, 7)
    set_setting(auto_run.conn, "tailor_batch", {"on": True, "count": 5, "draft": False})
    claude = Claude()
    auto_run.run(claude)
    assert claude.prompts == [] and runs(auto_run.conn) == [(7, "stopped", "off")]


def test_the_form_is_read_first_and_a_failed_read_stops_nothing(auto_run):
    conn = auto_run.conn
    conn.execute("UPDATE jobs SET ats = 'greenhouse', url = 'https://boards.greenhouse.io/acme/jobs/1', external_id = '1'")
    conn.commit()
    auto_run.ask(PROUD)
    auto.enqueue(conn, 7)
    auto_run.run(fetcher=FakeFetcher(error=RuntimeError("down")))
    assert runs(conn) == [(7, "done", None)]
    conn.execute("DELETE FROM answer_drafts")
    conn.execute("DELETE FROM app_settings WHERE key = 'greenhouse_forms'")
    conn.commit()
    auto.enqueue(conn, 7)
    auto_run.run(fetcher=FakeFetcher(load_fixture("greenhouse_form_anthropic.json")))
    assert len(drafted(conn)) == 4  # the pasted one, and the form's three written ones


# ---------------- tailoring's side ----------------


def test_a_tailored_job_gets_in_line_and_trouble_there_changes_nothing(auto_run, monkeypatch):
    said: list[str] = []
    batch.queue_drafts(auto_run.conn, 7, said.append)
    assert runs(auto_run.conn) == [(7, "queued", None)] and said == []
    monkeypatch.setattr(auto, "enqueue", lambda *a: (_ for _ in ()).throw(RuntimeError("secret")))
    batch.queue_drafts(auto_run.conn, 7, said.append)
    assert len(said) == 1 and "secret" not in said[0]


def test_it_starts_only_with_something_to_do(auto_run, tmp_path, no_real_drafting):
    assert not auto.start(auto_run.path, tmp_path) and no_real_drafting == []
    auto.enqueue(auto_run.conn, 7)
    assert auto.start(auto_run.path, tmp_path) and no_real_drafting[0][2:4] == ["answers", "--waiting"]
    assert (tmp_path / "logs" / auto.LOG_NAME).stat().st_mode & 0o777 == 0o600


def test_settings_read_the_new_switch(auto_run):
    assert batch.load_settings(auto_run.conn).draft
    set_setting(auto_run.conn, "tailor_batch", {"on": False, "count": 3})
    assert batch.load_settings(auto_run.conn) == batch.Settings(on=False, count=3, draft=True)
    set_setting(auto_run.conn, "tailor_batch", {"on": True, "count": 3, "draft": False})
    assert not batch.load_settings(auto_run.conn).draft


def test_the_word_check_marks_what_is_not_drafted(auto_run):
    auto_run.ask("When can you start?")
    auto_run.ask("Do you require visa sponsorship?")
    assert questions.to_draft(auto_run.conn, 7) == []


def test_tailor_waits_its_turn_instead_of_stopping(auto_run, monkeypatch):
    from tailor import cli as tailor_cli
    from tailor.progress import TailorBusy

    got = threading.Event()

    def press():
        with tailor_cli._turn(auto_run.path, "7"):
            got.set()

    with open(lock_path(auto_run.path), "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        with pytest.raises(TailorBusy):
            press()  # another resume, or drafts he asked for: busy, as ever
        monkeypatch.setattr(auto, "drafting", lambda *a: True)
        t = threading.Thread(target=press)
        t.start()
        assert not got.wait(0.3) and auto._tailoring_waits(auto_run.conn, auto_run.path)
        fcntl.flock(held, fcntl.LOCK_UN)
        t.join(5)
    assert got.is_set() and not auto._tailoring_waits(auto_run.conn, auto_run.path)


def test_a_long_form_is_drafted_in_rounds(auto_run, monkeypatch):
    monkeypatch.setattr(questions, "AT_ONCE", 2)
    for n in ("one", "two", "three"):
        auto_run.ask(f"Tell us about project number {n} you are proud of.")
    auto.enqueue(auto_run.conn, 7)
    auto_run.run()
    assert runs(auto_run.conn) == [(7, "done", None)] and not questions.to_draft(auto_run.conn, 7)
