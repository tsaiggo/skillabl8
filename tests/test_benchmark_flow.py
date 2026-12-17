"""Shared tasks, isolated evaluation and blind grading through the public CLI."""

import json

import pytest
from test_author_flow import Harness, call, make, run
from test_judge_flow import verdict

from skillabl8 import cli, judge_provider
from skillabl8.suite import load_suite


@pytest.fixture
def agent(tmp_path, monkeypatch):
    double = Harness()
    monkeypatch.setenv("SKILLABL8_HOME", str(tmp_path / "records"))
    monkeypatch.setenv("CODEX_API_KEY", "fixture")
    monkeypatch.setattr(cli, "Codex", lambda: double)
    return double


def test_public_catalog_and_visual_benchmark_planning(tmp_path, agent):
    catalog = run("benchmarks")
    packs = {p["id"]: p for p in catalog["benchmarks"]}
    assert {
        "writing",
        "humanizing",
        "frontend",
        "csv",
        "review",
        "refactor",
        "test_design",
        "property",
    } <= packs.keys()
    assert packs["frontend"]["available"] is True
    assert packs["frontend"]["evaluators"] == ["judge", "manual", "visual"]
    assert catalog["evaluators"]["visual"]["available"] is True
    assert "writing" in catalog["capabilities"]
    assert "tasks" not in packs["writing"]
    visual = run("benchmarks", "--show", "frontend")
    assert len(visual["tasks"]) == 4 and visual["tasks"][0]["criteria"]
    assert visual["tasks"][0]["modality"] == "visual"
    assert visual["tasks"][0]["viewports"] == [
        {"width": 390, "height": 844},
        {"width": 1440, "height": 900},
    ]
    skill, _ = make(tmp_path, description="Design responsive frontend interfaces and web pages.")
    item = run("audit", skill, "--benchmark", "auto")["skills"][0]
    assert "frontend" in item["capabilities"]
    assert item["status"] == "ready" and item["suite_sha256"] is not None
    assert (item["targets"], item["controls"]) == (3, 1)
    assert item["benchmark"]["packs"] == ["frontend"]
    assert item["benchmark"]["visual"] == 4
    assert item["benchmark"]["evaluators"] == ["judge", "manual", "visual"]
    assert "visual" in item["reason"].lower()
    assert not agent.calls


def test_fixed_public_set_and_specialization(tmp_path, agent):
    a, _ = make(tmp_path / "a", description="Humanize AI-generated writing and remove AI slop.")
    b, _ = make(tmp_path / "b", description="Improve writing.")
    scan = run("scan", a)["skills"][0]
    assert {"writing", "humanizing"} <= set(scan["suggested_benchmarks"])
    plan = tmp_path / "both.json"
    shared = run("audit", a, b, "--benchmark", "writing", "--save-plan", plan)
    left, right = shared["skills"]
    assert left["suite_sha256"] == right["suite_sha256"] and left["benchmark"]["checksum"]
    assert (left["targets"], left["controls"]) == (6, 2)
    assert left["benchmark"]["evaluators"] == ["judge", "manual"]
    assert shared["trials_per_model"] == 32
    opts = ["--benchmark", "humanizing", "--benchmark", "writing", "--benchmark", "writing"]
    frozen = tmp_path / "fixed.json"
    combined = run("try", a, *opts, "--save-suite", frozen)["skills"][0]
    assert combined["targets"] == 8 and combined["controls"] == 2
    assert combined["benchmark"] == run("audit", a, "--benchmark", "auto")["skills"][0]["benchmark"]
    assert combined["benchmark"] == run("try", a, *opts, "--author-evals")["skills"][0]["benchmark"]
    assert run("try", a, "-s", frozen)["skills"][0]["source"] == "benchmark"
    call("audit", "--plan", plan, "--benchmark", "auto", code=2)
    call("try", a, "-s", frozen, "--benchmark", "writing", code=2)
    call("try", a, "--benchmark", "unknown", code=2)
    call("try", a, "--benchmark", "auto", "--benchmark", "writing", code=2)
    call("try", b, "--benchmark", "humanizing", code=2)
    call("eval", b, "-s", frozen, "-m", "m", code=2)
    assert not agent.calls


def test_frozen_rubric_and_provenance(tmp_path, agent):
    skill, _ = make(tmp_path)
    frozen = tmp_path / "frozen.json"
    run("try", skill, "--benchmark", "writing", "--save-suite", frozen)
    suite = load_suite(frozen)
    assert suite.benchmark
    for key in ("prompt", "criteria", "assignment", "strip", "forged"):
        obj = suite.model_dump()
        tid = obj["tasks"][0]["id"]
        if key == "prompt":
            obj["tasks"][0]["prompt"] = "leak-private"
        elif key == "criteria":
            obj["benchmark"]["rubrics"][tid]["criteria"] = ["leak-private"]
        elif key == "assignment":
            obj["benchmark"]["assignments"][tid] = "unknown"
        elif key == "strip":
            del obj["benchmark"]
        else:
            suite.tasks[0].prompt = "leak-private"
            suite.benchmark.checksum = suite.benchmark.signature(suite.tasks)
            obj = suite.model_dump()
        frozen.write_text(json.dumps(obj))
        for op in ("try", "eval", "audit"):
            err = call(op, skill, "-s", frozen, "-m", "m", code=2)
            assert "leak-private" not in err
    assert not agent.calls


@pytest.mark.parametrize("author", [False, True])
def test_both_blind_overlays_are_descriptive(tmp_path, agent, monkeypatch, author):
    skill, _ = make(tmp_path)
    args = ["--author-evals"] if author else []
    item = run("try", skill, "--benchmark", "writing", *args, "-m", "m", "--run")["skills"][0]
    assert item["status"] == "complete"
    assert item["benchmark_results"]["m"]["writing"]["targets"]["pending_pairs"] == 6
    rid = item["run_id"]
    out, grades = tmp_path / "blind.json", tmp_path / "judged.json"
    raw = run("report", rid, "--review-out", out)
    form = json.loads(out.read_text())
    assert len(form["pairs"]) == 8 + author
    for pair in form["pairs"]:
        assert pair["criteria"] and "kind" not in pair and "model" not in pair
        for side in ("A", "B"):
            pair[side]["passed"] = pair[side]["answer"] == "private-good"
    out.write_text(json.dumps(form))
    monkeypatch.setattr(
        judge_provider, "evaluate", lambda model, payload, timeout: ("grader", verdict(payload))
    )
    assert run("judge", rid, "-m", "grader", "--run", "-o", grades)["scored_pairs"] == 8 + author
    for mode, path, field in (
        ("--review-in", out, "reviewed_pairs"),
        ("--judge-in", grades, "judged_pairs"),
    ):
        report = run("report", rid, mode, path)
        assert "private-" not in str(report)
        assert report["assessments"]["m"]["targets"]["tasks"] == 6
        assert report["assessments"]["m"]["evidence_basis"] in ("human_review", "llm_judge")
        assert report["decisions"]["m"]["action"] == "review"
        pack = report["benchmark_results"]["m"]["writing"]
        assert pack["targets"][field] == 6
        assert pack["controls"][field] == 2
        assert pack["targets"]["scored"]["delta"] == 1
        assert pack["targets"]["scored"]["p_value"] is None
        if author:
            assert report["author_evals"]["manual"] == report["author_results"]["m"][field] == 1
    assert run("report", rid) == raw
    assert len(agent.calls) == (8 + author) * 2


def test_deterministic_pack_preserves_control_and_decision_inputs(tmp_path, agent):
    skill, _ = make(tmp_path, description="Convert CSV to JSON.")
    static = run("try", skill, "--benchmark", "csv", "--author-evals", "-m", "m", "--run")[
        "skills"
    ][0]
    result = static["benchmark_results"]["m"]["csv"]
    assert result["controls"]["scored"]["task_wins"] == 0
    assert result["targets"]["scored"]["task_wins"] == static["targets"] > 0
    assert static["assessments"]["m"]["targets"]["tasks"] == static["targets"]
    assert static["author_results"]["m"]["pending_pairs"] == 1
    assert static["source"] == "mixed"
    assert static["benchmark"]["qualitative"] == 0
    assert "json_equals" in static["benchmark"]["evaluators"]


def test_auto_does_not_assume_drafting_includes_editing(tmp_path, agent):
    writer, _ = make(tmp_path, description="Write articles for scientists.")
    assert "writing" in run("scan", writer)["skills"][0]["capabilities"]
    auto = run("audit", writer, "--benchmark", "auto", "--author-evals")
    assert auto["trials_per_model"] == 0
    assert auto["skills"][0]["status"] == "needs_suite"
    assert run("try", writer, "--benchmark", "writing")["trials_per_model"] == 16


def test_generation_can_select_an_eligible_ability_without_relabeling_it_as_public(tmp_path, agent):
    skill, _ = make(tmp_path, description="Write property-based tests.")
    assert run("generate", skill, "--seed", 0)["profile"] == "property"
    dest = tmp_path / "generated.json"
    draft = run("generate", skill, "--profile", "test_design", "-o", dest, "--seed", 0)
    assert draft["profile"] == "test_design" and draft["targets"] == 6
    saved = load_suite(dest)
    assert saved.generation and not saved.benchmark
    preview = run("benchmarks", "--show", "test_design")
    assert [row["prompt"] for row in preview["tasks"] if row["kind"] == "target"] == [
        t.prompt for t in saved.tasks if t.kind == "target"
    ]
    item = run("audit", skill, "--suite", dest, "--author-evals")["skills"][0]
    assert item["generation"]["profile"] == "test_design" and item["benchmark"] is None
    call("generate", skill, "--profile", "review", code=2)
    call("generate", skill, "--profile", "writing", code=2)
    call("generate", skill, "--profile", "not-a-profile", code=2)
    assert not agent.calls


def test_public_objective_and_subjective_results_cannot_pollute_each_other(tmp_path, agent):
    skill, _ = make(tmp_path, description="Convert CSV to JSON. Rewrite prose.")
    target = tmp_path / "public.json"
    item = run("try", skill, "--benchmark", "auto", "--save-suite", target)["skills"][0]
    dry = run("eval", skill, "-s", target, "-m", "m", "--dry-run")
    assert dry["benchmark"] == item["benchmark"]
    assert dry["benchmark"]["automatic"] == 7 and dry["benchmark"]["qualitative"] == 8
    assert not agent.calls
    mixed = run("try", skill, "-s", target, "-m", "m", "--run")["skills"][0]
    alone = run("try", skill, "--benchmark", "csv", "-m", "m", "--run")["skills"][0]
    assert mixed["assessments"] == alone["assessments"]
    assert mixed["decisions"]["m"]["action"] == alone["decisions"]["m"]["action"] == "install"
    assert mixed["benchmark_results"]["m"]["writing"]["controls"]["pending_pairs"] == 2


@pytest.mark.parametrize(
    "description,slug",
    [
        ("Convert CSV to JSON.", "csv"),
        ("Write property-based tests.", "property"),
        ("Write unit tests.", "test_design"),
        ("Perform code reviews.", "review"),
        ("Refactor Python code.", "refactor"),
    ],
)
def test_pack_catalog_matches_execution_and_counts_replays(tmp_path, agent, description, slug):
    skill, _ = make(tmp_path, description=description)
    frozen = tmp_path / "shared.json"
    run("try", skill, "--benchmark", slug, "--save-suite", frozen)
    suite = load_suite(frozen)
    rows = run("benchmarks", "--show", slug)["tasks"]
    assert [t.model_dump() for t in suite.tasks] == rows
    manifest = skill / "SKILL.md"
    manifest.write_text(manifest.read_text() + "\n\n" + suite.tasks[0].prompt)
    item = run("try", skill, "-s", frozen)["skills"][0]
    assert suite.tasks[0].id in item["task_evidence"]["replayed"]
    assert not agent.calls


def test_runtime_policy_and_denied_dependencies_survive_portability(tmp_path, agent):
    ordinary, _ = make(tmp_path / "a", description="Rewrite prose.")
    blocked, _ = make(tmp_path / "b", description="Rewrite prose.")
    dest = tmp_path / "shared.json"
    run("try", ordinary, "--benchmark", "writing", "--save-suite", dest)
    (blocked / "agents").mkdir()
    (blocked / "agents/openai.yaml").write_text("policy:\n  allow_implicit_invocation: false\n")
    for kind in ("policy", "dependency"):
        if kind == "dependency":
            (blocked / "agents/openai.yaml").unlink()
            with (blocked / "SKILL.md").open("a") as stream:
                stream.write("\nRequires an external API.\n")
        assert run("audit", blocked, "--benchmark", "auto")["skills"][0]["status"] == "unsupported"
        for cmd in ("eval", "audit", "try"):
            call(cmd, blocked, "-s", dest, "-m", "m", code=2)
    assert not agent.calls


@pytest.mark.parametrize(
    "filename,fmt",
    [
        ("references/benchmark.json", "suite"),
        ("notes/copy.data", "suite"),
        ("notes/writing.txt", "preview"),
        ("notes/plan.json", "plan"),
    ],
)
def test_bundled_public_key_is_blocked_even_without_explicit_source(tmp_path, agent, filename, fmt):
    skill, _ = make(tmp_path, description="Convert CSV to JSON. Rewrite prose.")
    src = tmp_path / "questions.json"
    args = ["--benchmark", "auto"]
    if fmt == "preview":
        raw = call("benchmarks", "--show", "writing", "--json")
    elif fmt == "plan":
        run("audit", skill, *args, "--save-plan", src)
        raw = src.read_text()
    else:
        run("try", skill, *args, "--save-suite", src)
        raw = src.read_text()
    embedded = skill / filename
    embedded.parent.mkdir(parents=True)
    embedded.write_text(raw)
    for argv in (args, [*args, "--author-evals"]):
        assert "outside" in call("try", skill, *argv, "-m", "m", "--run", code=2)
    assert not agent.calls


def test_auto_mixed_modalities_composes_text_and_visual_packs(tmp_path, agent):
    skill, _ = make(tmp_path, description="Rewrite prose. Design responsive web pages.")
    item = run("audit", skill, "--benchmark", "auto")["skills"][0]
    assert item["benchmark"]["packs"] == ["writing", "frontend"]
    assert item["benchmark"]["qualitative"] == 12
    assert item["benchmark"]["visual"] == 4
    assert item["benchmark"]["evaluators"] == ["judge", "manual", "visual"]
    assert (item["targets"], item["controls"]) == (9, 3)
    assert not agent.calls


def test_verified_reads_survive_pending_qualitative_results(tmp_path, agent):
    skill, _ = make(tmp_path, description="Humanize AI-generated prose.")
    item = run("try", skill, "--benchmark", "auto", "-m", "m", "--run")["skills"][0]
    writing = item["benchmark_results"]["m"]["writing"]
    assert writing["target_reads"]["verified"] == 6
    assert writing["control_reads"]["verified"] == 2
    assert item["decisions"]["m"]["verified_reads"] == 0
    assert item["decisions"]["m"]["action"] == "review"


def test_legacy_suite_may_have_similar_ids_but_a_stripped_benchmark_is_rejected(tmp_path):
    frozen = tmp_path / "v1.json"
    legacy = {
        "version": 1,
        "tasks": [{"id": "abl8b-legacy", "prompt": "A", "expect": {"answer": "A"}}],
    }
    frozen.write_text(json.dumps(legacy))
    assert "benchmark" not in load_suite(frozen).model_dump()
    skill, _ = make(tmp_path, description="Convert CSV to JSON.")
    new = tmp_path / "fixed.json"
    run("try", skill, "--benchmark", "csv", "--save-suite", new)
    obj = json.loads(new.read_text())
    del obj["benchmark"]
    new.write_text(json.dumps(obj))
    assert "provenance" in call("try", skill, "--suite", new, code=2)


@pytest.mark.parametrize("description", ["Write articles.", "Route orders to teams."])
def test_unmatched_auto_pack_stays_empty_when_replaying_a_plan(tmp_path, agent, description):
    skill, _ = make(tmp_path, description=description)
    dest = tmp_path / "empty.json"
    preview = run("audit", skill, "--benchmark", "auto", "--save-plan", dest)
    replay = run("audit", "--plan", dest)
    assert preview["skills"] == replay["skills"]
    assert preview["trials_per_model"] == replay["trials_per_model"] == 0
    assert not agent.calls
