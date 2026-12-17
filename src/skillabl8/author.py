"""Import author examples privately and keep them separate from independent tasks."""

from dataclasses import dataclass

from .analysis import Summary
from .author_source import discover, read_author
from .evidence import task_input
from .skills import Skill
from .suite import AuthorManifest, AuthorRubric, Expectations, StrictModel, Suite, Task


class AuthorInfo(StrictModel):
    """Only counts and provenance labels are suitable for public reports."""

    selected: bool
    sources: list[str]
    automatic: int
    manual: int
    skipped: int
    generators_known: int
    tune: int
    holdout: int

    @property
    def count(self) -> int:
        return self.manual + self.automatic


class AuthorResult(StrictModel):
    scored: Summary
    pending_pairs: int
    reviewed_pairs: int
    judged_pairs: int = 0
    incomplete_pairs: int
    generator_overlap: bool | None


def _info(
    tasks: list[Task], cases: dict[str, AuthorRubric], skipped: int, *, selected: bool
) -> AuthorInfo:
    manual = sum(task.expect.manual for task in tasks if task.kind == "author")
    return AuthorInfo(
        selected=selected,
        sources=sorted({c.source for c in cases.values()}),
        automatic=len(cases) - manual,
        manual=manual,
        skipped=skipped,
        generators_known=sum(bool(c.generator_model) for c in cases.values()),
        tune=sum(c.split == "tune" for c in cases.values()),
        holdout=sum(c.split == "holdout" for c in cases.values()),
    )


def frozen_info(suite: Suite) -> AuthorInfo | None:
    if not (author := suite.author):
        return None
    return _info(suite.tasks, author.cases, author.skipped, selected=True)


@dataclass
class AuthorDraft:
    tasks: list[Task]
    cases: dict[str, AuthorRubric]
    skipped: int

    @property
    def info(self) -> AuthorInfo | None:
        if not self.skipped and not self.tasks:
            return None
        return _info(self.tasks, self.cases, self.skipped, selected=False)

    def attach(self, skill: Skill, base: Suite | None) -> Suite:
        if base and base.author:
            raise ValueError(
                "This suite already includes frozen author evals. Omit --author-evals."
            )
        if not self.tasks:
            raise ValueError("No usable author evals. Check evals.json and the declared fixtures.")
        if base and {task_input(t) for t in base.tasks}.intersection(
            task_input(t) for t in self.tasks
        ):
            raise ValueError(
                "Duplicate input across author and independent cases. Choose another suite."
            )
        tasks = [*base.tasks, *self.tasks] if base else self.tasks
        gen = base.generation if base else None
        author = AuthorManifest(
            skill_sha256=skill.sha256,
            cases=self.cases,
            skipped=self.skipped,
            checksum="0" * 64,
        )
        author.checksum = author.signature(tasks, gen)
        return Suite(
            version=1,
            tasks=tasks,
            generation=gen,
            author=author,
            benchmark=base.benchmark if base else None,
        )


def inspect_author(skill: Skill) -> AuthorDraft:
    """Discover on disk only. No source names, prompts, rubrics or parser errors in summaries."""
    draft = AuthorDraft([], {}, 0)
    try:
        paths = discover(skill)
    except (ValueError, OSError):
        return AuthorDraft([], {}, 1)
    seen = set()
    for path in paths:
        try:
            rows = read_author(skill, path)
        except (ValueError, OSError):
            draft.skipped += 1
            continue
        for row in rows:
            if row.issue:
                draft.skipped += 1
                continue
            try:
                task = Task(
                    id=f"author-{len(draft.tasks) + 1}",
                    kind="author",
                    prompt=row.prompt,
                    files=row.files,
                    expect=row.expect or Expectations(manual=True),
                )
                task.validate_workspace()
                rubric = AuthorRubric(
                    original_id=row.id,
                    source="bundled" if path.is_relative_to(skill.path) else "repository",
                    source_sha256=row.source_sha256,
                    expected_output=row.expected_output,
                    criteria=row.criteria,
                    split=row.split,
                    provenance=row.provenance,
                    generator_model=row.generator_model,
                )
            except ValueError:
                draft.skipped += 1
                continue
            key = task_input(task)
            if key in seen:
                draft.skipped += 1
                continue
            seen.add(key)
            draft.tasks.append(task)
            draft.cases[task.id] = rubric
    return draft
