"""Add one job Kumal was sent, by its link or by pasting its text (docs/ADD_JOB_PLAN.md).

    uv run python -m job_tracker.add_job --link "<link>"    # what a link gives, and whether it's here already; saves nothing
    ... | python -m job_tracker.add_job --stdin             # what the dashboard's Add a job uses: one JSON request in, one answer out

The dashboard sends its request on stdin, so a link or a posting's text is never in a command line or a log:

    {"do": "look", "link": ..., "text": ...}     → see `look`. Reads the database, never writes.
    {"do": "add", "draft": ..., "fields": ...}   → see `add`. Saves the job as New; the dashboard then moves
                                                   it to To apply with its ordinary Save, so tailoring, Undo
                                                   and the toast are the same as for any job.
    {"do": "score", "id": ...}                   → scores it (loads the model, so it takes some seconds).

Nothing here is sent to Claude, and nothing is ever deleted.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sqlite3
import sys
import uuid
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from research.pages import TooLong, at_most

from . import db, dedupe, filters, resume, score, targeting
from .discovery import posting_ref
from .models import ATS_NAMES, EMPLOYMENT_TYPES, SALARY_PERIODS, NormalizedJob, clean_title, mentions_remote, safe_url, to_utc_iso, unique_locations
from .posting import MAX_TEXT, MIN_TEXT, CantRead, Posting, parse_pay, pay_text, plain_link, read_link, read_text, tidy_link

log = logging.getLogger(__name__)

VISIBLE = """(j.status != 'new' OR j.id IN (SELECT job_id FROM added_jobs)
    OR (j.duplicate_of IS NULL AND j.excluded_reason IS NULL AND j.listing_closed_at IS NULL AND j.role_family IS NOT NULL
        AND EXISTS (SELECT 1 FROM job_scores s WHERE s.job_id = j.id AND s.score IS NOT NULL)))"""
"""The jobs the dashboard shows (web/lib/db.ts VISIBLE; a test keeps the two the same)."""

OVER = ("skipped", "closed")
"""A new posting of a job in one of these may be added again, with its label (SPEC.md, reposts)."""


@dataclass(frozen=True)
class Existing:
    kind: Literal["have", "stored", "repost"]
    """have: you can see it, so go there. stored: a run found it, but it's hidden; adding uses that record.
    repost: a new posting of a job you skipped or closed; it can be added, with its label."""
    id: int
    exact: bool = False
    """The very same posting (its number, or its link), not one that looks the same."""


LOOK_S = 60.0
"""The most a look may take, however slowly a site answers."""


# ---------------- Is it here already? ----------------


def _row(conn: sqlite3.Connection, job_id: int) -> sqlite3.Row:
    return conn.execute(f"SELECT j.*, {VISIBLE} AS visible FROM jobs j WHERE j.id = ?", (job_id,)).fetchone()


def _settle(conn: sqlite3.Connection, job_id: int, *, exact: bool) -> Existing | None:
    """What a stored record means for adding it: its canonical copy, or the job it's a repost of."""
    row = _row(conn, job_id)
    for _ in range(5):
        if row["duplicate_of"] is None or row["status"] != "new":
            break
        row = _row(conn, row["duplicate_of"])
    if row["visible"]:
        if row["status"] == "new" and row["repost_of"] is not None:
            earlier = _row(conn, row["repost_of"])
            if earlier["status"] not in ("new", *OVER):
                return Existing("have", earlier["id"])
        return Existing("have", row["id"], exact)
    if row["listing_closed_at"] is not None and not exact:
        return None  # a new posting of a job that's over
    return Existing("stored", row["id"], exact)


def find_by_link(conn: sqlite3.Connection, link: str | None, ref: tuple[str, str] | None = None) -> Existing | None:
    """The stored job this link (or a posting's own number) names, without opening anything."""
    found: list[int] = []
    for source, own in {r for r in (ref, posting_ref(link)) if r}:
        if source == "workday":
            # "-1", "-2" are the same number posted twice: told apart, so only the exact one counts.
            own = own.lower()
        found += [r[0] for r in conn.execute("SELECT id FROM jobs WHERE source = ? AND external_id = ? COLLATE NOCASE", (source, own))]
    if link and not found:
        plain = plain_link(link)
        own = conn.execute("SELECT id FROM jobs WHERE source = 'added' AND external_id = ?", (plain,)).fetchone()
        if own:  # read from this very page before
            return _settle(conn, own[0], exact=True)
        ways = {w for p in (plain, link.strip()) for w in (p, f"{p}/", p.replace("https://", "http://", 1), p.replace("http://", "https://", 1))}
        marks = ", ".join("?" for _ in ways)
        rows = conn.execute(
            f"SELECT id FROM jobs WHERE url IN ({marks}) OR apply_url IN ({marks}) UNION SELECT job_id FROM added_jobs WHERE link IN ({marks})",
            (*ways, *ways, *ways),
        )
        ids = [r[0] for r in rows]
        settled = {(s.kind, s.id): s for i in ids if (s := _settle(conn, i, exact=True))}
        # A company's general "apply here" link can be on many jobs: then it names none of them.
        return next(iter(settled.values())) if len(settled) == 1 else None
    return next((s for i in found if (s := _settle(conn, i, exact=True))), None)


def find_existing(conn: sqlite3.Connection, posting: Posting, link: str | None) -> Existing | None:
    """By its own number or link, then by company, title and place, as the daily run matches copies.
    `exact` is false when it only looks the same: you decide (two openings can have the same title)."""
    job = posting.job
    if hit := find_by_link(conn, link, (job.source, job.external_id) if job.ats else None):
        # A link given with pasted text can be a company's general careers page, so the title must agree too.
        if posting.how != "text" or dedupe.same_title(_row(conn, hit.id)["title"], job.title):
            return hit
        if hit.kind == "have":
            return replace(hit, exact=False)
    if job.ats and job.url and job.url != link and (hit := find_by_link(conn, job.url)) and dedupe.same_title(_row(conn, hit.id)["title"], job.title):
        return hit
    if not job.company or not job.title:
        return None
    now = db.utc_now()
    new = dedupe.Record(
        id=0, source=job.source, ats=job.ats, external_id=job.external_id, company=job.company, title=job.title,
        locations=job.locations, remote=job.remote, apply_url=job.apply_url, status="new", status_changed_at=now,
        first_seen_at=now, posted_at=job.posted_at, company_slug=posting.board if job.ats else None, added=True, link=link,
    )  # fmt: skip
    copies = {r[0] for r in conn.execute("SELECT id FROM jobs WHERE duplicate_of IS NOT NULL AND status = 'new'")}
    same = dedupe.find_same(new, (r for r in db.sort_records(conn) if r.id not in copies))
    if same is None:
        return None
    record, repost = same
    if not (job.locations or job.remote):
        # An unknown place matches the same title in any city: worth asking about, never enough to decide.
        settled = _settle(conn, record.id, exact=False)
        return settled if settled and settled.kind == "have" else None
    if record.acted and repost and record.status in OVER:
        return Existing("repost", record.id)
    return _settle(conn, record.id, exact=False)


# ---------------- Look ----------------


def look(conn: sqlite3.Connection, link: str | None, text: str | None = None, *, read: Callable[..., Posting] = read_link) -> dict[str, Any]:
    """What a link or pasted text gives. Only reads. {"state": ...}:

    have      id: you can already see this job; go to it
    cant      why: see posting.Why
    found     fields (what the boxes show), flags, hidden (why the filters would hide it, or null),
              guessed, repost (true: a new posting of a job you skipped or closed), similar (the id of a job you
              can see that looks the same, or null), and `draft`, which `add` takes back
    """
    try:
        if text is not None and text.strip():
            posting = read_text(text, link)
            url = posting.job.url
        else:
            url = tidy_link(link or "")
            known = find_by_link(conn, url)
            if known and known.kind == "have":
                return {"state": "have", "id": known.id}
            try:
                posting = read(url, board_of_site=lambda host: _board_of(conn, host))
            except CantRead as exc:
                # A run stored it, and the filters hid it: what it read then will do, unless it's gone.
                if known is None or exc.why == "gone" or _row(conn, known.id)["listing_closed_at"] is not None:
                    raise
                posting = _stored(conn, known.id)
    except CantRead as exc:
        return {"state": "cant", "why": exc.why}
    existing = find_existing(conn, posting, url)
    similar = existing.id if existing and existing.kind == "have" else None
    if existing and similar and existing.exact:
        return {"state": "have", "id": existing.id}
    job = posting.job
    outcome = _evaluate(conn, job)
    return {
        "state": "found",
        "fields": form_of(job),
        "flags": _flags(conn, job, outcome),
        "hidden": outcome.excluded_reason,
        "guessed": list(posting.guessed),
        "similar": similar,
        "repost": existing is not None and existing.kind == "repost",
        "draft": {**asdict(replace(posting, job=replace(job, extra={}))), "link": url},
    }


def _board_of(conn: sqlite3.Connection, host: str) -> str | None:
    """The Greenhouse board whose jobs live on this site, when it's one a run reads."""
    if not host or host.endswith("greenhouse.io") or any(c in host for c in "%_"):
        return None
    rows = conn.execute(
        "SELECT DISTINCT c.slug FROM jobs j JOIN companies c ON c.id = j.company_id WHERE j.source = 'greenhouse' AND j.url LIKE ? LIMIT 2",
        (f"https://{host}/%",),
    ).fetchall()
    return rows[0][0] if len(rows) == 1 else None


def _stored(conn: sqlite3.Connection, job_id: int) -> Posting:
    r = _row(conn, job_id)
    if len(r["description"] or "") < MIN_TEXT:
        raise CantRead("no_data")
    job = NormalizedJob(**{f: r[f] for f in _PLAIN}, locations=tuple(json.loads(r["locations"])), remote=bool(r["remote"]))
    slug = conn.execute("SELECT slug FROM companies WHERE id = ?", (r["company_id"],)).fetchone()
    on_board = bool(r["ats"] and slug)
    return Posting(job, r["ats"] if on_board else "text", slug[0] if on_board else None, checkable=on_board and r["ats"] != "workday")


_PLAIN = (
    "source", "ats", "external_id", "company", "title", "employment_type", "salary_min", "salary_max",
    "salary_currency", "salary_period", "posted_at", "url", "apply_url", "description",
)  # fmt: skip


def form_of(job: NormalizedJob) -> dict[str, str]:
    """The five things you can correct, as text."""
    places = list(job.locations)
    if job.remote and not mentions_remote(*places):
        places.append("Remote")
    return {
        "title": job.title,
        "company": job.company,
        "location": "; ".join(places),
        "pay": pay_text(job.salary_min, job.salary_max, job.salary_currency, job.salary_period),
        "description": job.description,
    }


def _evaluate(conn: sqlite3.Connection, job: NormalizedJob) -> filters.FilterResult:
    return filters.evaluate(
        title=job.title, employment_type=job.employment_type, locations=job.locations, remote=job.remote,
        description=job.description, targeting=targeting.load(conn),
    )  # fmt: skip


def _flags(conn: sqlite3.Connection, job: NormalizedJob, outcome: filters.FilterResult) -> list[str]:
    """The same flags its card will show. They need no model, only the resume's skills."""
    row = score.JobRow(
        0, job.title, job.company, outcome.role_family, job.locations, job.remote, job.employment_type, job.salary_min, job.salary_max,
        job.posted_at, db.utc_now(), job.description, outcome.move_for, added=True,
    )  # fmt: skip
    try:
        cv = resume.load(_resume_path(conn))
        match = score.match_from(score.skills.find_skills(score.skill_text(row), cv.vocabulary), cv)
    except resume.ResumeError:
        match = score.SkillMatch((), (), 0.0)
    found = score.adjustments(row, match, datetime.now(UTC), targeting.load(conn))
    return [a.flag for a in sorted((a for a in found if a.flag), key=lambda a: a.points) if a.flag]


def _resume_path(conn: sqlite3.Connection) -> Path:
    """The resume next to this database."""
    file = conn.execute("PRAGMA database_list").fetchone()["file"]
    return Path(file).parent / "resume.md" if file else resume.DEFAULT_RESUME_PATH


# ---------------- Add ----------------


class Invalid(Exception):
    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


def _draft(raw: Any) -> tuple[Posting, str | None]:
    """The draft `look` gave, back from the dashboard: every value checked again."""
    try:
        j = raw["job"]
        text = lambda k, most=300: v[:most] if isinstance(v := j.get(k), str) and v.strip() else None  # noqa: E731
        number = lambda k: float(v) if isinstance(v := j.get(k), (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None  # noqa: E731
        ats = j.get("ats") if j.get("ats") in ATS_NAMES else None
        source = ats or ("indeed" if j.get("source") == "indeed" else "added")
        job = NormalizedJob(
            source=source, ats=ats, external_id=text("external_id", 2000) or "", company=text("company") or "", title=text("title") or "",
            locations=unique_locations(list(j.get("locations") or [])[:30]), remote=j.get("remote") is True,
            employment_type=j["employment_type"] if j.get("employment_type") in EMPLOYMENT_TYPES else "unknown",
            salary_min=number("salary_min"), salary_max=number("salary_max"), salary_currency=text("salary_currency", 10),
            salary_period=j["salary_period"] if j.get("salary_period") in SALARY_PERIODS else None,
            posted_at=to_utc_iso(j.get("posted_at")), url=safe_url(j.get("url")), apply_url=safe_url(j.get("apply_url")),
            description=text("description", MAX_TEXT) or "",
        )  # fmt: skip
        how = raw["how"] if raw["how"] in (*ATS_NAMES, "page", "text") else "text"
        board = raw.get("board")
        posting = Posting(
            job, how, board[:200] if isinstance(board, str) else None, ends_at=to_utc_iso(raw.get("ends_at")), checkable=raw.get("checkable") is True
        )
        return posting, safe_url(raw.get("link"))
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise Invalid("link", "Look it up again.") from exc


def _corrected(job: NormalizedJob, fields: dict[str, Any]) -> tuple[NormalizedJob, list[str]]:
    """The job with what you typed, and which fields you changed."""
    before = form_of(job)
    typed = {k: fields[k].strip() if isinstance(fields.get(k), str) else before[k] for k in db.EDITABLE}
    changed = [k for k in db.EDITABLE if typed[k] != before[k].strip()]
    title, company = clean_title(typed["title"][:300]), clean_title(typed["company"][:200])
    if not title:
        raise Invalid("title", "Add the job's title.")
    if not company:
        raise Invalid("company", "Add the company's name.")
    if len(typed["description"]) < MIN_TEXT:
        raise Invalid("description", "That's too short to tailor from. Paste the whole posting.")
    job = replace(job, title=title, company=company, description=typed["description"][:MAX_TEXT])
    if "location" in changed:
        places = unique_locations(typed["location"].split(";"))
        job = replace(job, locations=places, remote=mentions_remote(*places))
    if "pay" in changed:
        pay = parse_pay(typed["pay"]) if typed["pay"] else (None, None, None, None)
        if pay is None:
            raise Invalid("pay", "Write the pay like $85k–$105k or $40/hour, or leave it empty.")
        job = replace(job, salary_min=pay[0], salary_max=pay[1], salary_currency=pay[2], salary_period=pay[3])
    return job, changed


def add(conn: sqlite3.Connection, draft: Any, fields: Any, anyway: int | None = None) -> dict[str, Any]:
    """Save it as a New job of yours, in one transaction. {"state": "added", "id"} | {"state": "have", "id"} |
    {"state": "similar", "id"} | {"state": "invalid", "field", "message"}. A record a run already stored is
    used, never copied. `anyway`: the look-alike you saw and said is another job."""
    try:
        posting, link = _draft(draft)
        job, changed = _corrected(posting.job, fields if isinstance(fields, dict) else {})
    except Invalid as exc:
        return {"state": "invalid", "field": exc.field, "message": str(exc)}
    now = db.utc_now()
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        # Looked for again: something may have been added or found since, and you may have corrected the title.
        existing = find_existing(conn, replace(posting, job=job), link)
        if existing and existing.kind == "have" and (existing.exact or existing.id != anyway):
            return {"state": "have" if existing.exact else "similar", "id": existing.id}
        company_id = None
        if posting.board and job.ats:
            row = db.find_company(conn, job.ats, posting.board)
            company_id = row["id"] if row else None
        if existing and existing.kind == "stored":
            job_id = existing.id
            job = _onto_stored(_row(conn, job_id), job, changed, exact=existing.exact)
        else:
            job_id = None
            if posting.how == "text" or not job.external_id:
                job = replace(job, external_id=f"text:{uuid.uuid4().hex}")
        outcome = _evaluate(conn, job)
        columns = {
            **{k: v for k, v in db.job_fields(job).items() if job_id is None or k not in ("source", "ats", "external_id")},
            "role_family": outcome.role_family,
            "excluded_reason": outcome.excluded_reason,
            "flags": json.dumps(list(outcome.flags)),
            "move_for": outcome.move_for,
            "duplicate_of": None,
            "repost_of": existing.id if existing and existing.kind == "repost" else None,
            "missed_runs": 0,
            "listing_closed_at": None,
            "closed_reason": None,
        }
        if job_id is None:
            columns |= {"company_id": company_id, "first_seen_at": now, "last_seen_at": now, "status": "new", "status_changed_at": now}
            cur = conn.execute(f"INSERT INTO jobs ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})", tuple(columns.values()))
            job_id = int(cur.lastrowid or 0)
            conn.execute("INSERT INTO status_history (job_id, status, changed_at, note) VALUES (?, 'new', ?, 'added by you')", (job_id, now))
        else:
            conn.execute(f"UPDATE jobs SET {', '.join(f'{k} = ?' for k in columns)} WHERE id = ?", (*columns.values(), job_id))
        conn.execute(
            "INSERT INTO added_jobs (job_id, added_at, link, how, board, edited, ends_at, checkable) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (job_id, now, link, posting.how, posting.board, json.dumps(changed), posting.ends_at, int(posting.checkable)),
        )
        db.bump_write_counter(conn)
    return {"state": "added", "id": job_id}


def _onto_stored(row: sqlite3.Row, job: NormalizedJob, changed: Sequence[str], *, exact: bool) -> NormalizedJob:
    """A hidden record a run stored, with what was read now (the very same posting) or only what you
    corrected (one that looks the same: its own details stay, except a description it never had)."""
    if exact:
        return job
    take = set(changed) | ({"description"} if len(row["description"] or "") < MIN_TEXT else set())
    new = db.job_fields(job)
    kept = {f: row[f] for f in _PLAIN} | {"locations": row["locations"], "remote": row["remote"]}
    kept |= {column: new[column] for name in take for column in db.EDITABLE[name]}
    return NormalizedJob(**{**kept, "locations": tuple(json.loads(kept["locations"])), "remote": bool(kept["remote"])})  # type: ignore[arg-type]


# ---------------- Command line ----------------


def _read_only(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    db.check_version(conn)
    return conn


def handle(request: Any, db_path: str | Path, *, make_embedder: Callable[[], score.Embedder] | None = None) -> dict[str, Any]:
    if not isinstance(request, dict):
        return {"state": "error"}
    if request.get("do") == "look":
        conn = _read_only(db_path)
        try:
            text = lambda k: v if isinstance(v := request.get(k), str) else None  # noqa: E731
            with at_most(LOOK_S):
                return look(conn, text("link"), text("text"))
        except TooLong:
            return {"state": "cant", "why": "no_answer"}
        finally:
            conn.close()
    conn = db.connect(db_path)
    try:
        if request.get("do") == "add":
            return add(conn, request.get("draft"), request.get("fields"), request.get("anyway"))
        if request.get("do") == "score" and isinstance(request.get("id"), int):
            score.quiet_model_logs()
            scored = score.score_added(conn, request["id"], resume.load(_resume_path(conn)), (make_embedder or score.default_embedder)())
            return {"state": "scored", "score": scored.score} if scored else {"state": "error"}
        return {"state": "error"}
    finally:
        conn.close()


CANT = {
    "not_a_link": "That doesn't look like a link.",
    "linkedin": "The tracker doesn't open LinkedIn. Paste the job's text instead.",
    "indeed": "The tracker doesn't open Indeed. Paste the job's text instead.",
    "whole_board": "That's a company's whole job list. Paste the link to one job.",
    "refused": "This site doesn't allow reading. Paste the job's text instead.",
    "no_data": "Couldn't find the job's details on this page. Paste the text instead.",
    "gone": "This posting isn't there any more.",
    "no_answer": "The site didn't answer. Try again, or paste the text.",
    "too_short": "That's too short to tailor from. Paste the whole posting.",
}


def _say(answer: dict[str, Any]) -> list[str]:
    if answer["state"] == "have":
        return [f"You already have this: job {answer['id']}"]
    if answer["state"] == "cant":
        return [CANT[answer["why"]]]
    f = answer["fields"]
    lines = [f["title"] or "(no title)", " · ".join(v for v in (f["company"], f["location"], f["pay"]) if v), f"{len(f['description']):,} characters of posting text"]
    if answer["similar"]:
        lines.append(f"You may already have this: job {answer['similar']}")
    lines += [f"! {flag}" for flag in answer["flags"]]
    if answer["hidden"]:
        lines.append(f"Your filters would hide this: {answer['hidden']}")
    if answer["repost"]:
        lines.append("A new posting of a job you skipped or closed.")
    return [*lines, "Nothing was saved."]


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m job_tracker.add_job", description="Look at one job by its link. Saves nothing.")
    way = p.add_mutually_exclusive_group(required=True)
    way.add_argument("--link", help="the job's link")
    way.add_argument("--stdin", action="store_true", help="one JSON request from the dashboard")
    p.add_argument("--db", default=str(db.DEFAULT_DB_PATH), help="SQLite file (default: data/job_tracker.db)")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s", stream=sys.stderr)
    try:
        if args.link:
            print("\n".join(_say(handle({"do": "look", "link": args.link}, args.db))))
            return 0
        print(json.dumps(handle(json.load(sys.stdin), args.db)))
        return 0
    except (sqlite3.Error, db.SchemaMismatch, resume.ResumeError, OSError, ValueError) as exc:
        busy = isinstance(exc, sqlite3.OperationalError) and "locked" in str(exc)
        print(f"add_job: {type(exc).__name__}{': ' + str(exc) if args.link else ''}", file=sys.stderr)
        if args.stdin:
            print(json.dumps({"state": "busy" if busy else "error"}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
