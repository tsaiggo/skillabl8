"""Paired experiments, independent of CLI formatting and storage."""

import asyncio
import itertools
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Literal, Self
from uuid import uuid4

from pydantic import (
    Field,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

from . import providers
from .agent import Agent, Arm, Completion, SkillRead, SkillReadEvidence
from .capabilities import TrackId
from .evidence import TaskEvidence
from .sandbox import SandboxMode, SandboxResult, require_sandbox, run_sandbox_check
from .skills import Skill, copy_skill
from .suite import StrictModel, Suite, Task

ARMS: tuple[Arm, Arm] = ("baseline", "enabled")
type Purpose = Literal["eval", "try", "audit", "upgrade"]
type TrialKey = tuple[str, str, int, Arm]


class Experiment(StrictModel):
    id: str = Field(default_factory=lambda: uuid4().hex, pattern=r"^[0-9a-f]{32}$")
    created: datetime = Field(default_factory=lambda: datetime.now(UTC))
    resumed_from: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    track: TrackId | None = None
    skill: Skill
    suite: Suite
    suite_source: str = "manual"
    # Older manifests do not contain these checks. Never reconstruct them from
    # a skill that may have been edited, removed, or downloaded temporarily.
    task_evidence: TaskEvidence | None = None
    purpose: Purpose = "eval"
    candidate_ref: str | None = None
    agent: str
    agent_version: str
    models: list[str] = Field(min_length=1)
    runs: int = Field(ge=1)
    timeout: int = Field(ge=1)
    jobs: int = Field(ge=1)

    @model_serializer(mode="wrap")
    def serialize(self, handler: SerializerFunctionWrapHandler) -> dict:
        data = handler(self)
        if self.resumed_from is None:
            data.pop("resumed_from", None)
        if self.track is None:
            data.pop("track", None)
        return data

    @field_validator("models")
    @classmethod
    def unique_models(cls, names: list[str]) -> list[str]:
        if any(not name.strip() or name != name.strip() or name.startswith("-") for name in names):
            raise ValueError("Expected non-empty model IDs with no surrounding spaces")
        if len(set(names)) != len(names):
            raise ValueError("Duplicate model. Use --runs for repeats.")
        return names

    @model_validator(mode="after")
    def check_purpose(self) -> Self:
        if self.purpose == "upgrade" and len(self.models) != 2:
            raise ValueError("Upgrade requires an ordered pair of models")
        if self.candidate_ref is not None and self.purpose != "try":
            raise ValueError("Only a candidate trial may specify a source")
        return self

    def pairs(self) -> Iterator[tuple[str, Task, int]]:
        return itertools.product(self.models, self.suite.tasks, range(1, self.runs + 1))

    @property
    def count(self) -> int:
        return len(self.models) * len(self.suite.tasks) * self.runs * 2


class Trial(StrictModel):
    model: str
    task_id: str
    repeat: int
    arm: Arm
    visible: bool | None = None
    loaded: bool | None = None
    skill_read: SkillRead = "unknown"
    skill_read_evidence: SkillReadEvidence | None = None
    elapsed_ms: int | None = Field(default=None, ge=0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    answer: str | None = None
    files: dict[str, str | None] = Field(default_factory=dict)
    checks: dict[str, bool] = Field(default_factory=dict)
    sandbox: SandboxResult | None = None
    passed: bool | None = None
    error: str | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler: SerializerFunctionWrapHandler) -> dict:
        data = handler(self)
        if self.sandbox is None:
            data.pop("sandbox", None)
        return data


@contextmanager
def _workspace(skill: Skill, arm: Arm, suite: Suite | None = None) -> Iterator[Path]:
    with TemporaryDirectory(prefix="skillabl8-") as folder:
        base = Path(folder).resolve()
        work = base / "work"
        work.mkdir()
        if arm == "enabled":
            frozen = suite.author.cases.values() if suite and suite.author else ()
            copy_skill(
                skill,
                work / ".agents/skills/target",
                private_sha256=frozenset(c.source_sha256 for c in frozen),
            )
        yield base


async def preflight(
    agent: Agent, skill: Skill, suite: Suite | None = None, *, sandbox: SandboxMode = "off"
) -> None:
    """Check both environments (and opt-in Layer 2 sandbox readiness) before any billable work."""
    require_sandbox(suite, sandbox)
    for arm in ARMS:
        with _workspace(skill, arm, suite) as base:
            async with asyncio.timeout(30):
                await agent.check(base, skill, arm)


async def _trial(
    agent: Agent,
    plan: Experiment,
    model: str,
    task: Task,
    repeat: int,
    arm: Arm,
    *,
    retries: int = 0,
    sandbox: SandboxMode = "off",
) -> Trial:
    record = Trial(model=model, task_id=task.id, repeat=repeat, arm=arm)
    for attempt in range(retries + 1):
        if attempt:
            await asyncio.sleep(min(8.0, 0.5 * (2 ** (attempt - 1))))
        record = Trial(model=model, task_id=task.id, repeat=repeat, arm=arm)
        try:
            with _workspace(plan.skill, arm, plan.suite) as base:
                work = base / "work"
                task.prepare(work)
                async with asyncio.timeout(30):
                    await agent.check(base, plan.skill, arm)
                record.visible = arm == "enabled"
                start = perf_counter()
                async with asyncio.timeout(plan.timeout):
                    result: Completion = await agent.run(base, task, model)
                record.elapsed_ms = round(1000 * (perf_counter() - start))
                verified = result.skill_read == "verified"
                observed = result.skill_read in ("verified", "partial")
                if observed != (result.skill_read_evidence is not None) or (
                    observed and arm == "baseline"
                ):
                    record.visible = None
                    raise ValueError("Inconsistent target skill read evidence")
                if arm == "enabled":
                    record.skill_read = result.skill_read
                    record.skill_read_evidence = result.skill_read_evidence
                    record.loaded = True if verified else None
                record.answer = result.answer
                record.input_tokens = result.input_tokens
                record.output_tokens = result.output_tokens
                record.files = task.collect(work)
                sandbox_passed: bool | None = None
                if task.expect.command is not None:
                    if sandbox == "off":
                        raise ValueError("Sandbox execution requires --sandbox docker or local.")
                    record.sandbox = await run_sandbox_check(
                        work, task.expect.command, mode=sandbox
                    )
                    sandbox_passed = record.sandbox.passed
                record.checks, record.passed = task.expect.score(
                    record.answer, record.files, sandbox_passed=sandbox_passed
                )
                return record
        except (TimeoutError, providers.TransientProviderError) as error:
            record.error = str(error).strip() or type(error).__name__
            record.passed = None
            if attempt < retries and record.visible is not None:
                continue
            return record
        except (ValueError, OSError, RuntimeError) as error:
            record.error = str(error).strip() or type(error).__name__
            record.passed = None
            return record
    return record


async def execute(
    agent: Agent,
    plan: Experiment,
    save: Callable[[Trial], None],
    *,
    retries: int = 0,
    max_tokens: int | None = None,
    existing: dict[TrialKey, Trial] | None = None,
    sandbox: SandboxMode = "off",
    cancel: Callable[[], bool] | None = None,
) -> None:
    """Bound concurrent pairs. Supports resuming verified trials, transient retries, token caps, cancellation, and Layer 2 sandbox."""
    if retries < 0 or retries > 5:
        raise ValueError("Retries must be between 0 and 5.")
    if max_tokens is not None and max_tokens < 1:
        raise ValueError("Token budget (--max-tokens) must be at least 1.")
    require_sandbox(plan.suite, sandbox)
    reused = existing or {}
    pairs = plan.pairs()
    rng = Random(plan.id)
    stopped_models: set[str] = set()
    isolation_failed = False
    budget_exhausted = False
    spent_tokens = 0

    async def worker() -> None:
        nonlocal isolation_failed, budget_exhausted, spent_tokens
        for model, task, repeat in pairs:
            if isolation_failed or budget_exhausted or (cancel and cancel()):
                return
            # Avoid running the baseline first in every pair.
            order = ARMS if rng.getrandbits(1) else ARMS[::-1]
            # Check if both arms were already completed in a resumed run.
            cached = [reused.get((model, task.id, repeat, arm)) for arm in order]
            if all(t is not None and t.error is None for t in cached):
                for t in cached:
                    assert t is not None
                    save(t)
                continue
            if max_tokens is not None and spent_tokens >= max_tokens:
                budget_exhausted = True
                return
            for arm, prior in zip(order, cached, strict=True):
                if isolation_failed or (cancel and cancel()):
                    return
                if model in stopped_models:
                    break
                if prior is not None and prior.error is None:
                    save(prior)
                    continue
                trial = await _trial(
                    agent, plan, model, task, repeat, arm, retries=retries, sandbox=sandbox
                )
                save(trial)
                spent_tokens += (trial.input_tokens or 0) + (trial.output_tokens or 0)
                if trial.error is not None:
                    # Don't pay for more unmatched trials. An ordinary check failure
                    # (passed=False) is a valid outcome and must still be paired.
                    stopped_models.add(model)
                    if trial.visible is None:
                        isolation_failed = True

    async with asyncio.TaskGroup() as group:
        for _ in range(min(plan.jobs, plan.count // 2)):
            group.create_task(worker())
