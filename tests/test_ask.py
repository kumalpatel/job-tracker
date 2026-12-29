"""The word check that says whose question it is (answers/ask.py). web/tests/answers.test.ts reads the same cases."""

import json
import re
from pathlib import Path

import pytest

from answers import ask, form
from tests.conftest import load_fixture

ROOT = Path(__file__).parents[1]


@pytest.mark.parametrize("text, kind, facts", load_fixture("asks.json"))
def test_cases(text, kind, facts):
    assert ask.ask_of(text) == (kind, tuple(facts))


def test_what_a_form_says_under_a_question_can_only_make_it_his():
    assert ask.ask_of("Confirm", "I agree to arbitration.").kind == "mine"
    assert ask.ask_of("Why us?", "Please list your visa sponsorship needs.").kind == "other"


def test_the_dashboard_has_the_same_patterns():
    ts = (ROOT / "web/lib/answers-shared.ts").read_text(encoding="utf-8").replace("\\/", "/")
    flat = re.sub(r"`,\s*String\.raw`", "|", ts)
    asks = [a.removeprefix(ask.CAN + "[^?]*") for patterns, _ in ask.TOPICS.values() for a in patterns]
    for pattern in (ask.MINE, ask.NOT_NOW, ask.US, ask.NOT_A_PLACE, ask.OPEN_ENDED, ask.CAN, *asks, *(no for _, no in ask.TOPICS.values() if no)):
        assert pattern in flat, pattern
    block = ts[ts.index("const TOPICS") : ts.index("/** About the past")]
    assert re.findall(r"^  (\w+): \{", block, re.M) == list(ask.TOPICS)
    assert len(re.findall(r"/i(?=[,\]\s}])|can\(", block)) - len(re.findall(r"not: ", block)) == len(asks)


def test_the_options_a_form_gives_are_the_ones_the_dashboard_reads():
    ts = (ROOT / "web/lib/answers.ts").read_text(encoding="utf-8")
    for key in form.FormQuestion("q", choices=("a",), help="b", mine=True, many=True).options:
        assert re.search(rf"\bo\.{key}\b", ts), key
