"""Reading a Greenhouse form (answers/form.py), with a saved copy of Anthropic's (Dec 28, 2026). No network."""

import json

import pytest

from answers import ask, cli, form, questions
from job_tracker import db
from job_tracker.fetch import FetchError
from tests.conftest import FakeFetcher, load_fixture

FORM = load_fixture("greenhouse_form_anthropic.json")
URL = "https://boards-api.greenhouse.io/v1/boards/anthropic/jobs/4400000008?questions=true"
LINK = "https://job-boards.greenhouse.io/anthropic/jobs/4400000008"


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "job_tracker.db")
    c.execute(
        "INSERT INTO jobs (id, source, ats, external_id, company, title, url, status, first_seen_at, last_seen_at, status_changed_at) "
        "VALUES (7, 'greenhouse', 'greenhouse', '4400000008', 'Anthropic', 'Engineer', ?, 'saved', '2026-12-28', '2026-12-28', '2026-12-28')",
        (LINK,),
    )
    c.commit()
    yield c
    c.close()


def rows(conn, **where):
    found = [dict(r) for r in conn.execute("SELECT * FROM application_questions WHERE job_id = 7 ORDER BY id")]
    return [r for r in found if all(r[k] == v for k, v in where.items())]


def read(conn, data=FORM):
    return form.read(conn, form.saved_jobs(conn)[0], FakeFetcher(data))


def by(texts, start):
    return next(t for t in texts if t.text.startswith(start))


def test_anthropics_form():
    found = form.parse(FORM)
    assert [q.text for q in found] == [
        "Are you open to working in-person in one of our offices 25% of the time?",
        "When is the earliest you would want to start working with us?",
        "Do you have any deadlines or timeline considerations we should be aware of?",
        "AI Policy for Application",
        "Why Anthropic?",
        "Do you require visa sponsorship?",
        "Will you now or will you in the future require employment visa sponsorship to work in the country in which the job you're applying for is located?",
        "Additional Information",
        "Are you open to relocation for this role?",
        'What is the address from which you plan on working? If you would need to relocate, please type "relocating".',
        "Have you ever interviewed at Anthropic before?",
        "Please read the arbitration agreement below",
        "Agreement to Arbitrate",
        "Can you write production level code?",
        "Veteran Status",
        "Race",
        "Gender",
    ]
    assert by(found, "Do you require").choices == ("Yes", "No") and by(found, "Do you require").required
    assert by(found, "Why Anthropic").help.startswith("Why do you want to work at Anthropic?")
    kinds = {q.text: "mine" if q.mine else ask.ask_of(q.text, q.help).kind for q in found}
    assert [t for t, k in kinds.items() if k == "mine"] == [
        "AI Policy for Application",
        'What is the address from which you plan on working? If you would need to relocate, please type "relocating".',
        "Please read the arbitration agreement below", "Agreement to Arbitrate", "Veteran Status", "Race", "Gender",
    ]  # fmt: skip


@pytest.mark.parametrize("label", ["LinkedIn Profile", "Website", "GitHub URL", "Link to your portfolio", "Preferred First Name", "Legal name", "Mobile number", "Email Address", "Street Address", "Zip Code"])
def test_left_out(label):
    q = {"label": label, "fields": [{"name": "question_1", "type": "input_text", "values": []}]}
    with_one = {"questions": [q, {"label": "Why us?", "fields": [{"name": "question_2", "type": "textarea"}]}]}
    assert [f.text for f in form.parse(with_one)] == ["Why us?"]


@pytest.mark.parametrize("label", ["What do you like about our website?", "How would you improve LinkedIn?", "Name a project you're proud of", "Which links of the supply chain have you worked on?"])
def test_kept(label):
    assert form.parse({"questions": [{"label": label, "fields": [{"name": "question_1", "type": "textarea"}]}]})[0].text == label


def test_read_twice_adds_nothing_twice(conn):
    assert read(conn) == "read"
    before = rows(conn)
    assert len(before) == 17 and all(r["source"] == "form" for r in before)
    assert read(conn) == "read"
    assert rows(conn) == before


def test_a_pasted_question_keeps_its_row_words_and_answer(conn):
    for key, text in (("why anthropic", "why anthropic"), ("why do you want to work at anthropic", "Why do you want to work at Anthropic?"), ("do you require a visa sponsorship", "Do you require a visa sponsorship")):
        conn.execute("INSERT INTO application_questions (job_id, key, text, source, created_at) VALUES (7, ?, ?, 'pasted', '2026-12-28')", (key, text))
    conn.execute("INSERT INTO answer_edits VALUES (1, 'Mine.', 'v1', '2026-12-28', '2026-12-28')")
    conn.commit()
    read(conn)
    pasted = rows(conn, source="pasted")
    assert [r["text"] for r in pasted] == ["why anthropic", "Why do you want to work at Anthropic?", "Do you require a visa sponsorship"]
    assert json.loads(pasted[2]["options"])["choices"] == ["Yes", "No"] and pasted[2]["required"] == 1
    texts = [r["text"] for r in rows(conn, source="form")]
    assert "Why Anthropic?" not in texts and "Do you require visa sponsorship?" not in texts
    assert conn.execute("SELECT text FROM answer_edits").fetchone()[0] == "Mine."


def test_a_changed_form_keeps_answers(conn):
    read(conn)
    why = rows(conn, text="Why Anthropic?")[0]["id"]
    conn.execute("INSERT INTO answer_edits VALUES (?, 'Mine.', 'v1', '2026-12-28', '2026-12-28')", (why,))
    conn.execute("UPDATE application_questions SET removed_at = '2026-12-28' WHERE key = 'gender'")
    conn.commit()
    changed = json.loads(json.dumps(FORM))
    next(q for q in changed["questions"] if q["label"] == "Why Anthropic?")["label"] = "Why us?"
    read(conn, changed)
    old = rows(conn, text="Why Anthropic?")[0]
    assert json.loads(old["options"])["gone"] and conn.execute("SELECT text FROM answer_edits WHERE question_id = ?", (why,)).fetchone()[0] == "Mine."
    assert "gone" not in json.loads(rows(conn, text="Why us?")[0]["options"])
    assert rows(conn, key="gender")[0]["removed_at"]  # one he took off stays off
    read(conn)  # and back again
    assert "gone" not in json.loads(rows(conn, text="Why Anthropic?")[0]["options"])
    assert len(rows(conn)) == 18


@pytest.mark.parametrize("data, error, state", [({"questions": []}, None, "failed"), ({"title": "x"}, None, "failed"), (["x"], None, "failed"), (None, FetchError("no", url=URL, status=404), "gone"), (None, FetchError("no", url=URL), "failed")])
def test_a_form_that_cant_be_read_changes_nothing(conn, data, error, state):
    read(conn)
    before = rows(conn)
    assert form.read(conn, form.saved_jobs(conn)[0], FakeFetcher(data, error=error)) == state
    assert rows(conn) == before
    kept = json.loads(conn.execute("SELECT value FROM app_settings WHERE key = 'greenhouse_forms'").fetchone()[0])["7"]
    assert kept["state"] == state and kept["read_at"]


def test_which_jobs_and_which_address(conn):
    fetcher = FakeFetcher(FORM)
    form.read(conn, form.saved_jobs(conn)[0], fetcher)
    assert fetcher.urls == [URL]
    assert form.saved_jobs(conn, unread_only=True) == []
    conn.execute("UPDATE jobs SET status = 'new'")
    assert form.saved_jobs(conn) == []
    # Found on Indeed, applied to on Greenhouse.
    conn.execute("UPDATE jobs SET status = 'saved', source = 'indeed', ats = NULL, external_id = 'abc', url = 'https://indeed.com/1', apply_url = ?", (LINK,))
    assert form.board_of(form.saved_jobs(conn)[0]) == ("anthropic", "4400000008")
    conn.execute("UPDATE jobs SET apply_url = 'https://jobs.lever.co/acme/1'")
    assert form.saved_jobs(conn) == []


def test_the_command_reads_one_job(conn, tmp_path, capsys):
    class Closing(FakeFetcher):
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

    path = tmp_path / "job_tracker.db"
    assert cli.read_form(7, path, lambda: Closing(FORM)) == 0 and len(rows(conn)) == 17
    assert cli.read_form(8, path, lambda: Closing(FORM)) == 4
    assert cli.read_form(7, path, lambda: Closing(error=RuntimeError("secret"))) == 4
    assert "secret" not in capsys.readouterr().out


def test_only_open_questions_are_drafted(conn):
    read(conn)
    picked = [q.text for q in questions.to_draft(conn, 7)]
    assert picked == ["Do you have any deadlines or timeline considerations we should be aware of?", "Why Anthropic?", "Additional Information"]
    assert questions.to_draft(conn, 7)[1].for_claude.startswith("Why Anthropic? (Why do you want to work at Anthropic?")


@pytest.mark.parametrize("a, b, hint, expected", load_fixture("same_questions.json"))
def test_the_same_question_in_other_words(a, b, hint, expected):
    assert questions.same(a, b, hint) is expected


def test_a_posting_question_answered_before_the_form_was_read_stays_the_only_one(conn):
    conn.execute("INSERT INTO application_questions (id, job_id, key, text, source, created_at) VALUES (1, 7, 'do you require a visa sponsorship', 'Do you require a visa sponsorship?', 'posting', '2026-12-28')")
    conn.execute("INSERT INTO answer_edits VALUES (1, 'No.', 'v1', '2026-12-28', '2026-12-28')")
    conn.commit()
    read(conn)
    assert [(r["id"], r["source"]) for r in rows(conn) if "require" in r["key"] and "employment" not in r["key"]] == [(1, "form")]
    assert len(rows(conn)) == 17


LONG = "<p>" + "About this question. " * 40 + "</p>"


def one(label, description="", type_="textarea", name="question_1"):
    return {"label": label, "description": description, "required": True, "fields": [{"name": name, "type": type_}]}


def test_a_rule_past_the_cut_or_on_a_field_left_out_still_counts(conn):
    rule = "Please do not use AI to write your application answers."
    for q in (one("Why us?", LONG + rule), one("Cover Letter", rule, "input_file", "cover_letter")):
        read(conn, {"questions": [q, one("How do you learn?", name="question_2")]})
        assert form.stored_rule(conn, 7) == rule
    form.read(conn, form.saved_jobs(conn)[0], FakeFetcher(error=FetchError("no", url=URL)))
    assert form.stored_rule(conn, 7) == rule  # a failed read keeps it
    read(conn)
    assert form.stored_rule(conn, 7) != rule


def test_a_consent_past_the_cut_is_his():
    assert form.parse({"questions": [one("Confirm", LONG + "I agree to the terms and conditions.")]})[0].mine


def test_two_questions_one_word_apart_are_two(conn):
    ask_ = "How many years of professional experience do you have building production web applications with %s?"
    conn.execute("INSERT INTO application_questions (job_id, key, text, source, created_at) VALUES (7, ?, ?, 'pasted', '2026-12-28')", (ask.question_key(ask_ % "React"), ask_ % "React"))
    conn.commit()
    read(conn, {"questions": [one(ask_ % "Angular"), one(ask_ % "React", name="question_2")]})
    assert [r["text"] for r in rows(conn)] == [ask_ % "React", ask_ % "Angular"]


@pytest.mark.parametrize("label", ["Portfolio management experience", "GitHub Actions experience", "Years of web site design", "Full name of the employee who referred you", "Legal name change: list any"])
def test_experience_isnt_a_link(label):
    assert form.parse({"questions": [one(label, type_="input_text")]})[0].text == label


def test_the_ones_read_longest_ago_come_first(conn):
    conn.execute("INSERT INTO jobs (id, source, ats, external_id, company, title, url, status, first_seen_at, last_seen_at, status_changed_at) SELECT 8, source, ats, '9', company, title, 'https://boards.greenhouse.io/acme/jobs/9', status, first_seen_at, last_seen_at, status_changed_at FROM jobs")
    conn.commit()
    read(conn)
    assert [j["id"] for j in form.saved_jobs(conn)] == [8, 7]


@pytest.mark.parametrize("label", ["What is your full name?", "What is your phone number?", "What's your email address?", "What is your LinkedIn URL?", "Mobile Phone Number", "Emergency contact name and phone"])
def test_contact_details_asked_as_questions_are_left_out(label):
    assert form.parse({"questions": [one(label, type_="input_text"), one("Why us?")]})[0].text == "Why us?"


def test_one_broken_field_doesnt_cost_the_form():
    bad = one("Why us?") | {"fields": 3}
    data = {"questions": [bad, one("Pick") | {"fields": [{"name": "q", "type": "multi_value_single_select", "values": 5}]}], "compliance": 7, "demographic_questions": {"questions": 1}}
    assert [q.text for q in form.parse(data)] == ["Why us?", "Pick"]
