"""SQLite stores the run manifest and status. The JSONL file is the trial evidence."""

import hashlib
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from statistics import mean
from typing import Literal

from pydantic import BaseModel, Field

from .advice import Assessment, assess
from .agent import Arm
from .analysis import Pair, Summary, analyze
from .decisions import Decision, Metrics, Upgrade, compare_upgrade, decide
from .engine import ARMS, Experiment, Purpose, Trial
from .evidence import TaskEvidence


class RunInfo(BaseModel):
    id: str
    created: str
    agent: str
    agent_version: str
    skill: str
    skill_sha256: str
    suite_sha256: str
    suite_source: str = "manual"
    purpose: Purpose = "eval"
    candidate_ref: str | None = None
    models: list[str]

    @classmethod
    def from_plan(cls, plan: Experiment) -> "RunInfo":
        return cls(
            id=plan.id,
            created=plan.created.isoformat(),
            agent=plan.agent,
            agent_version=plan.agent_version,
            skill=plan.skill.name,
            skill_sha256=plan.skill.sha256,
            suite_sha256=plan.suite.sha256,
            suite_source=plan.suite_source,
            purpose=plan.purpose,
            candidate_ref=plan.candidate_ref,
            models=plan.models,
        )


class Report(RunInfo):
    task_evidence: TaskEvidence | None = None
    status: Literal["complete", "incomplete"]
    expected: int
    recorded: int
    evidence: Path
    summaries: dict[str, Summary]
    assessments: dict[str, Assessment] = Field(default_factory=dict)
    decisions: dict[str, Decision] = Field(default_factory=dict)
    upgrade: Upgrade | None = None
    metrics: dict[str, dict[Arm, Metrics]]
    errors: list[str]


def _average(values: list[int | None]) -> float | None:
    measured = [x for x in values if x is not None]
    return mean(measured) if measured and len(measured) == len(values) else None


def _metrics(rows: list[Trial]) -> Metrics:
    return Metrics(
        elapsed_ms=_average([t.elapsed_ms for t in rows]),
        input_tokens=_average([t.input_tokens for t in rows]),
        output_tokens=_average([t.output_tokens for t in rows]),
    )


class Store:
    def __init__(self, root: Path):
        self.root = root.expanduser().resolve()
        self.db = self.root / "runs.sqlite3"

    @staticmethod
    def _plan(selected: str, created: str, manifest: str) -> Experiment:
        plan = Experiment.model_validate_json(manifest)
        if plan.id != selected or plan.created.isoformat() != created:
            raise ValueError("Run identity does not match its manifest")
        return plan

    def history(self, limit: int) -> list[RunInfo]:
        """Read the index only. Never infer verdicts without verifying evidence."""
        if not self.db.is_file():
            return []
        with closing(sqlite3.connect(self.db)) as db:
            rows = db.execute(
                "SELECT id, created, manifest FROM runs ORDER BY created DESC LIMIT ?", (limit,)
            )
            return [RunInfo.from_plan(self._plan(*row)) for row in rows]

    @contextmanager
    def record(self, plan: Experiment) -> Iterator[Callable[[Trial], None]]:
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        folder = self.root / plan.id
        folder.mkdir(mode=0o700)
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY, created TEXT NOT NULL, manifest TEXT NOT NULL, digest TEXT
            )""")
            manifest = plan.model_dump_json()
            conn.execute(
                "INSERT INTO runs VALUES (?, ?, ?, NULL)",
                (plan.id, plan.created.isoformat(), manifest),
            )
            conn.commit()
            digest = hashlib.sha256(manifest.encode())
            with (folder / "trials.jsonl").open("xb") as f:

                def write(trial: Trial) -> None:
                    line = (trial.model_dump_json() + "\n").encode()
                    f.write(line)
                    f.flush()
                    digest.update(line)

                yield write
            conn.execute("UPDATE runs SET digest = ? WHERE id = ?", (digest.hexdigest(), plan.id))
            conn.commit()

    def report(self, run_id: str | None = None) -> Report:
        if not self.db.is_file():
            raise ValueError(f"No saved experiments in {self.root}")
        with closing(sqlite3.connect(self.db)) as db:
            row = db.execute(
                "SELECT id, created, manifest, digest FROM runs WHERE (? IS NULL OR id = ?) "
                "ORDER BY created DESC LIMIT 1",
                (run_id, run_id),
            ).fetchone()
        if row is None:
            raise ValueError(f"No experiment found: {run_id or 'latest'}")
        selected, created, manifest, checksum = row
        plan = self._plan(selected, created, manifest)
        path = self.root / plan.id / "trials.jsonl"
        digest = hashlib.sha256(manifest.encode())
        actual = {}
        tasks = {task.id: task for task in plan.suite.tasks}
        errors: list[str] = []
        with path.open("rb") as file:
            for line in file:
                digest.update(line)
                t = Trial.model_validate_json(line)
                read = t.skill_read == "verified"
                if (
                    read != (t.skill_read_evidence is not None)
                    or read != (t.loaded is True)
                    or (read and (t.arm != "enabled" or t.visible is not True))
                    or (t.arm == "baseline" and t.skill_read != "unknown")
                ):
                    raise ValueError("Invalid skill read evidence")
                key = (t.model, t.task_id, t.repeat, t.arm)
                if (
                    t.model not in plan.models
                    or t.task_id not in tasks
                    or not 1 <= t.repeat <= plan.runs
                    or key in actual
                ):
                    raise ValueError("Unexpected or duplicate trial")
                if t.error is not None:
                    if t.passed is not None:
                        raise ValueError("Invalid verdict for failed execution")
                    errors.append(f"{t.model}/{t.task_id} #{t.repeat} {t.arm}: {t.error}")
                else:
                    if t.answer is None or t.visible != (t.arm == "enabled"):
                        raise ValueError("Trial is missing its response or visibility check")
                    checks = tasks[t.task_id].expect.grade(t.answer, t.files)
                    if t.checks != checks or t.passed != all(checks.values()):
                        raise ValueError("Saved checks disagree with the evidence")
                actual[key] = t
        if checksum is not None and digest.hexdigest() != checksum:
            raise ValueError("Evidence checksum mismatch: run manifest or trials changed")
        if checksum is None:
            errors.append("Run was interrupted before finalization")
        if len(actual) != plan.count:
            errors.append(f"{plan.count - len(actual)} missing trials")
        pairs: dict[str, list[Pair]] = {m: [] for m in plan.models}
        complete: dict[tuple[str, Arm], list[Trial]] = {
            (m, a): [] for m in plan.models for a in ARMS
        }
        for model, task, repeat in plan.pairs():
            a, b = (actual.get((model, task.id, repeat, arm)) for arm in ARMS)
            pairs[model].append(
                Pair(
                    task_id=task.id,
                    repeat=repeat,
                    baseline=a.passed if a else None,
                    enabled=b.passed if b else None,
                )
            )
            if a and b and a.passed is not None and b.passed is not None:
                complete[model, "baseline"].append(a)
                complete[model, "enabled"].append(b)
        warning = plan.task_evidence.warning if plan.task_evidence else None
        if checksum is None:
            warning = "Run was not finalized."
        summaries = {m: analyze(p, withhold=warning) for m, p in pairs.items()}
        assessments = {
            m: assess(
                plan.suite,
                pairs[m],
                complete[m, "enabled"],
                finalized=checksum is not None,
                synthetic=plan.agent == "demo",
                evidence=plan.task_evidence,
            )
            for m in plan.models
        }
        metrics: dict[str, dict[Arm, Metrics]] = {
            m: {a: _metrics(complete[m, a]) for a in ARMS} for m in plan.models
        }
        decisions = {
            m: decide(
                plan.purpose,
                assessments[m],
                metrics[m],
                complete=checksum is not None and not summaries[m].incomplete_pairs,
            )
            for m in plan.models
            if plan.purpose != "eval" and plan.agent != "demo"
        }
        return Report(
            **RunInfo.from_plan(plan).model_dump(),
            task_evidence=plan.task_evidence,
            status="incomplete" if errors else "complete",
            expected=plan.count,
            recorded=len(actual),
            evidence=path,
            summaries=summaries,
            assessments=assessments,
            decisions=decisions,
            upgrade=compare_upgrade(plan.models, decisions, complete=not errors)
            if plan.purpose == "upgrade" and decisions
            else None,
            errors=errors,
            metrics=metrics,
        )
