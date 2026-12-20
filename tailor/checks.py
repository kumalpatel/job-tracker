"""Checks in code on what the writing steps return, and turning the resume step's answer into a
picks file the resume builder reads.

These are the hard rules no prompt is trusted with: ids exist, Blue Heron stays off, only skills
rated professional/project/coursework print, every Work Experience job stays (with at least one
bullet) and Additional Experience is copied from base.yaml untouched.
"""

from __future__ import annotations

import copy
import re

from .library import ROLE_FAMILY, Library


def match_errors(value: dict, lib: Library) -> list[str]:
    errors = []
    for n, q in enumerate(value["direct_questions"], 1):
        if q["answer"] is not None and q["source"] not in lib.answers:
            errors.append(
                f"direct_questions[{n}] is answered from {q['source']!r}, which isn't a key of application_answers "
                f"({', '.join(lib.answers)}); answer null unless application_answers settles it"
            )
    for n, r in enumerate(value["requirements"], 1):
        for ref in r["evidence"]:
            if not lib.exists(ref):
                errors.append(f"requirements[{n}] evidence {ref!r} is not a library id")
        if r["status"] != "gap" and not r["evidence"]:
            errors.append(f"requirements[{n}] is {r['status']} but lists no evidence (use gap)")
        if r["status"] == "gap" and r["evidence"]:
            errors.append(f"requirements[{n}] is a gap but lists evidence (use partial)")
    return errors


def _bullet_errors(owner: dict, picks: list[dict], where: str) -> list[str]:
    errors, seen = [], set()
    known = {b["id"] for b in owner.get("bullets") or []}
    for b in picks:
        if b["id"] not in known:
            errors.append(f"{where}: bullet {b['id']!r} is not one of {owner['id']}'s bullets ({', '.join(sorted(known))})")
        if b["id"] in seen:
            errors.append(f"{where}: bullet {b['id']!r} is picked twice")
        if b["text"] is not None and not b["text"].strip():
            errors.append(f"{where}: bullet {b['id']!r} has empty text (use null to keep the library text)")
        seen.add(b["id"])
    return errors


def _name_words(name: str) -> list[str]:
    """Forms to look for: the name, and the name without a trailing "(...)" or "Ltd." part."""
    forms = {name, re.sub(r"\s*\(.*?\)", "", name), re.sub(r"[,.]?\s*(ltd|inc|llc)\.?$", "", name, flags=re.I)}
    base = re.sub(r"\s*\(.*?\)", "", name)
    forms.add(re.sub(r"[,.]?\s*(ltd|inc|llc)\.?$", "", base, flags=re.I))
    return [f.strip() for f in forms if len(f.strip()) >= 2]


def text_errors(texts: dict[str, str], lib: Library) -> list[str]:
    """Free text (summary, reworded bullets) may not name a skill that can't print or an entry
    tech resumes leave off. The builder only blocks ids, so words are checked here."""
    from .keywords import contains, normalize

    errors = []
    for where, text in texts.items():
        norm = normalize(text)
        for name in lib.unprintable_names():
            if contains(norm, normalize(name)):
                errors.append(f"{where}: names {name!r}, a skill with may_print false; take it out")
        for name in lib.excluded_names:
            if any(contains(norm, normalize(f)) for f in _name_words(name)):
                errors.append(f"{where}: names {name!r}, which tech resumes leave off; take it out")
    return errors


def free_text(value: dict) -> dict[str, str]:
    texts = {"summary": value["summary"]}
    for e in value["experience"]:
        texts |= {f"{e['job']}/{b['id']}": b["text"] for b in e["bullets"] if b["text"]}
    for p in value["projects"]:
        texts |= {f"{p['project']}/{b['id']}": b["text"] for b in p["bullets"] if b["text"]}
    return texts


def picked_bullets(value: dict) -> list[str]:
    """Every picked bullet as "owner/bullet", in print order."""
    refs = [f"{e['job']}/{b['id']}" for e in value["experience"] for b in e["bullets"]]
    refs += [f"{p['project']}/{b['id']}" for p in value["projects"] if p["show"] == "bullets" for b in p["bullets"]]
    return refs


def resume_errors(value: dict, lib: Library) -> list[str]:
    errors: list[str] = []

    # Skills: real ids, in their own group, allowed to print, once each.
    group_ids = {g["id"] for g in lib.groups}
    seen_skills: set[str] = set()
    for g in value["skills"]:
        if g["group"] not in group_ids:
            errors.append(f"skills: unknown group {g['group']!r} (known: {', '.join(sorted(group_ids))})")
            continue
        for s in g["items"]:
            skill = lib.skills.get(s)
            if not skill:
                errors.append(f"skills: {s!r} is not a library skill id")
            elif skill["group"] != g["group"]:
                errors.append(f"skills: {s!r} belongs to group {skill['group']!r}, not {g['group']!r}")
            elif not lib.printable(s):
                errors.append(f"skills: {s!r} may not print (may_print is false: level {(skill.get('usage') or {}).get('level')!r})")
            if s in seen_skills:
                errors.append(f"skills: {s!r} is listed twice")
            seen_skills.add(s)

    # Work Experience: exactly the primary jobs, each with at least one bullet.
    want = lib.primary_jobs()
    got = [e["job"] for e in value["experience"]]
    for j in got:
        if j not in lib.jobs:
            errors.append(f"experience: {j!r} is not a library job (or is excluded from tech resumes)")
        elif lib.jobs[j].get("category") != "primary":
            errors.append(f"experience: {j!r} is Additional Experience, not Work Experience")
    if missing := [j for j in want if j not in got]:
        errors.append(f"experience: every Work Experience job must stay; missing {', '.join(missing)}")
    if len(set(got)) != len(got):
        errors.append("experience: a job is listed twice")
    for e in value["experience"]:
        if e["job"] in lib.jobs:
            if not e["bullets"]:
                errors.append(f"experience: {e['job']!r} needs at least one bullet")
            errors += _bullet_errors(lib.jobs[e["job"]], e["bullets"], f"experience {e['job']}")

    # Projects.
    seen_projects: set[str] = set()
    for p in value["projects"]:
        project = lib.projects.get(p["project"])
        if not project:
            errors.append(f"projects: {p['project']!r} is not a library project")
            continue
        if p["project"] in seen_projects:
            errors.append(f"projects: {p['project']!r} is listed twice")
        seen_projects.add(p["project"])
        if p["show"] == "summary" and p["bullets"]:
            errors.append(f"projects {p['project']}: show is summary, so bullets must be empty")
        if p["show"] == "bullets":
            if not p["bullets"]:
                errors.append(f"projects {p['project']}: show is bullets but no bullets are picked")
            errors += _bullet_errors(project, p["bullets"], f"projects {p['project']}")

    # The rank covers exactly the picked bullets.
    picked = picked_bullets(value)
    rank = value["bullet_rank"]
    if sorted(rank) != sorted(picked):
        extra = sorted(set(rank) - set(picked))
        absent = sorted(set(picked) - set(rank))
        bits = []
        if absent:
            bits.append(f"missing {', '.join(absent)}")
        if extra:
            bits.append(f"not picked: {', '.join(extra)}")
        if len(rank) != len(set(rank)):
            bits.append("an entry is repeated")
        errors.append(f"bullet_rank must list every picked bullet exactly once, as owner/bullet ({'; '.join(bits) or 'order mismatch'})")
    errors += text_errors(free_text(value), lib)
    return errors


def to_picks(value: dict, lib: Library) -> dict:
    """The builder's picks file. Additional Experience, education and section order come from
    base.yaml; jobs keep the base resume's order. A bullet whose text is unchanged is a bare id."""

    def bullets(owner: dict, picks: list[dict]) -> list:
        library_text = {b["id"]: " ".join(b["text"].split()) for b in owner.get("bullets") or []}
        out: list = []
        for b in picks:
            text = " ".join((b["text"] or "").split())
            out.append(b["id"] if not text or text == library_text[b["id"]] else {"id": b["id"], "text": text})
        return out

    order = {j: n for n, j in enumerate(lib.primary_jobs())}
    experience = sorted(value["experience"], key=lambda e: order[e["job"]])
    base = lib.base
    picks: dict = {
        "role_family": ROLE_FAMILY,
        "summary": " ".join(value["summary"].split()),
        "sections": list(base["sections"]),
        "skills": [{"group": g["group"], "items": list(g["items"])} for g in value["skills"] if g["items"]],
        "experience": [{"job": e["job"], "bullets": bullets(lib.jobs[e["job"]], e["bullets"])} for e in experience],
        "additional": copy.deepcopy(base.get("additional") or []),
        "projects": [],
        "education": copy.deepcopy(base.get("education") or []),
    }
    for p in value["projects"]:
        entry: dict = {"project": p["project"], "show": p["show"]}
        if p["show"] == "bullets":
            entry["bullets"] = bullets(lib.projects[p["project"]], p["bullets"])
        picks["projects"].append(entry)
    for section in ("skills", "projects", "additional", "education"):
        if not picks[section] and section in picks["sections"]:
            picks["sections"].remove(section)
        if not picks[section]:
            del picks[section]
    return picks


def picks_bullets(picks: dict) -> list[tuple[str, str]]:
    """(section, "owner/bullet") for every bullet in a picks file."""
    out = []
    for e in picks.get("experience") or []:
        out += [("experience", f"{e['job']}/{b if isinstance(b, str) else b['id']}") for b in e.get("bullets") or []]
    for p in picks.get("projects") or []:
        out += [("projects", f"{p['project']}/{b if isinstance(b, str) else b['id']}") for b in p.get("bullets") or []]
    return out


def drop_bullet(picks: dict, ref: str) -> dict:
    """A copy of `picks` without that bullet."""
    owner, _, b_id = ref.partition("/")
    out = copy.deepcopy(picks)
    for entry in [*(out.get("experience") or []), *(out.get("projects") or [])]:
        if entry.get("job", entry.get("project")) == owner:
            entry["bullets"] = [b for b in entry.get("bullets") or [] if (b if isinstance(b, str) else b["id"]) != b_id]
    return out


def droppable(picks: dict, ref: str) -> bool:
    """A bullet can go if its job or project keeps at least one other bullet."""
    owner = ref.partition("/")[0]
    for entry in [*(picks.get("experience") or []), *(picks.get("projects") or [])]:
        if entry.get("job", entry.get("project")) == owner:
            return len(entry.get("bullets") or []) > 1
    return False


def bullet_text(picks: dict, ref: str, lib: Library) -> str:
    owner, _, b_id = ref.partition("/")
    for entry in [*(picks.get("experience") or []), *(picks.get("projects") or [])]:
        if entry.get("job", entry.get("project")) == owner:
            for b in entry.get("bullets") or []:
                if isinstance(b, dict) and b["id"] == b_id:
                    return b["text"]
    bullet = lib.bullet(ref)
    return " ".join(bullet["text"].split()) if bullet else ref
