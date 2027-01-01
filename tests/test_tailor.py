"""The tailor step (tailor/): schemas, code checks, the one-page loop, keyword match, the fact
check's rewrite loop, questions, and the output folder and its database link.

Headless calls are faked with canned answers. Tests marked `needs_builder` run the real resume
builder in ~/Projects/resume (xelatex); they're skipped where it isn't installed. Real builds write
their LaTeX to ~/Projects/resume/build/tailor-*/ (the builder's generated output, gitignored).

`lib` is a small made-up library, so editing the real one can't break a test. `real_lib` is Kumal's
own, only for tests that check it: the base resume passes the checks, left-off jobs stay out of prompts,
and real builds fit one page.
"""

from __future__ import annotations

import copy
import json
import shutil
import sqlite3
import subprocess
from datetime import date
from pathlib import Path

import pytest
import yaml

from job_tracker import db, update_db
from tailor import build, checks, keywords, library, output, pipeline, schemas
from tailor.claude import TailorError, ask, claude_runner, schema_errors
from tailor.jobinput import Job

FIXTURES = Path(__file__).parent / "fixtures" / "tailor"
RESUME_DIR = library.DEFAULT_RESUME_DIR
needs_builder = pytest.mark.skipif(
    not (shutil.which("xelatex") and shutil.which("uv") and (RESUME_DIR / "resume_build").is_dir()),
    reason="needs the resume builder (~/Projects/resume) and xelatex",
)


@pytest.fixture(scope="module")
def real_lib() -> library.Library:
    if not (RESUME_DIR / "library").is_dir():
        pytest.skip("needs ~/Projects/resume/library")
    return library.load(RESUME_DIR)


@pytest.fixture
def lib(tmp_path) -> library.Library:
    """A made-up library, loaded the way the real one is, so editing the real one can't break a test."""

    def skill(id_, name, group, level, evidence=()):
        return {"id": id_, "name": name, "group": group, "usage": {"level": level, "evidence": list(evidence)}}

    def job(id_, company, category, *bullets):
        return {"id": id_, "company": company, "title": "Engineer", "category": category,
                "bullets": [{"id": b, "text": text} for b, text in bullets]}  # fmt: skip

    files = {
        "library/rules.yaml": {
            "exclusions": [{"id": "no-freight", "entry": "freight-co", "when": {"role_family": ["tech"]}}],
            "answers": {"work_authorization": {"status": "fake-citizen-of-atlantis"}, "salary": {"expectation": "fake-salary-987654"}, "education": {"masters_degree": False}},
        },
        "library/experience.yaml": {"jobs": [
            job("clinic", "Clinic", "primary",
                ("report-scripts", "Wrote Python scripts that build the clinic's weekly reports"),
                ("task-board", "Built a task board in React for the front desk")),
            job("lab", "University Lab", "primary", ("sensor-viewer", "Built a HoloLens viewer for sensor readings"))
            | {"notes": ["Unpaid; nothing shipped to users."]},
            job("cafe", "Cafe", "additional"),
            job("freight-co", "Freight Co (America) Ltd.", "primary", ("ledgers", "Kept ledgers in Excel")),
        ]},
        "library/projects.yaml": {"projects": [
            {"id": "maze", "name": "Maze", "summary": "A maze solver.", "tech": ["python"], "bullets": []},
            {"id": "recipes", "name": "Recipes", "summary": "A recipe site.", "tech": ["react"], "notes": ["Unfinished."],
             "bullets": [{"id": "search", "text": "Built recipe search"}]},
        ]},
        "library/skills.yaml": {
            "groups": [{"id": "languages", "label": "Languages:"}, {"id": "web", "label": "Web:"}, {"id": "other", "label": "Other:"}],
            "skills": [
                skill("python", "Python", "languages", "professional", ["clinic", "freight-co"]),
                skill("react", "React", "web", "professional", ["clinic"]),
                skill("jest", "Jest", "web", "none"),
                skill("mysql", "MySQL", "other", "none"),
                skill("docker", "Docker", "other", "familiar"),
                skill("unity", "Unity", "other", "project", ["lab"]),
                skill("excel", "Excel", "other", "professional", ["freight-co"]),
            ],
        },
        "base.yaml": {
            "summary": "Software engineer who builds tools for a clinic.",
            "sections": ["summary", "skills", "experience", "additional", "projects", "education"],
            "skills": [{"group": "languages", "items": ["python"]}, {"group": "web", "items": ["react"]}, {"group": "other", "items": ["unity"]}],
            "experience": [{"job": "clinic", "bullets": ["report-scripts", "task-board"]}, {"job": "lab", "bullets": ["sensor-viewer"]}],
            "additional": [{"job": "cafe"}],
            "projects": [{"project": "maze", "show": "summary"}],
            "education": [{"id": "bs", "degree": "B.S. Computer Science", "school": "State University", "location": "Springfield"}],
        },
    }  # fmt: skip
    root = tmp_path / "resume"
    (root / "library").mkdir(parents=True)
    for name, data in files.items():
        (root / name).write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return library.load(root)


def write_pdf(path: Path, text: str) -> Path:
    """A one-page PDF with one line of plain text, made without the resume builder."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for n, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, obj)
    xref = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    path.write_bytes(out + b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref)
    return path


def base_answer(lib: library.Library) -> dict:
    """The base resume, as the resume step would answer it (every bullet in library words)."""
    b = lib.base
    value = {
        "summary": b["summary"],
        "skills": copy.deepcopy(b["skills"]),
        "experience": [{"job": e["job"], "bullets": [{"id": x, "text": None} for x in e["bullets"]]} for e in b["experience"]],
        "projects": [{"project": p["project"]} for p in b["projects"]],
        "bullet_rank": [],
        "library_suggestions": [],
    }
    value["bullet_rank"] = checks.picked_bullets(value)
    return value


# ---------------- schemas and the headless runner ----------------


def test_every_schema_is_valid_json_schema():
    import jsonschema

    for s in (schemas.PARSE, schemas.MATCH, schemas.RESUME, schemas.FACT_CHECK):
        jsonschema.Draft202012Validator.check_schema(s)


def test_ask_retries_once_with_the_errors_then_gives_up():
    prompts_seen = []

    def runner(step, prompt, schema):
        prompts_seen.append(prompt)
        return {"claims": "not a list"}

    with pytest.raises(TailorError, match="after 2 tries"):
        ask(runner, "fact check", "P", schemas.FACT_CHECK)
    assert len(prompts_seen) == 2
    assert "previous answer was rejected" in prompts_seen[1]


def test_ask_accepts_a_fixed_second_answer():
    answers = iter([{"claims": 1}, {"claims": []}])
    assert ask(lambda *_: next(answers), "fact check", "P", schemas.FACT_CHECK) == {"claims": []}


def test_ask_runs_the_steps_own_check():
    with pytest.raises(TailorError, match="bad id"):
        ask(lambda *_: {"claims": []}, "x", "P", schemas.FACT_CHECK, check=lambda v: ["bad id"], retries=0)


def test_schema_rejects_extra_keys():
    assert schema_errors({"claims": [], "extra": 1}, schemas.FACT_CHECK)


def test_resume_schema_allows_no_project_bullets(lib):
    """Projects print their one-sentence summary, never bullets: the writer can't ask for them."""
    value = base_answer(lib)
    assert not schema_errors(value, schemas.RESUME)
    value["projects"][0] |= {"show": "bullets", "bullets": [{"id": "search", "text": None}]}
    assert schema_errors(value, schemas.RESUME)


def test_tailored_projects_always_show_their_summary(lib):
    value = base_answer(lib)
    value["projects"] = [{"project": "recipes"}, {"project": "maze"}]
    picks = checks.to_picks(value, lib)
    assert picks["projects"] == [{"project": "recipes", "show": "summary"}, {"project": "maze", "show": "summary"}]
    assert all(section == "experience" for section, _ in checks.picks_bullets(picks))


def _fake_claude(monkeypatch, stdout: str, code: int = 0):
    monkeypatch.setattr(shutil, "which", lambda name: "/bin/claude" if name == "claude" else None)
    calls = []

    def run(cmd, **kw):
        calls.append((cmd, kw))
        return subprocess.CompletedProcess(cmd, code, stdout=stdout, stderr="boom" if code else "")

    monkeypatch.setattr(subprocess, "run", run)
    return calls


def test_runner_reads_structured_output_and_runs_without_tools(monkeypatch):
    calls = _fake_claude(monkeypatch, json.dumps({"type": "result", "is_error": False, "structured_output": {"n": 1}}))
    assert claude_runner()("parse", "the prompt", {"type": "object"}) == {"n": 1}
    cmd, kw = calls[0]
    assert cmd[cmd.index("--output-format") + 1] == "json"
    assert cmd[cmd.index("--tools") + 1] == ""
    assert "--json-schema" in cmd and "--no-session-persistence" in cmd
    assert kw["input"] == "the prompt"


@pytest.mark.parametrize(
    "stdout, code, message",
    [
        (json.dumps({"type": "result", "is_error": False, "subtype": "error_max_turns"}), 0, "no structured output"),
        (json.dumps({"is_error": True, "result": "limit"}), 0, "reported an error"),
        ("not json", 0, "wasn't JSON"),
        ("", 1, "exited 1"),
    ],
)
def test_runner_fails_cleanly(monkeypatch, stdout, code, message):
    _fake_claude(monkeypatch, stdout, code)
    with pytest.raises(TailorError, match=message):
        claude_runner()("parse", "p", {})


# ---------------- code checks on the resume step's answer ----------------


def test_base_answer_passes_and_round_trips_to_base_yaml(real_lib):
    value = base_answer(real_lib)
    assert checks.resume_errors(value, real_lib) == []
    assert checks.to_picks(value, real_lib) == real_lib.base


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda v: v["experience"][0]["bullets"].append({"id": "led-team-of-50", "text": "Led 50"}), "'led-team-of-50' is not one of"),
        (lambda v: v["skills"][2]["items"].append("docker"), "may not print"),  # familiar
        (lambda v: v["skills"][2]["items"].append("mysql"), "may not print"),  # none
        (lambda v: v["skills"][2]["items"].append("excel"), "may not print"),  # only an excluded job shows it
        (lambda v: v["skills"][0]["items"].append("cobol"), "not a library skill"),
        (lambda v: v["skills"][0]["items"].append("react"), "belongs to group"),
        (lambda v: v["experience"].append({"job": "freight-co", "bullets": [{"id": "ledgers", "text": None}]}), "'freight-co' is not a library job"),
        (lambda v: v["experience"].pop(1), "must stay"),
        (lambda v: v["experience"][1].update(bullets=[]), "at least one bullet"),
        (lambda v: v["experience"].append({"job": "cafe", "bullets": []}), "Additional Experience"),
        (lambda v: v["projects"].append({"project": "maze"}), "listed twice"),
        (lambda v: v["projects"].append({"project": "made-up-app"}), "not a library project"),
        (lambda v: v["bullet_rank"].pop(), "bullet_rank"),
        (lambda v: v["experience"][0]["bullets"].append(dict(v["experience"][0]["bullets"][0])), "picked twice"),
    ],
)
def test_resume_errors(lib, change, message):
    value = base_answer(lib)
    change(value)
    assert any(message in e for e in checks.resume_errors(value, lib)), checks.resume_errors(value, lib)


def test_my_left_off_entries_never_reach_a_prompt(real_lib):
    """Whatever rules.yaml leaves off, by name and by id, so the real names stay out of this file."""
    assert real_lib.excluded_names, "nothing is left off, so this test proves nothing"
    view = json.dumps(library.prompt_view(real_lib))
    forms = {*real_lib.excluded, *(f for name in real_lib.excluded_names for f in checks._name_words(name))}
    forms |= {f.rsplit(" ", 1)[0] for f in forms if f.count(" ") > 1}  # "Blue Heron" for "Blue Heron Lines"
    for form in forms:
        assert json.dumps(form)[1:-1].lower() not in view.lower(), "a left-off entry is in the prompt"


def test_excluded_entries_never_reach_a_prompt(lib):
    """Not the job, its bullets, its id as a skill's evidence, or a skill only it shows (Excel)."""
    view = json.dumps(library.prompt_view(lib))
    assert "Python" in view
    assert not [x for x in ("Freight Co", "freight-co", "Excel", "excel") if x in view]


def test_reworded_bullet_kept_and_unchanged_text_becomes_a_bare_id(lib):
    value = base_answer(lib)
    original = lib.bullet("clinic/report-scripts")["text"]
    value["experience"][0]["bullets"][0]["text"] = "  " + original + " "  # same words
    value["experience"][0]["bullets"][1]["text"] = "Built the front desk's React task board"
    picks = checks.to_picks(value, lib)
    assert picks["experience"][0]["bullets"] == ["report-scripts", {"id": "task-board", "text": "Built the front desk's React task board"}]
    assert picks["additional"] == lib.base["additional"]
    assert picks["education"] == lib.base["education"]


def test_jobs_keep_the_base_order(lib):
    value = base_answer(lib)
    value["experience"].reverse()
    assert [e["job"] for e in checks.to_picks(value, lib)["experience"]] == ["clinic", "lab"]


def test_match_evidence_must_be_library_ids(lib):
    value = {
        "requirements": [
            {"requirement": "Python", "kind": "required", "status": "met", "evidence": ["python", "made-up"], "note": ""},
            {"requirement": "Go", "kind": "required", "status": "met", "evidence": [], "note": ""},
            {"requirement": "Rust", "kind": "preferred", "status": "gap", "evidence": ["python"], "note": ""},
        ],
        "direct_questions": [],
    }
    errors = checks.match_errors(value, lib)
    assert len(errors) == 3 and "made-up" in errors[0]


# ---------------- one page ----------------


def overflowing_picks(lib) -> dict:
    p = copy.deepcopy(lib.base)
    # Projects only ever print their summary, so the extra length comes from job bullets.
    p["experience"][0]["bullets"] += ["dashboard-api-integration", "pytest-test-scripts"]
    p["experience"][1]["bullets"] += ["hololens-remote-simulator", "agile-sprints"]
    p["projects"] = [
        {"project": "job-tracker", "show": "summary"},
        {"project": "gridsolver", "show": "summary"},
        {"project": "revolve-3d", "show": "summary"},
        {"project": "streamflix", "show": "summary"},
    ]
    return p


@needs_builder
def test_overflowing_picks_are_trimmed_to_exactly_one_page(real_lib, tmp_path):
    picks = overflowing_picks(real_lib)
    builder = build.cli_builder(RESUME_DIR)
    first = builder(_write(tmp_path, "tailor-test-overflow-check", picks), tmp_path / "x.pdf")
    assert first.code == 2, "the fixture must overflow, or this test proves nothing"

    rank = [ref for _, ref in checks.picks_bullets(picks)]  # print order: the last ones are "weakest"
    result = build.build_one_page(picks, rank, real_lib, builder, tmp_path, "tailor-test-overflow", tmp_path / "out.pdf")
    assert build.page_count(result.pdf) == 1
    assert result.dropped, "something had to go"
    assert result.dropped == [r for r in reversed(rank) if r in result.dropped], "weakest first"
    for job in result.picks["experience"]:
        assert job["bullets"], f"{job['job']} lost its last bullet"
    assert [e["job"] for e in result.picks["experience"]] == [e["job"] for e in picks["experience"]]
    assert result.picks["additional"] == real_lib.base["additional"]
    assert [p["project"] for p in result.picks["projects"]] == [p["project"] for p in picks["projects"]]


def _write(tmp_path, name, picks) -> Path:
    path = tmp_path / f"{name}.yaml"
    build.write_picks(picks, path)
    return path


def test_stops_and_says_what_to_cut_when_nothing_more_can_go(lib, tmp_path):
    calls = []

    def always_long(picks_path, out):
        calls.append(yaml.safe_load(picks_path.read_text()))
        return build.Outcome(2, "build: the resume runs onto 2 pages; it must fit on one.\n  This spilled past page 1:\n    EDUCATION")

    picks = copy.deepcopy(lib.base)
    rank = [ref for _, ref in checks.picks_bullets(picks)]
    with pytest.raises(build.StillTooLong, match="Tell me what to cut") as exc:
        build.build_one_page(picks, rank, lib, always_long, tmp_path, "t", tmp_path / "o.pdf")
    assert "EDUCATION" in str(exc.value)
    last = calls[-1]
    assert all(len(j["bullets"]) == 1 for j in last["experience"])
    assert last["additional"] == lib.base["additional"]
    assert not (tmp_path / "o.pdf").exists()


def test_uv_exiting_2_is_not_read_as_overflow(lib, tmp_path):
    """uv exits 2 on its own errors ("Failed to spawn"): no bullets may be dropped for that."""
    with pytest.raises(TailorError, match="build failed") as exc:
        build.build_one_page(copy.deepcopy(lib.base), ["clinic/task-board"], lib,
                             lambda *_: build.Outcome(2, "error: Failed to spawn: `build`"), tmp_path, "t", tmp_path / "o.pdf")
    assert not isinstance(exc.value, build.StillTooLong)


def test_a_build_error_is_not_treated_as_overflow(lib, tmp_path):
    with pytest.raises(TailorError, match="build failed"):
        build.build_one_page(copy.deepcopy(lib.base), [], lib, lambda *_: build.Outcome(1, "xelatex failed"), tmp_path, "t", tmp_path / "o.pdf")


FIXTURE_DROPS = {
    "acme-front-end-software-engineer": ["cedar-clinic/ai-chat-assistant"],
    "globex-ai-software-engineer": [],
    "initech-software-engineer-i": [],
}
"""What each fixture loses to fit one page. Pinned so a library edit that makes them shed more
bullets shows up here instead of passing quietly."""


def _with_library_ids(picks: dict, lib) -> dict:
    """The fixtures' made-up job ids, swapped for the ones the base resume shows in the same places, so
    a real build knows them and no real job has to be named here. Returns made-up id -> real id."""
    ids = {}
    for section in ("experience", "additional"):
        assert len(picks[section]) == len(lib.base[section]), f"the base resume's {section} changed; update the fixtures"
        for entry, real in zip(picks[section], lib.base[section]):
            ids[entry["job"]] = real["job"]
            entry["job"] = real["job"]
    return ids


@needs_builder
@pytest.mark.parametrize("fixture", sorted(FIXTURES.glob("*.yaml")), ids=lambda p: p.stem)
def test_every_test_jobs_resume_is_one_page(real_lib, fixture, tmp_path):
    """Three tailored picks files shaped like real runs (fake summary, bullet text and education,
    made-up job ids), with projects printing their summary, fit on one page the way a tailor run
    does it: dropping the weakest job bullet until it fits, never a project."""
    picks = yaml.safe_load(fixture.read_text(encoding="utf-8"))
    assert all(p["show"] == "summary" and "bullets" not in p for p in picks["projects"])
    ids = _with_library_ids(picks, real_lib)
    rank = [ref for _, ref in checks.picks_bullets(picks)]  # print order: the last ones are "weakest"
    out = tmp_path / "resume.pdf"
    result = build.build_one_page(picks, rank, real_lib, build.cli_builder(RESUME_DIR), tmp_path, f"tailor-test-{fixture.stem}", out)
    assert build.page_count(out) == 1
    assert all(job["bullets"] for job in result.picks["experience"])
    assert result.picks["projects"] == picks["projects"]
    drops = [ref.split("/", 1) for ref in FIXTURE_DROPS[fixture.stem]]
    assert result.dropped == [f"{ids[job]}/{bullet}" for job, bullet in drops]


def test_there_are_three_test_job_fixtures():
    assert sorted(p.stem for p in FIXTURES.glob("*.yaml")) == sorted(FIXTURE_DROPS)


# ---------------- keyword match ----------------


def kw(term, kind="required", variants=()):
    return keywords.Keyword(term, kind, list(variants))


def test_score_weights_required_double():
    s = keywords.score("Python and Docker", [kw("Python"), kw("Go"), kw("Docker", "preferred"), kw("Engineer", "title")])
    # hit: Python (2) + Docker (1) of 2 + 2 + 1 + 1 = 6
    assert s.score == 50
    assert [k.term for k in s.hit] == ["Python", "Docker"]
    assert [k.term for k in s.missed] == ["Go", "Engineer"]


@pytest.mark.parametrize(
    "text, term, variants, hit",
    [
        ("JavaScript, TypeScript", "Java", [], False),
        ("Java, JavaScript", "Java", [], True),
        ("C# and Unity", "C", [], False),
        ("C# and Unity", "C#", [], True),
        ("Node.js services", "Node", [], True),
        ("NodeJS", "Node.js", [], True),
        ("node js", "Node.js", [], True),
        ("REST APIs", "RESTful APIs", ["REST APIs"], True),
        ("re-\nact apps", "React", [], True),
        ("workflow ﬁles", "files", [], True),
        ("Pythonic", "Python", [], False),
    ],
)
def test_matching(text, term, variants, hit):
    assert (keywords.score(text, [kw(term, variants=variants)]).score == 100) is hit


def test_no_keywords_scores_zero():
    assert keywords.score("anything", []).score == 0


def test_duplicate_terms_keep_the_strongest_kind():
    parsed = {"keywords": [
        {"term": "Python", "kind": "preferred", "variants": ["py"]},
        {"term": "python", "kind": "required", "variants": []},
    ]}
    (k,) = keywords.keywords_from_parse(parsed)
    assert k.kind == "required" and "py" in k.variants


@needs_builder
def test_score_reads_the_pdf_not_the_yaml(real_lib, tmp_path):
    out = tmp_path / "base.pdf"
    assert build.cli_builder(RESUME_DIR)(_write(tmp_path, "tailor-test-base", real_lib.base), out).code == 0
    text = keywords.pdf_text(out)
    assert "Python" in text
    # "Unpaid" is in the library (a job's note), never printed: a YAML-based score would hit it.
    s = keywords.score_pdf(out, [kw("Python"), kw("Unpaid")])
    assert [k.term for k in s.hit] == ["Python"] and s.score == 50


def test_missing_keywords_are_classified(lib):
    missed = [kw("MySQL"), kw("Docker"), kw("Kubernetes"), kw("Kafka", "preferred"), kw("Excel"), kw("Unity"), kw("HoloLens", "preferred")]
    got = {m["term"]: m["status"] for m in keywords.classify_missing(missed, lib)}
    assert got == {
        "MySQL": "never_used",  # rated none: stays missing, no question
        "Docker": "ask",  # familiar
        "Kubernetes": "ask",  # required, nowhere in the library
        "Kafka": "not_in_library",  # preferred, nowhere: stays missing
        "Excel": "left_off",  # only an excluded job shows it
        "Unity": "in_library",
        "HoloLens": "in_library",  # in a bullet's text
    }


# ---------------- the whole pipeline (fake Claude, fake builder) ----------------


PARSED = {
    "company": "Acme",
    "title": "Software Engineer I",
    "seniority": "entry",
    "requirements": [
        {"text": "Python", "kind": "required"},
        {"text": "Kubernetes", "kind": "required"},
    ],
    "keywords": [
        {"term": "Python", "kind": "required", "variants": []},
        {"term": "React", "kind": "required", "variants": []},
        {"term": "Kubernetes", "kind": "required", "variants": ["k8s"]},
        {"term": "MySQL", "kind": "preferred", "variants": []},
        {"term": "Software Engineer", "kind": "title", "variants": []},
    ],
    "direct_questions": ["Do you have a master's degree?", "Can you start in January?"],
}
MATCHED = {
    "requirements": [
        {"requirement": "Python", "kind": "required", "status": "met", "evidence": [], "note": "Professional use."},
        {"requirement": "Kubernetes", "kind": "required", "status": "gap", "evidence": [], "note": "No Kubernetes in the library."},
    ],
    "direct_questions": [
        {"question": "Do you have a master's degree?", "answer": "No", "source": "education"},
        {"question": "Can you start in January?", "answer": None, "source": None},
    ],
}


class FakeClaude:
    def __init__(self, lib, fact_checks):
        self.lib = lib
        self.job = lib.base["experience"][0]
        """The library's own ids, for evidence."""
        self.fact_checks = list(fact_checks)
        self.calls: list[tuple[str, str]] = []

    def __call__(self, step, prompt, schema):
        self.calls.append((step, prompt))
        if step == "parse":
            return copy.deepcopy(PARSED)
        if step == "match":
            matched = copy.deepcopy(MATCHED)
            matched["requirements"][0]["evidence"] = ["python", f"{self.job['job']}/{self.job['bullets'][0]}"]
            return matched
        if step == "resume":
            value = base_answer(self.lib)
            value["summary"] = "Software engineer who led a team of 12."
            return value
        if step == "fact check":
            verdicts = self.fact_checks.pop(0)
            return {"claims": [{"claim_id": "summary", "verdict": v, "evidence": [self.job["job"]], "problem": None if v == "backed" else "No team lead role.", "question": None if v == "backed" else "Did you lead a team?"} for v in verdicts]}
        raise AssertionError(step)


@pytest.fixture
def base_pdf(tmp_path) -> Path:
    return write_pdf(tmp_path / "built.pdf", "Software Engineer. Python and React.")


def copying_builder(pdf: Path):
    calls = []

    def run(picks_path, out):
        calls.append(picks_path.name)
        shutil.copy2(pdf, out)
        return build.Outcome(0, "built")

    run.calls = calls
    return run


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    c.execute(
        "INSERT INTO jobs (id, source, external_id, company, title, first_seen_at, last_seen_at, status_changed_at, description) "
        "VALUES (1, 'greenhouse', 'x1', 'Acme Corp', 'Software Engineer I', 't', 't', 't', 'Python, React, Kubernetes ...')"
    )
    c.commit()
    yield c
    c.close()


def job1() -> Job:
    return Job(description="Python React Kubernetes " * 20, job_id=1, company="Acme Corp", title="Software Engineer I", status="new", source="job 1")


def run_pipeline(lib, conn, root, fake, builder):
    return pipeline.tailor(job1(), conn, fake, builder, lib, root, log=lambda _m: None)


def test_personal_facts_never_reach_claude_the_logs_or_the_folder(lib, conn, tmp_path, base_pdf, caplog, capsys):
    """About you, your answers and the personal answers in rules.yaml, all made up: in no prompt, log or file."""
    caplog.set_level("DEBUG")
    conn.execute("INSERT INTO answer_facts VALUES ('location', 'Fakeville, Nowhere', 't'), ('salary', '987654-987655', 't')")
    conn.execute("INSERT INTO application_questions (id, job_id, key, text, source, created_at) VALUES (1, 1, 'k', 'Fake pasted question?', 'pasted', 't')")
    conn.execute("INSERT INTO answer_edits VALUES (1, 'My fake private answer', 'v', 't', 't')")
    conn.commit()
    fake = FakeClaude(lib, [["backed"]])
    r = run_pipeline(lib, conn, tmp_path / "applications", fake, copying_builder(base_pdf))
    out = capsys.readouterr()
    everywhere = "\n".join([p for _, p in fake.calls] + [caplog.text, out.out, out.err] + [f.read_text(errors="replace") for f in r.folder.iterdir()])
    assert len(fake.calls) == 4 and "masters_degree" in everywhere  # education is still sent
    for private in ("atlantis", "98765", "Fakeville", "Fake pasted", "fake private", "work_authorization"):
        assert private not in everywhere


def test_pipeline_writes_the_folder_scores_and_questions(lib, conn, tmp_path, base_pdf):
    fake = FakeClaude(lib, [["not_backed"], ["backed"]])
    root = tmp_path / "applications"
    r = run_pipeline(lib, conn, root, fake, copying_builder(base_pdf))

    assert [s for s, _ in fake.calls] == ["parse", "match", "resume", "fact check", "resume", "fact check"]
    # The writer is told what the fact check rejected; the fact check never sees the job text.
    assert "No team lead role." in fake.calls[4][1]
    assert "Kubernetes" not in fake.calls[3][1] and "Python React Kubernetes" not in fake.calls[3][1]
    # The keyword score never reaches the writer.
    for step, prompt in fake.calls:
        if step == "resume":
            assert "keyword match" not in prompt.lower() and "keyword_match" not in prompt

    assert r.folder == root / f"{date.today().isoformat()}-acme-corp-software-engineer-i"
    assert sorted(p.name for p in r.folder.iterdir()) == ["keyword_match.json", "match.json", "questions.md", "resume.pdf", "resume.yaml"]
    assert not list(root.glob(".staging-*"))

    km = json.loads((r.folder / "keyword_match.json").read_text())
    assert km["name"] == "keyword match"
    assert km["base"]["score"] == km["tailored"]["score"] == r.base.score
    assert {m["term"]: m["status"] for m in km["still_missing"]} == {"Kubernetes": "ask", "MySQL": "never_used"}

    match = json.loads((r.folder / "match.json").read_text())
    assert match["fact_check"]["tries"] == 2
    assert match["fact_check"]["caught"][0]["claim_id"] == "summary"

    q = (r.folder / "questions.md").read_text()
    assert "Can you start in January?" in q
    assert "master's degree" not in q  # answered from rules.yaml
    assert "Kubernetes" in q and "Did you lead a team?" in q
    assert "MySQL" not in q  # rated none: stays missing, no question

    row = conn.execute("SELECT * FROM applications WHERE job_id = 1").fetchone()
    assert row["folder"].endswith(r.folder.name) and row["sent_at"] is None
    assert row["needs_answers"] == 0  # a start date is for the application, not the resume
    assert (row["keyword_match_base"], row["keyword_match_tailored"]) == (r.base.score, r.tailored.score)


def test_fact_check_failing_three_times_stops_and_writes_nothing(lib, conn, tmp_path, base_pdf):
    fake = FakeClaude(lib, [["not_backed"]] * 3)
    builder = copying_builder(base_pdf)
    root = tmp_path / "applications"
    with pytest.raises(pipeline.FactCheckFailed, match="after 2 rewrites") as exc:
        run_pipeline(lib, conn, root, fake, builder)
    assert [s for s, _ in fake.calls].count("resume") == 3
    assert len(exc.value.caught) == 3
    assert builder.calls == []
    assert not root.exists() or not any(root.iterdir())
    assert conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0] == 0


def test_tailoring_again_replaces_the_unsent_folder(lib, conn, tmp_path, base_pdf):
    root = tmp_path / "applications"
    first = run_pipeline(lib, conn, root, FakeClaude(lib, [["backed"]]), copying_builder(base_pdf))
    (first.folder / "questions.md").unlink(missing_ok=True)
    (first.folder / "stale.txt").write_text("old")
    again = run_pipeline(lib, conn, root, FakeClaude(lib, [["backed"]]), copying_builder(base_pdf))
    assert again.folder == first.folder and again.why_folder.startswith("replacing")
    assert not (again.folder / "stale.txt").exists()
    assert conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0] == 1


def test_after_applying_the_sent_folder_is_locked_and_a_new_one_is_made(lib, conn, tmp_path, base_pdf):
    root = tmp_path / "applications"
    sent = run_pipeline(lib, conn, root, FakeClaude(lib, [["backed"]]), copying_builder(base_pdf))
    before = {p.name: p.read_bytes() for p in sent.folder.iterdir()}
    conn.execute("UPDATE jobs SET status = 'applied' WHERE id = 1")
    conn.commit()

    again = run_pipeline(lib, conn, root, FakeClaude(lib, [["backed"]]), copying_builder(base_pdf))
    assert again.folder != sent.folder and again.folder.name == sent.folder.name + "-2"
    assert {p.name: p.read_bytes() for p in sent.folder.iterdir()} == before
    rows = {r["folder"].split("/")[-1]: r["sent_at"] for r in conn.execute("SELECT folder, sent_at FROM applications")}
    assert rows[sent.folder.name] is not None and rows[again.folder.name] is None


def test_ever_applied_counts_even_after_closing(conn):
    conn.execute("UPDATE jobs SET status = 'closed' WHERE id = 1")
    conn.execute("INSERT INTO status_history (job_id, status, changed_at) VALUES (1, 'applied', 't')")
    assert output.was_applied(conn, 1)


def test_a_failed_build_leaves_the_earlier_folder_alone(lib, conn, tmp_path, base_pdf):
    root = tmp_path / "applications"
    first = run_pipeline(lib, conn, root, FakeClaude(lib, [["backed"]]), copying_builder(base_pdf))
    before = {p.name: p.read_bytes() for p in first.folder.iterdir()}
    with pytest.raises(TailorError):
        run_pipeline(lib, conn, root, FakeClaude(lib, [["backed"]]), lambda *_: build.Outcome(1, "xelatex failed"))
    assert {p.name: p.read_bytes() for p in first.folder.iterdir()} == before
    assert not list(root.glob(".staging-*"))


def test_an_unlinked_input_gets_a_folder_but_no_row(lib, conn, tmp_path, base_pdf):
    job = Job(description="x " * 200, source="posting.txt")
    r = pipeline.tailor(job, conn, FakeClaude(lib, [["backed"]]), copying_builder(base_pdf), lib, tmp_path / "a", log=lambda _m: None)
    assert r.folder.name.endswith("-acme-software-engineer-i") and not r.linked
    assert conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0] == 0


def test_no_questions_means_no_questions_md():
    assert output.questions_md("T", "C", {"a": [], "b": []}, ["add X"]) is None


# ---------------- job input ----------------


def test_job_input_by_id_url_and_file(conn, tmp_path):
    from tailor import jobinput

    long = "Python and React. " * 20
    conn.execute("UPDATE jobs SET description = ?, url = 'https://x.test/jobs/1' WHERE id = 1", (long,))
    assert jobinput.load("1", conn).job_id == 1
    assert jobinput.load("https://x.test/jobs/1", conn, http_get=lambda u: pytest.fail("fetched")).job_id == 1
    fetched = jobinput.load("https://y.test/a", conn, http_get=lambda u: long)
    assert fetched.job_id is None and fetched.description == long
    f = tmp_path / "jd.txt"
    f.write_text(long)
    assert jobinput.load(str(f), conn).description == long.strip()
    with pytest.raises(TailorError, match="no job with id"):
        jobinput.load("999", conn)
    with pytest.raises(TailorError, match="too short"):
        jobinput.load("https://y.test/b", conn, http_get=lambda u: "Sign in")


# ---------------- migration v8 ----------------


def test_v8_adds_applications_without_touching_jobs(tmp_path):
    path = tmp_path / "v7.db"
    raw = sqlite3.connect(path)
    for target, m in enumerate(db.MIGRATIONS[:7], start=1):
        raw.executescript(f"BEGIN;\n{m.script}\nPRAGMA user_version = {target};\nCOMMIT;")
    raw.execute("INSERT INTO statuses VALUES ('new', 'New', 1)")
    raw.execute(
        "INSERT INTO jobs (id, source, external_id, company, title, first_seen_at, last_seen_at, status_changed_at) "
        "VALUES (5, 'lever', 'a', 'Acme', 'SWE', 't', 't', 't')"
    )
    raw.commit()
    raw.close()
    update_db.update(path)
    conn = db.connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
    assert conn.execute("SELECT title FROM jobs WHERE id = 5").fetchone()[0] == "SWE"
    conn.execute("INSERT INTO applications (job_id, folder, created_at, updated_at) VALUES (5, 'applications/x', 't', 't')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO applications (job_id, folder, created_at, updated_at) VALUES (5, 'applications/x', 't', 't')")


# ---------------- review fixes: free text, answers, evidence, folder safety ----------------


@pytest.mark.parametrize(
    "text, bad",
    [
        ("Built Docker images for the dashboard", "Docker"),
        ("Tracked receivables at Freight Co", "Freight Co"),
        ("Built reports in Excel", "Excel"),
    ],
)
def test_free_text_may_not_name_unprintable_skills_or_excluded_entries(lib, text, bad):
    value = base_answer(lib)
    value["experience"][0]["bullets"][0]["text"] = text
    assert any(bad in e for e in checks.resume_errors(value, lib))
    value = base_answer(lib)
    value["summary"] = text
    assert any(bad in e for e in checks.resume_errors(value, lib))


def test_a_direct_answer_must_come_from_rules_yaml(lib):
    value = {"requirements": [], "direct_questions": [
        {"question": "On-site 5 days?", "answer": "Yes", "source": "relocation-ish"},
        {"question": "Highest degree?", "answer": "B.S.", "source": "education"},
        {"question": "Authorized?", "answer": "Made-up answer", "source": "work_authorization"},
        {"question": "Start date?", "answer": None, "source": None},
    ]}
    errors = checks.match_errors(value, lib)
    assert len(errors) == 2 and "relocation-ish" in errors[0]
    assert "'work_authorization'" in errors[1]  # only education is sent, so nothing else can be the source


def test_fact_check_evidence_must_be_real_and_backed_needs_some(lib):
    claims = [{"claim_id": "summary", "text": "x"}, {"claim_id": "bullet:a/b", "text": "y"}]
    value = {"claims": [
        {"claim_id": "summary", "verdict": "backed", "evidence": [], "problem": None, "question": None},
        {"claim_id": "bullet:a/b", "verdict": "backed", "evidence": ["made-up-id"], "problem": None, "question": None},
    ]}
    errors = pipeline._fact_check_errors(value, claims, lib)
    assert any("at least one library id" in e for e in errors) and any("made-up-id" in e for e in errors)


def test_a_folder_with_no_row_is_never_replaced(lib, conn, tmp_path, base_pdf):
    """A pasted-file run's folder (no row) that was sent must survive a run with the same name."""
    root = tmp_path / "applications"
    pasted = Job(description="x " * 200, source="jd.txt")
    first = pipeline.tailor(pasted, conn, FakeClaude(lib, [["backed"]]), copying_builder(base_pdf), lib, root, log=lambda _m: None)
    before = {p.name: p.read_bytes() for p in first.folder.iterdir()}
    again = pipeline.tailor(pasted, conn, FakeClaude(lib, [["backed"]]), copying_builder(base_pdf), lib, root, log=lambda _m: None)
    assert again.folder.name == first.folder.name + "-2"
    assert {p.name: p.read_bytes() for p in first.folder.iterdir()} == before


def test_publish_refuses_to_replace_what_isnt_this_jobs_unsent_folder(conn, tmp_path):
    root = tmp_path / "applications"
    target = root / "f"
    target.mkdir(parents=True)
    (target / "resume.pdf").write_text("sent")
    staging = root / ".staging-f"
    staging.mkdir()
    with pytest.raises(TailorError, match="refusing to replace"):
        output.publish(conn, staging, target, root, replace=True, job_id=1)  # no row for it
    with pytest.raises(TailorError, match="isn't directly inside"):
        output.publish(conn, staging, tmp_path / "elsewhere", root, replace=False, job_id=1)
    assert (target / "resume.pdf").read_text() == "sent"


def test_a_row_pointing_outside_applications_is_not_replaced(conn, tmp_path):
    root = tmp_path / "applications"
    outside = tmp_path / "somewhere-else"
    outside.mkdir()
    conn.execute(
        "INSERT INTO applications (job_id, folder, created_at, updated_at) VALUES (1, ?, 't', 't')", (str(outside),)
    )
    folder, replace, _ = output.choose_folder(conn, root, 1, "Acme", "SWE")
    assert folder.parent == root and not replace


def test_an_interrupted_swap_is_restored_not_deleted(tmp_path):
    root = tmp_path / "applications"
    (root / ".replaced-a").mkdir(parents=True)
    (root / ".replaced-a" / "resume.pdf").write_text("old")
    (root / ".replaced-b").mkdir()
    (root / "b").mkdir()
    notes = output.recover(root)
    assert (root / "a" / "resume.pdf").read_text() == "old"
    assert (root / ".replaced-b").exists() and (root / "b").exists()
    assert len(notes) == 2


def test_link_never_moves_a_folder_to_another_job(conn, tmp_path):
    conn.execute(
        "INSERT INTO jobs (id, source, external_id, company, title, first_seen_at, last_seen_at, status_changed_at) "
        "VALUES (2, 'lever', 'x2', 'Acme Corp', 'Software Engineer I', 't', 't', 't')"
    )
    folder = output.REPO_ROOT / "applications" / "test-shared-name"
    output.link(conn, 1, folder, needs_answers=False, base_score=1, tailored_score=2)
    with pytest.raises(TailorError, match="another job"):
        output.link(conn, 2, folder, needs_answers=False, base_score=1, tailored_score=2)
    assert conn.execute("SELECT job_id FROM applications").fetchone()[0] == 1


def test_fact_check_prompt_has_the_may_print_rule(lib):
    from tailor import prompts

    assert "may_print is false" in prompts.fact_check([], library.prompt_view(lib))


# ---------------- tester fixes ----------------


def test_copies_made_after_applying_stay_unsent_and_are_replaced(lib, conn, tmp_path, base_pdf):
    root = tmp_path / "applications"
    sent = run_pipeline(lib, conn, root, FakeClaude(lib, [["backed"]]), copying_builder(base_pdf))
    conn.execute("UPDATE jobs SET status = 'applied' WHERE id = 1")
    conn.execute("INSERT INTO status_history (job_id, status, changed_at) VALUES (1, 'applied', ?)", (db.utc_now(),))
    conn.commit()
    import time

    time.sleep(1.1)  # created_at has second precision
    second = run_pipeline(lib, conn, root, FakeClaude(lib, [["backed"]]), copying_builder(base_pdf))
    third = run_pipeline(lib, conn, root, FakeClaude(lib, [["backed"]]), copying_builder(base_pdf))
    assert second.folder.name == sent.folder.name + "-2"
    assert third.folder == second.folder and third.why_folder.startswith("replacing")
    rows = {Path(r["folder"]).name: r["sent_at"] for r in conn.execute("SELECT folder, sent_at FROM applications")}
    assert rows[sent.folder.name] is not None and rows[second.folder.name] is None


def test_gaps_follow_the_keyword_rules_and_arent_asked_twice(lib):
    matched = {"direct_questions": [], "requirements": [
        {"requirement": "Experience with Jest", "kind": "preferred", "status": "gap", "evidence": [], "note": "n"},
        {"requirement": "Microsoft Excel reporting", "kind": "preferred", "status": "gap", "evidence": [], "note": "n"},
        {"requirement": "Kubernetes in production", "kind": "required", "status": "gap", "evidence": [], "note": "n"},
        {"requirement": "Salesforce admin", "kind": "required", "status": "gap", "evidence": [], "note": "n"},
    ]}
    missing = [{"term": "Kubernetes", "kind": "required", "status": "ask", "skill": None, "level": None}]
    q = pipeline._questions(matched, [], missing, lib)
    gaps = q["Requirements the library doesn't cover"]
    assert len(gaps) == 1 and gaps[0].startswith("Salesforce")
    assert len(q["Keywords you might have"]) == 1


@pytest.mark.parametrize("text, term", [("REST APIs", "REST API"), ("REST API", "REST APIs"), ("unit tests", "unit test")])
def test_singular_and_plural_match(text, term):
    assert keywords.score(text, [kw(term)]).score == 100


def test_short_terms_get_no_plural():
    assert keywords.score("gos", [kw("Go")]).score == 0


def test_bad_inputs_give_one_line_errors(conn, tmp_path):
    from tailor import jobinput

    with pytest.raises(TailorError, match="can't read"):
        jobinput.load(str(tmp_path), conn)
    with pytest.raises(TailorError, match="empty"):
        jobinput.load("", conn)


def test_a_missing_db_is_not_created(tmp_path, capsys):
    from tailor import cli

    target = tmp_path / "nope" / "fresh.db"
    assert cli.main(["--job", "1", "--db", str(target)]) == 1
    assert not target.parent.exists()
    assert "no database" in capsys.readouterr().err


def test_notes_reach_prompts_only_as_limits_never_as_evidence(lib):
    from tailor import prompts

    view = library.prompt_view(lib)
    assert all("notes" not in e for e in view["jobs"] + view["projects"])
    lab = next(j for j in view["jobs"] if j["id"] == "lab")
    assert lab["limits"] == ["Unpaid; nothing shipped to users."]
    assert next(p for p in view["projects"] if p["id"] == "recipes")["limits"] == ["Unfinished."]
    check = prompts.fact_check([], view)
    assert '"limits" are never evidence' in check and "only a limit supports is not_backed" in check
    assert '"limits" are not evidence' in prompts.resume({}, {}, view)


def test_the_prompts_fit_any_tech_role_and_never_claim_its_field(lib):
    """Every kind of tech job (Dec 2026): the reader isn't told it's a software search, and neither
    the writer nor the fact check lets the job's title or field become the candidate's."""
    from tailor import prompts

    assert "junior software engineer" not in prompts.parse("Write docs.", "Acme", "Technical Writer")
    view = library.prompt_view(lib)
    assert "never call the candidate by the job's title or claim its field" in prompts.resume({}, {}, view)
    assert "a job title, field or specialism the library doesn't show" in prompts.fact_check([], view)
