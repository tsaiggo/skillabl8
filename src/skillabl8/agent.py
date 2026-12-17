"""Interface for an isolated arm of a paired experiment."""

from pathlib import Path
from typing import Literal, Protocol

from pydantic import Field

from .skills import Skill
from .suite import StrictModel, Task

type Arm = Literal["baseline", "enabled"]
type SkillRead = Literal["verified", "partial", "not_observed", "unknown"]
type SkillReadEvidence = Literal[
    "codex_cat",
    "codex_sed",
    "codex_head",
    "codex_chunked",
    "codex_read",
    "claude_read",
    "claude_skill",
    "api_injected",
]


class Completion(StrictModel):
    answer: str
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    skill_read: SkillRead = "unknown"
    skill_read_evidence: SkillReadEvidence | None = None


class Agent(Protocol):
    name: str
    version: str

    async def check(self, base: Path, skill: Skill, arm: Arm) -> None:
        """Abort before inference when the expected skill inventory cannot be confirmed."""
        ...

    async def run(self, base: Path, task: Task, model: str) -> Completion: ...
