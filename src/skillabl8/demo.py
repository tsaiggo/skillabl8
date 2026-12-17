"""Fixed, synthetic agent responses for exercising the CLI without any network or API key."""

import asyncio
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from .agent import Agent, Arm, Completion, SkillRead, SkillReadEvidence
from .capabilities import TrackId
from .engine import Experiment, execute
from .skills import Skill, resolve_skill
from .store import Store
from .suite import Expectations, Suite, Task, load_suite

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
        track="meta",
        suite=load_suite(EXAMPLE / "comparison.yaml"),
        agent=agent.name,
        agent_version=agent.version,
        models=list(_TOKENS),
        runs=3,
        jobs=1,
        timeout=10,
    )


_WORKBENCH_MODELS = ["atlas-v1", "atlas-v2", "atlas-mini"]
# Per-track simulated pass counts out of 6 targets: (base_passes, enabled_passes) per model.
_WORKBENCH_SPECS: tuple[
    tuple[TrackId, str, str, dict[str, tuple[int, int]], dict[str, bool]], ...
] = (
    (
        "knowledge",
        "react-best-practices",
        "React and Next.js performance guidelines.",
        {"atlas-v1": (1, 6), "atlas-v2": (6, 6), "atlas-mini": (1, 5)},
        {"atlas-v1": True, "atlas-v2": True, "atlas-mini": True},
    ),
    (
        "workflow",
        "systematic-debugging",
        "Root-cause debugging workflow before patching.",
        {"atlas-v1": (1, 5), "atlas-v2": (2, 6), "atlas-mini": (2, 3)},
        {"atlas-v1": True, "atlas-v2": True, "atlas-mini": True},
    ),
    (
        "visual",
        "frontend-design",
        "Distinctive production frontend UI design craft.",
        {"atlas-v1": (1, 6), "atlas-v2": (2, 6), "atlas-mini": (0, 5)},
        {"atlas-v1": True, "atlas-v2": True, "atlas-mini": True},
    ),
    (
        "prose",
        "unslop",
        "Remove AI writing patterns while preserving facts.",
        {"atlas-v1": (1, 6), "atlas-v2": (2, 6), "atlas-mini": (5, 0)},
        {"atlas-v1": True, "atlas-v2": True, "atlas-mini": False},
    ),
    (
        "tooling",
        "agent-browser",
        "Browser automation CLI workflow via CDP.",
        {"atlas-v1": (0, 6), "atlas-v2": (1, 6), "atlas-mini": (0, 5)},
        {"atlas-v1": True, "atlas-v2": True, "atlas-mini": True},
    ),
    (
        "meta",
        "ticket-code",
        "Route support tickets to internal queue codes (v1).",
        {"atlas-v1": (1, 3), "atlas-v2": (2, 3), "atlas-mini": (2, 1)},
        {"atlas-v1": True, "atlas-v2": False, "atlas-mini": False},
    ),
)


class _ScriptedWorkbenchDemo(Demo):
    def __init__(
        self,
        target_scores: dict[str, tuple[int, int]],
        control_enabled_ok: dict[str, bool],
    ):
        self.target_scores = target_scores
        self.control_enabled_ok = control_enabled_ok

    async def run(self, base: Path, task: Task, model: str) -> Completion:
        enabled = (base / MANIFEST).is_file()
        in_tok, out_tok = _TOKENS[model]
        read_state: SkillRead = "verified" if enabled else "unknown"
        read_ev: SkillReadEvidence | None = "api_injected" if enabled else None
        if task.kind == "control":
            ok = self.control_enabled_ok[model] if enabled else True
            return Completion(
                answer=(task.expect.answer or "CTRL") if ok else "OFF_SCOPE",
                input_tokens=in_tok[enabled],
                output_tokens=out_tok[enabled],
                skill_read=read_state,
                skill_read_evidence=read_ev,
            )
        idx = int(task.id.rsplit("-", 1)[-1])
        b_pass, e_pass = self.target_scores[model]
        ok = idx <= (e_pass if enabled else b_pass)
        return Completion(
            answer=(task.expect.answer or "OK") if ok else "MISS",
            input_tokens=in_tok[enabled],
            output_tokens=out_tok[enabled],
            skill_read=read_state,
            skill_read_evidence=read_ev,
        )


def _workbench_suite(slug: str) -> Suite:
    tasks = [
        Task(
            id=f"{slug}-t-{i}",
            kind="target",
            prompt=f"Simulated {slug} evaluation case #{i}.",
            expect=Expectations(answer=f"{slug.upper()}-{i}"),
        )
        for i in range(1, 7)
    ]
    tasks.append(
        Task(
            id=f"{slug}-ctrl",
            kind="control",
            prompt=f"Simulated {slug} adjacent control check.",
            expect=Expectations(answer="CTRL-OK"),
        )
    )
    return Suite(version=1, tasks=tasks)


def populate_workbench_demo(store: Store) -> list[dict[str, object]]:
    """Run offline synthetic experiments covering all 6 tracks plus a v1 -> v2 meta pair."""
    runs: list[dict[str, object]] = []
    with TemporaryDirectory(prefix="skillabl8-wb-demo-") as folder:
        root = Path(folder).resolve()
        meta_suite = _workbench_suite("ticket-code")
        for track, name, desc, scores, ctrl_ok in _WORKBENCH_SPECS:
            sdir = root / f"{name}-v1"
            sdir.mkdir(parents=True)
            (sdir / "SKILL.md").write_text(
                f"---\nname: {name}\ndescription: {desc}\n---\n# {name}\nSimulated v1.\n",
                encoding="utf-8",
            )
            skill = resolve_skill(str(sdir), [])
            suite = meta_suite if name == "ticket-code" else _workbench_suite(name)
            agent = _ScriptedWorkbenchDemo(scores, ctrl_ok)
            plan = Experiment(
                purpose="audit",
                skill=skill,
                track=track,
                suite=suite,
                suite_source="manual",
                agent=agent.name,
                agent_version=agent.version,
                models=list(_WORKBENCH_MODELS),
                runs=1,
                jobs=1,
                timeout=10,
            )
            with store.record(plan) as save:
                asyncio.run(execute(agent, plan, save))
            runs.append({"run_id": plan.id, "skill": name, "track": track, "version": "v1"})

        # Add ticket-code v2 on the exact same suite so Compare v1 -> v2 is immediately populated.
        v2_dir = root / "ticket-code-v2"
        v2_dir.mkdir(parents=True)
        (v2_dir / "SKILL.md").write_text(
            "---\nname: ticket-code\ndescription: Route support tickets cleanly without control regressions.\n---\n"
            "# ticket-code\nSimulated v2.\n",
            encoding="utf-8",
        )
        v2_skill = resolve_skill(str(v2_dir), [])
        v2_agent = _ScriptedWorkbenchDemo(
            {"atlas-v1": (1, 6), "atlas-v2": (2, 6), "atlas-mini": (2, 5)},
            {"atlas-v1": True, "atlas-v2": True, "atlas-mini": True},
        )
        v2_plan = Experiment(
            purpose="audit",
            skill=v2_skill,
            track="meta",
            suite=meta_suite,
            suite_source="manual",
            agent=v2_agent.name,
            agent_version=v2_agent.version,
            models=list(_WORKBENCH_MODELS),
            runs=1,
            jobs=1,
            timeout=10,
        )
        with store.record(v2_plan) as save:
            asyncio.run(execute(v2_agent, v2_plan, save))
        runs.append(
            {"run_id": v2_plan.id, "skill": "ticket-code", "track": "meta", "version": "v2"}
        )
    return runs
