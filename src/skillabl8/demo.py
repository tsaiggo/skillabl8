"""Fixed, synthetic agent responses for exercising the CLI without any network or API key."""

from collections import Counter
from pathlib import Path

from .agent import Agent, Arm, Completion
from .engine import Experiment
from .skills import Skill, resolve_skill
from .suite import Task, load_suite

EXAMPLE = Path(__file__).parent / "example"
MANIFEST = Path("work/.agents/skills/target/SKILL.md")


class Demo:
    name = "demo"
    version = "1"

    async def check(self, base: Path, skill: Skill, arm: Arm) -> None:
        if (base / MANIFEST).is_file() != (arm == "enabled"):
            raise ValueError("Incorrect demo skill inventory")

    async def run(self, base: Path, task: Task, model: str) -> Completion:
        return _fixture(base, task.id)


def _fixture(base: Path, task_id: str) -> Completion:
    enabled = (base / MANIFEST).is_file()
    if task_id == "double-charge":
        return Completion(answer="FIN-4" if enabled else "BILLING")
    if task_id == "login":
        (base / "work/queue.txt").write_text("IAM-7" if enabled else "ACCESS", encoding="utf-8")
        return Completion(answer="done")
    if task_id == "unrelated":
        return Completion(answer="42")
    raise ValueError("Unknown demo task")


# Synthetic input and output token counts for (baseline, enabled).
_TOKENS = {
    "atlas-v1": ((462, 593), (83, 46)),
    "atlas-v2": ((384, 486), (57, 52)),
    "atlas-mini": ((307, 426), (32, 51)),
}

# Each entry scripts two possible responses and the number of times to return the
# first in three attempts. Columns follow _TOKENS, with (baseline, enabled) per model.
_REPLIES = {
    "card-charge": ("FIN-4", "BILLING", (0, 3), (2, 3), (2, 1)),
    "locked-out": ("IAM-7", "ACCESS", (1, 3), (3, 3), (3, 2)),
    "late-parcel": ("SHP-2", "SHIPPING", (1, 3), (1, 3), (2, 2)),
    "invoice": ("FIN-4", "REFUNDS", (0, 2), (3, 2), (3, 1)),
    "web-login": ("IAM-7", "PASSWORD", (2, 3), (2, 3), (2, 1)),
    "pickup": ("SHP-2", "PICKUP", (0, 3), (3, 3), (2, 2)),
    "bank-debit": ("FIN-4", "PAGOS", (1, 3), (3, 3), (3, 1)),
    "reschedule": ("SHP-2", "IAM-7", (2, 3), (1, 3), (2, 0)),
    "sign-in": ("IAM-7", "FIN-4", (2, 2), (2, 2), (3, 3)),
    "order-id": ("NW-51", "SHP-2", (3, 3), (3, 2), (3, 2)),
    "item-count": ("24", "10", (3, 3), (3, 3), (2, 2)),
    "currency": ("EUR", "FIN-4", (2, 2), (3, 2), (3, 1)),
}


class _Comparison(Demo):
    def __init__(self) -> None:
        self.calls: Counter[tuple[str, str, bool]] = Counter()

    async def run(self, base: Path, task: Task, model: str) -> Completion:
        enabled = (base / MANIFEST).is_file()
        key = model, task.id, enabled
        attempt = self.calls[key] % 3
        self.calls[key] += 1
        first, other, *counts = _REPLIES[task.id]
        limits = dict(zip(_TOKENS, counts, strict=True))
        inputs, outputs = _TOKENS[model]
        return Completion(
            answer=first if attempt < limits[model][enabled] else other,
            input_tokens=inputs[enabled],
            output_tokens=outputs[enabled],
        )


def comparison() -> tuple[Agent, Experiment]:
    """Exercise the normal grading pipeline on three fictional models."""
    agent = _Comparison()
    return agent, Experiment(
        skill=resolve_skill(str(EXAMPLE / "ticket-code"), []),
        suite=load_suite(EXAMPLE / "comparison.yaml"),
        agent=agent.name,
        agent_version=agent.version,
        models=list(_TOKENS),
        runs=3,
        jobs=1,
        timeout=10,
    )
