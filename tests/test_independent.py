"""Exercise generation through the public CLI, including persisted, model-specific decisions."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from skillabl8 import cli
from skillabl8.agent import Completion
from skillabl8.suite import load_suite

runner = CliRunner()


def invoke(*args, code=0):
    result = runner.invoke(cli.app, [*map(str, args)])
    assert result.exit_code == code, (result.stdout, result.stderr, result.exception)
    return result.stderr if code else result.stdout


def command(*args):
    return json.loads(invoke(*args, "--json"))


@pytest.fixture
def local(tmp_path, monkeypatch):
    skill = tmp_path / "skill"
    skill.mkdir()
    (skill / "SKILL.md").write_text(
        "---\nname: csv-secret\ndescription: Convert CSV to JSON.\n---\nNever send private-body.\n"
    )
    monkeypatch.setenv("SKILLABL8_HOME", str(tmp_path / "store"))
    monkeypatch.setenv("CODEX_API_KEY", "fake-only")
    monkeypatch.setattr(cli, "Codex", lambda: pytest.fail("Unexpected agent launch"))
    return skill


@pytest.fixture
def provider(monkeypatch):
    calls = []

    def propose(model, prompt, *, timeout):
        calls.append((model, prompt, timeout))
        assert not any(x in prompt for x in ["private-body", "csv-secret", "fake-only", "/Users/"])
        assert "JSON" in prompt
        names = "headers rows comma quotes unicode empty numeric multiline".split()
        return "astra-6.3-2026-10-12", {
            "scenarios": [
                {"family": name, "variant": i, "words": ["Pear", "Mango"]}
                for i, name in enumerate(names)
            ]
        }

    monkeypatch.setattr("skillabl8.scenario_provider.propose", propose)
    return calls


class Fake:
    name = "codex"
    version = "scripted"

    def __init__(self):
        self.calls = []

    async def check(self, base, skill, arm):
        assert (base / "work/.agents/skills/target/SKILL.md").exists() == (arm == "enabled")

    async def run(self, base, task, model):
        on = (base / "work/.agents/skills/target/SKILL.md").exists()
        self.calls.append((task.prompt, model, on))
        correct = task.kind == "control" or on
        answer = task.expect.answer or json.dumps(task.expect.json_equals)
        return Completion(
            answer=answer if correct else "wrong",
            skill_read="verified" if on else "unknown",
            skill_read_evidence="codex_cat" if on else None,
        )


def test_offline_seed_quality_and_storage(local, tmp_path):
    a = tmp_path / "first.json"
    b = tmp_path / "second.json"
    args = ["generate", local, "--cases", "24", "--seed", "42"]
    summary = command(*args, "-o", a)
    assert summary["targets"] == 22 and summary["controls"] == 2
    assert summary["families"] == 8 and summary["generator_model"] is None
    assert "private-body" not in str(summary) and "prompt" not in str(summary)
    assert summary["suite_sha256"] == load_suite(a).sha256
    assert a.stat().st_mode & 0o777 == 0o600
    command(*args, "--output", b)
    assert a.read_bytes() == b.read_bytes()
    c = tmp_path / "other"
    command("generate", local, "--seed", 43, "--cases", 24, "-o", c)
    assert load_suite(c / "suite.json").tasks != load_suite(a).tasks
    assert not (tmp_path / "store").exists()
    assert "already exists" in invoke(*args, "-o", b, code=2)
    assert "outside" in invoke(*args, "-o", local / "nested", code=2)
    assert not (local / "nested").exists()


def test_variants_are_not_independent_votes(local, tmp_path, monkeypatch):
    path = tmp_path / "cases.json"
    command("generate", local, "--cases", 24, "-o", path)
    fake = Fake()
    monkeypatch.setattr(cli, "Codex", lambda: fake)
    run = command("audit", local, "--suite", path, "-m", "foo", "--run")["skills"][0]
    assert len(fake.calls) == 48
    d = run["decisions"]["foo"]
    assert d["action"] == "keep" and d["target_pairs"] == d["verified_reads"] == 22
    a = run["assessments"]["foo"]
    assert a["targets"]["p_value"] is None
    assert a["decision_targets"]["tasks"] == 8
    assert a["decision_targets"]["p_value"] == 0.0078125
    assert command("report", run["run_id"])["summaries"]["foo"]["p_value"] is None


def test_declared_generation_is_opt_in_and_frozen(local, provider, tmp_path, monkeypatch):
    path = tmp_path / "generated.json"
    args = ["generate", local, "--generator", "astra-6.3", "-o", path]
    assert "--run" in invoke(*args)
    assert not provider and not path.exists()
    monkeypatch.delenv("CODEX_API_KEY")
    assert "CODEX_API_KEY" in invoke(*args, "--run", code=2)
    assert not provider
    monkeypatch.setenv("CODEX_API_KEY", "fake-only")
    info = command(*args, "--run")
    assert info["generator_model"] == "astra-6.3"
    assert info["resolved_model"] == "astra-6.3-2026-10-12"
    assert len(provider) == 1
    invoke(*args, "--run", code=2)
    assert len(provider) == 1
    assert "Pear" in path.read_text() and "private-body" not in path.read_text()
    assert "same model" in invoke("try", local, "--suite", path, "-m", "astra-6.3").lower()


@pytest.mark.parametrize("change", ["answer", "generator", "family", "strip", "skill"])
def test_frozen_tampering_fails_before_launch(local, tmp_path, change):
    path = tmp_path / "cases.json"
    command("generate", local, "-o", path)
    data = json.loads(path.read_text())
    if change == "answer":
        data["tasks"][0]["expect"]["json_equals"] = ["sensitive"]
    elif change == "generator":
        data["generation"]["generator_model"] = "other"
    elif change == "family":
        data["generation"]["families"] = {}
    elif change == "strip":
        data.pop("generation")
    else:
        (local / "extra.txt").write_text("different")
    path.write_text(json.dumps(data))
    for cmd in ("try", "audit", "eval"):
        error = invoke(cmd, local, "--suite", path, "-m", "x", "--dry-run", code=2)
        assert "sensitive" not in error and "private-body" not in error


def test_same_generator_blocks_action_and_upgrade_but_keeps_effect(
    local, provider, tmp_path, monkeypatch
):
    path = tmp_path / "suite.json"
    plan = tmp_path / "plan.json"
    command("generate", local, "--generator", "astra-6.3", "--run", "-o", path)
    fake = Fake()
    monkeypatch.setattr(cli, "Codex", lambda: fake)
    old, new = "OpenAI/ASTRA_6.3", "other"
    command("audit", local, "--suite", path, "--save-plan", plan)
    item = command("audit", "--plan", plan, "--from", old, "--to", new, "--run")["skills"][0]
    assert len(provider) == 1
    assert item["decisions"][old]["effect"] == "beneficial"
    assert item["decisions"][old]["action"] == item["upgrade"]["action"] == "review"
    assert item["decisions"][new]["action"] == "keep"
    assert "same model" in item["decisions"][old]["reason"].lower()
    assert "same model" in item["upgrade"]["reason"].lower()
    assert (
        command("try", local, "--suite", path, "-m", old, "--run")["skills"][0]["decisions"][old][
            "action"
        ]
        == "review"
    )
    assert (
        command("eval", local, "--suite", path, "-m", old)["assessments"][old]["recommendation"]
        == "insufficient_evidence"
    )
    path.unlink()
    (local / "SKILL.md").unlink()
    html = tmp_path / "results.html"
    text = invoke("report", item["run_id"], "--html", html)
    assert "astra-6.3" in text and "same model" in text.lower()
    assert "same model" in html.read_text().lower() and "Pear" not in html.read_text()
    assert command("report", item["run_id"])["decisions"] == item["decisions"]


def describe(skill: Path, description: str, body: str = ""):
    (skill / "SKILL.md").write_text(
        f"---\nname: example\ndescription: {description}\n---\n{body}\n"
    )


@pytest.mark.parametrize(
    ("description", "profile"),
    [
        ("Write property-based tests.", "property"),
        ("编写属性测试。", "property"),
        ("Write unit tests. Never write property-based tests.", "test_design"),
        ("编写单元测试。禁止生成属性测试。", "test_design"),
        ("Perform code reviews.", "review"),
        ("Surgical code refactoring to improve maintainability.", "refactor"),
        ("Convert CSV to JSON.", "csv"),
    ],
)
def test_new_cases_even_with_documented_examples(local, tmp_path, description, profile):
    describe(local, description, 'Input: name,count\\npen,2\nOutput: [{"name":"pen","count":"2"}]')
    path = tmp_path / "generated.json"
    stats = command("generate", local / "SKILL.md", "--output", path)
    assert stats["profile"] == profile
    assert stats["targets"] == (8 if profile in {"csv", "property"} else 6)
    assert "pen,2" not in path.read_text()
    assert command("try", local, "--suite", path)["skills"][0]["task_evidence"]["replayed"] == []


@pytest.mark.parametrize("description", ["Convert CSV to JSON.", "Write property-based tests."])
def test_copied_exercise_in_freeform_body_is_rejected(local, tmp_path, description):
    describe(local, description)
    path = tmp_path / "original.json"
    args = ["generate", local, "--seed", 0]
    command(*args, "-o", path)
    exercise = load_suite(path).tasks[0].prompt
    if "CSV" in description:
        exercise = exercise.split("\n\n")[-1]
    describe(
        local, description, f"### Practice case\n{' '.join(exercise.split())}\nExpected answer: ..."
    )
    dest = tmp_path / "next.json"
    assert "independence" in invoke(*args, "-o", dest, code=2)
    assert not dest.exists()


@pytest.mark.parametrize(
    "description",
    [
        "Translate a text.",
        "Convert CSV to JSON. Infer column types.",
        "Write unit tests.",
        "Perform code reviews.",
        "Convert CSV to JSON. Requires credentials.",
    ],
)
def test_no_model_call_without_supported_contract(local, tmp_path, provider, description):
    describe(local, description, "Input: abc\nOutput: def")
    path = tmp_path / "forbidden.json"
    invoke("generate", local, "--generator", "g", "--run", "-o", path, code=2)
    assert not provider and not path.exists()


@pytest.mark.parametrize(
    "update",
    [
        {"answer": "secret"},
        {"variant": True},
        {"variant": -1},
        {"family": "secret"},
        {"words": ["secret\ninjection", "ok"]},
        {"words": ["secret", "SECRET"]},
        {"incident": None},
        {"words": None},
        {"family": "rows"},
        {"family": "rows", "variant": 1},
    ],
)
def test_untrusted_proposals_are_not_used_as_keys(local, tmp_path, monkeypatch, provider, update):
    from skillabl8 import scenario_provider

    original = scenario_provider.propose

    def bad(*args, **kwargs):
        model, raw = original(*args, **kwargs)
        raw["scenarios"][0].update(update)
        return model, raw

    monkeypatch.setattr(scenario_provider, "propose", bad)
    path = tmp_path / "unsafe.json"
    error = invoke("generate", local, "--generator", "g", "--run", "-o", path, code=2)
    assert "secret" not in error and not path.exists()


@pytest.mark.parametrize(
    "model", ["astra 6.3", "astra-6.3-20261012", "OpenAI:astra-6.3", "ASTRA_6.3_2026_10_12"]
)
def test_resolved_model_flagged_before_launch(local, tmp_path, provider, monkeypatch, model):
    path = tmp_path / "resolved.json"
    command("generate", local, "--generator", "alias", "--run", "-o", path)
    assert command("audit", local, "-s", path, "-m", model)["skills"][0]["generator_overlaps"] == [
        model
    ]
    monkeypatch.setattr(cli, "Codex", Fake)
    info = command("eval", local, "-s", path, "-m", model, "--dry-run")
    assert info["generator_overlaps"] == [model]
    assert info["generation"]["generator_model"] == "alias"


@pytest.mark.parametrize("mode", ["tie", "loss"])
def test_no_skip_or_remove_when_generator_was_tested(local, tmp_path, provider, monkeypatch, mode):
    path = tmp_path / "frozen.json"
    command("generate", local, "--generator", "alias", "--run", "-o", path)

    class Outcome(Fake):
        async def run(self, base, task, model):
            row = await super().run(base, task, model)
            correct = mode == "tie" or task.kind == "control" or row.skill_read != "verified"
            answer = task.expect.answer or json.dumps(task.expect.json_equals)
            return row.model_copy(update={"answer": answer if correct else "wrong"})

    monkeypatch.setattr(cli, "Codex", Outcome)
    for purpose in ("try", "audit"):
        decisions = command(purpose, local, "--suite", path, "-m", "alias", "-m", "other", "--run")[
            "skills"
        ][0]["decisions"]
        assert decisions["alias"]["action"] == "review"
        assert decisions["other"]["action"] == (
            "skip" if purpose == "try" else "retire" if mode == "tie" else "remove"
        )


def test_legacy_v1_identifier_does_not_require_generated_provenance(tmp_path):
    path = tmp_path / "legacy.json"
    path.write_text(
        '{"version":1,"tasks":[{"id":"abl8g-legacy","prompt":"A","expect":{"answer":"A"}}]}'
    )
    suite = load_suite(path)
    assert "generation" not in suite.model_dump()


def test_fresh_seed_by_default_can_be_replayed(local, monkeypatch):
    choices = iter([24, 31])
    monkeypatch.setattr("secrets.randbelow", lambda n: next(choices))
    first = command("generate", local)
    second = command("generate", local)
    assert first["seed"] == 24 and second["seed"] == 31
    assert first["suite_sha256"] != second["suite_sha256"]
    assert command("generate", local, "--seed", first["seed"]) == first


def test_property_variations_need_distinct_exercises(local, tmp_path, monkeypatch):
    from skillabl8.property_cases import FAMILIES, build_property

    describe(local, "Write property-based tests.")
    # Size cycles every 17 seeds. The same incident with shuffled choices is a replay.
    first = build_property("pagination", 0, False, incident=0)[0].prompt
    repeated = build_property("pagination", 17, False, incident=0)[0].prompt
    assert first != repeated and first.splitlines()[:2] == repeated.splitlines()[:2]
    scenarios = [{"family": name, "variant": 0, "incident": 0} for name in FAMILIES]
    scenarios.append({"family": "pagination", "variant": 17, "incident": 0})
    monkeypatch.setattr(
        "skillabl8.scenario_provider.propose", lambda *a, **k: ("g", {"scenarios": scenarios})
    )
    target = tmp_path / "cases.json"
    args = [
        "generate",
        local,
        "--seed",
        0,
        "--generator",
        "g",
        "--cases",
        11,
        "--run",
        "-o",
        target,
    ]
    assert "duplicate" in invoke(*args, code=2).lower()
    assert not target.exists()
    scenarios[-1]["incident"] = 1
    summary = command(*args)
    assert summary["targets"] == 9 and summary["families"] == 8
    assert summary["checked_inputs"] == 1723 and summary["faulty_outputs"] == 850


def test_overlapping_generator_on_upgrade_destination(local, tmp_path, monkeypatch, provider):
    path = tmp_path / "generated.json"
    command("generate", local, "--generator", "alias", "--run", "-o", path)
    monkeypatch.setattr(cli, "Codex", Fake)
    item = command("audit", local, "-s", path, "--from", "old", "--to", "astra-6.3", "--run")[
        "skills"
    ][0]
    assert item["decisions"]["old"]["action"] == "keep"
    assert item["decisions"]["astra-6.3"]["action"] == item["upgrade"]["action"] == "review"
    assert item["upgrade"]["change"] == 0 and "same model" in item["upgrade"]["reason"].lower()


def test_one_hidden_loss_blocks_positive_family_vote(local, tmp_path, monkeypatch):
    path = tmp_path / "grouped.json"
    command("generate", local, "--cases", 26, "--seed", 1, "-o", path)
    first = load_suite(path).tasks[0].id

    class Mixed(Fake):
        async def run(self, base, task, model):
            row = await super().run(base, task, model)
            if task.id != first:
                return row
            answer = (
                json.dumps(task.expect.json_equals) if row.skill_read != "verified" else "wrong"
            )
            return row.model_copy(update={"answer": answer})

    monkeypatch.setattr(cli, "Codex", Mixed)
    item = command("audit", local, "--suite", path, "-m", "foo", "--run")["skills"][0]
    assert item["assessments"]["foo"]["decision_targets"]["task_wins"] == 8
    assert item["decisions"]["foo"]["action"] == "review"


def test_frozen_plan_edited_or_multiple_skills_rejected_before_agent(local, tmp_path):
    suite, plan = tmp_path / "cases.json", tmp_path / "plan.json"
    command("generate", local, "-o", suite)
    command("audit", local, "--suite", suite, "--save-plan", plan)
    data = json.loads(plan.read_text())
    data["skills"][0]["suite"]["generation"]["seed"] ^= 1
    plan.write_text(json.dumps(data))
    for args in (
        ["--plan", plan],
        [local, local, "--suite", suite],
        ["--suite", suite],
        ["--plan", plan, "--suite", suite],
    ):
        invoke("audit", *args, "--run", "-m", "foo", code=2)
