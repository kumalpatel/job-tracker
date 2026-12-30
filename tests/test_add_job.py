"""Adding a job, and what the daily run may and may not do to it afterwards. Fake network, no model."""

import io
import json
import re
import time
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

import run_feed
from job_tracker import add_job, added, care, db, score
from job_tracker.models import NormalizedJob
from job_tracker.posting import CantRead, Posting, _Elsewhere, plain_link
from job_tracker.resume import load as load_resume

from .conftest import FIXTURES, FakeEmbedder

LONG = "Build dashboards in Python and SQL for the operations team. " * 6
LINK = "https://jobs.lever.co/acme/abc-1"


def job(**kw):
    base = dict(source="lever", ats="lever", external_id="abc-1", company="Acme", title="Data Analyst", locations=("Tempe, AZ",),
                url=LINK, apply_url=f"{LINK}/apply", description=LONG)  # fmt: skip
    return NormalizedJob(**{**base, **kw})


def reads(j, how="lever", board="acme", **kw):
    return lambda url, **_: Posting(j, how, board, **kw)


def fails(why):
    def read(url, **_):
        raise CantRead(why)

    return read


def never(url, **_):
    raise AssertionError("nothing should be opened")


@pytest.fixture
def path(tmp_path):
    (tmp_path / "resume.md").write_text((FIXTURES / "resume.md").read_text())
    return tmp_path / "jobs.db"


@pytest.fixture
def conn(path):
    c = db.connect(path)
    yield c
    c.close()


def look_and_add(conn, j=None, link=LINK, fields=None, **kw):
    seen = add_job.look(conn, link, read=reads(j or job(), **kw))
    assert seen["state"] == "found", seen
    return add_job.add(conn, seen["draft"], {**seen["fields"], **(fields or {})})


def row(conn, job_id):
    return conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()


def company(conn, ats="lever", slug="acme", name="Acme"):
    found = db.find_company(conn, ats, slug)
    return found["id"] if found else db.add_harvested_company(conn, name=name, ats=ats, slug=slug).id


def run(conn, jobs, ats="lever", slug="acme", note=None):
    """One daily run that read this company's board."""
    cid, run_id = company(conn, ats, slug), db.start_run(conn)
    db.record_board_result(conn, run_id, company_id=cid, source=ats, started_at=db.utc_now(), duration_ms=1, jobs=jobs, note=note)
    db.process_run(conn, run_id)
    return run_id


def set_status(conn, job_id, status, when=None):
    when = when or db.utc_now()
    with conn:
        conn.execute("UPDATE jobs SET status = ?, status_changed_at = ? WHERE id = ?", (status, when, job_id))
        conn.execute("INSERT INTO status_history (job_id, status, changed_at) VALUES (?, ?, ?)", (job_id, status, when))


# ---------------- Look ----------------


def test_look_saves_nothing(conn):
    before = list(conn.iterdump())
    seen = add_job.look(conn, LINK, read=reads(job(title="Senior Data Analyst", description=LONG + "Requires 5+ years of experience.")))
    assert seen["fields"]["title"] == "Senior Data Analyst" and seen["fields"]["location"] == "Tempe, AZ"
    assert "senior" in seen["hidden"] and any("5+ years" in f for f in seen["flags"])
    assert list(conn.iterdump()) == before


@pytest.mark.parametrize("why", ["refused", "no_data", "gone", "no_answer"])
def test_look_says_why_not(conn, why):
    assert add_job.look(conn, LINK, read=fails(why)) == {"state": "cant", "why": why}


def test_the_command_line(path, conn, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"do": "look", "text": "short"})))
    assert add_job.main(["--stdin", "--db", str(path)]) == 0
    assert json.loads(capsys.readouterr().out) == {"state": "cant", "why": "too_short"}
    assert add_job.main(["--link", "https://www.linkedin.com/jobs/view/1", "--db", str(path)]) == 0
    assert "doesn't open LinkedIn" in capsys.readouterr().out


def test_a_visible_job_opens_without_reading(conn):
    run(conn, [job()])
    score.score_all(conn, load_resume(FIXTURES / "resume.md"), FakeEmbedder())
    for link in (LINK, f"{LINK}/apply", f"{LINK}?utm_source=x", LINK.upper().replace("HTTPS", "https")):
        assert add_job.look(conn, link, read=never)["state"] == "have", link


@pytest.mark.parametrize("status", ["saved", "applied", "interviewing", "skipped", "closed"])
def test_a_job_you_acted_on_opens(conn, status):
    run(conn, [job()])
    set_status(conn, 1, status)
    assert add_job.look(conn, LINK, read=never) == {"state": "have", "id": 1}


def test_known_by_indeeds_number_and_greenhouses(conn):
    r = db.start_run(conn)
    indeed = NormalizedJob(source="indeed", ats=None, external_id="0123456789abcdef", company="Beta", title="Data Analyst", description=LONG)
    db.upsert_jobs(conn, [indeed, job(source="greenhouse", ats="greenhouse", external_id="77", url="https://beta.com/jobs?gh_jid=77")], run_id=r, company_id=None)
    set_status(conn, 1, "saved")
    set_status(conn, 2, "saved")
    assert add_job.look(conn, "https://www.indeed.com/viewjob?jk=0123456789abcdef", read=never)["id"] == 1
    assert add_job.look(conn, "https://other.beta.com/?gh_jid=77", read=never)["id"] == 2


def test_a_shared_apply_link_names_no_job(conn):
    r = db.start_run(conn)
    db.upsert_jobs(conn, [job(external_id=str(i), title=t, url="https://acme.com/careers", apply_url=None) for i, t in enumerate(["QA Engineer", "Web Developer"])], run_id=r, company_id=None)
    set_status(conn, 1, "saved")
    set_status(conn, 2, "saved")
    assert add_job.find_by_link(conn, "https://acme.com/careers") is None


def similar(answer):
    return answer["state"], answer.get("similar")


def test_the_same_job_from_another_site_is_pointed_out(conn):
    run(conn, [job()])
    set_status(conn, 1, "applied")
    page = job(source="added", ats=None, external_id="https://acme.com/j/9", url="https://acme.com/j/9", apply_url=None, company="Acme, Inc.")
    assert add_job.look(conn, "https://acme.com/j/9", read=reads(page, "page", None))["similar"] == 1


def test_a_new_posting_of_a_skipped_job_can_be_added_and_of_an_applied_one_is_pointed_out(conn):
    run(conn, [job()])
    set_status(conn, 1, "skipped")
    again, link = job(external_id="abc-2", url="https://jobs.lever.co/acme/abc-2", apply_url=None), "https://jobs.lever.co/acme/abc-2"
    seen = add_job.look(conn, link, read=reads(again))
    assert (seen["state"], seen["repost"]) == ("found", True)
    new = add_job.add(conn, seen["draft"], seen["fields"])["id"]
    assert new != 1 and row(conn, new)["repost_of"] == 1
    run(conn, [job(), again])
    assert row(conn, new)["repost_of"] == 1 and row(conn, new)["duplicate_of"] is None
    set_status(conn, 1, "applied")
    third = job(external_id="abc-3", url="https://jobs.lever.co/acme/abc-3", apply_url=None)
    assert similar(add_job.look(conn, third.url, read=reads(third))) == ("found", 1)


def test_a_look_alike_is_your_choice(conn):
    first = look_and_add(conn)["id"]
    twin = job(external_id="abc-2", url="https://jobs.lever.co/acme/abc-2", apply_url=None)
    seen = add_job.look(conn, twin.url, read=reads(twin))
    assert similar(seen) == ("found", first)
    assert add_job.add(conn, seen["draft"], seen["fields"]) == {"state": "similar", "id": first}
    assert add_job.add(conn, seen["draft"], seen["fields"], first + 5) == {"state": "similar", "id": first}  # not the one you saw
    second = add_job.add(conn, seen["draft"], seen["fields"], first)
    assert second["state"] == "added" and second["id"] != first
    assert add_job.add(conn, seen["draft"], seen["fields"], first) == {"state": "have", "id": second["id"]}  # its own number: never twice
    run(conn, [job(), twin])
    assert [row(conn, i)["duplicate_of"] for i in (first, second["id"])] == [None, None]


def test_an_unknown_place_only_asks(conn):
    """The same title in another city: you're asked if it's one you can see, and a hidden one is never used."""
    text = f"Acme\nData Analyst\n{LONG}"
    run(conn, [job(locations=("New York, NY",))])
    hidden = add_job.look(conn, "", text)
    assert hidden["fields"]["location"] == "" and similar(hidden) == ("found", None)
    fields = {**hidden["fields"], "company": "Acme"}  # what the text didn't say
    set_status(conn, 1, "saved")
    assert add_job.add(conn, hidden["draft"], fields) == {"state": "similar", "id": 1}
    set_status(conn, 1, "new")
    got = add_job.add(conn, hidden["draft"], fields)
    assert got["state"] == "added" and got["id"] != 1


def test_links_that_differ_only_in_the_jobs_number(conn):
    for a, b in (("https://acme.com/careers#/job/1", "https://acme.com/careers#/job/2"), ("https://acme.com/job?ref=100", "https://acme.com/job?ref=200")):
        one = job(source="added", ats=None, external_id=plain_link(a), url=plain_link(a), apply_url=None, title=f"Analyst {len(a)}")
        look_and_add(conn, one, link=a, how="page", board=None)
        other = replace(one, external_id=plain_link(b), url=plain_link(b), title="Welder")
        assert similar(add_job.look(conn, b, read=reads(other, "page", None))) == ("found", None)


def test_a_general_link_with_pasted_text(conn):
    """A company's careers page given as the link of several pasted jobs: each can still be added."""
    link, ids = "https://acme.com/careers", []
    for title in ("Data Analyst", "Payroll Clerk", "Network Engineer", "Help Desk Technician"):
        seen = add_job.look(conn, link, f"Acme\n{title}\nTempe, AZ\n{LONG}", read=never)
        assert seen["state"] == "found", seen
        got = add_job.add(conn, seen["draft"], {**seen["fields"], "title": title, "company": "Acme"}, seen["similar"])
        assert got["state"] == "added", got
        ids.append(got["id"])
    assert len(set(ids)) == 4


def test_later_postings_show_long_after_you_applied(conn):
    """An added job you applied to is no longer asked about, so it can't count as open for ever."""
    page = job(source="added", ats=None, external_id="https://acme.com/j/9", url="https://acme.com/j/9", apply_url=None)
    mine = look_and_add(conn, page, link=page.url, how="page", board=None)["id"]
    set_status(conn, mine, "applied")
    long_ago = (datetime.now(UTC) - timedelta(days=400)).isoformat()
    with conn:
        conn.execute("UPDATE jobs SET first_seen_at = ?, last_seen_at = ?, status_changed_at = ?", (long_ago,) * 3)
        conn.execute("UPDATE status_history SET changed_at = ?", (long_ago,))
        conn.execute("UPDATE added_jobs SET added_at = ?", (long_ago,))
    run(conn, [job()])
    new = conn.execute("SELECT * FROM jobs WHERE source = 'lever'").fetchone()
    assert (new["duplicate_of"], new["repost_of"]) == (None, None)


def test_a_copy_found_soon_after_you_applied_stays_hidden(conn):
    page = job(source="added", ats=None, external_id="https://acme.com/j/9", url="https://acme.com/j/9", apply_url=None)
    mine = look_and_add(conn, page, link=page.url, how="page", board=None)["id"]
    set_status(conn, mine, "applied")
    run(conn, [job()])
    assert conn.execute("SELECT duplicate_of FROM jobs WHERE source = 'lever'").fetchone()[0] == mine


@pytest.mark.parametrize("known", [True, False])
def test_adding_while_a_run_stores_the_same_board(path, known):
    """The run waits for the save, then reads: your correction stays, and the board's jobs are all stored."""
    import threading

    conn = db.connect(path)
    if known:
        run(conn, [job()])
    cid, run_id = company(conn), db.start_run(conn)
    seen = add_job.look(conn, LINK, read=reads(job()))
    assert seen["state"] == ("have" if known and row(conn, 1)["excluded_reason"] is None and add_job._row(conn, 1)["visible"] else "found")
    inside, go, failed = threading.Event(), threading.Event(), []

    def store():
        other = db.connect(path)
        try:
            inside.wait(5)
            go.set()
            db.upsert_jobs(other, [job(), job(external_id="other", title="Payroll Clerk")], run_id=run_id, company_id=cid)
        except Exception as exc:  # noqa: BLE001
            failed.append(exc)
        finally:
            other.close()

    t = threading.Thread(target=store)
    t.start()
    real = add_job.find_existing

    def slow(*a):
        got = real(*a)
        inside.set()
        go.wait(5)
        time.sleep(0.4)  # the run is waiting for the lock by now
        return got

    with pytest.MonkeyPatch.context() as m:
        m.setattr(add_job, "find_existing", slow)
        got = add_job.add(conn, seen["draft"], {**seen["fields"], "title": "Data Analyst, Night Team"})
    t.join(10)
    assert not failed and got["state"] == "added"
    assert row(conn, got["id"])["title"] == "Data Analyst, Night Team"
    assert conn.execute("SELECT count(*) FROM jobs WHERE source = 'lever'").fetchone()[0] == 2
    conn.close()


def test_a_copy_the_run_saw_keeps_yours_open(conn):
    page = job(source="added", ats=None, external_id="https://acme.com/j/9", url="https://acme.com/j/9", apply_url=None)
    mine = look_and_add(conn, page, link=page.url, how="page", board=None)["id"]
    asked = lambda r: pytest.fail("a run saw it: nothing to ask")  # noqa: E731
    run_id = run(conn, [job()])
    assert added.check_closings(conn, run_id, ask=asked) == 0
    with conn:
        conn.execute("UPDATE jobs SET listing_closed_at = '2026-12-01T00:00:00+00:00', closed_reason = 'missed_runs' WHERE id = ?", (mine,))
    added.check_closings(conn, run_id, ask=asked)
    assert row(conn, mine)["listing_closed_at"] is None  # a closed job of yours never hides an open one


def test_reopened_job_needs_three_new_days(conn):
    mine = look_and_add(conn)["id"]
    for day in (1, 2, 3):
        added.check_closings(conn, None, ask=lambda r: fails("gone")(""), today=date(2027, 1, day))
    assert row(conn, mine)["listing_closed_at"]
    run(conn, [job()])
    assert row(conn, mine)["listing_closed_at"] is None
    for day, why in ((5, "refused"), (6, "gone"), (7, "gone")):
        added.check_closings(conn, None, ask=lambda r, w=why: fails(w)(""), today=date(2027, 1, day))
    assert row(conn, mine)["listing_closed_at"] is None


def test_a_page_that_moved_or_never_ends_is_unknown_and_never_logged(conn, caplog, monkeypatch):
    look_and_add(conn)
    secret = "https://www.linkedin.com/jobs/view/SECRET?token=abc"

    def moved(r):
        raise _Elsewhere(secret)

    def odd(r):
        raise RuntimeError(secret)

    monkeypatch.setattr(added, "ONE_S", 0.2)
    for day, ask in enumerate((moved, odd, lambda r: time.sleep(5)), 1):
        began = time.monotonic()
        assert added.check_closings(conn, None, ask=ask, today=date(2027, 1, day)) == 0
        assert time.monotonic() - began < 2
        assert conn.execute("SELECT answer FROM added_jobs").fetchone()[0] == "unknown"
    assert "SECRET" not in caplog.text


def test_a_look_ends_in_time(path, monkeypatch):
    db.connect(path).close()
    monkeypatch.setattr(add_job, "LOOK_S", 0.2)
    monkeypatch.setattr(add_job, "look", lambda *a: time.sleep(5))
    assert add_job.handle({"do": "look", "link": LINK}, path) == {"state": "cant", "why": "no_answer"}


# ---------------- Add ----------------


def test_add_saves_it_as_new_and_yours(conn):
    got = look_and_add(conn, job(title="Senior Data Analyst"))
    r = row(conn, got["id"])
    assert (got["state"], r["status"], r["source"], r["external_id"], r["company_id"]) == ("added", "new", "lever", "abc-1", None)
    assert "senior" in r["excluded_reason"] and r["role_family"] == "data"
    a = conn.execute("SELECT * FROM added_jobs").fetchone()
    assert (a["job_id"], a["how"], a["board"], a["edited"], a["link"]) == (got["id"], "lever", "acme", "[]", LINK)
    assert conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0] == 0  # its company isn't added to the daily list
    assert look_twice(conn) == got["id"]


def look_twice(conn):
    return add_job.look(conn, LINK, read=never)["id"]


def test_adding_twice_at_once_makes_one(conn):
    seen = add_job.look(conn, LINK, read=reads(job()))
    first = add_job.add(conn, seen["draft"], seen["fields"])
    assert add_job.add(conn, seen["draft"], seen["fields"]) == {"state": "have", "id": first["id"]}


@pytest.mark.parametrize("fields, field", [
    ({"title": " "}, "title"), ({"company": ""}, "company"), ({"pay": "a lot"}, "pay"), ({"description": "Short."}, "description"),
])  # fmt: skip
def test_what_cant_be_saved(conn, fields, field):
    seen = add_job.look(conn, LINK, read=reads(job()))
    got = add_job.add(conn, seen["draft"], {**seen["fields"], **fields})
    assert (got["state"], got["field"]) == ("invalid", field)
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0


@pytest.mark.parametrize("draft", [None, {}, {"job": 3}, {"job": {}, "link": LINK}, {"job": {"locations": 5}, "how": "page"}])
def test_an_odd_draft(conn, draft):
    assert add_job.add(conn, draft, {})["state"] == "invalid"


def test_a_job_the_filters_hid_is_used_not_copied(conn):
    run(conn, [job(title="Senior Data Analyst")])
    got = look_and_add(conn, job(title="Senior Data Analyst"))
    assert got["id"] == 1 and conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1


def test_a_hidden_indeed_job_uses_what_is_stored(conn):
    r = db.start_run(conn)
    db.upsert_jobs(conn, [NormalizedJob(source="indeed", ats=None, external_id="0123456789abcdef", company="Beta", title="Senior Data Analyst", description=LONG)], run_id=r, company_id=None)
    db.process_run(conn, r)
    link = "https://www.indeed.com/viewjob?jk=0123456789abcdef"
    seen = add_job.look(conn, link)  # the real reader: it refuses Indeed without asking
    assert seen["state"] == "found" and seen["fields"]["company"] == "Beta"
    got = add_job.add(conn, seen["draft"], seen["fields"])
    assert got["id"] == 1 and conn.execute("SELECT checkable FROM added_jobs").fetchone()[0] == 0
    later = (datetime.now(UTC) + timedelta(days=60)).isoformat(timespec="seconds")
    db.process_run(conn, db.start_run(conn), now=later)
    assert row(conn, 1)["listing_closed_at"] is None  # Indeed's 30-day rule doesn't touch one you added


def test_pasted_text(conn):
    text = f"Acme Robotics\nData Analyst\nTempe, AZ\nFull-time\n{LONG}\nAcme Robotics builds robots."
    seen = add_job.look(conn, "https://www.linkedin.com/jobs/view/9", text, read=never)
    got = add_job.add(conn, seen["draft"], seen["fields"])
    r = row(conn, got["id"])
    assert (r["source"], r["url"], r["company"]) == ("added", "https://www.linkedin.com/jobs/view/9", "Acme Robotics")
    assert add_job.look(conn, "", text)["similar"] == got["id"]  # the same text again, without its link
    other = add_job.look(conn, None, text.replace("Data Analyst", "QA Engineer"))
    assert add_job.add(conn, other["draft"], other["fields"])["state"] == "added"


# ---------------- The daily run ----------------


def test_corrections_survive_the_run_and_the_rest_is_refreshed(conn):
    fields = {"title": "Data Analyst, Growth", "location": "Remote", "pay": "$90k–$100k"}
    got = look_and_add(conn, fields=fields)
    set_status(conn, got["id"], "saved")
    run(conn, [job(description=LONG + "Now hybrid.", employment_type="full_time")])
    r = row(conn, got["id"])
    assert (r["title"], json.loads(r["locations"]), r["remote"], r["salary_min"], r["status"]) == ("Data Analyst, Growth", ["Remote"], 1, 90000, "saved")
    assert r["description"].endswith("Now hybrid.") and r["employment_type"] == "full_time" and r["company_id"]
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1


@pytest.mark.parametrize("status", ["new", "saved", "skipped"])
def test_a_copy_found_later_hides_behind_yours(conn, status):
    page = job(source="added", ats=None, external_id="https://acme.com/j/9", url="https://acme.com/j/9", apply_url=None, title="Senior Data Analyst")
    mine = look_and_add(conn, page, link="https://acme.com/j/9", how="page", board=None)["id"]
    if status != "new":
        set_status(conn, mine, status)
    run(conn, [job(title="Senior Data Analyst")])
    copy = conn.execute("SELECT * FROM jobs WHERE id != ?", (mine,)).fetchone()
    assert copy["duplicate_of"] == mine and row(conn, mine)["duplicate_of"] is None


def test_a_copy_is_known_by_the_link_even_with_another_company_name(conn):
    link = "https://careers.beta.com/?gh_jid=77"
    page = job(source="added", ats=None, external_id=link, url=link, apply_url=link, company="Beta Holdings International", title="Analyst of Data")
    mine = look_and_add(conn, page, link=link, how="page", board=None)["id"]
    run(conn, [job(source="greenhouse", ats="greenhouse", external_id="77", company="Beta")], ats="greenhouse", slug="beta")
    assert conn.execute("SELECT duplicate_of FROM jobs WHERE id != ?", (mine,)).fetchone()[0] == mine


def test_never_missed_by_a_board_it_isnt_on(conn):
    run(conn, [job(title="Senior Data Analyst"), job(external_id="other", title="QA Engineer")])
    mine = look_and_add(conn, job(title="Senior Data Analyst"))["id"]
    for _ in range(5):
        run(conn, [])
    assert row(conn, mine)["listing_closed_at"] is None
    assert conn.execute("SELECT closed_reason FROM jobs WHERE external_id = 'other'").fetchone()[0] == "missed_runs"


@pytest.mark.parametrize("status", ["new", "saved"])
def test_adding_while_a_run_is_sorting(conn, monkeypatch, status):
    """Before this, a job saved after sorting had read the jobs stopped the run with a KeyError."""
    run(conn, [job(external_id="x", title="QA Engineer"), job(title="Senior Data Analyst")])
    real, done = db._Sorting.work_out, []

    def work_out(self, yours):
        real(self, yours)
        if not done:
            done.append(look_and_add(conn, job(external_id="new", title="Web Developer", url="https://jobs.lever.co/acme/new"), link="https://jobs.lever.co/acme/new")["id"])
            done.append(look_and_add(conn, job(title="Senior Data Analyst"), fields={"title": "Staff Analyst"})["id"])  # one it had read
            for i in done:
                set_status(conn, i, status)

    monkeypatch.setattr(db._Sorting, "work_out", work_out)
    r = db.start_run(conn)
    db.process_run(conn, r)
    assert [row(conn, i)["status"] for i in done] == [status, status]
    assert row(conn, done[1])["title"] == "Staff Analyst" and row(conn, done[1])["listing_closed_at"] is None
    monkeypatch.undo()
    run(conn, [job(title="Senior Data Analyst")])
    assert row(conn, done[1])["title"] == "Staff Analyst"


def test_adding_before_the_filters_read_the_jobs(conn, monkeypatch):
    run(conn, [job()])
    real = db._filter_inputs

    def inputs(c):
        if c.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1:
            look_and_add(conn, job(external_id="new", title="Web Developer", url="https://jobs.lever.co/acme/new"), link="https://jobs.lever.co/acme/new")
        return real(c)

    monkeypatch.setattr(db, "_filter_inputs", inputs)
    db.process_run(conn, db.start_run(conn))


# ---------------- Scores ----------------


def test_scored_like_the_run_would_and_moves_nobody(conn):
    cv, model = load_resume(FIXTURES / "resume.md"), FakeEmbedder()
    run(conn, [job(external_id=str(i), title=t, description=LONG + t * 5) for i, t in enumerate(["Data Analyst", "Data Engineer", "Reporting Analyst", "BI Developer"])])
    score.score_all(conn, cv, model)
    before = dict(conn.execute("SELECT job_id, score FROM job_scores").fetchall())
    mine = [
        look_and_add(conn, job(external_id=f"m{i}", title=t, url=f"https://jobs.lever.co/acme/m{i}"), link=f"https://jobs.lever.co/acme/m{i}")["id"]
        for i, t in enumerate(["Senior Data Scientist", "Registered Nurse"])
    ]
    one = {i: score.score_added(conn, i, cv, model).score for i in mine}
    assert row(conn, mine[1])["role_family"] is None  # no role type fits; still scored
    score.score_all(conn, cv, model)
    after = dict(conn.execute("SELECT job_id, score FROM job_scores").fetchall())
    assert {i: after[i] for i in mine} == one
    assert {i: after[i] for i in before} == before


def test_added_while_scoring_keeps_its_score(conn, monkeypatch):
    cv, model = load_resume(FIXTURES / "resume.md"), FakeEmbedder()
    run(conn, [job()])
    real, mine = score.job_skills, []

    def skills(c, jobs, resume):
        if not mine:
            mine.append(0)
            mine[0] = look_and_add(conn, job(external_id="n", title="Senior Data Analyst", url="https://jobs.lever.co/acme/n", locations=("Mesa, AZ",)), link="https://jobs.lever.co/acme/n")["id"]
            with conn:
                conn.execute("INSERT INTO job_scores (job_id, score, scored_at) VALUES (?, 71, ?)", (mine[0], db.utc_now()))
        return real(c, jobs, resume)

    monkeypatch.setattr(score, "job_skills", skills)
    monkeypatch.setattr(score, "_fill_pool", score._fill_pool)
    score.score_all(conn, cv, model)
    assert conn.execute("SELECT score FROM job_scores WHERE job_id = ?", (mine[0],)).fetchone()[0] == 71


# ---------------- Closing ----------------


def closing(conn, answers, status="saved", ends=None, start=date(2027, 1, 5), **kw):
    """One answer a day; returns the days the listing was closed after."""
    mine = look_and_add(conn, ends_at=ends, **kw)["id"]
    set_status(conn, mine, status)
    closed = []
    for n, answer in enumerate(answers):
        day = start + timedelta(days=n)

        def ask(r, answer=answer):
            if isinstance(answer, str):
                raise CantRead(answer)
            if isinstance(answer, Exception):
                raise answer
            return answer

        with conn:
            conn.execute("UPDATE added_jobs SET checked_at = NULL")
        added.check_closings(conn, None, ask=ask, today=day)
        if row(conn, mine)["listing_closed_at"]:
            closed.append(n)
    return mine, closed


OPEN = Posting(job(), "lever", "acme")


def test_closed_after_not_found_on_three_days(conn):
    mine, closed = closing(conn, ["gone", "gone", "gone"])
    assert closed == [2] and row(conn, mine)["status"] == "saved" and row(conn, mine)["closed_reason"] == "missed_runs"
    run(conn, [job()])
    assert row(conn, mine)["listing_closed_at"] is None  # seen again: open again


@pytest.mark.parametrize("answers", [
    ["refused"] * 6, ["no_answer"] * 6, ["no_data"] * 6, [RuntimeError("odd")] * 6, ["gone", "gone", OPEN, "gone", "gone"], ["gone", "refused", "gone", "no_answer"],
])  # fmt: skip
def test_nothing_else_closes_it(conn, answers):
    assert closing(conn, answers)[1] == []


def test_the_same_day_counts_once(conn):
    mine = look_and_add(conn)["id"]
    for _ in range(4):
        with conn:
            conn.execute("UPDATE added_jobs SET checked_at = NULL")
        added.check_closings(conn, None, ask=lambda r: fails("gone")(""), today=date(2027, 1, 5))
    assert row(conn, mine)["listing_closed_at"] is None
    asked = []
    added.check_closings(conn, None, ask=lambda r: asked.append(1))  # and it's asked once a day
    assert not asked


def test_an_end_date_that_passes(conn):
    ended = replace(OPEN, ends_at="2027-01-06T00:00:00+00:00")
    assert closing(conn, [ended] * 4, ends="2027-01-06T00:00:00+00:00")[1] == [2, 3]


def test_an_end_date_that_had_passed_already_says_nothing(conn):
    old = replace(OPEN, ends_at="2026-01-01T00:00:00+00:00")
    assert closing(conn, [old] * 3, ends="2026-01-01T00:00:00+00:00")[1] == []


def test_who_is_asked(conn):
    mine = look_and_add(conn)["id"]
    asked = []
    ask = lambda r: asked.append(r["job_id"]) or OPEN  # noqa: E731
    added.check_closings(conn, run(conn, [job()]), ask=ask)
    assert not asked and conn.execute("SELECT answer FROM added_jobs").fetchone()[0] == "open"  # the run saw it
    for status, expected in (("skipped", 0), ("applied", 0), ("saved", 1)):
        with conn:
            conn.execute("UPDATE added_jobs SET checked_at = NULL")
        set_status(conn, mine, status)
        added.check_closings(conn, None, ask=ask)
        assert len(asked) == expected, status


def workday_job(conn, board="intel.wd1/External", number="JR1"):
    j = job(source="workday", ats="workday", external_id=f"{board.partition('.')[0].lower()}/{number}", company=board.partition(".")[0].title(),
            url=f"https://{board.partition('/')[0]}.myworkdayjobs.com/External/job/Phoenix/Data-Analyst_{number}", apply_url=None)  # fmt: skip
    return look_and_add(conn, j, link=j.url, how="workday", board=board)["id"]


class Noon(datetime):
    """Today at noon, so half an hour ago is today too."""

    @classmethod
    def now(cls, tz=None):
        return datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0).astimezone(tz)


def blocked_today(conn, *slugs, minutes_ago):
    r = db.start_run(conn)
    at = (Noon.now(UTC) - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds")
    for slug in slugs:
        db.record_board_result(conn, r, company_id=company(conn, "workday", slug, slug), source="workday", started_at=at, duration_ms=0,
                               jobs=None, error="the site showed a security check (HTTP 429)", blocked=True)  # fmt: skip


def test_a_workday_job_waits_while_its_company_is_paused(conn):
    """Not asked, so nothing is counted or closed, however long it lasts. Asked again the day the company is back."""
    mine, other = workday_job(conn, board="Intel.wd5/Other_Site"), workday_job(conn, board="usaa.wd1/USAA", number="R2")
    cid = company(conn, "workday", "intel.wd1/External", "Intel")
    asked = []

    def ask(r):
        asked.append(r["job_id"])
        raise CantRead("gone")

    state = lambda: tuple(conn.execute("SELECT checked_at, answer, gone_days, gone_on FROM added_jobs WHERE job_id = ?", (mine,)).fetchone())  # noqa: E731

    def on(day):
        with conn:
            conn.execute("UPDATE added_jobs SET checked_at = '2026-12-01T00:00:00+00:00'")
        asked.clear()
        added.check_closings(conn, None, ask=ask, today=date(2027, 1, day))
        return sorted(asked)

    assert on(1) == on(2) == [mine, other]  # gone twice: one more would close it
    with conn:
        conn.execute("UPDATE companies SET paused_at = '2027-01-02T14:00:00+00:00', blocked_runs = 3 WHERE id = ?", (cid,))
    before = state()[2:]
    assert on(3) == [other]
    assert all(on(day) == [] for day in range(4, 9))  # the other one was closed on day 3
    assert state()[2:] == before == (2, "2027-01-02") and row(conn, mine)["listing_closed_at"] is None
    assert row(conn, other)["listing_closed_at"]
    with conn:  # its site answered a run (or Turn back on)
        conn.execute("UPDATE companies SET paused_at = NULL, blocked_runs = 0 WHERE id = ?", (cid,))
    assert on(9) == [mine] and row(conn, mine)["listing_closed_at"]


@pytest.mark.parametrize("blocks, minutes_ago, asked_for", [
    ((), 0, [1, 2]),
    (("a.wd1/x",), 2, [2]),  # wd1 rests
    (("a.wd1/x",), 30, [1, 2]),  # it has rested
    (("a.wd1/x", "b.wd1/x"), 30, [2]),  # a second block: over for wd1
    (("a.wd1/x", "b.wd5/x", "c.wd12/x"), 30, []),  # three companies: over for Workday
])  # fmt: skip
def test_a_workday_job_waits_while_workday_rests(conn, monkeypatch, blocks, minutes_ago, asked_for):
    monkeypatch.setattr(added, "datetime", Noon)
    assert [workday_job(conn), workday_job(conn, board="cisco.wd5/Jobs", number="R3")] == [1, 2]
    lever = look_and_add(conn)["id"]
    blocked_today(conn, *blocks, minutes_ago=minutes_ago)
    before = conn.execute("SELECT * FROM added_jobs ORDER BY job_id").fetchall()
    asked = []
    added.check_closings(conn, None, ask=lambda r: asked.append(r["job_id"]) or OPEN)
    assert sorted(asked) == [*asked_for, lever]  # the other job systems carry on
    for r in before:
        if r["job_id"] not in asked:
            assert tuple(conn.execute("SELECT * FROM added_jobs WHERE job_id = ?", (r["job_id"],)).fetchone()) == tuple(r)


@pytest.mark.parametrize("earlier, listed", [((), False), (("a.wd1/x",), True)])
def test_a_block_on_an_added_job_holds_in_later_runs_that_day(conn, monkeypatch, earlier, listed):
    """No company on the list on that server, or a second block that ends its group: a Refresh later that day
    doesn't ask the other added jobs there. The next day they're asked."""
    clock = {"now": Noon.now(UTC)}

    class Then(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock["now"].astimezone(tz)

    monkeypatch.setattr(added, "datetime", Then)
    monkeypatch.setattr(db, "utc_now", lambda: clock["now"].isoformat(timespec="seconds"))
    first, second = workday_job(conn), workday_job(conn, board="usaa.wd1/USAA", number="R2")
    blocked_today(conn, *earlier, minutes_ago=30)
    asked = []

    def ask(r):
        asked.append(r["job_id"])
        raise CantRead("refused", blocked=True, retry_after=None)

    def later(hours):
        clock["now"] = Noon.now(UTC) + timedelta(hours=hours)
        asked.clear()
        added.check_closings(conn, None, ask=ask, today=clock["now"].astimezone().date())
        return list(asked)

    assert later(0) == [first]
    assert later(0.05) == []  # it rests
    if listed:
        assert later(5) == []  # the group's second block today
        assert care.WorkdayCare.from_history(conn, clock["now"]).free_at("wd1") is None  # for its companies too
    assert later(24) == [second]
    assert row(conn, first)["listing_closed_at"] is None


def test_a_paused_company_a_run_did_see_keeps_the_job_open(conn):
    j = job(source="workday", ats="workday", external_id="intel/JR1")
    mine = workday_job(conn)
    r = run(conn, [j], "workday", "intel.wd1/External")
    with conn:
        conn.execute("UPDATE companies SET paused_at = 'x' WHERE ats = 'workday'")
    added.check_closings(conn, r, ask=lambda r: pytest.fail("not while it's paused"))
    assert conn.execute("SELECT answer FROM added_jobs WHERE job_id = ?", (mine,)).fetchone()[0] == "open"


def test_a_failing_check_never_fails_the_run(tmp_path, conn, path):
    (tmp_path / "c.yaml").write_text("companies: []\n")

    def broken(c, run_id):
        raise RuntimeError("odd")

    from .conftest import FakeFetcher

    args = ["--db", str(path), "--companies", str(tmp_path / "c.yaml"), "--resume", str(path.parent / "resume.md")]
    seen = []
    assert run_feed.main(args, fetcher_factory=FakeFetcher, indeed_fn=None, embedder_factory=FakeEmbedder, added_fn=broken) == 0
    assert run_feed.main(args, fetcher_factory=FakeFetcher, indeed_fn=None, embedder_factory=FakeEmbedder, added_fn=lambda c, r: seen.append(r) or 0) == 0
    assert seen == [2]


def test_the_dashboard_shows_the_same_jobs():
    ts = (Path(__file__).parent.parent / "web/lib/db.ts").read_text()
    flat = lambda s: re.sub(r"[\s()]+", "", s)  # noqa: E731
    theirs = flat(re.search(r"export const VISIBLE = `([^`]+)`", ts)[1]).replace("s.scoreISNOTNULL", "SCORED")
    ours = flat(add_job.VISIBLE).replace(flat("EXISTS (SELECT 1 FROM job_scores s WHERE s.job_id = j.id AND s.score IS NOT NULL)"), "SCORED")
    assert ours == theirs
