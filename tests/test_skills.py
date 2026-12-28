"""The skill vocabulary and the resume parser."""

import pytest

from job_tracker import resume, skills

from .conftest import FIXTURES


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Python, React, Node.js and REST APIs", ["Python", "React", "Node.js", "REST APIs"]),
        ("C#, C++ and .NET Core", ["C#", "C++", ".NET"]),
        ("ReactJS or React.js", ["React"]),
        ("Postgres and PostgreSQL", ["PostgreSQL"]),
        ("k8s on EKS", ["Kubernetes"]),
        ("Golang services", ["Go"]),
        ("Java and JavaScript", ["Java", "JavaScript"]),
        ("TypeScript", ["TypeScript"]),
        ("GitHub and GitLab", ["Git"]),
    ],
)
def test_aliases_find_the_canonical_skill(text, expected):
    assert skills.find_skills(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "We react quickly to the rest of the market.",
        "Clear guard rails and good containers for shipping.",
        "Go to the office; excellent swift response; a cluster node.",
        "MySQL is not the same as plain sql",  # finds MySQL and SQL, but never confuses them
    ],
)
def test_everyday_words_are_not_skills(text):
    found = skills.find_skills(text)
    assert not set(found) & {"React", "REST APIs", "Ruby on Rails", "Docker", "Go", "Swift", "Node.js", "Excel"}


def test_mysql_and_sql_are_separate():
    assert skills.find_skills("MySQL") == ["MySQL"]
    assert skills.find_skills("SQL and MySQL") == ["SQL", "MySQL"]


def test_skills_come_in_order_of_first_mention():
    assert skills.find_skills("Docker first, then Python, then Docker again") == ["Docker", "Python"]


def test_empty_text_has_no_skills():
    assert skills.find_skills("") == []


# ---------------- resume ----------------


def test_resume_skills_include_projects_and_experience():
    cv = resume.load(FIXTURES / "resume.md")
    for name in ("Python", "React", "TypeScript", "Flask", "PostgreSQL", "REST APIs", "Unity", "C#", "Docker", "Git"):
        assert name in cv.skills


def test_unknown_resume_skill_is_matched_by_name(caplog):
    cv = resume.load(FIXTURES / "resume.md")
    assert "Widgetry" in cv.skills
    assert "Widgetry" in caplog.text
    assert skills.find_skills("We use widgetry daily", cv.vocabulary) == ["Widgetry"]


def test_resume_text_drops_name_and_contact_and_markdown():
    cv = resume.load(FIXTURES / "resume.md")
    assert "Test Person" not in cv.text
    assert "test@example.com" not in cv.text
    assert "555" not in cv.text
    assert "**" not in cv.text and "##" not in cv.text
    assert "Built REST APIs in Python" in cv.text


def test_resume_without_sections_is_an_error():
    with pytest.raises(resume.ResumeError):
        resume.parse("just some text")


def test_missing_resume_is_an_error(tmp_path):
    with pytest.raises(resume.ResumeError, match="can't read"):
        resume.load(tmp_path / "nope.md")


# ---------------- weak names: everyday words, places, companies ----------------


@pytest.mark.parametrize(
    "text",
    [
        "React to incidents quickly.",
        "Unity and collaboration are our values.",
        "Spark curiosity in your team.",
        "Own Go/No-Go decisions",
        "Go and see our site",
        "Located in Cypress, TX.",
        "Monitor airflow and cooling in the data center",
        "Carry the torch for quality",
        "American Express, Visa and Discover",
        "Sentinel events reporting in a hospital",
        "Medicare Part C/D claims analysis",
        "Microsoft Windows(R) and Office(R)",
        "THE REST OF THE TEAM",
        "Section C, below",
        "Grades B, C, or D",
        "Lambda Labs is hiring",
        "At Swift Transportation we move freight",
    ],
)
def test_weak_names_alone_are_not_skills(text):
    assert skills.find_skills(text) == []


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Proficient in R and Python.", ["R", "Python"]),
        ("Experience with React, TypeScript and Go.", ["React", "TypeScript", "Go"]),
        ("Python, R, Go, Rust", ["Python", "R", "Go", "Rust"]),
        ("Built services in Node.js and Express.js.", ["Node.js", "Express"]),
        ("Objective-C, Swift and Xcode.", ["Objective-C", "Swift"]),
        ("C/C++ and Python", ["C", "C++", "Python"]),
        ("REST and GraphQL APIs", ["REST APIs", "GraphQL"]),
        ("VB.NET", [".NET"]),
        ("Unity and C# for AR", ["Unity", "C#"]),
    ],
)
def test_weak_names_count_next_to_other_skills(text, expected):
    assert skills.find_skills(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("NIST 800-53, FedRAMP and SOC 2 audits", ["NIST", "FedRAMP", "SOC 2"]),
        ("Okta or SAML, Nessus scans, STIGs", ["Identity & access", "Vulnerability scanning", "STIGs"]),
        ("BGP and OSPF on Juniper routers", ["Routing protocols", "Juniper"]),
        ("Fiber optic splicing with an OTDR; VoIP phones", ["Fiber optics", "VoIP"]),
        ("SystemVerilog and VHDL for FPGAs", ["Verilog", "VHDL", "FPGA"]),
        ("Altium, FreeRTOS, STM32, I2C, SPI", ["PCB design", "RTOS", "Microcontrollers", "I2C/SPI"]),
        ("Figma wireframes and usability testing", ["Figma", "Wireframing", "User research"]),
        ("Gather business requirements, map them in Visio and run user acceptance testing", ["Requirements gathering", "Process mapping", "User acceptance testing"]),
        ("Data entry in SharePoint", ["Data entry", "SharePoint"]),
        ("Technical writing with MadCap Flare", ["Technical documentation"]),
    ],
)  # fmt: skip
def test_skill_words_for_the_wider_role_types(text, expected):
    found = skills.find_skills(text)
    assert [s for s in found if s in expected] == expected, found


@pytest.mark.parametrize(
    "text",
    [
        "Juniper Square is a great place to work",
        "Must maintain compliance and complete all required security training.",
        "Swift, accurate data entry. Go above and beyond.",
        "SPI Health is an equal opportunity employer",
        "Requirements: a high school diploma",
        "We visit customers and envision the future",
        "Go to our SharePoint site",
        "React to SAP S/4HANA outages",
        "Swift response to NIST findings",
    ],
)
def test_everyday_words_near_the_new_ones_are_not_skills(text):
    assert set(skills.find_skills(text)) <= {"Data entry", "SharePoint", "SAP", "NIST"}


def test_signature_changes_with_the_vocabulary():
    base = skills.signature(skills.VOCABULARY)
    assert base == skills.signature(skills.VOCABULARY)
    assert base != skills.signature((*skills.VOCABULARY, skills.literal("Widgetry")))
    assert skills.signature([skills._skill("X", "x")]) != skills.signature([skills._skill("X", "x", vouches=False)])


def test_resume_skill_items_in_brackets_and_other_headings(tmp_path):
    p = tmp_path / "r.md"
    p.write_text("# X\n\n## Technical Skills\n\n- **Data:** Python (Gizmo, NumPy)\n", encoding="utf-8")
    cv = resume.load(p)
    assert {"Python", "Gizmo", "NumPy"} <= set(cv.skills)


def test_non_utf8_resume_is_a_clean_error(tmp_path):
    p = tmp_path / "bin.md"
    p.write_bytes(b"\xff\xfe\x00junk")
    with pytest.raises(resume.ResumeError, match="UTF-8"):
        resume.load(p)


def test_weak_resume_skill_is_known_not_a_loose_literal(tmp_path, caplog):
    p = tmp_path / "r.md"
    p.write_text("# X\n\n## Skills\n\n- **Web:** React, Go, Python\n", encoding="utf-8")
    cv = resume.load(p)
    assert "isn't in the skill vocabulary" not in caplog.text
    assert len(cv.vocabulary) == len(skills.VOCABULARY)
    assert skills.find_skills("the ability to react quickly and go fast", cv.vocabulary) == []
