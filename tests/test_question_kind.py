"""Which of a job's questions hold a resume back (tailor/question_kind.py)."""

import json
import re
from pathlib import Path

import pytest

from tailor import output, question_kind

ROOT = Path(__file__).parents[1]
CASES = json.loads((ROOT / "tests/fixtures/question_kinds.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("question, kind", CASES)
def test_kinds(question, kind):  # web/tests/question-kind.test.ts reads the same cases
    assert question_kind.question_kind(question) == kind
    assert output.needs_answers({"Questions the job asks": [question]}) == (kind == "resume")


def test_the_dashboard_has_the_same_patterns():
    ts = (ROOT / "web/lib/question-kind.ts").read_text(encoding="utf-8")
    for name in ("PREFIX", "WRITTEN", "CONDITION", "RESUME"):
        block = re.search(rf"export const {name} =(.*?)\n(?=export|const|/\*\*|\n)", ts, re.S)
        assert block and "".join(re.findall(r"String\.raw`(.*?)`", block[1])) == getattr(question_kind, name)
