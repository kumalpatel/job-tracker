"""Rebuilding resume.md from the LaTeX resume, the --sync-resume command and the out-of-date warning."""

import hashlib
import logging
import os
import shutil
import sqlite3
from pathlib import Path

import pytest

import run_feed as cli
from job_tracker import db, resume, resume_sync

from .conftest import FIXTURES, FakeEmbedder, job_state, loosen_one_job
from .test_score import conn  # noqa: F401  (a scored-feed database fixture)

TEX = FIXTURES / "resume_tex"
EXPECTED = (FIXTURES / "resume_tex_expected.md").read_text(encoding="utf-8")


@pytest.fixture
def tex(tmp_path) -> Path:
    """A copy of the LaTeX fixture, so tests can change it."""
    return Path(shutil.copytree(TEX, tmp_path / "resume_tex"))


def _set_mtime(path: Path, t: float) -> None:
    os.utime(path, (t, t))


def _snapshot(folder: Path) -> dict[str, tuple[str, float]]:
    return {
        str(p.relative_to(folder)): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime)
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


# ---------------- conversion ----------------


def test_build_matches_the_markdown_format():
    assert resume_sync.build(resume_sync.read_source(TEX)) == EXPECTED


def test_build_leaves_out_additional_experience_and_comments():
    md = resume_sync.build(resume_sync.read_source(TEX))
    assert "Barista" not in md and "Coffee Shop" not in md
    assert "comment" not in md
    assert "[your-github-url]" not in md and "github.com/alexexample/ledger" not in md


def test_build_result_scores():
    cv = resume.parse(resume_sync.build(resume_sync.read_source(TEX)))
    assert "Python" in cv.skills and "PostgreSQL" in cv.skills


def test_reading_lists_every_input_file():
    names = [p.relative_to(TEX).as_posix() for p in resume_sync.read_source(TEX).files]
    assert names[0] == "main.tex"
    assert "sections/education.tex" in names and "config/header.tex" in names


def test_unknown_command_stops_the_build(tex):
    (tex / "sections" / "projects.tex").write_text(
        "\\section{Projects}\n\\projectHeading{X}{url}{Python}\nUses \\fancything{a} here.\n", encoding="utf-8"
    )
    with pytest.raises(resume_sync.ResumeSyncError, match=r"\\fancything"):
        resume_sync.build(resume_sync.read_source(tex))


def test_project_without_a_link(tex):
    """\\projectHeadingNoLink{Name}{Stack}: the resume build uses it for a project with no repo or demo."""
    (tex / "sections" / "projects.tex").write_text(
        "\\section{Projects}\n\\projectHeadingNoLink\n  {Job Tracker}\n  {Python, SQLite}\n\nA tool.\n\n\\sectionsep\n",
        encoding="utf-8",
    )
    md = resume_sync.build(resume_sync.read_source(tex))
    assert "### Job Tracker\nPython, SQLite\n\nA tool.\n" in md


def test_unknown_section_is_left_out_with_a_warning(tex, caplog):
    with (tex / "sections" / "education.tex").open("a", encoding="utf-8") as f:
        f.write("\n\\section{Hobbies}\nClimbing.\n")
    with caplog.at_level(logging.WARNING):
        md = resume_sync.build(resume_sync.read_source(tex))
    assert "Climbing" not in md
    assert "Hobbies" in caplog.text


def test_missing_input_file_is_an_error(tex):
    (tex / "sections" / "skills.tex").unlink()
    with pytest.raises(resume_sync.ResumeSyncError, match="skills"):
        resume_sync.read_source(tex)


def test_missing_folder_is_an_error(tmp_path):
    with pytest.raises(resume_sync.ResumeSyncError, match="main.tex"):
        resume_sync.read_source(tmp_path / "nope")


def test_percent_escape_is_not_a_comment():
    assert resume_sync._strip_comments("100\\% done % gone\nnext") == "100\\% done next"


def test_write_keeps_one_backup_and_replaces_it(tmp_path):
    target = tmp_path / "resume.md"
    target.write_text("v1", encoding="utf-8")
    assert resume_sync.write(target, "v2") == tmp_path / "resume.md.bak"
    resume_sync.write(target, "v3")
    assert target.read_text() == "v3"
    assert (tmp_path / "resume.md.bak").read_text() == "v2"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["resume.md", "resume.md.bak"]


def test_write_without_an_old_file_makes_no_backup(tmp_path):
    assert resume_sync.write(tmp_path / "resume.md", "new") is None
    assert not (tmp_path / "resume.md.bak").exists()


# ---------------- out-of-date check ----------------


def test_not_stale_when_resume_is_newer(tex, tmp_path):
    md = tmp_path / "resume.md"
    md.write_text("anything", encoding="utf-8")
    for f in resume_sync.read_source(tex).files:
        _set_mtime(f, 1_000_000)
    _set_mtime(md, 2_000_000)
    assert resume_sync.staleness(tex, md) is None


def test_stale_when_latex_is_newer_and_different(tex, tmp_path):
    md = tmp_path / "resume.md"
    md.write_text(EXPECTED.replace("TrailMap", "OldName"), encoding="utf-8")
    _set_mtime(md, 1_000_000)
    warning = resume_sync.staleness(tex, md)
    assert warning and "--sync-resume" in warning and "\n" not in warning


def test_not_stale_when_latex_is_newer_but_builds_the_same(tex, tmp_path):
    md = tmp_path / "resume.md"
    md.write_text(EXPECTED, encoding="utf-8")
    _set_mtime(md, 1_000_000)  # older than every .tex
    assert resume_sync.staleness(tex, md) is None


def test_stale_check_is_silent_without_a_latex_folder(tmp_path):
    assert resume_sync.staleness(tmp_path / "nope", tmp_path / "resume.md") is None


def test_stale_when_latex_is_newer_and_broken(tex, tmp_path):
    md = tmp_path / "resume.md"
    md.write_text(EXPECTED, encoding="utf-8")
    _set_mtime(md, 1_000_000)
    (tex / "sections" / "summary.tex").write_text("\\section{Summary}\n\\weird{x}\n", encoding="utf-8")
    warning = resume_sync.staleness(tex, md)
    assert warning and "can't be synced" in warning


# ---------------- CLI ----------------


def _db_path(c) -> str:
    path = c.execute("PRAGMA database_list").fetchone()["file"]
    c.close()
    return path


class CountingEmbedder(FakeEmbedder):
    texts = 0

    def encode(self, texts):
        CountingEmbedder.texts += len(texts)
        return super().encode(texts)


def _sync(db, tex, md, answer, *extra, **kw):
    asked = []

    def confirm(q):
        asked.append(q)
        return answer

    CountingEmbedder.texts = 0
    code = cli.main(
        ["--db", db, "--resume", str(md), "--resume-source", str(tex), "--sync-resume", *extra],
        confirm=confirm,
        embedder_factory=CountingEmbedder,
        **kw,
    )
    return code, asked


def test_sync_shows_diff_asks_writes_backup_and_rescores(conn, tex, tmp_path, capsys):  # noqa: F811
    md = tmp_path / "resume.md"
    md.write_text(EXPECTED.replace("TrailMap", "OldName"), encoding="utf-8")
    before = _snapshot(tex)
    code, asked = _sync(_db_path(conn), tex, md, True)
    assert code == 0
    assert asked and "Overwrite" in asked[0]
    out = capsys.readouterr().out
    assert "-### OldName" in out and "+### TrailMap" in out
    assert md.read_text() == EXPECTED
    assert "OldName" in (tmp_path / "resume.md.bak").read_text()
    assert CountingEmbedder.texts > 0  # re-scored
    assert _snapshot(tex) == before  # the LaTeX folder is untouched


def test_sync_reapplies_the_filters_before_rescoring(conn, tex, tmp_path):  # noqa: F811
    """Like --score-only, a sync re-applies the filters before it scores (Kumal, Dec 2026)."""
    job_id = loosen_one_job(conn)
    md = tmp_path / "resume.md"
    md.write_text(EXPECTED.replace("TrailMap", "OldName"), encoding="utf-8")
    path = _db_path(conn)
    code, _ = _sync(path, tex, md, True)
    assert code == 0
    reason, score_ = job_state(path, job_id)
    assert reason.startswith("remote flag only")
    assert score_ is None  # filtered first, so it wasn't scored


def test_sync_up_to_date_does_not_refilter(conn, tex, tmp_path, capsys):  # noqa: F811
    """Nothing changed, so nothing is re-filtered or re-scored."""
    job_id = loosen_one_job(conn)
    md = tmp_path / "resume.md"
    md.write_text(EXPECTED, encoding="utf-8")
    path = _db_path(conn)
    code, asked = _sync(path, tex, md, True)
    assert code == 0 and not asked
    assert "nothing to re-filter or re-score" in capsys.readouterr().out
    assert job_state(path, job_id)[0] is None


def test_sync_refilter_failure_says_how_to_finish(conn, tex, tmp_path, monkeypatch, caplog):  # noqa: F811
    """The resume is written, the re-apply fails: nothing in the database changes, and the error
    says to run --score-only (a second sync would find the resume up to date)."""
    job_id = loosen_one_job(conn)
    md = tmp_path / "resume.md"
    md.write_text(EXPECTED.replace("TrailMap", "OldName"), encoding="utf-8")
    path = _db_path(conn)

    def busy(_conn):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(db, "reapply_rules", busy)
    with caplog.at_level(logging.ERROR):
        code, _ = _sync(path, tex, md, True)
    assert code == 1
    assert md.read_text() == EXPECTED and (tmp_path / "resume.md.bak").exists()
    assert job_state(path, job_id)[0] is None
    assert CountingEmbedder.texts == 0
    assert "run --score-only" in caplog.text


def test_sync_never_writes_a_resume_that_cant_be_scored(conn, tex, tmp_path, monkeypatch):  # noqa: F811
    md = tmp_path / "resume.md"
    md.write_text(EXPECTED.replace("TrailMap", "OldName"), encoding="utf-8")
    monkeypatch.setattr(resume_sync, "build", lambda _source: "no headings here\n")
    code, asked = _sync(_db_path(conn), tex, md, True)
    assert code == 1 and not asked
    assert "OldName" in md.read_text() and not (tmp_path / "resume.md.bak").exists()


def test_sync_answer_no_changes_nothing(conn, tex, tmp_path):  # noqa: F811
    md = tmp_path / "resume.md"
    old = EXPECTED.replace("TrailMap", "OldName")
    md.write_text(old, encoding="utf-8")
    code, asked = _sync(_db_path(conn), tex, md, False)
    assert code == 1 and asked
    assert md.read_text() == old
    assert not (tmp_path / "resume.md.bak").exists()
    assert CountingEmbedder.texts == 0


def test_sync_up_to_date_does_not_ask_or_rescore(conn, tex, tmp_path, capsys):  # noqa: F811
    md = tmp_path / "resume.md"
    md.write_text(EXPECTED, encoding="utf-8")
    code, asked = _sync(_db_path(conn), tex, md, True)
    assert code == 0 and not asked
    assert "already up to date" in capsys.readouterr().out
    assert CountingEmbedder.texts == 0
    assert resume_sync.staleness(tex, md) is None


def test_sync_creates_a_missing_resume(conn, tex, tmp_path):  # noqa: F811
    md = tmp_path / "resume.md"
    code, _ = _sync(_db_path(conn), tex, md, True)
    assert code == 0 and md.read_text() == EXPECTED


def test_sync_broken_latex_leaves_resume_alone(conn, tex, tmp_path):  # noqa: F811
    md = tmp_path / "resume.md"
    md.write_text("old", encoding="utf-8")
    (tex / "sections" / "summary.tex").write_text("\\section{Summary}\n\\weird{x}\n", encoding="utf-8")
    code, asked = _sync(_db_path(conn), tex, md, True)
    assert code == 1 and not asked
    assert md.read_text() == "old"


def test_sync_with_no_terminal_refuses(conn, tex, tmp_path, monkeypatch):  # noqa: F811
    md = tmp_path / "resume.md"
    md.write_text("old", encoding="utf-8")
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    path = _db_path(conn)
    code = cli.main(["--db", path, "--resume", str(md), "--resume-source", str(tex), "--sync-resume"])
    assert code == 1
    assert md.read_text() == "old"
    assert not (tmp_path / "resume.md.bak").exists()


@pytest.mark.parametrize("flag", ["--dry-run", "--score-only"])
def test_sync_rejects_other_modes(flag):
    assert cli.main(["--sync-resume", flag]) == 2


def test_normal_run_warns_when_stale(conn, tex, tmp_path, caplog):  # noqa: F811
    md = tmp_path / "resume.md"
    md.write_text((FIXTURES / "resume.md").read_text(encoding="utf-8"), encoding="utf-8")
    _set_mtime(md, 1_000_000)
    path = _db_path(conn)
    with caplog.at_level(logging.WARNING):
        code = cli.main(["--db", path, "--score-only", "--resume", str(md), "--resume-source", str(tex)])
    assert code == 0
    warnings = [r.getMessage() for r in caplog.records if "--sync-resume" in r.getMessage()]
    assert len(warnings) == 1
    assert md.read_text() == (FIXTURES / "resume.md").read_text(encoding="utf-8")  # not auto-synced


def test_normal_run_is_quiet_when_current(conn, tex, tmp_path, caplog):  # noqa: F811
    md = tmp_path / "resume.md"
    md.write_text(EXPECTED, encoding="utf-8")
    path = _db_path(conn)
    with caplog.at_level(logging.WARNING):
        cli.main(["--db", path, "--score-only", "--resume", str(md), "--resume-source", str(tex)])
    assert "--sync-resume" not in caplog.text


# ---------------- review fixes: nothing lost without a trace ----------------


def test_text_in_an_environment_without_items_is_kept():
    bullets, text = resume_sync._bullets_and_text(r"\begin{skillList} \textbf{Cloud:} AWS, GCP \\ \end{skillList}")
    assert bullets == [] and text == "Cloud: AWS, GCP"


def test_skill_line_in_another_form_reaches_the_resume(tex):
    (tex / "sections" / "skills.tex").write_text(
        "\\section{Skills}\n\\begin{skillList}\n  \\singleItem{Languages:}{Python}\n  \\\\\n"
        "  \\textbf{Cloud:} AWS, GCP \\\\\n\\end{skillList}\n",
        encoding="utf-8",
    )
    md = resume_sync.build(resume_sync.read_source(tex))
    assert "- **Languages:** Python" in md and "Cloud: AWS, GCP" in md


def test_line_break_with_a_length_leaves_nothing():
    assert resume_sync._inline(r"Line one \\[4pt] line two \\*[2pt] three") == "Line one line two three"


def test_item_label_is_dropped():
    assert resume_sync._bullets_and_text(r"\begin{itemize}\item[--] Did a thing\end{itemize}")[0] == ["Did a thing"]


def test_math_mode_is_an_error():
    with pytest.raises(resume_sync.ResumeSyncError, match="math"):
        resume_sync._inline(r"Cut costs by $>$10\%")
    assert resume_sync._inline(r"Saved \$5k") == "Saved $5k"


def test_comment_after_a_line_break_is_dropped():
    assert resume_sync._strip_comments("foo \\\\% private note\nbar") == "foo \\\\bar"
    assert resume_sync._strip_comments("odd \\\\\\% kept\n") == "odd \\\\\\% kept\n"


def test_section_written_in_main_tex_and_include_are_read(tex):
    main = (tex / "main.tex").read_text(encoding="utf-8")
    main = main.replace("\\input{sections/projects}", "\\include{sections/projects}")
    main = main.replace("\\end{document}", "\\section{Certifications}\nAWS CCP\n\\end{document}")
    (tex / "main.tex").write_text(main, encoding="utf-8")
    source = resume_sync.read_source(tex)
    assert "TrailMap" in resume_sync.build(source)
    assert "Certifications" in source.text  # read, then left out with a warning as an unknown section


def test_nested_input_is_followed(tex):
    (tex / "sections" / "extra.tex").write_text(
        "\\projectHeading{Nested}{url}{Go}\nA nested project.\n", encoding="utf-8"
    )
    with (tex / "sections" / "projects.tex").open("a", encoding="utf-8") as f:
        f.write("\n\\input{sections/extra}\n")
    source = resume_sync.read_source(tex)
    assert tex / "sections" / "extra.tex" in source.files
    assert "### Nested" in resume_sync.build(source)


def test_input_name_with_a_dot_gets_tex_added(tex):
    shutil.copy(tex / "sections" / "education.tex", tex / "sections" / "education.v1.2.tex")
    main = (tex / "main.tex").read_text(encoding="utf-8").replace("sections/education.tex", "sections/education.v1.2")
    (tex / "main.tex").write_text(main, encoding="utf-8")
    assert tex / "sections" / "education.v1.2.tex" in resume_sync.read_source(tex).files


def test_preamble_inputs_are_not_followed(tex):
    main = (tex / "main.tex").read_text(encoding="utf-8")
    (tex / "main.tex").write_text("\\input{glyphtounicode}\n" + main, encoding="utf-8")
    assert resume_sync.build(resume_sync.read_source(tex)) == EXPECTED


def test_heading_with_a_changed_argument_count_is_an_error(tex):
    commands = (tex / "config" / "commands.tex").read_text(encoding="utf-8")
    (tex / "config" / "commands.tex").write_text(commands.replace("{\\resumeHeading}[4]", "{\\resumeHeading}[5]"))
    with pytest.raises(resume_sync.ResumeSyncError, match="5 arguments"):
        resume_sync.build(resume_sync.read_source(tex))


def test_macro_does_not_match_a_longer_name():
    tex = "\\newcommand{\\yourNameShort}{AE}\n\\newcommand{\\yourName}{Alex Example}"
    assert resume_sync._macro(tex, "yourName") == "Alex Example"
    assert resume_sync._macro("\\newcommand\\yourName{Alex}", "yourName") == "Alex"


def test_write_keeps_the_file_mode(tmp_path):
    target = tmp_path / "resume.md"
    target.write_text("v1", encoding="utf-8")
    target.chmod(0o644)
    resume_sync.write(target, "v2")
    assert target.stat().st_mode & 0o777 == 0o644


def test_failed_write_leaves_the_resume_and_no_temp_file(tmp_path, monkeypatch):
    target = tmp_path / "resume.md"
    target.write_text("v1", encoding="utf-8")

    def broken(*a):
        raise OSError("disk full")

    monkeypatch.setattr(resume_sync.os, "replace", broken)
    with pytest.raises(OSError):
        resume_sync.write(target, "v2")
    assert target.read_text() == "v1"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["resume.md", "resume.md.bak"]


def test_stale_check_with_no_resume_says_so(tex, tmp_path):
    warning = resume_sync.staleness(tex, tmp_path / "resume.md")
    assert warning and "doesn't exist" in warning


@pytest.mark.parametrize(
    "typed, expected", [("y", True), ("yes", True), (" Y ", True), ("", False), ("n", False), ("sure", False)]
)
def test_ask_reads_y_or_yes(typed, expected, monkeypatch):
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: typed)
    assert cli._ask("Overwrite?") is expected


@pytest.mark.parametrize("error", [EOFError, KeyboardInterrupt])
def test_ask_end_of_input_or_ctrl_c_is_no(error, monkeypatch):
    def raise_(prompt):
        raise error

    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", raise_)
    assert cli._ask("Overwrite?") is False


def test_sync_with_report_prints_it(conn, tex, tmp_path, capsys):  # noqa: F811
    md = tmp_path / "resume.md"
    md.write_text("old", encoding="utf-8")
    code, _ = _sync(_db_path(conn), tex, md, True, "--report")
    assert code == 0
    assert "== Top 20 overall ==" in capsys.readouterr().out


# ---------------- tester fixes ----------------


def test_raw_percent_in_a_url_is_not_a_comment():
    tex = resume_sync._strip_comments("\\href{https://x.com/a%20b}{site} % note\nnext")
    assert resume_sync._inline(tex) == "site next"


def test_common_commands_convert():
    assert resume_sync._inline(r"\textsc{Acme} \url{https://a.io} and more\ldots{} Mesa \sep AZ") == (
        "Acme https://a.io and more... Mesa | AZ"
    )


def test_unknown_command_is_named_on_its_own(tex):
    (tex / "sections" / "summary.tex").write_text("\\section{Summary}\nHi \\fancy{x}.\n", encoding="utf-8")
    with pytest.raises(resume_sync.ResumeSyncError) as err:
        resume_sync.build(resume_sync.read_source(tex))
    assert "\\fancy" in str(err.value) and "\\fancyx" not in str(err.value)


def test_missing_heading_argument_names_the_section(tex):
    (tex / "sections" / "projects.tex").write_text("\\section{Projects}\n\\projectHeading{Oops}{x}\n", encoding="utf-8")
    with pytest.raises(resume_sync.ResumeSyncError, match="'Projects' section"):
        resume_sync.build(resume_sync.read_source(tex))


def test_summary_paragraphs_stay_apart(tex):
    (tex / "sections" / "summary.tex").write_text(
        "\\section{Summary}\nFirst Python paragraph.\n\nSecond one.\n", encoding="utf-8"
    )
    assert "## Summary\n\nFirst Python paragraph.\n\nSecond one.\n\n" in resume_sync.build(resume_sync.read_source(tex))
