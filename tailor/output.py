"""The job's output folder, its files, questions.md, and its link in the database.

    applications/<YYYY-MM-DD>-<company>-<role>/
        resume.yaml          the picks file the PDF was built from
        resume.pdf           one page
        match.json           requirement -> evidence or gap, plus what the fact check caught
        keyword_match.json   base vs tailored keyword match, hits and misses
        questions.md         only when something needs Kumal's answer

Everything is written to a staging folder first and moved into place only when the run worked, so
a failed run never leaves a half-written folder or touches an earlier one.

Replacing is the exception, never the default. A folder is replaced only when it is this job's
own unsent folder (its row in `applications` says so). Anything else already on disk (a sent
folder, another job's, or one with no row at all, like a pasted-file run's) is left alone and the
new folder gets a -2, -3 suffix.

Sent folders (TAILORING_SPEC.md §4): once the job is applied (its status is applied, interviewing
or offer now, or it was ever applied), its folders are "what I sent" and are never written again.

One tailor run at a time holds `applications/.tailor.lock` from choosing the folder to linking it,
so two runs never pick, stage or build the same folder.
"""

from __future__ import annotations

import fcntl
import shutil
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from job_tracker.db import utc_now

from .claude import TailorError
from .library import slug
from .question_kind import changes_resume

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_APPLICATIONS = REPO_ROOT / "applications"
SENT_STATUSES = ("applied", "interviewing", "offer")


@contextmanager
def run_lock(root: Path) -> Iterator[None]:
    """Hold the applications folder's lock (waits for another tailor run to finish)."""
    root.mkdir(parents=True, exist_ok=True)
    with open(root / ".tailor.lock", "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def applied_at(conn: sqlite3.Connection, job_id: int) -> str | None:
    """When the job was first applied (or later), "" if it is but the history doesn't say when,
    None if it never was."""
    row = conn.execute(
        "SELECT MIN(changed_at) FROM status_history WHERE job_id = ? AND status IN ('applied', 'interviewing', 'offer')",
        (job_id,),
    ).fetchone()
    if row and row[0]:
        return row[0]
    status = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return "" if status and status["status"] in SENT_STATUSES else None


def was_applied(conn: sqlite3.Connection, job_id: int) -> bool:
    return applied_at(conn, job_id) is not None


def rel(folder: Path) -> str:
    """The folder as the `applications` table stores it (relative to the repo when inside it)."""
    try:
        return str(folder.resolve().relative_to(REPO_ROOT))
    except ValueError:
        return str(folder.resolve())


def _from_row(value: str) -> Path:
    folder = Path(value)
    return folder if folder.is_absolute() else REPO_ROOT / folder


def _inside(folder: Path, root: Path) -> bool:
    return folder.resolve().parent == root.resolve()


def _row(conn: sqlite3.Connection, folder: Path) -> sqlite3.Row | None:
    return conn.execute("SELECT job_id, sent_at FROM applications WHERE folder = ?", (rel(folder),)).fetchone()


def choose_folder(
    conn: sqlite3.Connection, root: Path, job_id: int | None, company: str, title: str, today: date | None = None
) -> tuple[Path, bool, str]:
    """(folder, replace, why) for this run. Locks the job's folders first if it has been applied.
    `replace` is True only for this job's own unsent folder."""
    if job_id is not None:
        applied = applied_at(conn, job_id)
        if applied is not None:
            # What existed when you applied is what you sent. A copy made after that stays
            # unsent, so tailoring again replaces it instead of piling up -2, -3, -4.
            with conn:
                if applied:
                    conn.execute(
                        "UPDATE applications SET sent_at = ? WHERE job_id = ? AND sent_at IS NULL AND created_at <= ?",
                        (applied, job_id, applied),
                    )
                elif not conn.execute(
                    "SELECT 1 FROM applications WHERE job_id = ? AND sent_at IS NOT NULL", (job_id,)
                ).fetchone():
                    conn.execute(
                        "UPDATE applications SET sent_at = ? WHERE job_id = ? AND sent_at IS NULL", (utc_now(), job_id)
                    )
        row = conn.execute(
            "SELECT folder FROM applications WHERE job_id = ? AND sent_at IS NULL ORDER BY updated_at DESC, id DESC LIMIT 1",
            (job_id,),
        ).fetchone()
        if row:
            folder = _from_row(row["folder"])
            if _inside(folder, root):
                return folder, folder.exists(), "replacing this job's unsent folder"
    name = f"{(today or date.today()).isoformat()}-{slug(company, 30)}-{slug(title, 50)}"
    folder = root / name
    n = 2
    while folder.exists() or (folder.parent / f".replaced-{folder.name}").exists():
        folder = root / f"{name}-{n}"
        n += 1
    return folder, False, "new folder"


def recover(root: Path) -> list[str]:
    """Undo a swap a crashed run left half done: `.replaced-X` is the old folder X. Put it back if X
    is missing; if both exist, keep both and say so (never delete either)."""
    notes = []
    if not root.is_dir():
        return notes
    for old in sorted(root.glob(".replaced-*")):
        target = root / old.name.removeprefix(".replaced-")
        if not target.exists():
            old.rename(target)
            notes.append(f"restored {target.name} from an interrupted run")
        else:
            notes.append(f"left {old.name} alone (an interrupted run's old copy of {target.name}); remove it once you've checked it")
    return notes


def staging_for(folder: Path) -> Path:
    staging = folder.parent / f".staging-{folder.name}"
    if staging.exists():
        shutil.rmtree(staging)  # a crashed run's scratch; we hold the lock, so it isn't anyone's live work
    staging.mkdir(parents=True)
    return staging


def publish(conn: sqlite3.Connection, staging: Path, folder: Path, root: Path, *, replace: bool, job_id: int | None) -> None:
    """Move the finished staging folder into place. Replaces `folder` only when told to, and only
    after checking again that it's inside `root`, this job's, and unsent."""
    if not _inside(folder, root):
        raise TailorError(f"refusing to write {folder}: it isn't directly inside {root}")
    if not folder.exists():
        staging.rename(folder)
        return
    row = _row(conn, folder)
    if not (replace and row and row["job_id"] == job_id and row["sent_at"] is None):
        raise TailorError(f"refusing to replace {folder}: it isn't this job's unsent folder")
    old = folder.parent / f".replaced-{folder.name}"
    folder.rename(old)
    staging.rename(folder)
    shutil.rmtree(old)


def link(
    conn: sqlite3.Connection, job_id: int, folder: Path, *, needs_answers: bool, base_score: int, tailored_score: int
) -> None:
    now = utc_now()
    with conn:
        cur = conn.execute(
            """INSERT INTO applications (job_id, folder, created_at, updated_at, needs_answers,
                                         keyword_match_base, keyword_match_tailored)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(folder) DO UPDATE SET updated_at = excluded.updated_at,
                   needs_answers = excluded.needs_answers,
                   keyword_match_base = excluded.keyword_match_base,
                   keyword_match_tailored = excluded.keyword_match_tailored
               WHERE applications.job_id = excluded.job_id AND applications.sent_at IS NULL""",
            (job_id, rel(folder), now, now, int(needs_answers), base_score, tailored_score),
        )
        if cur.rowcount != 1:
            raise TailorError(f"{folder} is already linked to another job or was sent; its row was not changed")


BLOCKING = ("Questions the job asks",)
"""The questions.md sections that can make a resume Needs answers (Kumal, Dec 2026). Every other one is
a suggestion: the resume is Ready without it. web/lib/tailor-shared.ts BLOCKING_SECTIONS is the same
list; a test keeps them equal."""


def needs_answers(sections: dict[str, list[str]]) -> bool:
    """Only a question whose answer could change the resume counts (question_kind.py). A condition, a
    form question or one about the company is for the application: the resume is Ready."""
    return any(changes_resume(q) for heading in BLOCKING for q in sections.get(heading) or [])


def questions_md(title: str, company: str, sections: dict[str, list[str]], suggestions: list[str]) -> str | None:
    """questions.md, or None when there's nothing to ask (library additions alone don't make one)."""
    if not any(sections.values()):
        return None
    if needs_answers(sections):
        intro = "The job asks things only you can answer; answer those before you apply. Anything else below is a suggestion."
    elif any(sections.get(heading) for heading in BLOCKING):
        intro = "This resume is ready. What the job asks is for the application itself; anything else below is a suggestion."
    else:
        intro = "This resume is ready. Everything below is a suggestion."
    lines = [f"# Questions: {title} at {company}", "", f"{intro} Nothing below was guessed or filled in.", ""]
    for heading, items in sections.items():
        if items:
            lines += [f"## {heading}", "", *[f"- [ ] {q}" for q in items], ""]
    if suggestions:
        lines += [
            "## Library additions to consider",
            "",
            "Only add these if they're true. The tailor step never writes to the library.",
            "",
            *[f"- {s}" for s in suggestions],
            "",
        ]
    return "\n".join(lines)
