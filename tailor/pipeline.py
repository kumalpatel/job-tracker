"""parse -> match -> resume -> fact check (rewrite, at most 2 more tries) -> one-page build ->
keyword match (base vs tailored) -> questions -> output folder + database link."""

from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import build, checks, keywords, library, output, prompts, schemas
from .claude import Runner, TailorError, ask
from .jobinput import Job

FACT_CHECK_REWRITES = 2
"""TAILORING_SPEC.md §4.5: a failure means a rewrite, max 2 tries, then stop and report."""


class FactCheckFailed(TailorError):
    def __init__(self, message: str, caught: list[dict], failures: list[dict] | None = None, questions: list[str] | None = None):
        super().__init__(message)
        self.caught = caught
        self.failures = failures or []
        """The claims the last try still failed on (the ones that stopped the run)."""
        self.questions = questions or []


@dataclass
class Result:
    folder: Path
    why_folder: str
    parsed: dict
    matched: dict
    picks: dict
    dropped: list[str]
    caught: list[dict]
    """Every claim the fact check rejected, on any try, with what happened to it."""
    base: keywords.Score
    tailored: keywords.Score
    missing: list[dict]
    questions: dict[str, list[str]]
    linked: bool
    attempts: int
    notes: list[str] = field(default_factory=list)


def claims_for(picks: dict, lib: library.Library) -> list[dict]:
    """What the fact check reviews: the summary and every reworded bullet. A bullet printed in the
    library's own words, a project summary and the skills (checked in code) are backed as-is."""
    claims = [{"claim_id": "summary", "text": picks["summary"]}]
    for section, ref in checks.picks_bullets(picks):
        text = checks.bullet_text(picks, ref, lib)
        if text != " ".join(lib.bullet(ref)["text"].split()):
            claims.append({"claim_id": f"bullet:{ref}", "text": text, "reworded_from": ref})
    return claims


def _fact_check_errors(value: dict, claims: list[dict], lib: library.Library) -> list[str]:
    want = {c["claim_id"] for c in claims}
    got = [c["claim_id"] for c in value["claims"]]
    errors = []
    if missing := sorted(want - set(got)):
        errors.append(f"no verdict for: {', '.join(missing)}")
    if extra := sorted(set(got) - want):
        errors.append(f"verdicts for claims that weren't given: {', '.join(extra)}")
    if len(got) != len(set(got)):
        errors.append("a claim has two verdicts")
    for c in value["claims"]:
        if c["verdict"] == "not_backed" and not (c["problem"] or "").strip():
            errors.append(f"{c['claim_id']}: not_backed needs a problem")
        if bad := [e for e in c["evidence"] if not lib.exists(e)]:
            errors.append(f"{c['claim_id']}: evidence {', '.join(map(repr, bad))} is not a library id")
        if c["verdict"] == "backed" and not c["evidence"]:
            errors.append(f"{c['claim_id']}: backed needs at least one library id as evidence")
    return errors


def tailor(
    job: Job,
    conn: sqlite3.Connection,
    runner: Runner,
    builder: build.Builder,
    lib: library.Library,
    applications_root: Path,
    log: Callable[[str], None] = print,
    on_step: Callable[[int, int | None], None] = lambda _n, _rewrite: None,
) -> Result:
    """`on_step(n, rewrite)` is told when each of the 6 steps starts (rewrite: which rewrite of
    step 3, or None), for the dashboard's progress file."""
    view = library.prompt_view(lib)

    log("1/6 parse the job")
    on_step(1, None)
    parsed = ask(runner, "parse", prompts.parse(job.description, job.company, job.title), schemas.PARSE)
    company = job.company or parsed["company"] or "unknown-company"
    title = job.title or parsed["title"]
    kws = keywords.keywords_from_parse(parsed)
    if not kws:
        raise TailorError("parse: the posting gave no keywords to match on; is the description complete?")

    log("2/6 match requirements to the library")
    on_step(2, None)
    matched = ask(
        runner, "match", prompts.match(parsed, view), schemas.MATCH, check=lambda v: checks.match_errors(v, lib)
    )

    caught: list[dict] = []
    failures: list[dict] | None = None
    previous: dict | None = None
    picks: dict | None = None
    attempts = 0
    for attempt in range(FACT_CHECK_REWRITES + 1):
        attempts = attempt + 1
        log("3/6 write the resume" + (f" (rewrite {attempt} of {FACT_CHECK_REWRITES})" if attempt else ""))
        on_step(3, attempt or None)
        written = ask(
            runner,
            "resume",
            prompts.resume(parsed, matched, view, failures, previous),
            schemas.RESUME,
            check=lambda v: checks.resume_errors(v, lib),
        )
        picks = checks.to_picks(written, lib)
        rank = list(written["bullet_rank"])
        suggestions = list(written["library_suggestions"])

        log("4/6 fact check (a separate call)")
        on_step(4, attempt or None)
        claims = claims_for(picks, lib)
        verdict = ask(
            runner,
            "fact check",
            prompts.fact_check(claims, view),
            schemas.FACT_CHECK,
            check=lambda v, c=claims: _fact_check_errors(v, c, lib),
        )
        texts = {c["claim_id"]: c["text"] for c in claims}
        failures = [
            {**v, "text": texts[v["claim_id"]], "try": attempts} for v in verdict["claims"] if v["verdict"] == "not_backed"
        ]
        caught += failures
        if not failures:
            break
        log(f"  fact check rejected {len(failures)} claim(s): " + "; ".join(f["claim_id"] for f in failures))
        previous = written
    else:
        questions = sorted({f["question"] for f in caught if f.get("question")})
        raise FactCheckFailed(
            f"the fact check still rejected {len(failures)} claim(s) after {FACT_CHECK_REWRITES} rewrites; "
            "nothing was written and no folder was made. What it caught:\n"
            + "\n".join(f"  - {f['claim_id']}: {f['text']}\n    problem: {f['problem']}" for f in failures)
            + ("\nIts questions for you (not saved anywhere; answer them in the library, then run again):\n"
               + "\n".join(f"  - {q}" for q in questions) if questions else ""),
            caught,
            failures=failures,
            questions=questions,
        )
    for c in caught:
        c["outcome"] = "rewritten or dropped in a later try"

    with output.run_lock(applications_root):
        for note in output.recover(applications_root):
            log(f"  {note}")
        folder, replace, why_folder = output.choose_folder(conn, applications_root, job.job_id, company, title)
        built, base_score, tailored_score, missing, questions = _build_and_publish(
            conn, job, lib, builder, applications_root, folder, replace, picks, rank,
            parsed, matched, caught, kws, suggestions, company, title, attempts, log, on_step,
        )  # fmt: skip
        linked = job.job_id is not None
        if linked:
            output.link(
                conn,
                job.job_id,
                folder,
                needs_answers=output.needs_answers(questions),
                base_score=base_score.score,
                tailored_score=tailored_score.score,
            )
    return Result(
        folder=folder,
        why_folder=why_folder,
        parsed=parsed,
        matched=matched,
        picks=built.picks,
        dropped=built.dropped,
        caught=caught,
        base=base_score,
        tailored=tailored_score,
        missing=missing,
        questions=questions,
        linked=linked,
        attempts=attempts,
        notes=suggestions,
    )


def _build_and_publish(
    conn, job, lib, builder, applications_root, folder, replace, picks, rank,
    parsed, matched, caught, kws, suggestions, company, title, attempts, log, on_step,
):  # fmt: skip
    """Build, score and write into a staging folder, then move it into place. Runs under the lock."""
    staging = output.staging_for(folder)
    try:
        with tempfile.TemporaryDirectory(prefix="tailor-") as tmp:
            work = Path(tmp)
            log("5/6 build to one page")
            on_step(5, None)
            built = build.build_one_page(
                picks, rank, lib, builder, work, f"tailor-{folder.name}", staging / "resume.pdf", log=log
            )
            # Built under its own name per job (never build/base/, which --sync-resume reads,
            # and never a name another run shares: the builder clears its tree first).
            base_pdf = work / "base.pdf"
            base_picks = work / f"tailor-{folder.name}-base.yaml"
            build.write_picks(lib.base, base_picks)
            base_result = builder(base_picks, base_pdf)
            if base_result.code != 0:
                raise TailorError(f"couldn't build the base resume for the keyword match:\n{base_result.message}")

            log("6/6 keyword match and questions")
            on_step(6, None)
            base_score = keywords.score_pdf(base_pdf, kws)
            tailored_score = keywords.score_pdf(built.pdf, kws)
            missing = keywords.classify_missing(tailored_score.missed, lib)

        questions = _questions(matched, caught, missing, lib)
        _write(staging, job, parsed, matched, built, caught, base_score, tailored_score, missing, questions, suggestions, company, title, attempts, kws)
        output.publish(conn, staging, folder, applications_root, replace=replace, job_id=job.job_id)
    except BaseException:
        if staging.exists():
            shutil.rmtree(staging)
        raise
    return built, base_score, tailored_score, missing, questions


def _settled(requirement: str, missing: list[dict], lib: library.Library) -> bool:
    """A gap needs no question when it names a skill the library says you've never used (rated
    none) or one only entries left off tech resumes show (Excel), or when a keyword question
    already asks about it."""
    text = keywords.normalize(requirement)
    for s in lib.skills.values():
        usage = s.get("usage") or {}
        evidence = usage.get("evidence") or []
        never = usage.get("level") == "none"
        left_off = bool(evidence) and all(e in lib.excluded for e in evidence)
        if (never or left_off) and keywords.contains(text, keywords.normalize(s["name"])):
            return True
    return any(
        m["status"] == "ask" and any(keywords.contains(text, f) for f in keywords.spellings(m["term"], []))
        for m in missing
    )


def _questions(matched: dict, caught: list[dict], missing: list[dict], lib: library.Library) -> dict[str, list[str]]:
    # Answered only when the answer came from rules.yaml (match_errors checks the source).
    asked = [f"The job asks: {q['question']}" for q in matched["direct_questions"] if not q["answer"]]
    gaps = [
        f"{r['requirement']} ({r['kind']}): {r['note']} If you have this, tell me and add it to the library."
        for r in matched["requirements"]
        if r["status"] == "gap" and not _settled(r["requirement"], missing, lib)
    ]
    claims = []
    for c in caught:
        if c.get("question") and c["question"] not in claims:
            claims.append(c["question"])
    kw = []
    for m in missing:
        if m["status"] != "ask":
            continue
        if m["skill"]:
            kw.append(
                f"{m['term']} ({m['kind']} keyword) is in your skills as {m['level'] or 'unrated'}. "
                "Have you used it enough to list it? If so, update its level in skills.yaml."
            )
        else:
            kw.append(f"{m['term']} (required keyword) isn't anywhere in the library. Have you used it? If so, where?")
    return {
        "Questions the job asks": asked,
        "Requirements the library doesn't cover": gaps,
        "Claims the fact check couldn't back": claims,
        "Keywords you might have": kw,
    }


def _write(staging, job, parsed, matched, built, caught, base_score, tailored_score, missing, questions, suggestions, company, title, attempts, kws) -> None:
    header = (
        f"# Tailored resume picks for {title} at {company} ({job.source}).\n"
        "# Written by `python -m tailor`; build with the resume project's `build --picks <this file> --out <pdf>`.\n"
    )
    build.write_picks(built.picks, staging / "resume.yaml", header)
    match_json = {
        "job": {"id": job.job_id, "company": company, "title": title, "source": job.source, "seniority": parsed["seniority"]},
        "requirements": matched["requirements"],
        "direct_questions": matched["direct_questions"],
        "fact_check": {"tries": attempts, "caught": caught},
        "dropped_to_fit": built.dropped,
        "library_suggestions": suggestions,
    }
    (staging / "match.json").write_text(json.dumps(match_json, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    hit_base = {k.term for k in base_score.hit}
    hit_tailored = {k.term for k in tailored_score.hit}
    keyword_json = {
        "name": "keyword match",
        "how": "Share of the job's keywords found in the text pulled out of the PDF; required keywords count double.",
        "weights": keywords.WEIGHTS,
        "keywords": [{"term": k.term, "kind": k.kind, "variants": k.variants} for k in kws],
        "base": base_score.as_json(),
        "tailored": tailored_score.as_json(),
        "gained": sorted(hit_tailored - hit_base),
        "lost": sorted(hit_base - hit_tailored),
        "still_missing": missing,
    }
    (staging / "keyword_match.json").write_text(json.dumps(keyword_json, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    md = output.questions_md(title, company, questions, suggestions)
    if md:
        (staging / "questions.md").write_text(md, encoding="utf-8")
