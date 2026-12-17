"""Freeze task provenance while the candidate package is still available."""

import unicodedata
from collections import defaultdict

from pydantic import model_validator

from .generate import MAX_MANIFEST_BYTES, matches_csv_template, replayed_targets
from .skills import Skill
from .suite import StrictModel, Suite, Task


class TaskEvidence(StrictModel):
    replayed: list[str]
    duplicates: list[str]
    provenance_checked: bool = False

    @model_validator(mode="before")
    @classmethod
    def _legacy_evidence(cls, value: object) -> object:
        # Capped runs did not record whether the generator could inspect the
        # manifest for replays. Never upgrade such a review during playback.
        if isinstance(value, dict) and "read_limit" in value and "provenance_checked" not in value:
            value = value.copy()
            value["provenance_checked"] = value.pop("read_limit") is None
        return value

    @property
    def warning(self) -> str | None:
        if not self.provenance_checked:
            return "Could not verify that targets are independent of skill examples. Review only."
        if self.duplicates:
            return "Possible duplicate inputs. Review whitespace variants before deciding."
        if self.replayed:
            return "Skill examples are replays. Only new target cases count toward a decision."
        return None


def _normalized(text: str) -> str:
    # Only detect suspect inputs. Never rewrite the actual prompt, code or files.
    return " ".join(unicodedata.normalize("NFKC", text).split())


def task_input(task: Task) -> tuple[str, tuple[tuple[str, str], ...]]:
    """A grading rule, task ID or order change cannot make an input novel."""
    files = tuple(sorted((key, _normalized(value)) for key, value in task.files.items()))
    return _normalized(task.prompt).rstrip(".。!? "), files


def classify_tasks(
    skill: Skill,
    suite: Suite,
    *,
    replay_only: bool = False,
    author_inputs: list[Task] | None = None,
    allow_skill_sha_mismatch: bool = False,
) -> TaskEvidence:
    if not allow_skill_sha_mismatch and (
        (suite.generation and suite.generation.skill_sha256 != skill.sha256)
        or (suite.author and suite.author.skill_sha256 != skill.sha256)
    ):
        raise ValueError("Skill hash differs from the frozen suite. Regenerate for this package.")
    size = (skill.path / "SKILL.md").stat().st_size
    # Custom eval accepts larger manifests than the offline question generator.
    # Keep their descriptive scores, but do not infer from uninspectable inputs.
    can_inspect = size <= MAX_MANIFEST_BYTES
    if can_inspect and matches_csv_template(skill, suite):
        raise ValueError("The CSV template conflicts with this skill. Supply compatible cases.")
    groups = defaultdict(list)
    for task in suite.tasks:
        groups[task_input(task)].append(task.id)
    replayed = []
    if replay_only:
        replayed = [task.id for task in suite.tasks if task.kind == "target"]
    elif can_inspect:
        replayed = replayed_targets(skill, suite)
    if author_inputs:
        known = {task_input(t) for t in author_inputs}
        replayed.extend(
            t.id
            for t in suite.tasks
            if t.kind == "target" and t.id not in replayed and task_input(t) in known
        )
    return TaskEvidence(
        replayed=replayed,
        duplicates=[task for group in groups.values() if len(group) > 1 for task in group],
        provenance_checked=can_inspect,
    )
