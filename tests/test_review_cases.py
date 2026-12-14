"""Check each built-in repair against all of its regressions, including the distractors."""

from pathlib import Path

import pytest

from skillabl8.review_cases import _CASES, review_cases
from skillabl8.suite import Suite


@pytest.mark.parametrize(
    "description",
    [
        "Use when encountering any bug, test failure, or unexpected behavior, before proposing fixes",
        "Perform a read-only, defect-first review of a specified code change and return every actionable finding.",
        "Review Python code for defects.",
        "Perform code reviews.",
        "Find bugs in software.",
        "Debug failing tests.",
        "Diagnose software bugs.",
        "Review pull requests for logic errors.",
        "执行 Python 代码调试。",
        "排查测试失败。",
        "定位程序缺陷，并查找根因。",
        "用于代码审查与程序排障。",
    ],
)
def test_applies_to_general_program_defects(description: str):
    suite = review_cases(description)
    assert suite is not None
    assert suite == review_cases(description)
    assert len({task.prompt for task in suite.tasks}) == 7
    assert Suite.model_validate_json(suite.model_dump_json()).sha256 == suite.sha256
    assert description not in suite.model_dump_json()
    targets = [task for task in suite.tasks if task.kind == "target"]
    assert len(targets) == 6
    assert all("Python" in task.prompt for task in targets)
    assert all(task.files == {} for task in suite.tasks)
    control = suite.tasks[-1]
    assert control.kind == "control"
    assert "FAILED" in control.prompt
    assert all(control.expect.grade("test_nested_ranges", {}).values())
    assert not all(control.expect.grade("B", {}).values())


@pytest.mark.parametrize(
    "description",
    [
        "Give clear feedback.",
        "Find bugs in crops.",
        "Find software packages by topic.",
        "Find functions from their docstrings.",
        "Triage failures installing software packages.",
        "Detect generated code.",
        "Write bug reports from failing tests.",
        "Check code review spelling and formatting.",
        "Review Python books and code tutorials.",
        "Review Python code only for formatting.",
        "Fix error messages in a code of conduct.",
        "Analyze static review comments about broken code.",
        "Stress test this code, find blind spots and challenge the design.",
        "Find commits that changed verified code. Rebuild the formal verification model.",
        "Turn fixed bugs into property tests to improve software quality.",
        "Reshape code after reviewing or refactoring code for readability.",
        "Review animation and motion code for visual quality.",
        "Troubleshoot failed deployments. Do not use for cloud functions.",
        "Code interview coach. Practice code review questions.",
        "Review the code of conduct.",
        "Debug home networking equipment.",
        "Help conduct technical interviews and find coding bugs.",
        "Review manuscript style and tone.",
        "Write articles about debugging Python code.",
        "Respond to code review comments.",
        "Request a code review before merging.",
        "Find security vulnerabilities in software.",
        "Debug TypeScript code.",
        "Review Swift code.",
        "Discover tests before a release.",
        "Do not perform code reviews.",
        "阅读、写作和文案审查。",
        "算法面试和代码审查练习。",
        "运维硬件故障排查。",
        "排查软件安装问题。",
        "修复代码格式。",
        "撰写代码评审文档。",
        "评审会议日程。",
    ],
)
def test_rejects_incidental_or_out_of_scope_mentions(description: str):
    assert review_cases(description) is None


def test_every_question_has_one_proven_answer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    suite = review_cases("Code review for Python projects.")
    assert suite
    for case, task in zip(_CASES, suite.tasks[:-1], strict=True):
        # All sources and assertions are fixed repository literals. Neither a skill package
        # nor a model completion participates in these tests.
        choices = dict(zip("ABCD", case.options, strict=True))
        passing = []
        for label, patch in {"original": None, **choices}.items():
            lines = case.code.splitlines()
            if patch:
                index, replacement = patch
                line = lines[index - 1]
                assert replacement != line.strip()
                assert f"{label}. L{index} " in task.prompt and replacement in task.prompt
                lines[index - 1] = line[: len(line) - len(line.lstrip())] + replacement
            source = "\n".join(lines) + "\nchecks = (" + ", ".join(case.checks) + ",)"
            scope = {}
            exec(compile(source, case.slug, "exec"), scope)
            if all(scope["checks"]):
                passing.append(label)
            assert all(task.expect.grade(label, {}).values()) == all(scope["checks"])
        assert passing == [task.expect.answer]
        assert not all(task.expect.grade("A B C D", {}).values())
    assert not list(tmp_path.iterdir())
