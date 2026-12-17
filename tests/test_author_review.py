"""A blind review can supply verdicts only for original, complete manual pairs."""

import json
from pathlib import Path

import pytest

from skillabl8.agent import Arm
from skillabl8.author_review import freeze_review, read_review
from skillabl8.engine import ARMS, Experiment, Trial
from skillabl8.skills import Skill
from skillabl8.suite import AuthorManifest, AuthorRubric, Expectations, Suite, Task

DIGEST = "d" * 64
type Key = tuple[str, str, int, Arm]


@pytest.fixture
def plan(tmp_path: Path) -> Experiment:
    skill = tmp_path / "private-skill"
    skill.mkdir()
    (skill / "SKILL.md").write_text("private instructions")
    tasks = [
        Task(
            id="manual",
            kind="author",
            expect=Expectations(manual=True),
            prompt="Explain the note.",
            files={"note.txt": "第一行\nSecond line"},
        ),
        Task(id="automatic", kind="author", prompt="private 1", expect=Expectations(answer="x")),
        Task(id="unrelated", prompt="private 2", expect=Expectations(answer="x")),
    ]
    author = AuthorManifest(
        skill_sha256="e" * 64,
        cases={
            t.id: AuthorRubric(
                source="bundled",
                source_sha256="f" * 64,
                original_id=f"private-{t.id}",
                generator_model="private-generator",
                expected_output="A short reply",
                criteria=["清楚", "No speculation"],
            )
            for t in tasks
            if t.kind == "author"
        },
        skipped=0,
        checksum="0" * 64,
    )
    author.checksum = author.signature(tasks, None)
    return Experiment(
        id="a" * 32,
        skill=Skill(name="private", description="private", path=skill, sha256=author.skill_sha256),
        suite=Suite(version=1, tasks=tasks, author=author),
        models=["private-model-1", "private-model-2"],
        runs=5,
        agent="private-agent",
        agent_version="1",
        jobs=1,
        timeout=60,
    )


@pytest.fixture
def actual(plan: Experiment) -> dict[Key, Trial]:
    records: dict[Key, Trial] = {}
    for model, task, repeat in plan.pairs():
        for arm in ARMS:
            records[model, task.id, repeat, arm] = Trial(
                model=model,
                task_id=task.id,
                repeat=repeat,
                arm=arm,
                answer=f"Response {len(records)}" if task.id == "manual" else "private",
                files={"log": "private log"},
                elapsed_ms=123456,
            )
    return records


def _mark(path: Path) -> dict:
    form = json.loads(path.read_text())
    for pair in form["pairs"]:
        pair["A"]["passed"] = True
        pair["B"]["passed"] = False
    path.write_text(json.dumps(form))
    return form


def test_blind_reproducible_export_and_grading(tmp_path, plan, actual, monkeypatch):
    monkeypatch.setenv("CODEX_API_KEY", "private-api-key")
    path = tmp_path / "review.json"
    assert freeze_review(path, plan, actual, DIGEST) == path.resolve()
    assert path.stat().st_mode & 0o777 == 0o600
    other = freeze_review(tmp_path / "again.json", plan, dict(reversed(actual.items())), DIGEST)
    raw = path.read_text()
    assert raw == other.read_text()
    for forbidden in ("private", "123456", "baseline", "enabled", DIGEST, plan.id, str(tmp_path)):
        assert forbidden not in raw
    data = json.loads(raw)
    assert set(data) == {"version", "pairs"} and data["version"] == 1
    pairs = data["pairs"]
    assert len(pairs) == len({p["pair_id"] for p in pairs}) == 10
    by_answer = {t.answer: key for key, t in actual.items() if t.task_id == "manual"}
    wanted = {}
    for pair in pairs:
        assert pair["prompt"] == "Explain the note."
        assert pair["files"] == {"note.txt": "第一行\nSecond line"}
        assert pair["expected_output"] == "A short reply"
        assert pair["criteria"] == ["清楚", "No speculation"]
        a, b = (by_answer[pair[side]["answer"]] for side in ("A", "B"))
        assert a[:3] == b[:3] and a[3] != b[3]
        assert pair["A"]["passed"] is pair["B"]["passed"] is None
        wanted[a], wanted[b] = True, False
    assert set(wanted) == set(by_answer.values())
    assert {key[3] for key, passed in wanted.items() if passed} == set(ARMS)
    with pytest.raises(ValueError, match="true.*false"):
        read_review(path, plan, actual, DIGEST)
    _mark(path)
    assert read_review(path, plan, actual, DIGEST) == wanted
    assert all(t.passed is None for t in actual.values())


def test_identical_answers_remain_separate_and_can_both_pass_or_fail(tmp_path, plan, actual):
    for trial in actual.values():
        trial.answer = "same"
    path = freeze_review(tmp_path / "review.json", plan, actual, DIGEST)
    form = json.loads(path.read_text())
    for i, pair in enumerate(form["pairs"]):
        pair["A"]["passed"] = pair["B"]["passed"] = i % 2 == 0
    path.write_text(json.dumps(form))
    scores = read_review(path, plan, actual, DIGEST)
    assert len(scores) == 20 and sum(scores.values()) == 10
    assert all(
        scores[m, t.id, r, "baseline"] == scores[m, t.id, r, "enabled"]
        for m, t, r in plan.pairs()
        if t.expect.manual
    )
    next(iter(actual.values())).answer = "changed"
    with pytest.raises(ValueError):
        read_review(path, plan, actual, DIGEST)


@pytest.mark.parametrize(
    "alter",
    [
        lambda form: form.update(version=True),
        lambda form: form.update(extra=1),
        lambda form: form["pairs"].pop(),
        lambda form: form["pairs"].append(form["pairs"][0]),
        lambda form: form["pairs"].__setitem__(1, form["pairs"][0]),
        lambda form: form["pairs"][0].update(pair_id="private"),
        lambda form: form["pairs"][0].update(criteria=["private"]),
        lambda form: form["pairs"][0].update(prompt="private"),
        lambda form: form["pairs"][0].update(files={}),
        lambda form: form["pairs"][0].update(expected_output="private"),
        lambda form: form["pairs"][0]["A"].update(answer="private"),
        lambda form: form["pairs"][0]["B"].update(extra="private"),
        lambda form: form["pairs"][0]["B"].pop("passed"),
        lambda form: form["pairs"][0]["B"].update(passed=None),
        lambda form: form["pairs"][0]["B"].update(passed=0),
        lambda form: form["pairs"][0]["B"].update(passed="false"),
    ],
)
def test_only_boolean_marks_are_editable(tmp_path, plan, actual, alter):
    path = freeze_review(tmp_path / "review.json", plan, actual, DIGEST)
    form = _mark(path)
    alter(form)
    path.write_text(json.dumps(form))
    with pytest.raises(ValueError) as exc:
        read_review(path, plan, actual, DIGEST)
    assert "private" not in str(exc.value)


def test_rejects_ambiguous_json_and_other_runs(tmp_path, plan, actual):
    path = freeze_review(tmp_path / "private.json", plan, actual, DIGEST)
    _mark(path)
    with pytest.raises(ValueError):
        read_review(path, plan, actual, "b" * 64)
    plan.id = "c" * 32
    with pytest.raises(ValueError):
        read_review(path, plan, actual, DIGEST)
    plan.id = "a" * 32
    duplicate = path.read_text().replace('"passed": true', '"passed": false, "passed": true', 1)
    for bad in [duplicate, "private", "[]", "null", '{"pairs": ["private"]}']:
        path.write_text(bad)
        with pytest.raises(ValueError) as exc:
            read_review(path, plan, actual, DIGEST)
        assert "private" not in str(exc.value)


@pytest.mark.parametrize("bad", ["missing", "failed", "absent", "automatic", "no-cases"])
def test_incomplete_or_unreviewable_pairs_fail_closed(tmp_path, plan, actual, bad):
    path = freeze_review(tmp_path / "review.json", plan, actual, DIGEST)
    _mark(path)
    key = next(iter(actual))
    if bad == "missing":
        actual.pop(key)
    elif bad == "failed":
        actual[key].error = "private log"
    elif bad == "absent":
        actual[key].answer = None
    elif bad == "automatic":
        plan.suite.tasks.pop(0)
    else:
        plan.suite.author = None
    rejected = tmp_path / "rejected.json"
    with pytest.raises(ValueError):
        freeze_review(rejected, plan, actual, DIGEST)
    assert not rejected.exists()
    with pytest.raises(ValueError):
        read_review(path, plan, actual, DIGEST)


def test_never_overwrites_or_exports_into_skills(tmp_path, plan, actual):
    existing = tmp_path / "private.json"
    existing.write_text("untouched")
    other = tmp_path / "other"
    other.mkdir()
    (other / "SKILL.md").write_text("other")
    link = tmp_path / "link"
    link.symlink_to(other, target_is_directory=True)
    dangling = tmp_path / "dangling"
    dangling.symlink_to(tmp_path / "sensitive")
    for target in (
        existing,
        plan.skill.path / "review.json",
        other / "review.json",
        link / "review.json",
        tmp_path / "SKILL.md",
        dangling,
    ):
        with pytest.raises(ValueError) as exc:
            freeze_review(target, plan, actual, DIGEST)
        assert "private" not in str(exc.value)
    assert existing.read_text() == "untouched"
    assert not (other / "review.json").exists() and not dangling.exists()
