"""SQLite stores the run manifest and status. The JSONL file is the trial evidence."""

import hashlib
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from statistics import mean
from typing import Literal

from pydantic import BaseModel, Field

from .advice import GROUP_NOTE, Assessment, Reads, assess, assess_blind
from .agent import Arm
from .analysis import Pair, Summary, analyze
from .author import AuthorInfo, AuthorResult, frozen_info
from .author_review import Key, freeze_review, read_review
from .benchmarks import BenchmarkInfo, BenchmarkResult, benchmark_info
from .capabilities import TrackId
from .decisions import Decision, Metrics, Upgrade, compare_upgrade, decide
from .engine import ARMS, Experiment, Purpose, Trial
from .evidence import TaskEvidence
from .judge import Judge, JudgeSummary
from .suite import Generation


class RunInfo(BaseModel):
    id: str
    created: str
    agent: str
    agent_version: str
    skill: str
    skill_sha256: str
    suite_sha256: str
    suite_source: str = "manual"
    track: TrackId | None = None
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
            track=plan.track,
            purpose=plan.purpose,
            candidate_ref=plan.candidate_ref,
            models=plan.models,
        )


class Report(RunInfo):
    judge: JudgeSummary | None = None
    generation: Generation | None = None
    author_evals: AuthorInfo | None = None
    author_results: dict[str, AuthorResult] = Field(default_factory=dict)
    benchmark: BenchmarkInfo | None = None
    benchmark_results: dict[str, dict[str, BenchmarkResult]] = Field(default_factory=dict)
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


@dataclass
class _Outcomes:
    """Descriptive results. Missing trials and ungraded responses are distinct."""

    scored: list[Pair] = field(default_factory=list)
    missing: int = 0
    pending: int = 0
    reviewed: int = 0
    reads: Counter[str] = field(default_factory=Counter)

    def add(
        self, pair: Pair, success: bool, manual: bool, model: str, grades: dict[Key, bool]
    ) -> None:
        if not success:
            self.missing += 1
            return
        if manual:
            key = (model, pair.task_id, pair.repeat)
            if (*key, "baseline") not in grades:
                self.pending += 1
                return
            pair.baseline = grades[*key, "baseline"]
            pair.enabled = grades[*key, "enabled"]
            self.reviewed += 1
        self.scored.append(pair)

    def result(
        self, judged: bool, *, author: bool = False, overlap: bool | None = None
    ) -> AuthorResult:
        source = "Author cases" if author else "Pack breakdowns"
        return AuthorResult(
            scored=analyze(
                self.scored,
                withhold=f"{source} are descriptive only. Unreviewed pairs are excluded.",
            ),
            pending_pairs=self.pending,
            reviewed_pairs=0 if judged else self.reviewed,
            judged_pairs=self.reviewed if judged else 0,
            incomplete_pairs=self.missing,
            generator_overlap=overlap,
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

    def _verified(
        self, run_id: str | None
    ) -> tuple[Experiment, dict[Key, Trial], str | None, list[str]]:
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
                observed = t.skill_read in ("verified", "partial")
                if (
                    observed != (t.skill_read_evidence is not None)
                    or read != (t.loaded is True)
                    or (observed and (t.arm != "enabled" or t.visible is not True))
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
                    task_obj = tasks[t.task_id]
                    if (task_obj.expect.command is not None) != (t.sandbox is not None):
                        raise ValueError("Inconsistent sandbox check evidence")
                    checks, passed = task_obj.expect.score(
                        t.answer,
                        t.files,
                        sandbox_passed=t.sandbox.passed if t.sandbox is not None else None,
                    )
                    if t.checks != checks or t.passed != passed:
                        raise ValueError("Saved checks disagree with the evidence")
                actual[key] = t
        if checksum is not None and digest.hexdigest() != checksum:
            raise ValueError("Evidence checksum mismatch: run manifest or trials changed")
        if checksum is None:
            errors.append("Run was interrupted before finalization")
        if len(actual) != plan.count:
            errors.append(f"{plan.count - len(actual)} missing trials")
        return plan, actual, checksum, errors

    def load_for_resume(self, run_id: str) -> tuple[Experiment, dict[Key, Trial]]:
        """Verify an incomplete run and return its manifest plus all valid successful trials."""
        plan, actual, checksum, errors = self._verified(run_id)
        if not errors and checksum is not None:
            raise ValueError("Run is already complete. Nothing to resume.")
        reusable = {key: trial for key, trial in actual.items() if trial.error is None}
        return plan, reusable

    def judge(self, run_id: str) -> Judge:
        plan, actual, checksum, errors = self._verified(run_id)
        if errors or checksum is None:
            raise ValueError("Only complete, verified runs support blind judging.")
        return Judge(plan, actual, checksum)

    def report(
        self,
        run_id: str | None = None,
        *,
        review_out: Path | None = None,
        review_in: Path | None = None,
        judge_in: Path | None = None,
    ) -> Report:
        if sum(x is not None for x in (review_out, review_in, judge_in)) > 1:
            raise ValueError("Use --review-out, --review-in and --judge-in separately.")
        plan, actual, checksum, errors = self._verified(run_id)
        path = self.root / plan.id / "trials.jsonl"
        grades: dict[Key, bool] = {}
        judge = None
        if review_in or review_out or judge_in:
            if errors or checksum is None:
                raise ValueError("Only complete, verified runs support blind review.")
            if review_out:
                freeze_review(review_out, plan, actual, checksum)
            if review_in:
                grades = read_review(review_in, plan, actual, checksum)
            if judge_in:
                judge, grades = Judge(plan, actual, checksum).replay(judge_in)
        pairs: dict[str, list[Pair]] = {m: [] for m in plan.models}
        authors = {m: _Outcomes() for m in plan.models}
        packs: dict[tuple[str, str, bool], _Outcomes] = defaultdict(_Outcomes)
        universal: dict[tuple[str, bool], _Outcomes] = defaultdict(_Outcomes)
        manifest = plan.suite.benchmark
        gen_rubrics = (
            plan.suite.generation.rubrics
            if plan.suite.generation and plan.suite.generation.oracle == "blind_rubric"
            else (plan.suite.external.rubrics if plan.suite.external else {})
        )
        has_automatic = any(t.kind in ("target", "control") for t in plan.suite.tasks)
        author_only = all(t.kind == "author" for t in plan.suite.tasks)
        complete: dict[tuple[str, Arm], list[Trial]] = {
            (m, a): [] for m in plan.models for a in ARMS
        }
        for model, task, repeat in plan.pairs():
            a, b = (actual.get((model, task.id, repeat, arm)) for arm in ARMS)
            pair = Pair(
                task_id=task.id,
                repeat=repeat,
                baseline=a.passed if a else None,
                enabled=b.passed if b else None,
            )
            success = bool(a and b and a.error is None and b.error is None)
            if task.kind == "author":
                authors[model].add(pair, success, task.expect.manual, model, grades)
            elif manifest:
                pack = manifest.assignments[task.id]
                rubric = manifest.rubrics.get(task.id)
                control = rubric.control if rubric else task.kind == "control"
                bucket = packs[model, pack, control]
                bucket.add(pair, success, task.expect.manual, model, grades)
                if success and b:
                    bucket.reads[b.skill_read] += 1
            elif task.id in gen_rubrics:
                rubric = gen_rubrics[task.id]
                bucket = universal[model, rubric.control]
                bucket.add(pair, success, task.expect.manual, model, grades)
                if success and b:
                    bucket.reads[b.skill_read] += 1
            automatic = task.kind in ("target", "control")
            if automatic:
                pairs[model].append(pair)
            # Manual cases must not change cost/read metrics used in an automatic decision.
            include = automatic if has_automatic else (author_only or task.kind != "author")
            if a and b and success and include:
                complete[model, "baseline"].append(a)
                complete[model, "enabled"].append(b)
        author_results: dict[str, AuthorResult] = {}
        if author := plan.suite.author:
            author_results = {
                m: authors[m].result(judge is not None, author=True, overlap=author.overlaps(m))
                for m in plan.models
            }
        benchmark_results: dict[str, dict[str, BenchmarkResult]] = {}
        if manifest:
            benchmark_results = {
                m: {
                    slug: BenchmarkResult(
                        targets=packs[m, slug, False].result(judge is not None),
                        controls=packs[m, slug, True].result(judge is not None),
                        target_reads=Reads(**packs[m, slug, False].reads),
                        control_reads=Reads(**packs[m, slug, True].reads),
                    )
                    for slug in manifest.packs
                }
                for m in plan.models
            }
        warning = plan.task_evidence.warning if plan.task_evidence else None
        if plan.suite.generation and plan.suite.generation.grouped:
            warning = warning or GROUP_NOTE
        if checksum is None:
            warning = "Run was not finalized."
        blind_graded = (
            not has_automatic
            and not author_only
            and (manifest is not None or bool(gen_rubrics))
            and (review_in is not None or judge_in is not None)
        )
        summaries = {
            m: (
                author_results[m].scored
                if author_only
                else (
                    analyze(
                        [*universal[m, False].scored, *universal[m, True].scored],
                        withhold=warning,
                    )
                    if blind_graded and gen_rubrics
                    else analyze(p, withhold=warning)
                )
            )
            for m, p in pairs.items()
        }
        assessments: dict[str, Assessment] = {}
        for m in plan.models:
            if blind_graded and (manifest is not None or gen_rubrics):
                if manifest is not None:
                    t_pairs = [p for slug in manifest.packs for p in packs[m, slug, False].scored]
                    c_pairs = [p for slug in manifest.packs for p in packs[m, slug, True].scored]
                    pending_count = sum(
                        packs[m, slug, is_ctrl].pending
                        for slug in manifest.packs
                        for is_ctrl in (False, True)
                    )
                else:
                    t_pairs = list(universal[m, False].scored)
                    c_pairs = list(universal[m, True].scored)
                    pending_count = universal[m, False].pending + universal[m, True].pending
                blocked_reason: str | None = None
                if judge is not None:
                    if m in judge.overlaps:
                        blocked_reason = (
                            "Same model used for judging and evaluation. "
                            "Use a cross-family judge or human blind review before deciding."
                        )
                    elif judge.generator_overlap is True:
                        blocked_reason = "Judge model overlaps case generator. Review only."
                    elif judge.status != "complete" or judge.pending_pairs:
                        blocked_reason = (
                            "Judge run is partial or has uncertain/conflicting pairs. Review only."
                        )
                assessments[m] = assess_blind(
                    plan.suite,
                    t_pairs,
                    c_pairs,
                    complete[m, "enabled"],
                    basis="llm_judge" if judge is not None else "human_review",
                    finalized=checksum is not None,
                    synthetic=plan.agent == "demo",
                    evidence=plan.task_evidence,
                    judge_blocked_reason=blocked_reason,
                    pending_pairs=pending_count,
                    model=m,
                )
            else:
                assessments[m] = assess(
                    plan.suite,
                    pairs[m],
                    complete[m, "enabled"],
                    finalized=checksum is not None,
                    synthetic=plan.agent == "demo",
                    evidence=plan.task_evidence,
                    model=m,
                )
        metrics: dict[str, dict[Arm, Metrics]] = {
            m: {a: _metrics(complete[m, a]) for a in ARMS} for m in plan.models
        }
        decisions = {
            m: decide(
                plan.purpose,
                assessments[m],
                metrics[m],
                complete=checksum is not None
                and not summaries[m].incomplete_pairs
                and not authors[m].missing
                and not any(p.missing for (name, _, _), p in packs.items() if name == m)
                and not any(p.missing for (name, _), p in universal.items() if name == m),
            )
            for m in plan.models
            if plan.purpose != "eval" and plan.agent != "demo"
        }
        return Report(
            **RunInfo.from_plan(plan).model_dump(),
            task_evidence=plan.task_evidence,
            generation=plan.suite.generation,
            author_evals=frozen_info(plan.suite),
            author_results=author_results,
            benchmark=benchmark_info(plan.suite),
            benchmark_results=benchmark_results,
            judge=judge,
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
