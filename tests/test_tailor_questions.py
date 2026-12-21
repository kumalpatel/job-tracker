"""python -m tailor --questions (tailor/questions.py): which jobs, every section, merging across
jobs, dropping what the library already answers, numbering, the saved file, and read-only.

Made-up jobs and a small made-up library; never the real database or ~/Projects/resume."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml

from job_tracker import db
from tailor import cli, questions

NOW = "2026-12-21T14:00:00+00:00"
EARLIER = "2026-12-20T14:00:00+00:00"


def questions_md(title: str, company: str, sections: dict[str, list[str]], additions: list[str] = ()) -> str:
    lines = [f"# Questions: {title} at {company}", "", "This resume needs your answers before it's ready. Nothing below was guessed or filled in.", ""]
    for heading, items in sections.items():
        lines += [f"## {heading}", "", *[f"- [ ] {q}" for q in items], ""]
    if additions:
        lines += ["## Library additions to consider", "", "Only add these if they're true. The tailor step never writes to the library.", ""]
        lines += [f"- {a}" for a in additions] + [""]
    return "\n".join(lines)


def kw_missing(term: str, kind: str = "required") -> str:
    return f"{term} ({kind} keyword) isn't anywhere in the library. Have you used it? If so, where?"


def kw_in_skills(term: str, level: str = "unrated", kind: str = "required") -> str:
    return (
        f"{term} ({kind} keyword) is in your skills as {level}. "
        "Have you used it enough to list it? If so, update its level in skills.yaml."
    )


@pytest.fixture
def resume_dir(tmp_path) -> Path:
    lib = tmp_path / "resume" / "library"
    lib.mkdir(parents=True)
    (lib / "skills.yaml").write_text(yaml.safe_dump({"skills": [
        {"id": "python", "name": "Python", "usage": {"level": "professional"}},
        {"id": "perl", "name": "Perl", "usage": {"level": "none"}},
        {"id": "go", "name": "Go", "usage": {"level": None}},
        {"id": "bash", "name": "Bash", "usage": {"level": None, "note": "Scripts on a Linux server."}},
    ]}))  # fmt: skip
    (lib / "experience.yaml").write_text(yaml.safe_dump({"jobs": [
        {"id": "clinic", "company": "Clinic", "title": "Engineer", "notes": ["Never on call; no Kubernetes."],
         "bullets": [{"id": "etl", "text": "Built Airflow pipelines that load clinic data nightly."}]},
    ]}))  # fmt: skip
    (lib / "projects.yaml").write_text(yaml.safe_dump({"projects": [
        {"id": "tracker", "name": "Tracker", "bullets": [{"id": "cron", "text": "Runs on a cron schedule."}]},
    ]}))  # fmt: skip
    return tmp_path / "resume"


@pytest.fixture
def setup(tmp_path):
    """A database and an applications folder; returns (db_path, add_job)."""
    dbfile = tmp_path / "data" / "job_tracker.db"
    dbfile.parent.mkdir()
    conn = db.connect(dbfile)
    apps = tmp_path / "applications"

    def add_job(job_id, company, title, md: str | None, *, status="new", needs=True, updated=NOW, folder_name=None):
        if not conn.execute("SELECT 1 FROM jobs WHERE id = ?", (job_id,)).fetchone():
            conn.execute(
                "INSERT INTO jobs (id, source, external_id, company, title, first_seen_at, last_seen_at, status, status_changed_at) "
                "VALUES (?, 'greenhouse', ?, ?, ?, ?, ?, ?, ?)",
                (job_id, f"x{job_id}", company, title, NOW, NOW, status, NOW),
            )
        folder = apps / (folder_name or f"job-{job_id}")
        folder.mkdir(parents=True)
        if md is not None:
            (folder / "questions.md").write_text(md, encoding="utf-8")
        conn.execute(
            "INSERT INTO applications (job_id, folder, created_at, updated_at, needs_answers) VALUES (?, ?, ?, ?, ?)",
            (job_id, str(folder), updated, updated, int(needs)),
        )
        conn.commit()

    yield dbfile, add_job
    conn.close()


def run(dbfile, resume_dir, capsys) -> tuple[int, str, str]:
    code = cli.main(["--questions", "--db", str(dbfile), "--resume-dir", str(resume_dir)])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_nothing_open(setup, resume_dir, capsys):
    dbfile, add_job = setup
    add_job(1, "Acme", "Engineer", questions_md("Engineer", "Acme", {"Keywords you might have": [kw_missing("Rust")]}), needs=False)
    code, out, _ = run(dbfile, resume_dir, capsys)
    assert code == 0
    assert out == "No open questions.\n"
    assert (dbfile.parent / "open-questions.md").read_text() == "No open questions.\n"


def test_reads_every_section_and_numbers_them_through_in_groups(setup, resume_dir, capsys):
    dbfile, add_job = setup
    md = questions_md(
        "Engineer",
        "Acme",
        {
            "Questions the job asks": ["The job asks: Can you work on site 3 days a week?"],
            "Requirements the library doesn't cover": ["L2 support (required): None shown. If you have this, tell me and add it to the library."],
            "Claims the fact check couldn't back": ["Did the dashboards serve more than one clinic?"],
            "Keywords you might have": [kw_missing("Rust"), kw_in_skills("Go")],
        },
        additions=["If you ran load tests, add a bullet."],
    )
    add_job(1, "Acme", "Engineer", md)
    code, out, _ = run(dbfile, resume_dir, capsys)
    assert code == 0
    assert "6 questions from 1 job. Answer by number." in out
    headings = [line[3:] for line in out.splitlines() if line.startswith("## ")]
    assert headings == list(questions.GROUPS)
    numbered = [line for line in out.splitlines() if line.split(". ")[0].isdigit()]
    assert [line.split(".")[0] for line in numbered] == ["1", "2", "3", "4", "5", "6"]
    assert numbered[0] == "1. Did the dashboards serve more than one clinic?"
    assert "Rust isn't anywhere in the library" in out  # the "(required keyword)" bit is dropped
    assert "If you ran load tests, add a bullet." in out
    assert "The job asks: Can you work on site 3 days a week?" in out
    assert "L2 support (required)" in out
    assert "   (Acme: Engineer)" in out
    assert (dbfile.parent / "open-questions.md").read_text() == out


def test_merges_duplicates_across_jobs_and_lists_the_jobs(setup, resume_dir, capsys):
    dbfile, add_job = setup
    add_job(1, "Acme", "Engineer", questions_md("Engineer", "Acme", {
        "Keywords you might have": [kw_missing("Rust"), kw_missing("Terraform")],
        "Claims the fact check couldn't back": ["Is the pipeline written in Python?"],
    }))  # fmt: skip
    add_job(2, "Beta", "SRE", questions_md("SRE", "Beta", {
        "Keywords you might have": [kw_missing("rust", "preferred")],
        "Claims the fact check couldn't back": ["Is the pipeline  written in Python"],
    }))  # fmt: skip
    _, out, _ = run(dbfile, resume_dir, capsys)
    assert "3 questions from 2 jobs" in out
    assert out.count("isn't anywhere in the library") == 2
    lines = out.splitlines()
    rust = next(i for i, line in enumerate(lines) if "Rust isn't" in line)
    assert lines[rust + 1] == "   (Acme: Engineer; Beta: SRE)"
    claim = next(i for i, line in enumerate(lines) if "pipeline" in line)
    assert lines[claim + 1] == "   (Acme: Engineer; Beta: SRE)"
    # Asked by more jobs comes first in its group.
    assert lines.index(next(line for line in lines if "Terraform" in line)) > rust


def test_drops_what_the_library_already_answers(setup, resume_dir, capsys):
    dbfile, add_job = setup
    add_job(1, "Acme", "Engineer", questions_md("Engineer", "Acme", {"Keywords you might have": [
        kw_missing("Python"),        # a skill rated professional
        kw_missing("Perl"),          # rated none: still answered
        kw_missing("Airflow"),       # in a bullet
        kw_missing("Kubernetes"),    # in a job's notes
        kw_missing("Linux"),         # in a skill's note
        kw_missing("cron"),          # in a project bullet
        kw_in_skills("Go"),          # still unrated: kept
        kw_in_skills("Bash"),        # unrated; its note doesn't rate it: kept
        kw_missing("Rust"),          # nowhere: kept
        kw_missing("Java"),          # "JavaScript" isn't Java; nowhere: kept
    ], "Requirements the library doesn't cover": [
        "Python at scale (required): Not shown. If you have this, tell me and add it to the library.",  # can't tell: kept
    ]}))  # fmt: skip
    _, out, _ = run(dbfile, resume_dir, capsys)
    for gone in ("Python isn't", "Perl", "Airflow", "Kubernetes", "Linux", "cron"):
        assert gone not in out
    for kept in ("Go is in your skills", "Bash is in your skills", "Rust isn't", "Java isn't", "Python at scale"):
        assert kept in out
    assert "5 questions from 1 job" in out


def test_only_the_newest_resume_and_not_skipped_or_closed_jobs(setup, resume_dir, capsys):
    dbfile, add_job = setup
    one = lambda term: questions_md("T", "C", {"Keywords you might have": [kw_missing(term)]})  # noqa: E731
    add_job(1, "Acme", "Engineer", one("OldTerm"), updated=EARLIER, folder_name="acme-old")
    add_job(1, "Acme", "Engineer", one("NewTerm"), updated=NOW, folder_name="acme-new")
    add_job(2, "Beta", "SRE", one("SkippedTerm"), status="skipped")
    add_job(3, "Gamma", "Dev", one("ClosedTerm"), status="closed")
    add_job(4, "Delta", "Dev", one("AnsweredTerm"), updated=NOW, folder_name="delta-new", needs=False)
    add_job(4, "Delta", "Dev", one("StaleTerm"), updated=EARLIER, folder_name="delta-old")  # older one still needs answers
    add_job(5, "Echo", "Dev", one("AppliedTerm"), status="applied")
    _, out, _ = run(dbfile, resume_dir, capsys)
    assert "NewTerm" in out and "AppliedTerm" in out
    for gone in ("OldTerm", "SkippedTerm", "ClosedTerm", "AnsweredTerm", "StaleTerm"):
        assert gone not in out


def test_a_missing_questions_file_is_said_and_left_out(setup, resume_dir, capsys):
    dbfile, add_job = setup
    add_job(1, "Acme", "Engineer", None)
    add_job(2, "Beta", "SRE", questions_md("SRE", "Beta", {"Keywords you might have": [kw_missing("Rust")]}))
    code, out, err = run(dbfile, resume_dir, capsys)
    assert code == 0
    assert "Rust" in out and "Acme: Engineer needs answers but has no readable" in err


def test_writes_nothing_but_the_list(setup, resume_dir, capsys, tmp_path):
    dbfile, add_job = setup
    add_job(1, "Acme", "Engineer", questions_md("Engineer", "Acme", {"Keywords you might have": [kw_missing("Rust")]}))

    def snapshot() -> dict[str, str]:
        return {
            str(p.relative_to(tmp_path)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(tmp_path.rglob("*"))
            if p.is_file() and p.name != questions.OUTPUT_NAME and not p.name.endswith("-shm")  # readers touch the lock index
        }

    before = snapshot()
    run(dbfile, resume_dir, capsys)
    assert snapshot() == before
    assert (dbfile.parent / questions.OUTPUT_NAME).is_file()


def test_a_missing_library_is_an_error(setup, tmp_path, capsys):
    dbfile, _ = setup
    code, out, err = run(dbfile, tmp_path / "nowhere", capsys)
    assert code == 1 and out == "" and "missing library file" in err
