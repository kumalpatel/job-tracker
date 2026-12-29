"""Greenhouse's public form questions, for jobs in To apply (docs/ANSWERS_PLAN.md step 9).

One GET a job, of the public job data (`…/jobs/<id>?questions=true`), through the feed's own polite fetcher.
Nothing is ever sent to a form. Left out: name, contact details, file uploads and links, which are filled in on
the form itself. Self-identification questions are marked Kumal's here; the rest are sorted by their wording
like any other (answers/ask.py).

They're `application_questions` rows with source "form". A question that's already there, pasted or read before,
keeps its row, its words and its answer, and only gains the form's choices. One that leaves the form is marked
gone, never deleted. What a form says beyond the question is in `options`, a JSON object:
{"choices": [...], "help": "...", "many": true, "mine": true, "gone": true}, each key only when it applies.
When each form was last read, and a rule about AI on it, are in `app_settings` under "greenhouse_forms".
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from job_tracker import db
from job_tracker.collectors._common import slug_path
from job_tracker.collectors.greenhouse import BASE
from job_tracker.discovery import parse_board_url
from job_tracker.fetch import FetchError, Fetcher
from job_tracker.models import html_to_text

from . import ai_rule, ask, questions

SETTING = "greenhouse_forms"
MAX_QUESTIONS = 80
MAX_CHOICES = 300
MAX_CHOICE = 200
MAX_HELP = 500

_CONTACT_FIELD = re.compile(r"^(?:(?:first|last|middle|preferred|full)_name|email|phone|resume|cover_letter|location|latitude|longitude)(?:_\w+)?\Z")
_ASKS = r"(?:(?:what(?: is|['’]s)|please (?:enter|provide|add|share)) )?(?:your )?"
_NAME_OR_CONTACT = re.compile(
    rf"^{_ASKS}(?:(?:(?:first|last|middle|full|legal|preferred|maiden|nick|given|family)(?: and |/| & | )?)+ ?)?name(?: pronunciation)?(?: ?\([^)]*\))?\Z"
    rf"|^{_ASKS}(?:e-?mail|(?:mobile |cell |home )?(?:phone|telephone)|mobile|cell)(?: (?:address|number))?\Z|^(?:street |mailing |home |postal )?address(?: line \d)?\Z|^(?:zip|postal)(?: ?code)?\Z|^emergency contact\b",
    re.IGNORECASE,
)
_SITE = r"(?:linked ?in|git ?hub|gitlab|portfolio|(?:personal )?web ?site|twitter|blog)"
_LINK = re.compile(
    rf"^(?:\(optional\) )?(?:(?:what(?: is|['’]s)|please (?:enter|provide|add|share)) )?(?:(?:a )?link to )?(?:your |my |personal )*{_SITE}(?:(?:, ?|/| / | or | and | & ){_SITE})*(?: (?:profile|url|links?|page|account|handle|username))*(?: ?\([^)]*\))?\Z|^(?:other |any |additional )*(?:urls?|links?|web ?sites?)\Z",
    re.IGNORECASE,
)
"""The whole label: "GitHub Actions experience" is a question."""
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")


@dataclass(frozen=True)
class FormQuestion:
    text: str
    required: bool = False
    choices: tuple[str, ...] = ()
    help: str = ""
    mine: bool = False
    many: bool = False
    """Takes more than one of its choices."""

    @property
    def options(self) -> dict[str, Any]:
        found = {"choices": list(self.choices), "help": self.help, "many": self.many, "mine": self.mine}
        return {k: v for k, v in found.items() if v}


def board_of(job: sqlite3.Row) -> tuple[str, str] | None:
    """(board, job id) when this job is on a public Greenhouse board: by its links, else by the board it was read from."""
    for url in (job["url"], job["apply_url"]):
        ref = parse_board_url(url)
        if ref and ref.ats == "greenhouse" and ref.job_id:
            return ref.slug, ref.job_id
    if job["ats"] == "greenhouse" and job["slug"] and str(job["external_id"]).isdigit():
        return job["slug"], str(job["external_id"])
    return None


def _one_line(value: object, limit: int) -> str:
    text = " ".join(html_to_text(value if isinstance(value, str) else "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _left_out(label: str, hint: str, types: set[str], names: set[str]) -> bool:
    label = label.rstrip(" ?:.")
    if types & {"input_file", "input_hidden"} or any(_CONTACT_FIELD.match(n) for n in names):
        return True
    if _NAME_OR_CONTACT.search(label) or re.search(r"\bpronounce your name\b", hint, re.IGNORECASE):
        return True
    return bool(types) and types <= {"input_text", "textarea"} and bool(_LINK.search(label))


def _list(value: object) -> list:
    """One field that isn't what it should be doesn't cost the whole form."""
    return value if isinstance(value, list) else []


def parse(data: object) -> list[FormQuestion]:
    """The questions worth showing, in the form's order. Raises ValueError when the data isn't a form."""
    if not isinstance(data, dict) or not isinstance(data.get("questions"), list) or not data["questions"]:
        raise ValueError("no questions in the job data")
    groups = [(q, False) for q in data["questions"]]
    for block in _list(data.get("compliance")):
        groups += [(q, True) for q in _list(block.get("questions") if isinstance(block, dict) else None)]
    about_you = data.get("demographic_questions")
    groups += [(q, True) for q in _list(about_you.get("questions") if isinstance(about_you, dict) else None)]
    out: dict[str, FormQuestion] = {}
    for q, mine in groups:
        if not isinstance(q, dict) or len(out) >= MAX_QUESTIONS:
            continue
        label = _CAMEL.sub(" ", _one_line(q.get("label"), ask.QUESTION_MAX)) if mine else _one_line(q.get("label"), ask.QUESTION_MAX)
        label = re.sub(r"\s*\*+\Z", "", label)
        whole = " ".join(html_to_text(q.get("description") if isinstance(q.get("description"), str) else "").split())
        hint = _one_line(q.get("description"), MAX_HELP)
        if hint != whole:
            # What's cut still counts: a consent at the end of a long text makes it Kumal's.
            mine = mine or ask.ask_of(label, whole).kind == "mine"
            hint += " (The rest is on the form.)"
        fields = [f for f in _list(q.get("fields")) if isinstance(f, dict)]
        # Self-identification blocks list their choices on the question itself.
        values = [v for f in fields for v in _list(f.get("values"))] or _list(q.get("answer_options"))
        types, names = {str(f.get("type")) for f in fields}, {str(f.get("name")) for f in fields}
        key = ask.question_key(label)
        if not key or key in out or (not mine and _left_out(label, hint, types, names)):
            continue
        choices = [_one_line(v.get("label"), MAX_CHOICE) for v in values if isinstance(v, dict)][:MAX_CHOICES]
        out[key] = FormQuestion(label, q.get("required") is True, tuple(dict.fromkeys(c for c in choices if c)), hint, mine, bool(choices) and ("multi_value_multi_select" in types or q.get("type") == "multi_value_multi_select"))
    return list(out.values())


def rule_in(data: dict) -> str | None:
    """A rule about AI anywhere on the form, the fields left out included, and before anything is cut."""
    texts = [f"{q.get('label') or ''}\n{html_to_text(q.get('description'))}" for q in data["questions"] if isinstance(q, dict) and isinstance(q.get("description") or "", str)]
    rules = [r for r in map(ai_rule.find_rule, texts) if r]
    strict = [r for r in rules if not r.interviews_only]
    return (strict or rules)[0].quote if rules else None


def stored_rule(conn: sqlite3.Connection, job_id: int) -> str | None:
    rule = _reads(conn).get(str(job_id), {}).get("rule")
    return rule if isinstance(rule, str) else None


def store(conn: sqlite3.Connection, job_id: int, found: Iterable[FormQuestion]) -> None:
    """Adds what's new and updates what's there. Never touches an answer, a wording, or a question he took off."""
    now = db.utc_now()
    conn.execute("BEGIN IMMEDIATE")
    with conn:
        rows = conn.execute("SELECT id, key, text, source, options FROM application_questions WHERE job_id = ? ORDER BY id", (job_id,)).fetchall()
        by_key = {r["key"]: r for r in rows}
        found = list(found)
        on_form = {by_key[k]["id"] for q in found if (k := ask.question_key(q.text)) in by_key}
        for q in found:
            options = json.dumps(q.options, ensure_ascii=False)
            # Its own words first; then one that's nearly the same and that no other question on the form is.
            row = by_key.get(ask.question_key(q.text)) or next(
                (r for r in rows if r["source"] != "form" and r["id"] not in on_form and questions.same(r["text"], q.text, q.help)), None
            )
            if row:
                on_form.add(row["id"])
                # The posting's own becomes the form's, so it stays when tailoring again words the posting's differently.
                conn.execute(
                    "UPDATE application_questions SET options = ?, required = max(required, ?), source = iif(source = 'posting', 'form', source) WHERE id = ?",
                    (options, int(q.required), row["id"]),
                )
            else:
                conn.execute(
                    "INSERT INTO application_questions (job_id, key, text, source, required, options, created_at) VALUES (?, ?, ?, 'form', ?, ?, ?)",
                    (job_id, ask.question_key(q.text), q.text, int(q.required), options, now),
                )
        for r in rows:
            if r["source"] == "form" and r["id"] not in on_form:
                conn.execute("UPDATE application_questions SET options = ? WHERE id = ?", (json.dumps({**questions.options_of(r["options"]), "gone": True}, ensure_ascii=False), r["id"]))


def _reads(conn: sqlite3.Connection) -> dict[str, dict]:
    row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (SETTING,)).fetchone()
    try:
        value = json.loads(row["value"]) if row else {}
    except ValueError:
        value = {}
    return {k: v for k, v in value.items() if isinstance(v, dict)} if isinstance(value, dict) else {}


def _remember(conn: sqlite3.Connection, job_id: int, state: str, rule: str | None = None) -> None:
    now = db.utc_now()
    conn.execute("BEGIN IMMEDIATE")
    with conn:
        reads = _reads(conn)
        # A read that failed keeps what the last good one found.
        good = {"read_at": now, "rule": rule} if state == "read" else {k: reads.get(str(job_id), {}).get(k) for k in ("read_at", "rule")}
        reads[str(job_id)] = {"state": state, "at": now, **{k: v for k, v in good.items() if v}}
        saved = {str(r[0]) for r in conn.execute("SELECT id FROM jobs WHERE status IN ('saved', 'applied', 'interviewing', 'offer')")}
        value = json.dumps({k: v for k, v in reads.items() if k in saved or k == str(job_id)})
        conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (SETTING, value, now),
        )


def saved_jobs(conn: sqlite3.Connection, unread_only: bool = False) -> list[sqlite3.Row]:
    """The jobs in To apply that are on Greenhouse: never read first, then the longest ago."""
    rows = conn.execute(
        "SELECT j.id, j.url, j.apply_url, j.ats, j.external_id, c.slug FROM jobs j LEFT JOIN companies c ON c.id = j.company_id AND c.ats = 'greenhouse' "
        "WHERE j.status = 'saved' ORDER BY j.status_changed_at, j.id"
    ).fetchall()
    reads = _reads(conn)
    rows.sort(key=lambda r: str(reads.get(str(r["id"]), {}).get("at", "")))
    return [r for r in rows if not (unread_only and str(r["id"]) in reads) and board_of(r)]


def read(conn: sqlite3.Connection, job: sqlite3.Row, fetcher: Fetcher) -> str:
    """Reads one job's form: "read", "gone" (the posting is closed) or "failed". What's stored stays in the last two."""
    rule = None
    board, job_id = board_of(job)  # type: ignore[misc]
    try:
        data = fetcher.get_json(f"{BASE}/{slug_path(board)}/jobs/{job_id}?questions=true")
        found = parse(data)
        rule = rule_in(data)
        store(conn, job["id"], found)
        state = "read"
    except FetchError as exc:
        state = "gone" if exc.status == 404 else "failed"
    except ValueError:
        state = "failed"
    _remember(conn, job["id"], state, rule)
    return state
