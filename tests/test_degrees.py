"""Does a posting require a degree above a bachelor's (job_tracker/degrees.py)? The real cases are cut
from postings in the database, with the headings above the degree kept."""

import json
from pathlib import Path

import pytest

from job_tracker.degrees import SENTENCE_LIMIT, required_degree

POSTINGS = json.loads((Path(__file__).parent / "fixtures/degree_postings.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("posting", POSTINGS, ids=lambda p: f"{p['job']}-{p['company']}")
def test_real_postings(posting):
    ask = required_degree(posting["text"])
    assert (ask.level if ask else None) == posting["level"]
    if ask:
        assert ask.sentence == posting["sentence"]
        # The posting's own words, not a paraphrase.
        assert ask.sentence.strip("… ") in " ".join(posting["text"].split())
        assert len(ask.sentence) <= SENTENCE_LIMIT + 10


@pytest.mark.parametrize(
    "text",
    [
        "Master's degree preferred.",
        "A master's degree is a plus.",
        "Master's degree or equivalent experience required.",
        "Master's degree or 3 years of experience.",
        "Master's degree in Computer Science, or 3+ years building software.",
        "Bachelor's or master's degree in Computer Science required.",
        "BS/MS in Computer Science required.",
        "BA or MA in Economics; MS in Statistics required",
        "4-year degree required. Master's degree required for the senior level.",
        "Preferred qualifications:\n- Master's degree in Statistics",
        "Nice to have\n• PhD in Computer Science",
        "We don't require a PhD in anything.",
        "No master's degree required.",
        "Benefits: tuition help toward a master's degree.",
        "You will mentor PhD students.",
        "Our founders hold PhDs from MIT and Stanford.",
        "Certified Scrum Master in an agile team required.",
        "AI-fluent, but you don't need to be a PhD.",
        "No need for a master's degree.",
        "A PhD is not a requirement.",
        "Highly recommended: Master's or PhD in Computer Science",
        "You have a degree in Statistics, or an MBA with a quantitative emphasis",
        "Education: PhD, Master, BBA in Finance",
        "Designed as an alternative to earning an MBA or a master's degree.",
        "We'll pay for your master's degree.",
        "Our CEO holds a PhD from MIT.",
        "Work closely with PhD scientists.",
        "You must support PhD-level scientists.",
        "Requires a PhD-level understanding of statistics.",
        "Master's degree or relevant work history",
        "Master's degree or AWS certification required",
        "Requires 5 years of experience (3 with a Master's degree)",
        "Requirements:\n- Master's degree in CS, or\n- 6+ years of professional experience",
        "Location: Jackson, MS or remote. Must have MS Office.",
        "",
    ],
)
def test_not_required(text):
    assert required_degree(text) is None


@pytest.mark.parametrize(
    "text, level",
    [
        ("Master's degree required.", "master's degree"),
        ("Must have an M.S. in Computer Science.", "master's degree"),
        ("Requirements:\n- MS or PhD in Statistics\n- 3 years of SQL", "master's degree"),
        ("Minimum Qualifications\nPh.D. in Physics", "PhD"),
        ("An advanced degree in a quantitative field is required.", "graduate degree"),
        ("Master's degree or foreign equivalent in Computer Science.", "master's degree"),
        ("Master's degree in Computer Science or a related field and 3+ years of experience", "master's degree"),
        ("A PhD with 3+ years of relevant work experience, or an MSc with 5+ years, in engineering", "master's degree"),
        ("Master's level degree in Software Engineering", "master's degree"),
        ("Master's degree required, PhD preferred", "master's degree"),
        ("PhD or MS with 2+ years of research experience", "master's degree"),
        ("Master’s degree in Engineering with 4+ years of industry experience. OR a PhD in the same field.", "master's degree"),
        ("Requirements: Master's degree in Data Science or related field 3+ years of data science experience Python SQL Spark Airflow and "
         "strong analytical and communication skills in every setting Join our team", "master's degree"),
        # A preferred extra elsewhere doesn't soften the requirement.
        ("Required:\n- Master's degree in Data Science\nPreferred:\n- PhD", "master's degree"),
    ],
)
def test_required(text, level):
    ask = required_degree(text)
    assert ask is not None, text
    assert ask.level == level
    assert ask.flag == f"Requires a {level}: “{ask.sentence}”"
