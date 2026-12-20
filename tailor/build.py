"""Build a picks file with the resume builder's CLI, and keep it to exactly one page.

`uv run build --picks <file> --out <pdf>` in the resume project. Exit 2 means it ran past one
page (the builder writes nothing then). Each time, the weakest remaining bullet (last in the
writer's rank) is dropped and the build runs again. Fonts, margins and spacing are never touched,
no Work Experience job loses its last bullet, and Additional Experience and projects are never
dropped. If nothing more can go, it stops and says what spilled.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pypdf import PdfReader

from . import checks
from .claude import TailorError
from .library import Library


class StillTooLong(TailorError):
    """Every droppable bullet is gone and it still runs past one page."""

    def __init__(self, message: str, dropped: list[str] | None = None):
        super().__init__(message)
        self.dropped = list(dropped or [])


@dataclass
class BuildResult:
    picks: dict
    pdf: Path
    dropped: list[str] = field(default_factory=list)
    """"owner/bullet" refs dropped to fit, in the order they went."""


@dataclass
class Outcome:
    code: int
    message: str

    @property
    def overflow(self) -> bool:
        """The builder's own "runs past one page" (exit 2 with its message). uv exits 2 on its own
        errors too ("Failed to spawn"), which must not be read as a long resume."""
        return self.code == 2 and "runs onto" in self.message and "must fit on one" in self.message


BUILD_TIMEOUT = 180.0


Builder = Callable[[Path, Path], Outcome]


def cli_builder(resume_dir: Path) -> Builder:
    """Run the resume project's build command."""

    def run(picks_path: Path, out: Path) -> Outcome:
        env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}  # use the resume project's venv
        try:
            # --frozen: never rewrite the resume project's uv.lock or re-resolve its dependencies.
            proc = subprocess.run(
                ["uv", "run", "--frozen", "--quiet", "build", "--picks", str(picks_path), "--out", str(out)],
                cwd=resume_dir,
                capture_output=True,
                text=True,
                env=env,
                timeout=BUILD_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            return Outcome(1, f"the resume build didn't finish within {BUILD_TIMEOUT:.0f}s (xelatex stuck?)")
        return Outcome(proc.returncode, (proc.stderr or proc.stdout).strip())

    return run


def page_count(pdf: Path) -> int:
    return len(PdfReader(pdf).pages)


def write_picks(picks: dict, path: Path, header: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(picks, sort_keys=False, allow_unicode=True, width=100)
    path.write_text(header + text, encoding="utf-8")


def build_one_page(
    picks: dict,
    rank: list[str],
    lib: Library,
    builder: Builder,
    work: Path,
    name: str,
    out: Path,
    log: Callable[[str], None] = lambda _m: None,
) -> BuildResult:
    """Build `picks` (as work/<name>.yaml, so its LaTeX lands in the resume's build/<name>/) to
    `out`, dropping the weakest bullet until it fits on one page. `rank` is best first."""
    dropped: list[str] = []
    picks_path = work / f"{name}.yaml"
    while True:
        write_picks(picks, picks_path)
        result = builder(picks_path, out)
        if result.code == 0:
            pages = page_count(out)
            if pages != 1:
                raise TailorError(f"the builder said it built one page, but {out} has {pages}")
            return BuildResult(picks=picks, pdf=out, dropped=dropped)
        if not result.overflow:
            raise TailorError(f"the resume build failed (exit {result.code}):\n{result.message}")
        candidates = [ref for ref in reversed(rank) if ref not in dropped and checks.droppable(picks, ref)]
        if not candidates:
            raise StillTooLong(
                "the tailored resume still runs past one page after dropping every bullet that can go "
                "(each job keeps at least one; jobs, Additional Experience and projects are never dropped, "
                "and fonts and spacing are never shrunk).\n"
                f"Dropped so far: {', '.join(dropped) or 'nothing'}.\n"
                "Tell me what to cut: a project, or the summary shortened.\n"
                f"Builder said:\n{result.message}",
                dropped,
            )
        weakest = candidates[0]
        log(f"  over one page; dropping the weakest bullet: {weakest}")
        picks = checks.drop_bullet(picks, weakest)
        dropped.append(weakest)
