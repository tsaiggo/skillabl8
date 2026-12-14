from pathlib import Path

import pytest
from pydantic import ValidationError

from skillabl8.suite import Expectations, Suite, Task, load_suite

CASE = {"id": "format-1", "prompt": "Format this", "expect": {"answer": "done"}}


def test_yaml_fingerprint_ignores_formatting_but_includes_rubric(tmp_path: Path) -> None:
    path = tmp_path / "suite.yaml"
    path.write_text(
        "version: 1\ntasks:\n  - {prompt: Format this, expect: {answer: done}, id: format-1}\n",
        encoding="utf-8",
    )
    original = load_suite(path)
    equivalent = Suite.model_validate({"version": 1, "tasks": [CASE]})
    assert original.sha256 == equivalent.sha256
    path.write_text(original.model_dump_json().replace("done", "changed"), encoding="utf-8")
    assert load_suite(path).sha256 != original.sha256


def test_yaml_duplicate_key_cannot_silently_replace_an_assertion(tmp_path: Path) -> None:
    path = tmp_path / "suite.yaml"
    path.write_text(
        "version: 1\ntasks:\n  - id: x\n    prompt: test\n"
        "    expect: {answer: first, answer: second}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Duplicate YAML key"):
        load_suite(path)


@pytest.mark.parametrize("version", [True, 1.0, "1", 2])
def test_only_integer_version_one_accepted(version: object) -> None:
    with pytest.raises(ValidationError):
        Suite.model_validate({"version": version, "tasks": [CASE]})


@pytest.mark.parametrize(
    "tasks",
    [
        [],
        [CASE, {**CASE, "prompt": "another input"}],
        [
            {**CASE, "files": {"a": "X", "b": "Y"}},
            {**CASE, "id": "x", "prompt": " Format this ", "files": {"b": "Y", "a": "X"}},
        ],
        [{**CASE, "id": "../x"}],
        [{**CASE, "prompt": "  "}],
        [{**CASE, "expect": {}}],
        [{**CASE, "expect": {"contains": [""]}}],
        [{**CASE, "unknown": "typo"}],
    ],
)
def test_invalid_tasks(tasks: list[object]) -> None:
    with pytest.raises(ValidationError):
        Suite.model_validate({"version": 1, "tasks": tasks})


@pytest.mark.parametrize(
    "names",
    [
        ["../outside"],
        ["/absolute"],
        ["D:/file"],
        ["dir\\file"],
        ["dir/.agents/skills/skill/SKILL.md"],
        ["dir/AGENTS.md"],
        ["src//a"],
        ["Result.txt", "result.txt"],
        ["Src", "src/a"],
    ],
)
def test_input_and_output_paths_use_same_validation(names: list[str]) -> None:
    files = dict.fromkeys(names, "text")
    with pytest.raises(ValidationError):
        Task.model_validate({**CASE, "files": files})
    with pytest.raises(ValidationError):
        Expectations(files=files)


def test_prepare_and_grade_keep_expected_values_out_of_workspace(tmp_path: Path) -> None:
    task = Task(
        id="change",
        prompt="Edit the sample and write a report",
        files={"src/a": "before\r\n"},
        expect=Expectations(
            answer="Task complete", contains=["complete"], files={"src/a": "after\n", "log": ""}
        ),
    )
    task.prepare(tmp_path)
    assert (tmp_path / "src/a").read_bytes() == b"before\r\n"
    assert not (tmp_path / "log").exists()
    (tmp_path / "extra").write_bytes(b"not an output")
    assert task.collect(tmp_path) == {"src/a": "before\r\n", "log": None}
    assert task.expect.grade("complete", task.collect(tmp_path)) == {
        "answer": False,
        "contains[0]": True,
        "file:src/a": False,
        "file:log": False,
    }
    (tmp_path / "src/a").write_bytes(b"after\n")
    (tmp_path / "log").touch()
    assert all(task.expect.grade(" Task complete\n", task.collect(tmp_path)).values())


@pytest.mark.parametrize("link_parent", [True, False])
def test_reject_redirected_output(tmp_path: Path, link_parent: bool) -> None:
    task = Task.model_validate({**CASE, "expect": {"files": {"dir/result": "expected"}}})
    work = tmp_path / "work"
    work.mkdir()
    (tmp_path / "result").write_bytes(b"expected")
    if link_parent:
        (work / "dir").symlink_to(tmp_path, target_is_directory=True)
    else:
        (work / "dir").mkdir()
        (work / "dir/result").symlink_to(tmp_path / "result")
    with pytest.raises(ValueError, match="redirected output"):
        task.collect(work)


@pytest.mark.parametrize("data", [b"\xff", b"x" * 1_048_577], ids=["binary", "oversize"])
def test_invalid_output_is_not_a_grading_result(tmp_path: Path, data: bytes) -> None:
    task = Task.model_validate({**CASE, "expect": {"files": {"result": "expected"}}})
    (tmp_path / "result").write_bytes(data)
    with pytest.raises(ValueError):
        task.collect(tmp_path)


def test_original_fingerprints_and_check_keys_are_stable() -> None:
    legacy = (
        '{"version":1,"tasks":[{"id":"format-1","prompt":"Format this","files":{},'
        '"expect":{"answer":"done","contains":[],"files":{}}}]}'
    )
    original = Suite.model_validate_json(legacy)
    assert original.sha256 == "c284b051aa65234d83103527ddb9a7efc57af9d2b7b205e9f391d963e7d8191a"
    assert original.tasks[0].kind == "target"
    assert original.tasks[0].expect.grade(" done ", {}) == {"answer": True}
    explicit = Suite.model_validate({"version": 1, "tasks": [{**CASE, "kind": "target"}]})
    assert explicit.sha256 == original.sha256
    assert Suite.model_validate_json(explicit.model_dump_json()).sha256 == original.sha256


def test_task_kind_and_evaluators_change_the_fingerprint() -> None:
    def suite(**fields) -> Suite:
        return Suite.model_validate({"version": 1, "tasks": [{**CASE, **fields}]})

    cases = [
        suite(),
        suite(kind="control"),
        suite(expect={"answer": "done", "json_equals": None}),
        suite(expect={"json_equals": {"code": 1}}),
        suite(expect={"json_equals": {"code": True}}),
        suite(expect={"python_ast": "x=1"}),
        suite(expect={"python_ast": "x=2"}),
    ]
    assert len({case.sha256 for case in cases}) == len(cases)
    for case in cases:
        assert Suite.model_validate_json(case.model_dump_json()).sha256 == case.sha256
    with pytest.raises(ValidationError):
        suite(kind="other")


def test_control_cannot_duplicate_a_target() -> None:
    with pytest.raises(ValidationError, match="Duplicate task input"):
        Suite.model_validate(
            {"version": 1, "tasks": [CASE, {**CASE, "id": "extra", "kind": "control"}]}
        )


def test_json_suite_preserves_exponents_and_rejects_duplicate_reference_keys(
    tmp_path: Path,
) -> None:
    path = tmp_path / "suite.json"
    source = (
        '{"version":1,"tasks":[{"id":"data","prompt":"Format this",'
        '"expect":{"json_equals":{"amount":1e+20}}}]}'
    )
    path.write_text(source, encoding="utf-8")
    expect = load_suite(path).tasks[0].expect
    assert expect.grade('{"amount": 1e20}', {}) == {"json_equals": True}
    assert expect.grade('{"amount": "1e+20"}', {}) == {"json_equals": False}
    path.write_text(source.replace("1e+20", '1e+20,"amount":2'), encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate JSON key"):
        load_suite(path)
