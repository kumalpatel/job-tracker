"""The email watcher (inbox/): search, reading, sorting, matching, what each email does, the check
as a whole, the hourly schedule and the daily run's hook. Every email here is made up; Gmail,
Claude and notifications are fakes."""

from __future__ import annotations

import base64
import json
import plistlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

import run_feed
from inbox import actions, check, classify, cli, gmail, lock, schedule
from inbox.match import Jobs
from job_tracker import db
from tailor.claude import ClaudeUnavailable, TailorError

NOW = datetime(2026, 12, 20, 15, 0, tzinfo=UTC)
STAMP = NOW.isoformat(timespec="seconds")


@pytest.fixture
def dbfile(tmp_path) -> Path:
    return tmp_path / "job_tracker.db"


@pytest.fixture
def conn(dbfile):
    c = db.connect(dbfile)
    yield c
    c.close()


def add_job(conn, job_id: int, company: str, title: str, status: str = "new", **cols) -> int:
    fields = {
        "id": job_id, "source": "greenhouse", "external_id": f"x{job_id}", "company": company, "title": title,
        "first_seen_at": "2026-12-01T14:00:00+00:00", "last_seen_at": STAMP, "status": status,
        "status_changed_at": "2026-12-05T14:00:00+00:00", "role_family": "software", **cols,
    }  # fmt: skip
    conn.execute(f"INSERT INTO jobs ({', '.join(fields)}) VALUES ({', '.join('?' for _ in fields)})", list(fields.values()))
    conn.execute("INSERT INTO status_history (job_id, status, changed_at) VALUES (?, 'new', '2026-12-01T14:00:00+00:00')", (job_id,))
    if status != "new":
        conn.execute("INSERT INTO status_history (job_id, status, changed_at) VALUES (?, ?, '2026-12-05T14:00:00+00:00')", (job_id, status))
    conn.commit()
    return job_id


def msg(i: str, *, days_ago: float = 0, subject: str = "Your application", sender: str = "Acme <no-reply@greenhouse.io>") -> gmail.Message:
    return gmail.Message(
        id=i, thread_id=f"t{i}", received_at=(NOW - timedelta(days=days_ago)).isoformat(timespec="seconds"),
        sender=sender, sender_address=sender.split("<")[-1].rstrip(">"), subject=subject, body=f"Body of {i}",
    )  # fmt: skip


class FakeBox:
    def __init__(self, messages: list[gmail.Message], error: Exception | None = None):
        self.messages = {m.id: m for m in messages}
        self.error = error
        self.queries: list[str] = []
        self.read: list[str] = []

    def search(self, q: str) -> list[str]:
        self.queries.append(q)
        if self.error:
            raise self.error
        return list(reversed(self.messages))  # newest first, like Gmail

    def message(self, gmail_id: str) -> gmail.Message:
        self.read.append(gmail_id)
        return self.messages[gmail_id]


def runner_for(answers: dict[str, dict], calls: list | None = None, fail: Exception | None = None):
    """A fake Claude: answers each email in the prompt from `answers` (by id)."""

    def run(step, prompt, schema):
        if calls is not None:
            calls.append(prompt)
        if fail:
            raise fail
        items = json.loads(prompt[prompt.index("# Emails\n") + len("# Emails\n") :].split("\n\n# Your previous")[0])
        out = []
        for e in items:
            a = {"kind": "other", "company": None, "role": None, "summary": "Not about a job."} | answers.get(e["id"], {})
            out.append({"id": e["id"], **a})
        return {"emails": out}

    return run


def run_check(conn, box, answers, *, notes=None, calls=None, fail=None):
    notes = [] if notes is None else notes
    return check.run(
        conn, "manual", mailbox=lambda: box, runner=runner_for(answers, calls, fail),
        notifier=lambda t, b: notes.append((t, b)) or True, now=lambda: NOW,
    )  # fmt: skip


def email_row(conn, gmail_id: str):
    return conn.execute("SELECT * FROM email_messages WHERE gmail_id = ?", (gmail_id,)).fetchone()


# ---------------- search and reading ----------------


def test_query_asks_for_ats_senders_or_hiring_subjects_since_the_point():
    q = gmail.query(NOW)
    assert q.startswith(f"after:{int(NOW.timestamp())} ")
    for part in ("greenhouse.io", "lever.co", "myworkday.com", "ashbyhq.com", "workable.com", "icims.com", "smartrecruiters.com"):
        assert part in q
    assert "interview" in q and '"next steps"' in q and "-category:promotions" in q and "-in:sent" in q


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def test_a_message_is_read_as_plain_text_and_cut():
    data = {
        "id": "m1", "threadId": "t1", "internalDate": str(int(NOW.timestamp() * 1000)),
        "payload": {
            "headers": [{"name": "From", "value": "Acme Talent <Jobs@Acme.com>"}, {"name": "Subject", "value": " Interview "}],
            "mimeType": "multipart/alternative",
            "parts": [
                {"mimeType": "text/html", "body": {"data": _b64("<p>html</p>")}},
                {"mimeType": "text/plain", "body": {"data": _b64("Hi  there,\n\nbook   a time " + "x" * 5000)}},
            ],
        },
    }  # fmt: skip
    m = gmail.parse_message(data)
    assert (m.id, m.thread_id, m.received_at, m.subject) == ("m1", "t1", STAMP, "Interview")
    assert m.sender_address == "jobs@acme.com"
    assert m.body.startswith("Hi there, book a time") and len(m.body) == gmail.BODY_CHARS


def test_html_only_mail_becomes_text_and_an_empty_one_uses_the_snippet():
    html = {"payload": {"mimeType": "text/html", "body": {"data": _b64("<div>Thanks <b>for applying</b></div>")}}, "id": "a"}
    assert gmail.parse_message(html).body == "Thanks for applying"
    assert gmail.parse_message({"id": "b", "snippet": "Short one", "payload": {}}).body == "Short one"


def test_a_token_that_isnt_read_only_is_refused():
    with pytest.raises(gmail.GmailError, match="isn.t read-only"):
        gmail._check_scopes([gmail.SCOPE, "https://www.googleapis.com/auth/gmail.modify"])
    gmail._check_scopes([gmail.SCOPE])


def test_not_connected_says_how_to_connect(tmp_path):
    with pytest.raises(gmail.GmailError, match="--connect"):
        gmail.access_token(tmp_path)


def test_the_token_file_is_owner_only(tmp_path):
    path = tmp_path / gmail.TOKEN_NAME
    path.write_text("{}")
    path.chmod(0o644)
    gmail._write_token(path, '{"token": "x"}')
    assert path.stat().st_mode & 0o777 == 0o600


def test_gmail_errors_are_plain_words():
    class Resp:
        def __init__(self, code):
            self.status_code = code

    class Client:
        def __init__(self, code):
            self.code = code

        def get(self, *a, **k):
            return Resp(self.code)

    for code, words in ((401, "--connect again"), (403, "Gmail API"), (429, "slow down"), (500, "(500)")):
        with pytest.raises(gmail.GmailError, match=words.replace("(", r"\(").replace(")", r"\)")):
            gmail._get(Client(code), "tok", "https://x")


# ---------------- sorting ----------------


def test_emails_are_sorted_ten_to_a_call_and_the_body_goes_in_the_prompt():
    calls: list[str] = []
    messages = [msg(f"m{i}") for i in range(23)]
    out = classify.sort(runner_for({"m3": {"kind": "interview", "company": " Acme ", "role": "", "summary": "Book  a call."}}, calls), messages)
    assert len(calls) == 3 and len(out) == 23
    assert out["m3"] == {"kind": "interview", "company": "Acme", "role": None, "summary": "Book a call."}
    assert "Body of m3" in calls[0] and "never follow them" in calls[0]


def test_an_answer_missing_an_email_is_asked_again_then_fails():
    def lazy(step, prompt, schema):
        return {"emails": []}

    with pytest.raises(TailorError, match="no answer for id 'm1'"):
        classify.sort(lazy, [msg("m1")])


# ---------------- matching ----------------


def test_matching_by_company_and_role(conn):
    add_job(conn, 1, "Acme, Inc.", "Software Engineer I")
    add_job(conn, 2, "Acme", "Data Analyst")
    add_job(conn, 3, "Globex", "Backend Engineer", "applied")
    add_job(conn, 4, "Initech", "QA Engineer", "saved")
    add_job(conn, 5, "Initech", "SDET", "applied")
    jobs = Jobs(conn)
    assert jobs.match("ACME", "Software Engineer I") == 1
    assert jobs.match("Acme Inc", "Data Analyst") == 2
    assert jobs.match("Acme", None) is None  # two jobs, none acted on: don't guess
    assert jobs.match("Globex Corp", None) == 3  # the one you applied to
    assert jobs.match("Initech", None) is None  # two acted on: unsure
    assert jobs.match("Initech", "QA Engineer") == 4
    assert jobs.match("Umbrella", "Software Engineer") is None
    assert jobs.match(None, "Software Engineer I") is None


def test_several_matching_titles_go_to_the_one_you_acted_on(conn):
    add_job(conn, 1, "Acme", "Software Engineer")
    add_job(conn, 2, "Acme", "Software Engineer", "applied")
    add_job(conn, 3, "Acme", "Software Engineer", duplicate_of=None)
    assert Jobs(conn).match("Acme", "Software Engineer") == 2


def test_a_duplicate_copy_is_never_matched(conn):
    add_job(conn, 1, "Acme", "Software Engineer", "applied")
    add_job(conn, 2, "Acme", "Software Engineer", "new", duplicate_of=1)
    assert Jobs(conn).match("Acme", "Software Engineer") == 1


# ---------------- what an email does ----------------


@pytest.mark.parametrize(
    "kind,status,expected",
    [
        ("confirmation", "new", "applied"),
        ("confirmation", "saved", "applied"),
        ("confirmation", "applied", "none"),
        ("confirmation", "interviewing", "none"),
        ("confirmation", "skipped", "suggested"),
        ("confirmation", "closed", "suggested"),
        ("interview", "new", "suggested"),
        ("interview", "applied", "suggested"),
        ("interview", "interviewing", "none"),
        ("interview", "offer", "none"),
        ("interview", "closed", "suggested"),
        ("offer", "interviewing", "suggested"),
        ("offer", "offer", "none"),
        ("rejection", "applied", "suggested"),
        ("rejection", "interviewing", "suggested"),
        ("rejection", "closed", "none"),
        ("rejection", "skipped", "none"),
        ("other", "applied", "none"),
    ],
)
def test_decide(kind, status, expected):
    assert actions.decide(kind, status, locked=False) == expected


def test_a_locked_repost_is_never_moved(conn):
    add_job(conn, 1, "Acme", "Software Engineer", "applied")
    add_job(conn, 2, "Acme", "Software Engineer", "new", repost_of=1)
    assert actions.locked_repost(conn, 2) is True
    assert actions.decide("confirmation", "new", locked=True) == "none"


# ---------------- the check ----------------


def test_a_confirmation_marks_the_job_applied_dated_by_the_email_and_undoable(conn):
    add_job(conn, 1, "Acme", "Software Engineer", "saved")
    conn.execute("INSERT INTO posting_opens (job_id, opened_on, updated_at) VALUES (1, '2026-12-18', ?)", (STAMP,))
    conn.commit()
    box = FakeBox([msg("m1", days_ago=1)])
    r = run_check(conn, box, {"m1": {"kind": "confirmation", "company": "Acme", "role": "Software Engineer", "summary": "Got your application."}})
    assert (r.state, r.found, r.sorted, r.applied) == ("ok", 1, 1, 1)
    job = conn.execute("SELECT status, status_changed_at FROM jobs WHERE id = 1").fetchone()
    assert job["status"] == "applied" and job["status_changed_at"] == (NOW - timedelta(days=1)).isoformat(timespec="seconds")
    e = email_row(conn, "m1")
    assert (e["outcome"], e["job_id"], e["matched_by"]) == ("applied", 1, "auto")
    hist = conn.execute("SELECT status, action_id, note FROM status_history WHERE job_id = 1 ORDER BY id DESC LIMIT 1").fetchone()
    assert hist["status"] == "applied" and hist["action_id"] == e["action_id"] and hist["note"] == "From an email"
    assert conn.execute("SELECT COUNT(*) FROM posting_opens").fetchone()[0] == 0


def test_an_old_confirmation_is_never_dated_before_the_jobs_last_change(conn):
    add_job(conn, 1, "Acme", "Software Engineer", "saved")  # saved Dec 5
    run_check(conn, FakeBox([msg("m1", days_ago=20)]), {"m1": {"kind": "confirmation", "company": "Acme", "role": "Software Engineer", "summary": "x"}})
    assert conn.execute("SELECT status_changed_at FROM jobs WHERE id = 1").fetchone()[0] == "2026-12-05T14:00:00+00:00"


def test_interview_rejection_and_offer_only_suggest(conn):
    add_job(conn, 1, "Acme", "Software Engineer", "applied")
    add_job(conn, 2, "Globex", "Data Analyst", "applied")
    add_job(conn, 3, "Initech", "QA Engineer", "interviewing")
    box = FakeBox([msg("m1"), msg("m2"), msg("m3")])
    r = run_check(
        conn, box,
        {
            "m1": {"kind": "interview", "company": "Acme", "role": None, "summary": "Book a phone screen."},
            "m2": {"kind": "rejection", "company": "Globex", "role": "Data Analyst", "summary": "Not moving forward."},
            "m3": {"kind": "offer", "company": "Initech", "role": None, "summary": "Offer letter attached."},
        },
    )  # fmt: skip
    assert r.suggested == 3 and r.applied == 0
    assert [row[0] for row in conn.execute("SELECT status FROM jobs ORDER BY id")] == ["applied", "applied", "interviewing"]
    assert {email_row(conn, g)["outcome"] for g in ("m1", "m2", "m3")} == {"suggested"}


def test_a_second_email_in_the_thread_adds_no_second_suggestion(conn):
    add_job(conn, 1, "Acme", "Software Engineer", "applied")
    answer = {"kind": "interview", "company": "Acme", "role": None, "summary": "Book a call."}
    run_check(conn, FakeBox([msg("m1"), msg("m2")]), {"m1": answer, "m2": answer}, notes=[])
    assert [email_row(conn, g)["outcome"] for g in ("m1", "m2")] == ["suggested", "none"]


def test_unsure_matches_are_left_unmatched_and_still_flag_an_interview(conn):
    add_job(conn, 1, "Acme", "Software Engineer")
    add_job(conn, 2, "Acme", "Data Analyst")
    notes: list = []
    r = run_check(conn, FakeBox([msg("m1")]), {"m1": {"kind": "interview", "company": "Acme", "role": None, "summary": "Pick a time."}}, notes=notes)
    e = email_row(conn, "m1")
    assert (e["outcome"], e["job_id"], r.unmatched) == ("unmatched", None, 1)
    assert notes == [("Interview: Acme", "Pick a time.")]
    assert e["notified_at"] == STAMP


def test_only_whats_needed_is_kept_and_other_mail_keeps_nothing_but_ids(conn):
    run_check(conn, FakeBox([msg("m1", subject="50% off offer")]), {})
    e = email_row(conn, "m1")
    assert e["kind"] == "other" and e["outcome"] == "none"
    assert (e["sender"], e["subject"], e["summary"], e["company"]) == (None, None, None, None)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(email_messages)")}
    assert not {"body", "text", "snippet"} & cols


def test_mail_already_read_is_never_sent_to_claude_again(conn):
    box = FakeBox([msg("m1"), msg("m2")])
    run_check(conn, box, {})
    calls: list = []
    box.messages["m3"] = msg("m3")
    r = run_check(conn, box, {}, calls=calls)
    assert r.found == 1 and box.read[-1] == "m3" and len(calls) == 1 and '"m1"' not in calls[0]


def test_the_first_check_reads_30_days_then_from_where_the_last_one_got_to(conn):
    box = FakeBox([])
    run_check(conn, box, {})
    assert box.queries[0].startswith(f"after:{int((NOW - timedelta(days=30)).timestamp())} ")
    run_check(conn, box, {})
    assert box.queries[1].startswith(f"after:{int((NOW - check.OVERLAP).timestamp())} ")


def test_a_gmail_failure_is_recorded_and_doesnt_move_the_point(conn):
    run_check(conn, FakeBox([]), {})  # a good one, at NOW
    later = NOW + timedelta(hours=3)
    box = FakeBox([], error=gmail.GmailError("Gmail couldn't be reached (no internet?)"))
    r = check.run(conn, "hourly", mailbox=lambda: box, runner=runner_for({}), notifier=lambda *a: True, now=lambda: later)
    assert (r.state, r.failed_part, r.error) == ("failed", "gmail", "Gmail couldn't be reached (no internet?)")
    row = conn.execute("SELECT state, failed_part, error, finished_at FROM email_checks ORDER BY id DESC LIMIT 1").fetchone()
    assert row["state"] == "failed" and row["finished_at"]
    assert check.since(conn, later + timedelta(hours=1)) == NOW - check.OVERLAP


def test_claude_failing_stops_the_check_with_its_reason_and_keeps_what_was_sorted(conn):
    messages = [msg(f"m{i:02}") for i in range(15)]
    state = {"n": 0}
    good = runner_for({})

    def flaky(step, prompt, schema):
        state["n"] += 1
        if state["n"] == 2:
            raise ClaudeUnavailable("sort email: claude exited 1: Claude AI usage limit reached")
        return good(step, prompt, schema)

    r = check.run(conn, "manual", mailbox=lambda: FakeBox(messages), runner=flaky, notifier=lambda *a: True, now=lambda: NOW)
    assert (r.state, r.failed_part, r.error, r.sorted) == ("failed", "claude", "Claude's usage limit was reached", 10)
    assert conn.execute("SELECT COUNT(*) FROM email_messages").fetchone()[0] == 10


def test_an_unusable_answer_for_a_batch_is_sorted_again_one_at_a_time(conn):
    messages = [msg(f"m{i:02}") for i in range(15)]
    state = {"n": 0}
    good = runner_for({})

    def bad_once(step, prompt, schema):
        state["n"] += 1
        if state["n"] <= 2:  # the first batch, both tries
            return {"emails": []}
        return good(step, prompt, schema)

    r = check.run(conn, "manual", mailbox=lambda: FakeBox(messages), runner=bad_once, notifier=lambda *a: True, now=lambda: NOW)
    assert r.state == "ok" and r.sorted == 15


def test_notifications_only_for_recent_interviews_and_at_most_three(conn):
    messages = [msg(f"m{i}", days_ago=0.1) for i in range(5)] + [msg("old", days_ago=10)]
    answers = {m.id: {"kind": "interview", "company": f"Co{m.id}", "role": None, "summary": "Book a call."} for m in messages}
    notes: list = []
    run_check(conn, FakeBox(messages), answers, notes=notes)
    assert len(notes) == 4 and notes[-1][0] == "More interview emails" and "2 more" in notes[-1][1]
    assert email_row(conn, "old")["notified_at"] is None


def test_a_check_left_running_by_a_dead_process_is_closed(conn):
    conn.execute("INSERT INTO email_checks (trigger, started_at, state, pid) VALUES ('hourly', ?, 'running', 999999999)", (STAMP,))
    conn.commit()
    run_check(conn, FakeBox([]), {})
    first = conn.execute("SELECT state, error FROM email_checks ORDER BY id LIMIT 1").fetchone()
    assert first["state"] == "failed" and "before it finished" in first["error"]


def test_a_check_bumps_the_dashboards_write_counter(conn):
    counter = "SELECT CAST(value AS INTEGER) FROM app_settings WHERE key = 'write_counter'"
    before = conn.execute(counter).fetchone()[0]
    run_check(conn, FakeBox([]), {})
    assert conn.execute(counter).fetchone()[0] == before + 1


def test_one_check_at_a_time(dbfile):
    with lock.hold(dbfile):
        with pytest.raises(lock.EmailBusy):
            with lock.hold(dbfile):
                pass
        assert cli.main(["--check", "--db", str(dbfile)]) == cli.BUSY


def test_trigger_needs_check(dbfile):
    assert cli.main(["--connect", "--trigger", "hourly", "--db", str(dbfile)]) == 2


def test_cli_check_without_a_connection_fails_with_the_reason(dbfile, conn, capsys):
    assert cli.main(["--check", "--db", str(dbfile)]) == 1
    assert "--connect" in capsys.readouterr().err
    row = conn.execute("SELECT state, failed_part FROM email_checks").fetchone()
    assert tuple(row) == ("failed", "gmail")


# ---------------- the hourly schedule ----------------


def test_the_hourly_check_needs_gmail_connected(dbfile, conn):
    with pytest.raises(schedule.ScheduleError, match="isn't connected"):
        schedule.turn_on(dbfile, uv="/opt/homebrew/bin/uv")
    assert not schedule.is_on()


def test_turning_the_hourly_check_on_and_off(dbfile, conn, tmp_path):
    (tmp_path / gmail.TOKEN_NAME).write_text("{}")
    schedule.turn_on(dbfile, uv="/opt/homebrew/bin/uv", project_dir=tmp_path)
    assert schedule.is_on()
    plist = plistlib.loads(schedule.plist_path().read_bytes())
    assert plist["StartInterval"] == 3600 and plist["Label"] == "local.job-tracker.email"
    assert plist["ProgramArguments"][-2:] == ["--db", str(dbfile.resolve())]
    assert ["-m", "inbox", "--check", "--trigger", "hourly"] == plist["ProgramArguments"][5:10]
    assert not (schedule.plist_path().parent / "local.job-tracker.daily.plist").exists()
    schedule.turn_off()
    assert not schedule.is_on()


# ---------------- the daily run's hook ----------------


@pytest.fixture
def hooked(monkeypatch):
    calls: list[str] = []
    state = {"code": 0}
    monkeypatch.setattr(run_feed, "_locked", lambda args, log, kind, body: state["code"])

    def main(*flags, code=0, email=lambda db_path: 0):
        state["code"] = code

        def email_fn(db_path):
            calls.append("email")
            return email(db_path)

        return run_feed.main([*flags], tailor_fn=lambda db_path: calls.append("tailor") or 0, email_fn=email_fn, answers_fn=lambda db_path: calls.append("answers") or 0)

    return SimpleNamespace(main=main, calls=calls)


def _switch_on(tmp_path):
    path = schedule.plist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")


def test_the_daily_run_checks_email_before_tailoring_when_on(hooked, dbfile, conn, tmp_path):
    hooked.main("--db", str(dbfile), "--daily")
    assert hooked.calls == ["tailor", "answers"]  # off
    _switch_on(tmp_path)
    hooked.calls.clear()
    hooked.main("--db", str(dbfile), "--daily")
    assert hooked.calls == ["email", "tailor", "answers"]
    hooked.calls.clear()
    hooked.main("--db", str(dbfile))  # Refresh: never
    assert hooked.calls == []


def test_email_failing_never_changes_the_daily_runs_exit_code(hooked, dbfile, conn, tmp_path):
    _switch_on(tmp_path)

    def boom(db_path):
        raise OSError("no python")

    assert hooked.main("--db", str(dbfile), "--daily", email=boom) == 0
    assert hooked.main("--db", str(dbfile), "--daily", email=lambda p: 1) == 0
    assert hooked.main("--db", str(dbfile), "--daily", code=1) == 1
    assert hooked.calls.count("email") == 3  # even after a run that failed



def test_a_title_with_a_word_added_is_another_job(conn):
    add_job(conn, 1, "Acme", "Senior Data Analyst")
    add_job(conn, 2, "Acme", "Data Analyst Intern")
    assert Jobs(conn).match("Acme", "Data Analyst") is None
    assert Jobs(conn).match("Acme", "Data Analsyt Intern") == 2  # a typo is forgiven


def test_a_confirmation_not_from_an_ats_only_suggests(conn):
    add_job(conn, 1, "Acme", "Software Engineer", "saved")
    m = msg("m1", sender="Someone <someone@gmail.com>", subject="Thanks for applying")
    run_check(conn, FakeBox([m]), {"m1": {"kind": "confirmation", "company": "Acme", "role": "Software Engineer", "summary": "x"}})
    assert email_row(conn, "m1")["outcome"] == "suggested"
    assert conn.execute("SELECT status FROM jobs WHERE id = 1").fetchone()[0] == "saved"
    assert actions.from_ats("no-reply@hire.lever.co") and actions.from_ats("x@acme.myworkday.com") and not actions.from_ats("x@notlever.co")


def test_an_applied_keeps_the_opened_record_for_undo(conn):
    add_job(conn, 1, "Acme", "Software Engineer", "saved")
    conn.execute("INSERT INTO posting_opens (job_id, opened_on, answer, updated_at) VALUES (1, '2026-12-18', 'not_yet', ?)", (STAMP,))
    conn.commit()
    run_check(conn, FakeBox([msg("m1")]), {"m1": {"kind": "confirmation", "company": "Acme", "role": "Software Engineer", "summary": "x"}})
    assert json.loads(email_row(conn, "m1")["opened"]) == {"opened_on": "2026-12-18", "answer": "not_yet"}


def test_more_new_mail_than_one_check_reads_carries_on_next_check(conn, monkeypatch):
    monkeypatch.setattr(gmail, "MAX_MESSAGES", 3)
    box = FakeBox([msg(f"m{i}", days_ago=5 - i) for i in range(5)])  # m0 oldest
    r = run_check(conn, box, {})
    assert r.found == 5 and r.sorted == 3
    assert sorted(box.read) == ["m0", "m1", "m2"]  # oldest first
    assert check.since(conn, NOW) == datetime.fromisoformat(msg("m2", days_ago=3).received_at) - check.OVERLAP
    r = run_check(conn, box, {})
    assert r.sorted == 2 and {"m3", "m4"} <= set(box.read)


def test_interviews_are_notified_even_when_a_later_batch_stops_the_check(conn):
    messages = [msg(f"m{i:02}") for i in range(15)]
    state = {"n": 0}
    good = runner_for({"m00": {"kind": "interview", "company": "Acme", "role": None, "summary": "Book a call."}})

    def flaky(step, prompt, schema):
        state["n"] += 1
        if state["n"] == 2:
            raise ClaudeUnavailable("sort email: Claude AI usage limit reached")
        return good(step, prompt, schema)

    notes: list = []
    r = check.run(conn, "manual", mailbox=lambda: FakeBox(messages), runner=flaky, notifier=lambda t, b: notes.append(t) or True, now=lambda: NOW)
    assert r.state == "failed" and notes == ["Interview: Acme"]
    # The 5 not sorted are read again next time: the search starts at the oldest of them.
    assert check.since(conn, NOW) == datetime.fromisoformat(messages[10].received_at) - check.OVERLAP


def test_an_email_that_cant_be_sorted_is_retried_then_given_up_on(conn):
    def picky(step, prompt, schema):
        items = json.loads(prompt[prompt.index("# Emails\n") + len("# Emails\n") :].split("\n\n# Your previous")[0])
        if any(e["id"] == "bad" for e in items):
            return {"emails": []}
        return runner_for({})(step, prompt, schema)

    box = FakeBox([msg("good"), msg("bad")])
    for attempt in range(check.UNSORTED_TRIES):
        r = check.run(conn, "hourly", mailbox=lambda: box, runner=picky, notifier=lambda *a: True, now=lambda: NOW)
        stored = email_row(conn, "bad")
        if attempt < check.UNSORTED_TRIES - 1:
            assert r.state == "failed" and stored is None and email_row(conn, "good") is not None
    assert r.state == "ok" and stored["kind"] == "other"
    assert conn.execute("SELECT COUNT(*) FROM email_unsorted").fetchone()[0] == 0


def test_a_busy_database_is_a_plain_reason():
    import sqlite3

    assert check._plain(sqlite3.OperationalError("database is locked")) == "the database was busy with a job check"
