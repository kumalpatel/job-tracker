"""The questions one job asks, as the job page lists them (web/lib/answers.ts readQuestions), and which of them
drafting may take on by itself. A question's words are read here and sent nowhere."""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass

from tailor import output
from tailor.questions import parse

from . import ask

AT_ONCE = 20
"""As many as one press of Draft answers takes (web/lib/drafting.ts DRAFT_AT_ONCE)."""
_WORD = re.compile(r"[a-z0-9]+[+#]*")
_SMALL = frozenset("a an the and or of to in on at for with is are do does you your we our us this that it please optional required role position job currently legally".split())


def options_of(raw: str | None) -> dict:
    try:
        value = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower())) - _SMALL


def same(a: str, b: str, hint: str = "") -> bool:
    """The same question but for small words: "React" and "Angular" are two. `hint` is what the form says under `b`: people paste that too."""
    if hint and ask.question_key(a) in (ask.question_key(hint), ask.question_key(re.split(r"(?<=[?.!])\s", hint)[0])):
        return True
    x = _words(a)
    return len(x) >= 2 and x == _words(b)


@dataclass
class Asked:
    text: str
    source: str
    id: int | None = None
    help: str = ""
    choices: bool = False
    mine: bool = False
    answered: bool = False
    tried: bool = False
    """Drafting has been here: there's a draft, or a reason there's none."""

    @property
    def for_claude(self) -> str:
        return f"{self.text} ({self.help})" if self.help else self.text

    @property
    def may_draft(self) -> bool:
        return not self.mine and not self.choices and ask.ask_of(self.text, self.help).kind == "other"


def from_row(r: sqlite3.Row) -> Asked:
    o = options_of(r["options"])
    hint = o.get("help") if isinstance(o.get("help"), str) else ""
    return Asked(r["text"], r["source"], r["id"], hint, bool(o.get("choices")), o.get("mine") is True)


def _posting(conn: sqlite3.Connection, job_id: int) -> list[str]:
    row = conn.execute("SELECT folder FROM applications WHERE job_id = ? ORDER BY updated_at DESC, id DESC LIMIT 1", (job_id,)).fetchone()
    if not row:
        return []
    try:
        # An absolute folder replaces the root.
        md = (output.REPO_ROOT / row["folder"] / "questions.md").read_text(encoding="utf-8")
    except (OSError, ValueError):  # gone, or not text
        return []
    sections = parse(md)
    return [q for heading in output.BLOCKING for q in sections.get(heading, [])]


def asked(conn: sqlite3.Connection, job_id: int) -> list[Asked]:
    rows = conn.execute(
        "SELECT q.*, e.question_id IS NOT NULL AS answered, d.question_id IS NOT NULL AS tried FROM application_questions q "
        "LEFT JOIN answer_edits e ON e.question_id = q.id LEFT JOIN answer_drafts d ON d.question_id = q.id WHERE q.job_id = ? ORDER BY q.id",
        (job_id,),
    ).fetchall()
    by_key = {r["key"]: r for r in rows}
    form = [from_row(r) for r in rows if r["source"] == "form" and not r["removed_at"] and not options_of(r["options"]).get("gone")]
    out: dict[str, Asked] = {}
    for text in _posting(conn, job_id):
        key = ask.question_key(text)
        if not key or key in out:
            continue
        r = by_key.get(key)
        q = from_row(r) if r else Asked(ask.question_text(text), "posting")
        if r:
            q.answered, q.tried = bool(r["answered"]), bool(r["tried"])
        # The form asks it in its own words: those are the ones to answer.
        elif any(same(q.text, f.text, f.help) for f in form):
            continue
        out[key] = q
    for r in rows:
        if r["key"] in out or r["removed_at"] or r["source"] == "posting" or (r["source"] == "form" and options_of(r["options"]).get("gone")):
            continue
        q = from_row(r)
        q.answered, q.tried = bool(r["answered"]), bool(r["tried"])
        out[r["key"]] = q
    return list(out.values())


def to_draft(conn: sqlite3.Connection, job_id: int) -> list[Asked]:
    """Written questions nobody has answered or tried to draft yet. Never a legal or personal one, one About you
    answers, or one with set choices."""
    return [q for q in asked(conn, job_id) if not q.answered and not q.tried and q.may_draft][:AT_ONCE]


def ids(conn: sqlite3.Connection, job_id: int, wanted: list[Asked], now: str) -> list[int]:
    """Their rows' ids. A posting's question gets its row here, as it does when Kumal first touches it."""
    out = []
    with conn:
        for q in wanted:
            if q.id is None:
                key = ask.question_key(q.text)
                conn.execute("INSERT INTO application_questions (job_id, key, text, source, created_at) VALUES (?, ?, ?, 'posting', ?) ON CONFLICT(job_id, key) DO NOTHING", (job_id, key, q.text, now))
                q.id = conn.execute("SELECT id FROM application_questions WHERE job_id = ? AND key = ?", (job_id, key)).fetchone()[0]
            out.append(q.id)
    return out
