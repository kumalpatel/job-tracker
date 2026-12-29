"""Employers with a rule about candidates using AI (answers/ai_rule.py); web/tests/drafting.test.ts reads the same cases."""

import json
import re
from pathlib import Path

import pytest

from answers import ai_rule

ROOT = Path(__file__).parents[1]
CASES = json.loads((ROOT / "tests/fixtures/ai_rules.json").read_text(encoding="utf-8"))
POSTINGS = json.loads((ROOT / "tests/fixtures/ai_rule_postings.json").read_text(encoding="utf-8"))


def covers(rule):
    return None if rule is None else "interviews" if rule.interviews_only else "applying"


@pytest.mark.parametrize("text, what", CASES)
def test_cases(text, what):
    rule = ai_rule.find_rule(f"About us\nWe make things. {text}\nBenefits")
    assert covers(rule) == what
    assert rule is None or rule.quote == text


@pytest.mark.parametrize("name, text, what", POSTINGS)
def test_a_whole_posting(name, text, what):
    assert covers(ai_rule.find_rule(f"About us\n{text}\nBenefits")) == what


def test_who_gets_only_points():
    assert ai_rule.points_only("Anthropic, PBC", "No mention.")  # known without the posting saying so
    assert not ai_rule.points_only("Acme", "No mention.")
    assert not ai_rule.points_only("Acme", "AI tools are not permitted during interviews.")
    assert ai_rule.points_only("Acme", "AI tools are not permitted during interviews.", ["Do you confirm you did not use AI to write these answers? Applications written with AI will be rejected."])


def test_the_dashboard_has_the_same_patterns():
    ts = (ROOT / "web/lib/ai-rule.ts").read_text(encoding="utf-8")
    for name in ("AI", "WHO", "POLICY", "BAN", "NOT_ONE", "INTERVIEWS", "APPLYING", "WHY_OR_ELSE", "ASIDE", "USE", "THEIRS", "WELCOME"):
        block = re.search(rf"^const {name} =(.*?)(?=^const|^export|^/\*\*|^\n)", ts, re.S | re.M)
        assert block and "".join(re.findall(r"String\.raw`(.*?)`", block[1])) == getattr(ai_rule, name), name
    assert set(re.findall(r'^  "?([\w ]+)"?: \{ url:', ts, re.M)) == set(ai_rule.KNOWN)


def test_every_way_the_tester_reached_past_interviews():
    for text in (
        "Candidates are not permitted to use AI at any point, including during interviews.",
        "Please do not use AI when answering these questions or during interviews.",
        "AI tools are not permitted during live interviews, or in any material you send us.",
        "Candidates may not use AI tools during interviews; written work must be your own.",
        "Do not use AI during interviews. Do not use AI for the essay questions.",
        "Please refrain from using AI in interviews. Submissions written by ChatGPT are discarded.",
    ):
        rule = ai_rule.find_rule(text)
        assert rule and not rule.interviews_only, text
