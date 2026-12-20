"""The JSON schema for each headless call's output.

Passed to `claude -p --json-schema`, and checked again with `jsonschema` on what comes back (the
CLI's own check isn't trusted alone). Ids are checked against the library separately (checks.py).
"""

from __future__ import annotations

_STR = {"type": "string"}
_NULLABLE_STR = {"type": ["string", "null"]}
_STR_LIST = {"type": "array", "items": _STR}


def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {
        "type": "object",
        "properties": props,
        "required": list(props) if required is None else required,
        "additionalProperties": False,
    }


PARSE = _obj(
    {
        "company": _NULLABLE_STR,
        "title": {"type": "string", "minLength": 1},
        "seniority": {"enum": ["entry", "junior", "mid", "senior", "unclear"]},
        "requirements": {
            "type": "array",
            "items": _obj({"text": {"type": "string", "minLength": 1}, "kind": {"enum": ["required", "preferred"]}}),
        },
        "keywords": {
            "type": "array",
            "items": _obj(
                {
                    "term": {"type": "string", "minLength": 1},
                    "kind": {"enum": ["required", "preferred", "title"]},
                    "variants": _STR_LIST,
                }
            ),
        },
        "direct_questions": _STR_LIST,
    }
)

MATCH = _obj(
    {
        "requirements": {
            "type": "array",
            "items": _obj(
                {
                    "requirement": {"type": "string", "minLength": 1},
                    "kind": {"enum": ["required", "preferred"]},
                    "status": {"enum": ["met", "partial", "gap"]},
                    "evidence": _STR_LIST,
                    "note": _STR,
                }
            ),
        },
        "direct_questions": {
            "type": "array",
            "items": _obj({"question": _STR, "answer": _NULLABLE_STR, "source": _NULLABLE_STR}),
        },
    }
)

_BULLET_PICK = _obj({"id": {"type": "string", "minLength": 1}, "text": _NULLABLE_STR})

RESUME = _obj(
    {
        "summary": {"type": "string", "minLength": 1},
        "skills": {
            "type": "array",
            "items": _obj({"group": _STR, "items": _STR_LIST}),
        },
        "experience": {
            "type": "array",
            "items": _obj({"job": _STR, "bullets": {"type": "array", "items": _BULLET_PICK}}),
        },
        "projects": {
            "type": "array",
            "items": _obj(
                {
                    "project": _STR,
                    "show": {"enum": ["summary", "bullets"]},
                    "bullets": {"type": "array", "items": _BULLET_PICK},
                }
            ),
        },
        "bullet_rank": _STR_LIST,
        "library_suggestions": _STR_LIST,
    }
)

FACT_CHECK = _obj(
    {
        "claims": {
            "type": "array",
            "items": _obj(
                {
                    "claim_id": _STR,
                    "verdict": {"enum": ["backed", "not_backed"]},
                    "evidence": _STR_LIST,
                    "problem": _NULLABLE_STR,
                    "question": _NULLABLE_STR,
                }
            ),
        }
    }
)
