"""Tests for two-stage blind universal task synthesis and blind-rubric provenance."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from skillabl8 import providers
from skillabl8.agent import Arm, Completion
from skillabl8.audit import prepare_try
from skillabl8.engine import Experiment, execute
from skillabl8.skills import Skill, resolve_skill
from skillabl8.store import Store
from skillabl8.suite import Suite, Task, load_suite
from skillabl8.synthesize import (
    extract_brief_llm,
    extract_brief_local,
    load_brief,
    save_brief,
    stage2_prompt,
    synthesize_universal,
)


def _write_skill(root: Path, name: str, description: str, body: str) -> Skill:
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n\n{body}\n",
        encoding="utf-8",
    )
    return resolve_skill(str(folder), [])


def _synth_payload(n_targets: int = 6, n_controls: int = 2) -> dict:
    return {
        "targets": [
            {
                "family": f"scenario-{i}",
                "prompt": f"Diagnose incident #{i} where cache eviction stalls under spike load.",
                "files": {f"log_{i}.txt": f"WARN spike={i} latency_ms={500 + i * 10}"},
                "criteria": [
                    f"Identifies root cause mechanism for incident #{i}.",
                    "Proposes a concrete verification step without inventing log lines.",
                ],
            }
            for i in range(1, n_targets + 1)
        ],
        "controls": [
            {
                "family": f"extract-{i}",
                "prompt": f"Return only the exact incident ID from this line: [INC-90{i}] timeout.",
                "files": {},
                "criteria": [
                    f"Returns INC-90{i} accurately.",
                    "Does not add speculative debugging advice.",
                ],
            }
            for i in range(1, n_controls + 1)
        ],
    }


class _MockAgent:
    name = "codex"
    version = "0.114.0"

    async def check(self, base: Path, skill: Skill, arm: Arm) -> None:
        return None

    async def run(self, base: Path, task: Task, model: str) -> Completion:
        has_skill = (base / "work/.agents/skills/target/SKILL.md").is_file()
        if has_skill:
            return Completion(
                answer=f"Improved grounded analysis for {task.id} with exact evidence.",
                skill_read="verified",
                skill_read_evidence="codex_cat",
                input_tokens=150,
                output_tokens=80,
            )
        return Completion(
            answer=f"Basic unassisted reply for {task.id}.",
            skill_read="unknown",
            input_tokens=100,
            output_tokens=60,
        )


def test_stage1_local_brief_strips_body_rules_and_examples(tmp_path: Path) -> None:
    secret_rule = "SECRET_INTERNAL_CHECKLIST_NEVER_USE_FOOBAR_42"
    secret_example = "Input: alpha-999 -> Output: BETA-777"
    skill = _write_skill(
        tmp_path,
        "incident-triage",
        "Structured root-cause analysis for production latency incidents. Use this skill when debugging slow services.",
        f"""# Latency Triage

## Failure Modes
Check queue depth and connection pool exhaustion.

## Secret Rules
{secret_rule}

## Examples
{secret_example}

```bash
echo SHOULD_NEVER_APPEAR
```
""",
    )
    brief = extract_brief_local(skill)
    assert brief.extraction_mode == "local_stripped"
    assert brief.modality == "text"
    assert brief.language == "en"
    assert brief.blinded_from == ["skill_body", "examples", "bundled_evals"]
    view = json.dumps(brief.stage2_view())
    assert secret_rule not in view
    assert secret_example not in view
    assert "SHOULD_NEVER_APPEAR" not in view
    assert "incident-triage" not in view
    # Instructional headings like "Secret Rules" and "Examples" are filtered out.
    assert "Secret Rules" not in brief.section_topics
    assert "Examples" not in brief.section_topics
    assert "Failure Modes" in brief.section_topics


def test_stage1_detects_visual_modality_and_dependencies(tmp_path: Path) -> None:
    skill = _write_skill(
        tmp_path,
        "landing-polish",
        "Design distinctive landing pages and web UI typography using an external MCP plugin.",
        "# Visual Hierarchy\nKeep whitespace generous.",
    )
    with pytest.raises(ValueError, match="--allow-external"):
        extract_brief_local(skill)
    brief = extract_brief_local(skill, allow_external=True)
    assert brief.modality == "visual"
    assert "frontend" in brief.capabilities


def test_save_and_load_brief_enforces_location_and_hash(tmp_path: Path) -> None:
    skill = _write_skill(tmp_path, "sql-tuner", "Optimize Postgres SQL queries.", "# Indexing")
    brief = extract_brief_local(skill)
    with pytest.raises(ValueError, match="outside all skill directories"):
        save_brief(skill.path / "brief.json", brief, skill)

    out = save_brief(tmp_path / "brief.json", brief, skill)
    assert (out.stat().st_mode & 0o777) == 0o600
    loaded = load_brief(out, skill)
    assert loaded.extraction_mode == "user_supplied"
    assert loaded.domain == brief.domain

    # Modifying skill invalidates brief hash.
    (skill.path / "SKILL.md").write_text(
        "---\nname: sql-tuner\ndescription: Changed description.\n---\n# New\n",
        encoding="utf-8",
    )
    changed = resolve_skill(str(skill.path), [])
    with pytest.raises(ValueError, match="SHA-256"):
        load_brief(out, changed)


def test_stage1_llm_extractor_sanitizes_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    skill = _write_skill(
        tmp_path,
        "commit-crafter",
        "Write clear git commit messages from diffs.",
        "# Conventional Style\nNever mention internal tickets.",
    )
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")

    def fake_request_json(model: str, parts, **kwargs):
        assert model == "anthropic:claude-sonnet-4-5"
        return (
            "claude-sonnet-4-5-20250929",
            {
                "domain": "Authoring concise commit messages for commit-crafter diffs.",
                "section_topics": ["Diff summarization", "Scope naming"],
                "out_of_scope_hints": [
                    "Extract exact commit SHA from a git log without editing",
                    "Count changed files in a diff summary",
                ],
            },
        )

    monkeypatch.setattr(providers, "request_json", fake_request_json)
    brief = extract_brief_llm(skill, "anthropic:claude-sonnet-4-5")
    assert brief.extraction_mode == "llm_abstracted"
    assert brief.extractor_model == "claude-sonnet-4-5-20250929"
    assert "commit-crafter" not in brief.domain
    assert brief.blinded_from == ["skill_body_direct", "examples", "bundled_evals"]


def test_universal_synthesis_plan_mode_is_offline(tmp_path: Path) -> None:
    skill = _write_skill(
        tmp_path,
        "release-notes",
        "Turn raw PR changelogs into user-facing release notes.",
        "# Breaking Changes\nGroup user impact clearly.",
    )
    brief_file = tmp_path / "brief.json"
    summary = synthesize_universal(
        skill,
        output=None,
        cases=8,
        seed=42,
        generator="gemini:gemini-2.5-pro",
        run=False,
        timeout=60,
        save_brief_path=brief_file,
    )
    assert summary["mode"] == "plan"
    assert summary["model_called"] is False
    assert summary["targets"] == 6
    assert summary["controls"] == 2
    assert summary["oracle"] == "blind_rubric"
    assert brief_file.is_file()


def test_universal_synthesis_live_blind_prompt_and_frozen_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret_body = "INTERNAL_TRICK_XYZ_987654"
    skill = _write_skill(
        tmp_path,
        "incident-triage",
        "Diagnose production latency spikes and write clear incident postmortems.",
        f"# Root Cause\nAlways apply {secret_body}.\n",
    )
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    captured_prompt: list[str] = []

    def fake_request_json(model: str, parts, **kwargs):
        captured_prompt.append(parts[0].text)
        return "claude-sonnet-4-5-20250929", _synth_payload(6, 2)

    monkeypatch.setattr(providers, "request_json", fake_request_json)
    out = tmp_path / "universal.json"
    summary = synthesize_universal(
        skill,
        output=out,
        cases=8,
        seed=7,
        generator="anthropic:claude-sonnet-4-5",
        run=True,
        timeout=60,
    )
    assert summary["mode"] == "saved"
    assert summary["model_called"] is True
    assert summary["resolved_model"] == "claude-sonnet-4-5-20250929"
    assert len(captured_prompt) == 1
    assert secret_body not in captured_prompt[0]
    assert "incident-triage" not in captured_prompt[0]

    loaded = load_suite(out)
    assert loaded.generation is not None
    assert loaded.generation.profile == "universal"
    assert loaded.generation.oracle == "blind_rubric"
    assert loaded.generation.blinded_from == ["skill_body", "examples", "bundled_evals"]
    assert len(loaded.generation.rubrics) == 8
    assert sum(not r.control for r in loaded.generation.rubrics.values()) == 6
    assert sum(r.control for r in loaded.generation.rubrics.values()) == 2

    # Tampering with any rubric invalidates checksum.
    raw = json.loads(out.read_text(encoding="utf-8"))
    first_key = next(iter(raw["generation"]["rubrics"]))
    raw["generation"]["rubrics"][first_key]["criteria"][0] = "Tampered criterion"
    tampered = tmp_path / "tampered.json"
    tampered.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="Frozen suite or provenance changed"):
        load_suite(tampered)


def test_universal_synthesis_rejects_skill_leakage_and_replayed_examples(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    skill = _write_skill(
        tmp_path,
        "incident-triage",
        "Diagnose production latency spikes.",
        "Input: alpha-spike-input\nOutput: alpha-fix\n",
    )
    monkeypatch.setenv("CODEX_API_KEY", "test-key")

    # Case 1: Leaked skill reference in prompt.
    leaked = _synth_payload(3, 2)
    leaked["targets"][0]["prompt"] = "Using the incident-triage skill, analyze this trace."
    monkeypatch.setattr(
        providers,
        "request_json",
        lambda *a, **kw: ("gpt-5.4-2026-01-01", leaked),
    )
    with pytest.raises(ValueError, match="leaked a skill reference"):
        synthesize_universal(
            skill,
            output=tmp_path / "leaked.json",
            cases=5,
            seed=1,
            generator="gpt-5.4",
            run=True,
            timeout=60,
        )

    # Case 2: Replayed documented input from SKILL.md.
    replayed = _synth_payload(3, 2)
    replayed["targets"][0]["prompt"] = "Input: alpha-spike-input"
    monkeypatch.setattr(
        providers,
        "request_json",
        lambda *a, **kw: ("gpt-5.4-2026-01-01", replayed),
    )
    with pytest.raises(ValueError, match="anti-leakage/independence"):
        synthesize_universal(
            skill,
            output=tmp_path / "replayed.json",
            cases=5,
            seed=1,
            generator="gpt-5.4",
            run=True,
            timeout=60,
        )


def test_universal_visual_synthesis_assigns_viewports_to_targets_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    skill = _write_skill(
        tmp_path,
        "visual-studio",
        "Design editorial frontend interfaces and responsive landing pages.",
        "# Layout\nUse strong typographic scale.",
    )
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    def fake_request(model: str, parts, **kwargs):
        assert "VISUAL MODALITY" in parts[0].text
        return "gemini-2.5-pro", _synth_payload(3, 2)

    monkeypatch.setattr(providers, "request_json", fake_request)
    out = tmp_path / "visual_uni.json"
    synthesize_universal(
        skill,
        output=out,
        cases=5,
        seed=9,
        generator="gemini:gemini-2.5-pro",
        run=True,
        timeout=60,
    )
    suite = load_suite(out)
    assert suite.generation is not None
    for rubric in suite.generation.rubrics.values():
        if rubric.control:
            assert rubric.modality == "text"
            assert rubric.viewports == []
        else:
            assert rubric.modality == "visual"
            assert [(v.width, v.height) for v in rubric.viewports] == [(390, 844), (1440, 900)]

    cand = prepare_try(skill, suite, None)
    assert cand.finding.status == "ready"
    assert cand.finding.targets == 3
    assert cand.finding.controls == 2
    assert "visual" in cand.finding.evaluators


def test_universal_suite_end_to_end_blind_review_and_generator_overlap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    skill = _write_skill(
        tmp_path,
        "incident-triage",
        "Diagnose production latency spikes and write root-cause analyses.",
        "# Triage\nCorrelate metrics and logs.",
    )
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(
        providers,
        "request_json",
        lambda *a, **kw: ("claude-sonnet-4-5-20250929", _synth_payload(6, 2)),
    )
    suite_file = tmp_path / "uni.json"
    synthesize_universal(
        skill,
        output=suite_file,
        cases=8,
        seed=5,
        generator="anthropic:claude-sonnet-4-5",
        run=True,
        timeout=60,
    )
    suite: Suite = load_suite(suite_file)
    cand = prepare_try(skill, suite, None)
    assert cand.finding.status == "ready"

    store = Store(tmp_path / "data")
    plan = Experiment(
        purpose="audit",
        skill=skill,
        suite=suite,
        suite_source="generated",
        task_evidence=cand.finding.task_evidence,
        agent="codex",
        agent_version="0.114.0",
        models=["gpt-5.4", "claude-sonnet-4-5"],
        runs=1,
        timeout=30,
        jobs=1,
    )
    with store.record(plan) as save:
        asyncio.run(execute(_MockAgent(), plan, save))

    # Pending report before grading -> review
    pending = store.report(plan.id)
    assert pending.decisions["gpt-5.4"].action == "review"
    assert pending.decisions["claude-sonnet-4-5"].action == "review"

    # Export blind sheet and grade enabled=True, baseline=False on targets; both True on controls.
    sheet_path = tmp_path / "blind.json"
    store.report(plan.id, review_out=sheet_path)
    sheet = json.loads(sheet_path.read_text(encoding="utf-8"))
    assert len(sheet["pairs"]) == 16  # 2 models x 8 tasks
    for pair in sheet["pairs"]:
        is_control = "INC-90" in pair["prompt"]
        for side in ("A", "B"):
            if is_control:
                pair[side]["passed"] = True
            else:
                pair[side]["passed"] = "Improved grounded analysis" in pair[side]["answer"]
    graded_path = tmp_path / "blind_done.json"
    graded_path.write_text(json.dumps(sheet), encoding="utf-8")

    graded = store.report(plan.id, review_in=graded_path)
    # Non-overlapping model (gpt-5.4) gets keep with medium confidence (6 targets, human review).
    assert graded.decisions["gpt-5.4"].action == "keep"
    assert graded.decisions["gpt-5.4"].confidence == "medium"
    assert graded.decisions["gpt-5.4"].evidence_basis == "human_review"
    # Overlapping model (claude-sonnet-4-5 == generator) is forced to review!
    assert graded.decisions["claude-sonnet-4-5"].action == "review"
    assert graded.decisions["claude-sonnet-4-5"].generator_overlap is True

    # Judge preview also detects generator overlap when judge == synthesis generator.
    judge_summary = store.judge(plan.id).run(
        "anthropic:claude-sonnet-4-5",
        run=False,
        output=None,
        resume=None,
        max_calls=100,
        timeout=60,
    )
    assert judge_summary.generator_overlap is True
    assert "claude-sonnet-4-5" in judge_summary.overlaps


def test_stage2_prompt_has_no_skill_identity(tmp_path: Path) -> None:
    skill = _write_skill(tmp_path, "secret-xyz-skill", "Format SQL queries cleanly.", "# Style")
    brief = extract_brief_local(skill)
    prompt = stage2_prompt(brief, targets=6, controls=2, seed=123)
    assert "secret-xyz-skill" not in prompt
    assert skill.sha256 not in prompt
