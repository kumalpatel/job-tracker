"""Employers with a rule about candidates using AI (answers/ai_rule.py); web/tests/drafting.test.ts reads the same cases."""

import json
import re
from pathlib import Path

import pytest

from answers import ai_rule

ROOT = Path(__file__).parents[1]
CASES = json.loads((ROOT / "tests/fixtures/ai_rules.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("text, rule", CASES)
def test_cases(text, rule):
    assert ai_rule.rule_sentence(f"About us\nWe make things. {text}\nBenefits") == (text if rule else None)


def test_an_employer_known_to_have_one_counts_without_it():
    assert ai_rule.has_rule("Anthropic, PBC", "No mention.")
    assert not ai_rule.has_rule("Acme", "No mention.")


def test_the_dashboard_has_the_same_patterns():
    ts = (ROOT / "web/lib/ai-rule.ts").read_text(encoding="utf-8")
    for name in ("AI", "WHO", "POLICY", "BAN", "NOT_ONE"):
        block = re.search(rf"^const {name} =(.*?)(?=^const|^export|^/\*\*|^\n)", ts, re.S | re.M)
        assert block and "".join(re.findall(r"String\.raw`(.*?)`", block[1])) == getattr(ai_rule, name), name
    assert set(re.findall(r'^  "?([\w ]+)"?: \{ url:', ts, re.M)) == set(ai_rule.KNOWN)
