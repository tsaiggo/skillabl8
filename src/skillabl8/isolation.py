"""Keep a grading suite out of the package copied into the enabled workspace."""

import hashlib
import stat
from pathlib import Path

from .evidence import task_input
from .skills import Skill
from .suite import Suite, load_suite

_EVAL_NAMES = {"eval", "evals", "suite", "suites", "evaluation", "evaluations"}
_OUTSIDE = "Keep the suite and all copies outside the tested skill directory"


def _evaluation_file(relative: Path) -> bool:
    if relative.suffix.casefold() not in {".yaml", ".yml", ".json"}:
        return False
    return relative.stem.casefold() in _EVAL_NAMES or any(
        part.casefold() in _EVAL_NAMES for part in relative.parts[:-1]
    )


def _digest(path: Path) -> bytes:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def check_suite_location(skill: Skill, suite: Suite, source: Path | None = None) -> None:
    """Check aliases and exact copies, then compare likely bundled evaluation files."""
    if source is not None:
        source = source.expanduser().resolve(strict=True)
        if source.is_relative_to(skill.path):
            raise ValueError(_OUTSIDE)
    size = source.stat().st_size if source is not None else None
    digest = None
    targets = {task_input(task) for task in suite.tasks if task.kind == "target"}
    if not targets:
        targets = {task_input(task) for task in suite.tasks}
    # Don't parse arbitrary assets. Bound parsing even for a large evaluation
    # tree, and fail closed if we cannot rule out a copy of the answer key.
    byte_budget = 4 * 1024 * 1024
    file_budget = 128
    for path in skill.path.rglob("*"):
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            continue
        if source is not None and info.st_size == size:
            if digest is None:
                digest = _digest(source)
            if _digest(path) == digest:
                raise ValueError(_OUTSIDE)
        if not _evaluation_file(path.relative_to(skill.path)):
            continue
        byte_budget -= info.st_size
        file_budget -= 1
        if byte_budget < 0 or file_budget < 0:
            raise ValueError("Too many bundled evaluation files. Move them outside the skill.")
        try:
            bundled = load_suite(path)
        except ValueError:
            # Other tools' configuration and rubrics need not use our format.
            continue
        if any(task_input(task) in targets for task in bundled.tasks):
            raise ValueError(_OUTSIDE)
