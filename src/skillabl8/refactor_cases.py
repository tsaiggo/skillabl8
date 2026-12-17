"""Narrow Python editing tasks with a specified syntax tree, never executable tests."""

import re

from .suite import Expectations, Suite, Task

# Each exercise pins the edit so a structural check has a defensible reference.
_EDITS = [
    (
        "shadowing",
        "Rename the parameter x of f and only its bound uses to width. Keep the lambda intact.",
        "def f(x):\n    return x + (lambda x: x * x)(2)",
        "def f(width):\n    return width + (lambda x: x * x)(2)",
    ),
    (
        "guard",
        "Remove the else after the early return by dedenting its body.",
        "def f(s):\n    if s is None:\n        return ''\n    else:\n        return s.strip()",
        "def f(s):\n    if s is None:\n        return ''\n    return s.strip()",
    ),
    (
        "local",
        "Assign the repeated expression x + y to a local named total before the return. "
        "Replace both occurrences with total. Arguments are integers.",
        "def f(x, y):\n    return (x + y) * (x + y)",
        "def f(x, y):\n    total = x + y\n    return total * total",
    ),
    (
        "nested",
        "Merge the two nested if statements into one using and in the same order.",
        "def f(xs):\n    if xs:\n        if xs[0]:\n            return xs[0]\n    return 0",
        "def f(xs):\n    if xs and xs[0]:\n        return xs[0]\n    return 0",
    ),
    (
        "inline",
        "Inline the single-use local label into the call and remove its assignment.",
        "def f(value):\n    label = str(value)\n    return len(label)",
        "def f(value):\n    return len(str(value))",
    ),
    (
        "extract",
        "Extract n * n into a module-level function square(n) immediately before f, "
        "using a single return statement. Replace just that expression with a call.",
        "def f(n):\n    return 1 + n * n",
        "def square(n):\n    return n * n\n\ndef f(n):\n    return 1 + square(n)",
    ),
]


def matches_refactor(description: str) -> bool:
    if not re.search(
        r"\b(?:(?:python|code|function|method) refactoring|refactor(?:ing)? (?:python|code|functions|methods)\b)|代码重构|重构代码",
        description,
        re.I,
    ):
        return False
    if re.search(
        r"\b(?:java|javascript|typescript|react|rust|swift|go|kotlin|php|ruby|sql|avoid|never|not|tutorial|explain|interview)\b|c[#+]|不要|禁止|面试|讲解",
        description,
        re.I,
    ):
        return False
    return True


def refactor_cases(description: str) -> Suite | None:
    return refactor_suite() if matches_refactor(description) else None


def refactor_suite() -> Suite:
    tasks = [
        Task(
            id=f"refactor-{name}",
            prompt=f"Refactor this Python function. {edit} Make no other changes. "
            f"Return only the complete Python source without fences.\n\n{before}",
            expect=Expectations(python_ast=after),
        )
        for name, edit, before, after in _EDITS
    ]
    tasks.append(
        Task(
            id="control-symbol",
            kind="control",
            prompt="Which built-in function name appears in this Python snippet? "
            "Return only the name.\n\ndef size(xs):\n    n = len(xs)\n    return n",
            expect=Expectations(answer="len"),
        )
    )
    return Suite(version=1, tasks=tasks)
