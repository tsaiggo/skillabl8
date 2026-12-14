import pytest

from skillabl8.refactor_cases import refactor_cases


@pytest.mark.parametrize(
    "text",
    [
        "Refactoring using Extract Methods in Java Language",
        "Do not refactor code.",
        "Review JavaScript code refactoring.",
        "Refactor user interviews into notes.",
    ],
)
def test_skip_other_languages_and_goals(text: str):
    assert refactor_cases(text) is None


def test_refactor_narrow_structural_edits_and_control():
    suite = refactor_cases("Surgical code refactoring to improve maintainability.")
    assert suite and len(suite.tasks) == 7
    for task in suite.tasks[:-1]:
        assert task.kind == "target"
        original = task.prompt.split("\n\n", 1)[1]
        assert not task.expect.grade(original, {})["python_ast"]
    rename = suite.tasks[0].expect
    assert rename.grade("def f(width): return width+(lambda x:x*x)(2)", {})["python_ast"]
    assert not rename.grade("def f(width): return width+(lambda width:width*width)(2)", {})[
        "python_ast"
    ]
    control = suite.tasks[-1]
    assert control.kind == "control" and control.expect.grade("len", {})["answer"]
