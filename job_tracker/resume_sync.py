"""Rebuild data/resume.md from Kumal's LaTeX resume, and tell when it's out of date.

The resume project (~/Projects/resume) builds its PDF from library/ + a picks file; each build
writes the full LaTeX tree to build/<picks name>/. This reads build/base/ (the base resume, the
tech version), so run `uv run build --picks base.yaml --out <file.pdf>` there first. The LaTeX
folder is only ever read: no file there is written, and LaTeX is never run.

`main.tex` names the files in order with `\\input{...}`. From them:

- `config/header.tex` gives the name and contact line (`\\yourName`, `\\yourEmail`, ...).
- Each `\\section{...}` becomes a `## ` section. The Markdown always has the same order: Summary,
  Experience, Projects, Skills, Education. "Additional Experience" is left out on purpose (it's
  not tech work); any other section this doesn't know is left out with a warning.

The result must have no LaTeX left in it (no backslash or brace) and must pass `resume.parse`, or
nothing is built.
"""

from __future__ import annotations

import difflib
import logging
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import resume

log = logging.getLogger(__name__)

DEFAULT_SOURCE = Path.home() / "Projects" / "resume" / "build" / "base"


class ResumeSyncError(Exception):
    pass


# Section title in the LaTeX (lowercase) -> the Markdown section it fills. None: left out on purpose.
_SECTIONS: dict[str, str | None] = {
    "summary": "Summary",
    "professional summary": "Summary",
    "experience": "Experience",
    "work experience": "Experience",
    "projects": "Projects",
    "skills": "Skills",
    "technical skills": "Skills",
    "education": "Education",
    "additional experience": None,
    "additional experiences": None,
}
_ORDER = ("Summary", "Experience", "Projects", "Skills", "Education")

# Entry headings (from config/commands.tex) and how many arguments each takes.
_HEADINGS = {
    "resumeHeading": 4,
    "projectHeading": 3,
    "projectHeadingNoLink": 2,
    "projectHeadingWithDate": 4,
    "educationHeading": 3,
}

# Commands that only style the page: dropped along with this many brace arguments.
_STYLE = {
    "noindent": 0,
    "normalfont": 0,
    "selectfont": 0,
    "sectionsep": 0,
    "fakeNewLine": 0,
    "newline": 0,
    "par": 0,
    "small": 0,
    "large": 0,
    "centering": 0,
    "color": 1,
    "vspace": 1,
    "hspace": 1,
    "fontsize": 2,
    "bf": 0,
    "bfseries": 0,
    "it": 0,
    "itshape": 0,
    "scshape": 0,
}
_STYLE_PREFIXES = ("custom",)  # font switches like \customRalewayRegular
# Commands whose last argument is the text to keep.
_KEEP_TEXT = {
    "textbf": 1, "textit": 1, "textsc": 1, "emph": 1, "underline": 1, "texttt": 1, "mbox": 1, "href": 2, "url": 1,
}  # fmt: skip
# Commands that stand for a piece of text (\sep is from config/commands.tex).
_SYMBOLS = {"ldots": "...", "dots": "...", "textbar": "|", "sep": " | "}
_ESCAPES = {"&": "&", "%": "%", "#": "#", "$": "$", "_": "_", "{": "{", "}": "}"}


@dataclass(frozen=True)
class Source:
    files: tuple[Path, ...]
    """main.tex and every file it inputs, in order."""
    text: str
    """All of them joined, comments removed."""


# ---------------- reading ----------------


def _strip_comments(tex: str) -> str:
    """Drop `%` comments. A `%` at the end of a line also joins it to the next, as in LaTeX, but a
    command name still ends there (`\\selectfont%` + newline + `Text` is not `\\selectfontText`)."""
    # An even run of backslashes before % is line breaks (\\), so the % starts a comment; an odd run escapes it.
    # hyperref lets a URL hold a raw %, so inside \href{..} and \url{..} it isn't a comment.
    url = r"(\\(?:href|url)\s*\{)([^{}\n]*)\}"
    tex = re.sub(url, lambda m: m.group(1) + re.sub(r"(?<!\\)%", r"\\%", m.group(2)) + "}", tex)
    pattern = r"(\\[A-Za-z]+)?(?<!\\)((?:\\\\)*)%[^\n]*\n?"
    return re.sub(pattern, lambda m: (m.group(1) + " " if m.group(1) else "") + m.group(2), tex)


_MAX_DEPTH = 5


def _read(path: Path) -> str:
    try:
        return _strip_comments(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise ResumeSyncError(f"can't read {path}: {exc}") from exc


def _expand(tex: str, folder: Path, files: list[Path], depth: int) -> str:
    """Replace every \\input{x} / \\include{x} with that file's text, the way LaTeX does (x.tex
    unless the name already ends in .tex; paths are relative to the resume folder)."""

    def one(m: re.Match) -> str:
        if depth >= _MAX_DEPTH:
            raise ResumeSyncError(f"\\input nested more than {_MAX_DEPTH} deep at {m.group(0)}")
        name = m.group(1).strip()
        path = folder / (name if name.endswith(".tex") else name + ".tex")
        files.append(path)
        return "\n" + _expand(_read(path), folder, files, depth + 1) + "\n"

    return re.sub(r"\\(?:input|include)\s*\{([^}]+)\}", one, tex)


def read_source(folder: str | Path = DEFAULT_SOURCE) -> Source:
    """main.tex's document body (everything between \\begin{document} and \\end{document}, or all
    of it if those are missing), with every \\input and \\include filled in."""
    folder = Path(folder).expanduser()
    main = folder / "main.tex"
    main_tex = _read(main)
    files = [main]
    m = re.search(r"\\begin\{document\}(.*?)(?:\\end\{document\}|\Z)", main_tex, re.DOTALL)
    # The preamble is left alone: it can \input TeX's own files (like glyphtounicode) that aren't here.
    body = m.group(1) if m else main_tex
    text = _expand(body, folder, files, 0)
    return Source(files=tuple(dict.fromkeys(files)), text=text)


# ---------------- LaTeX helpers ----------------


def _group(tex: str, pos: int) -> tuple[str, int]:
    """The brace group starting at or after `pos` (whitespace skipped): its contents and the index after it."""
    while pos < len(tex) and tex[pos].isspace():
        pos += 1
    if pos >= len(tex) or tex[pos] != "{":
        raise ResumeSyncError(f"expected '{{' near: {tex[pos:pos + 40]!r}")
    depth, start = 0, pos
    while pos < len(tex):
        c = tex[pos]
        if c == "\\":
            pos += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return tex[start + 1 : pos], pos + 1
        pos += 1
    raise ResumeSyncError(f"unclosed '{{' near: {tex[start:start + 40]!r}")


def _args(tex: str, pos: int, n: int) -> tuple[list[str], int]:
    out = []
    for _ in range(n):
        arg, pos = _group(tex, pos)
        out.append(arg)
    return out, pos


def _inline(tex: str) -> str:
    """LaTeX text to plain text on one line. Unknown commands are left in, for `_check` to catch."""
    out: list[str] = []
    i = 0
    while i < len(tex):
        c = tex[i]
        if c == "\\":
            nxt = tex[i + 1 : i + 2]
            if nxt in _ESCAPES:
                out.append(_ESCAPES[nxt])
                i += 2
                continue
            if nxt == "\\":  # a line break, maybe with a star and a length: \\*[4pt]
                out.append(" ")
                i = re.match(r"\\\\\*?(?:\s*\[[^\]]*\])?", tex[i:]).end() + i
                continue
            m = re.match(r"[A-Za-z]+", tex[i + 1 :])
            if not m:
                out.append(c)
                i += 1
                continue
            name, end = m.group(0), i + 1 + len(m.group(0))
            if name in _STYLE or name.startswith(_STYLE_PREFIXES):
                if tex[end : end + 1] == "*":  # \vspace*{..}
                    end += 1
                _, i = _args(tex, end, _STYLE.get(name, 0))
                continue
            if name in _KEEP_TEXT:
                args, i = _args(tex, end, _KEEP_TEXT[name])
                out.append(_inline(args[-1]))
                continue
            if name in _SYMBOLS:
                out.append(_SYMBOLS[name])
                i = end
                continue
            out.append(tex[i:end] + " ")  # unknown: kept, apart from its argument, so the check names it
            i = end
            continue
        if c == "$":
            raise ResumeSyncError(f"math mode ($...$) can't be converted to plain text, near: {tex[i:i + 40]!r}")
        if c in "{}":  # a bare group like {\bf x}: the braces go, the text stays
            i += 1
            continue
        out.append("\u00a0" if c == "~" else c)
        i += 1
    text = "".join(out).replace("\u00a0", " ")
    text = text.replace("---", "\u2014").replace("--", "\u2013")
    return re.sub(r"\s+", " ", text).strip()


def _check(markdown: str) -> None:
    left = re.findall(r"\\[A-Za-z]+|\\.|[{}]", markdown)
    if left:
        found = ", ".join(dict.fromkeys(left))
        raise ResumeSyncError(f"LaTeX the sync doesn't know how to convert is left in the resume: {found}")


def _sections(tex: str) -> list[tuple[str, str]]:
    """(title, body) for each \\section, in order. Text before the first section is the header."""
    found = list(re.finditer(r"\\section\*?\{", tex))
    out = []
    for k, m in enumerate(found):
        title, after = _group(tex, m.end() - 1)
        end = found[k + 1].start() if k + 1 < len(found) else len(tex)
        out.append((_inline(title), tex[after:end]))
    return out


def _entries(body: str) -> list[tuple[str, list[str], str]]:
    """(heading command, its args, the body up to the next heading) for each entry in a section."""
    pattern = re.compile(r"\\(" + "|".join(sorted(_HEADINGS, key=len, reverse=True)) + r")(?![A-Za-z])")
    found = list(pattern.finditer(body))
    out = []
    for k, m in enumerate(found):
        args, after = _args(body, m.end(), _HEADINGS[m.group(1)])
        end = found[k + 1].start() if k + 1 < len(found) else len(body)
        out.append((m.group(1), args, body[after:end]))
    lead = body[: found[0].start()] if found else body
    if _inline(lead):
        out.insert(0, ("", [], lead))
    return out


def _bullets_and_text(body: str) -> tuple[list[str], str]:
    """The \\item lines of any environment, and all the other text (outside environments, or inside
    one before its first \\item), so nothing is dropped without a trace."""
    bullets: list[str] = []
    env = re.compile(r"\\begin\{(\w+)\}(.*?)\\end\{\1\}", re.DOTALL)

    def take(m: re.Match) -> str:
        lead, *items = re.split(r"\\item(?![A-Za-z])", m.group(2))
        for item in items:
            bullets.append(_inline(re.sub(r"^\s*\[[^\]]*\]", "", item)))  # \item[label] text
        return f" {lead} "

    text = _inline(env.sub(take, body))
    return [b for b in bullets if b], text


# ---------------- building ----------------


def _definition(name: str) -> str:
    """Regex for the start of \\newcommand{\\name} or \\newcommand\\name (not \\nameLonger)."""
    n = re.escape(name)
    return r"\\(?:re)?newcommand\*?\s*(?:\{\\" + n + r"\}|\\" + n + r"(?![A-Za-z]))"


def _macro(tex: str, name: str) -> str:
    m = re.search(_definition(name), tex)
    if not m:
        return ""
    value, _ = _group(tex, m.end())
    return _inline(value)


def _header(tex: str) -> list[str]:
    name = _macro(tex, "yourName")
    if not name:
        raise ResumeSyncError("no \\yourName in the header")
    contact = [_macro(tex, "yourLocation"), _macro(tex, "yourEmail"), _macro(tex, "yourPhone")]
    if user := _macro(tex, "linkedInUserName"):
        contact.append(f"linkedin.com/in/{user}")
    if user := _macro(tex, "githubUserName"):
        contact.append(f"github.com/{user}")
    lines = [f"# {name}", ""]
    if any(contact):
        lines += [" | ".join(c for c in contact if c), ""]
    return lines


def _check_heading_definitions(tex: str) -> None:
    """The heading commands must take the arguments this reads, or a changed one would leak text."""
    for name, n in _HEADINGS.items():
        m = re.search(_definition(name) + r"\s*\[(\d+)\]", tex)
        if m and int(m.group(1)) != n:
            raise ResumeSyncError(
                f"\\{name} now takes {m.group(1)} arguments; the sync reads {n}. Update _HEADINGS in resume_sync.py"
            )


def _entry_lines(cmd: str, args: list[str], body: str) -> list[str]:
    a = [_inline(x) for x in args]
    bullets, text = _bullets_and_text(body)
    if cmd == "resumeHeading":  # {Company}{Title}{Place}{Dates}
        lines = [f"### {a[1]}, {a[0]}", " | ".join(x for x in (a[2], a[3]) if x)]
    elif cmd == "projectHeading":  # {Name}{URL}{Stack}: the URL is left out
        lines = [f"### {a[0]}", a[2]]
    elif cmd == "projectHeadingNoLink":  # {Name}{Stack}: a project with no link yet
        lines = [f"### {a[0]}", a[1]]
    elif cmd == "projectHeadingWithDate":  # {Name}{URL}{Stack}{Date}
        lines = [f"### {a[0]}", " | ".join(x for x in (a[2], a[3]) if x)]
    elif cmd == "educationHeading":  # {Degree}{School}{Place}
        lines = [f"### {a[0]}, {a[1]}", a[2]]
    else:  # text before the first heading
        lines = []
    lines = [x for x in lines if x]
    if text:
        lines += (["", text] if lines else [text])
    if bullets:
        lines += [""] + [f"- {b}" for b in bullets]
    return lines


def _skills_lines(body: str) -> list[str]:
    lines = []
    rest = body
    for m in list(re.finditer(r"\\singleItem(?![A-Za-z])", body)):
        (label, items), end = _args(body, m.end(), 2)
        rest = rest.replace(body[m.start() : end], " ", 1)
        label = _inline(label)
        lines.append(f"- **{label}** {_inline(items)}" if label else f"- {_inline(items)}")
    bullets, text = _bullets_and_text(rest)
    lines += [f"- {b}" for b in bullets]
    if text:
        lines.append(text)  # anything unexpected: kept, so a leftover command is caught
    return lines


def _section_blocks(title: str, body: str) -> tuple[str, list[list[str]]] | None:
    """The Markdown section this LaTeX section fills and its blocks (one per entry or paragraph);
    None if it's left out."""
    key = title.lower().strip()
    if key not in _SECTIONS:
        log.warning("resume sync: leaving out the section %r (not one of %s)", title, ", ".join(_ORDER))
        return None
    target = _SECTIONS[key]
    if target is None:
        return None
    if target == "Summary":
        blocks = [[p] for p in (_inline(part) for part in re.split(r"\n\s*\n", body)) if p]
    elif target == "Skills":
        blocks = [_skills_lines(body)]
    else:
        blocks = [_entry_lines(*e) for e in _entries(body)]
    return target, [b for b in blocks if b]


def build(source: Source) -> str:
    """The Markdown resume for this LaTeX source. Raises ResumeSyncError if any LaTeX would be left."""
    _check_heading_definitions(source.text)
    lines = _header(source.text)
    by_section: dict[str, list[list[str]]] = {}
    for title, body in _sections(source.text):
        try:
            found = _section_blocks(title, body)
        except ResumeSyncError as exc:
            raise ResumeSyncError(f"in the {title!r} section: {exc}") from exc
        if found:
            by_section.setdefault(found[0], []).extend(found[1])
    for target in _ORDER:
        blocks = by_section.get(target)
        if not blocks:
            continue
        lines += [f"## {target}", ""]
        for block in blocks:
            lines += block + [""]
    markdown = "\n".join(lines).rstrip() + "\n"
    _check(markdown)
    try:
        resume.parse(markdown)
    except resume.ResumeError as exc:
        raise ResumeSyncError(f"the rebuilt resume wouldn't score: {exc}") from exc
    return markdown


# ---------------- comparing and writing ----------------


def diff(current: str, new: str, current_name: str, new_name: str) -> list[str]:
    return list(
        difflib.unified_diff(current.splitlines(), new.splitlines(), fromfile=current_name, tofile=new_name, lineterm="")
    )


def write(path: str | Path, markdown: str) -> Path | None:
    """Write the resume, first copying the old one to <name>.bak (one copy, replaced each time).
    Atomic: a crash leaves the old file or the new one, never half of it. Returns the .bak path."""
    path = Path(path)
    backup = None
    if path.exists():
        backup = path.with_name(path.name + ".bak")
        shutil.copy2(path, backup)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(markdown)
            f.flush()
            os.fsync(f.fileno())
        if backup is not None:
            shutil.copymode(backup, tmp)  # mkstemp makes it 0600; keep the old file's mode
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return backup


def staleness(folder: str | Path, resume_path: str | Path) -> str | None:
    """A one-line warning if the LaTeX changed after resume.md was written and would build a
    different resume; None if it's current, or if there's no LaTeX folder to compare with."""
    folder, resume_path = Path(folder).expanduser(), Path(resume_path)
    if not (folder / "main.tex").exists():
        return None
    if not resume_path.exists():
        return f"resume: {resume_path} doesn't exist; run --sync-resume to build it from {folder}"
    try:
        source = read_source(folder)
        resume_mtime = resume_path.stat().st_mtime
        if all(f.stat().st_mtime <= resume_mtime for f in source.files):
            return None
        if build(source) == resume_path.read_text(encoding="utf-8"):
            return None
    except (ResumeSyncError, OSError, UnicodeDecodeError) as exc:
        return f"resume: {folder} changed since {resume_path.name} was built, and it can't be synced: {exc}"
    return f"resume: {folder} changed since {resume_path.name} was built; run --sync-resume to update it"
