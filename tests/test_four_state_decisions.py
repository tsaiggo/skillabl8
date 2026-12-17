"""Four-state decisions (keep/retire/remove/review), internalization, and calibrated blind review."""

from __future__ import annotations

import json
from pathlib import Path

from test_author_flow import Harness, make, run
from test_judge_flow import verdict as text_verdict

from skillabl8 import cli, judge_provider
from skillabl8.advice import assess
from skillabl8.analysis import Pair
from skillabl8.decisions import Metrics, compare_upgrade, decide
from skillabl8.engine import Trial
from skillabl8.evidence import TaskEvidence
from skillabl8.suite import Expectations, Suite, Task


def _suite(n: int = 6) -> Suite:
    tasks = [
        Task(id=f"t{i}", kind="target", prompt=f"Task {i}", expect=Expectations(answer="ok"))
        for i in range(n)
    ]
    tasks.append(Task(id="c0", kind="control", prompt="Control", expect=Expectations(answer="ok")))
    return Suite(version=1, tasks=tasks)


def _enabled_trials(suite: Suite, read: str = "verified") -> list[Trial]:
    return [
        Trial(
            model="m",
            task_id=t.id,
            repeat=1,
            arm="enabled",
            visible=True,
            loaded=True if read == "verified" else None,
            skill_read=read,  # type: ignore[arg-type]
            skill_read_evidence="codex_cat"
            if read == "verified"
            else ("codex_chunked" if read == "partial" else None),
            answer="ok",
            passed=True,
        )
        for t in suite.tasks
    ]


def _metrics() -> dict:
    return {
        "baseline": Metrics(elapsed_ms=100, input_tokens=100, output_tokens=20),
        "enabled": Metrics(elapsed_ms=130, input_tokens=150, output_tokens=25),
    }


def test_high_baseline_tie_is_redundant_retire_while_zero_tie_is_insufficient() -> None:
    suite = _suite(6)
    ev = TaskEvidence(replayed=[], duplicates=[], provenance_checked=True)
    # 100% baseline -> 100% enabled with verified reads = internalized / redundant.
    high_pairs = [Pair(task_id=t.id, repeat=1, baseline=True, enabled=True) for t in suite.tasks]
    high = assess(
        suite, high_pairs, _enabled_trials(suite), finalized=True, synthetic=False, evidence=ev
    )
    assert high.recommendation == "redundant"
    assert high.internalized is True
    assert high.confidence == "high"
    audit_d = decide("audit", high, _metrics(), complete=True)
    try_d = decide("try", high, _metrics(), complete=True)
    assert audit_d.action == "retire" and audit_d.effect == "redundant"
    assert audit_d.confidence == "high" and audit_d.evidence_basis == "objective"
    assert try_d.action == "skip" and try_d.effect == "redundant"

    # Upgrade from beneficial old model to internalized new model recommends retire.
    gain_pairs = [
        Pair(task_id=t.id, repeat=1, baseline=(t.kind == "control"), enabled=True)
        for t in suite.tasks
    ]
    old_a = assess(
        suite, gain_pairs, _enabled_trials(suite), finalized=True, synthetic=False, evidence=ev
    )
    old_d = decide("upgrade", old_a, _metrics(), complete=True)
    new_d = decide("upgrade", high, _metrics(), complete=True)
    up = compare_upgrade(["old", "new"], {"old": old_d, "new": new_d}, complete=True)
    assert up.action == "retire" and "internalized" in up.reason.lower()

    # 0% baseline -> 0% enabled (both arms failed every target) must NOT be called internalized.
    zero_pairs = [
        Pair(task_id=t.id, repeat=1, baseline=(t.kind == "control"), enabled=(t.kind == "control"))
        for t in suite.tasks
    ]
    zero = assess(
        suite, zero_pairs, _enabled_trials(suite), finalized=True, synthetic=False, evidence=ev
    )
    assert zero.internalized is False
    assert zero.recommendation == "insufficient_evidence"
    assert decide("audit", zero, _metrics(), complete=True).action == "review"


def test_partial_reads_are_distinguished_from_untriggered_in_advice() -> None:
    suite = _suite(6)
    ev = TaskEvidence(replayed=[], duplicates=[], provenance_checked=True)
    pairs = [
        Pair(task_id=t.id, repeat=1, baseline=(t.kind == "control"), enabled=True)
        for t in suite.tasks
    ]
    untriggered = assess(
        suite,
        pairs,
        _enabled_trials(suite, read="not_observed"),
        finalized=True,
        synthetic=False,
        evidence=ev,
    )
    assert "not triggered" in untriggered.reason.lower()
    partial = assess(
        suite,
        pairs,
        _enabled_trials(suite, read="partial"),
        finalized=True,
        synthetic=False,
        evidence=ev,
    )
    assert partial.target_reads.partial == 6
    assert "partial" in partial.reason.lower()


def test_calibrated_blind_review_produces_confidence_labeled_decision_and_blocks_overlap(
    tmp_path: Path, monkeypatch
) -> None:
    class RealisticWritingHarness(Harness):
        async def run(self, base, task, model):
            reply = await super().run(base, task, model)
            if task.id.endswith(("-transcript", "-proof")):
                # Both arms pass controls at baseline; targets improve with the skill.
                reply.answer = "private-good"
            return reply

    monkeypatch.setenv("SKILLABL8_HOME", str(tmp_path / "records"))
    monkeypatch.setenv("CODEX_API_KEY", "fixture")
    monkeypatch.setattr(cli, "Codex", RealisticWritingHarness)
    skill, _ = make(tmp_path, description="Rewrite prose clearly.")
    item = run("try", skill, "--benchmark", "writing", "-m", "subject", "--run")["skills"][0]
    rid = item["run_id"]
    # Before grading: stays review with evidence_basis="none".
    assert item["decisions"]["subject"]["action"] == "review"
    assert item["decisions"]["subject"]["evidence_basis"] == "none"

    # Cross-family complete LLM judge (non-overlapping): produces confidence="medium" install.
    monkeypatch.setattr(
        judge_provider,
        "evaluate",
        lambda model, payload, *, timeout: ("other-grader", text_verdict(payload)),
    )
    cross_out = tmp_path / "cross.json"
    run("judge", rid, "-m", "other-grader", "--run", "-o", cross_out)
    graded = run("report", rid, "--judge-in", cross_out)
    d = graded["decisions"]["subject"]
    assert d["action"] == "install"
    assert d["confidence"] == "medium"
    assert d["evidence_basis"] == "llm_judge"

    # Same-model judge overlap: MUST stay review!
    monkeypatch.setattr(
        judge_provider,
        "evaluate",
        lambda model, payload, *, timeout: ("subject-2026-01-01", text_verdict(payload)),
    )
    overlap_out = tmp_path / "overlap.json"
    run("judge", rid, "-m", "subject", "--run", "-o", overlap_out)
    biased = run("report", rid, "--judge-in", overlap_out)
    assert biased["decisions"]["subject"]["action"] == "review"

    # Human blind review: produces confidence="medium" install with evidence_basis="human_review".
    sheet = tmp_path / "human.json"
    run("report", rid, "--review-out", sheet)
    form = json.loads(sheet.read_text())
    for pair in form["pairs"]:
        for side in ("A", "B"):
            pair[side]["passed"] = pair[side]["answer"] == "private-good"
    sheet.write_text(json.dumps(form))
    human_rep = run("report", rid, "--review-in", sheet)
    hd = human_rep["decisions"]["subject"]
    assert hd["action"] == "install"
    assert hd["confidence"] == "medium"
    assert hd["evidence_basis"] == "human_review"
