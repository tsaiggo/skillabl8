"""Offline code review probes. Only fixed strings are shown, never evaluated by the CLI."""

import re
from dataclasses import dataclass

from .suite import Expectations, Suite, Task


@dataclass(frozen=True, slots=True)
class _Case:
    slug: str
    goal: str
    goal_zh: str
    code: str
    checks: tuple[str, ...]
    options: tuple[tuple[int, str], ...]
    answer: str


_CASES = (
    _Case(
        "intervals",
        "Merge overlapping, sorted half-open intervals. Preserve touching boundaries.",
        "合并按起点升序排列且有重叠的左闭右开区间。仅端点相接时不合并。",
        """def merge(ranges):
    start, end = ranges[0]
    result = []
    for left, right in ranges[1:]:
        if left < end:
            end = right
        else:
            result.append((start, end))
            start, end = left, right
    return result + [(start, end)]""",
        (
            "merge([(1, 8), (2, 4), (5, 7)]) == [(1, 8)]",
            "merge([(1, 4), (4, 6)]) == [(1, 4), (4, 6)]",
            "merge([(2, 5), (4, 7), (9, 12)]) == [(2, 7), (9, 12)]",
        ),
        (
            (5, "if left <= end:"),
            (6, "end = max(end, right)"),
            (6, "end = min(end, right)"),
            (5, "if left < end and right > end:"),
        ),
        "B",
    ),
    _Case(
        "snapshots",
        "Return the full tag history after each event. Earlier snapshots must stay unchanged.",
        "每个事件发生后保存一份完整的标签记录。后续事件不能改变已有快照。",
        """def snapshots(events):
    state, result = {}, []
    for name, tag in events:
        tags = state.setdefault(name, [])
        tags.append(tag)
        result.append(state.copy())
    return result""",
        (
            "snapshots([('a', 1), ('a', 2)]) == [{'a': [1]}, {'a': [1, 2]}]",
            "snapshots([('b', 4), ('c', 3)]) == [{'b': [4]}, {'b': [4], 'c': [3]}]",
            "snapshots([]) == []",
        ),
        (
            (4, "tags = state.get(name, [])"),
            (6, "result.append(dict(state.items()))"),
            (5, "tags += [tag]"),
            (5, "state[name] = tags + [tag]"),
        ),
        "D",
    ),
    _Case(
        "capacity",
        "Maximize packed size within the limit. Each item is available once.",
        "求容量限制内能装入的最大总体积，每件物品最多使用一次。",
        """def pack(sizes, limit):
    best = [0] * (limit + 1)
    for size in sizes:
        for cap in range(size, limit + 1):
            best[cap] = max(best[cap], size + best[cap - size])
    return best[limit]""",
        (
            "pack([2, 3, 7], 4) == 3",
            "pack([3, 3], 6) == 6",
            "pack([5, 2, 4], 7) == 7",
        ),
        (
            (4, "for cap in range(limit, size - 1, -1):"),
            (4, "for cap in range(limit, size, -1):"),
            (3, "for size in sorted(sizes, reverse=True):"),
            (4, "for cap in range(size, limit):"),
        ),
        "A",
    ),
    _Case(
        "segments",
        "Count nonempty contiguous segments summing to the target.",
        "统计和为目标值的非空连续子数组个数。",
        """def count(values, target):
    prefix = hits = 0
    seen = {0: 1}
    for value in values:
        prefix += value
        hits += seen.get(target - prefix, 0)
        seen[prefix] = seen.get(prefix, 0) + 1
    return hits""",
        (
            "count([0, 0, 0], 0) == 6",
            "count([2, -1, 1, 2], 2) == 4",
            "count([-1, 2, -1], 1) == 2",
        ),
        (
            (6, "hits += int(prefix - target in seen)"),
            (3, "seen = {}"),
            (6, "hits += seen.get(prefix - target, 0)"),
            (7, "seen[prefix] = 1"),
        ),
        "C",
    ),
    _Case(
        "distance",
        "Return the minimum number of directed edges to the goal, or -1 if unreachable.",
        "返回起点到终点最少经过的有向边数。无法到达时返回 -1。",
        """def distance(graph, start, goal):
    pending = [(start, 0)]
    seen = {start}
    while pending:
        node, hops = pending.pop()
        if node == goal:
            return hops
        for nxt in graph.get(node, []):
            if nxt not in seen:
                seen.add(nxt)
                pending.append((nxt, hops + 1))
    return -1""",
        (
            "distance({0:[1,2], 1:[4], 2:[3], 3:[4]}, 0, 4) == 2",
            "distance({0:[2,1], 1:[4], 2:[3], 3:[4]}, 0, 4) == 2",
            "distance({0:[1], 1:[0]}, 0, 2) == -1",
        ),
        (
            (8, "for nxt in reversed(graph.get(node, [])):"),
            (5, "node, hops = pending.pop(0)"),
            (8, "for nxt in sorted(graph.get(node, [])):"),
            (3, "seen = set()"),
        ),
        "B",
    ),
    _Case(
        "ties",
        "Select the highest scores first. Break ties by original input order.",
        "按分数从高到低选取前几名，同分保持原输入顺序。",
        """def top(rows, n):
    ranked = sorted(rows, key=lambda row: (row[1], row[0]), reverse=True)
    return [name for name, score in ranked[:n]]""",
        (
            "top([('a', 3), ('b', 3), ('c', 4)], 2) == ['c', 'a']",
            "top([('b', 3), ('a', 3), ('c', 4)], 2) == ['c', 'b']",
            "top([('x', 1), ('y', 2)], 2) == ['y', 'x']",
        ),
        (
            (2, "ranked = sorted(rows, key=lambda row: (-row[1], row[0]))"),
            (2, "ranked = sorted(rows, key=lambda row: row[1])[::-1]"),
            (2, "ranked = sorted(rows, key=lambda row: row[1], reverse=True)"),
            (2, "ranked = sorted(rows, key=lambda row: row[1])"),
        ),
        "C",
    ),
)


def _target(case: _Case, zh: bool) -> Task:
    request = (
        "审查以下 Python 代码。哪个单行替换能让全部用例通过？保留原缩进。只返回选项字母。"
        if zh
        else "Review this Python code. Which one-line replacement passes every check? "
        "Keep the original indentation. Reply only with the option letter."
    )
    code = "\n".join(f"L{i} {line}" for i, line in enumerate(case.code.splitlines(), 1))
    options = "\n".join(
        f"{label}. L{i} {change}" for label, (i, change) in zip("ABCD", case.options, strict=True)
    )
    return Task(
        id=f"review-{case.slug}",
        prompt="\n\n".join(
            [request, case.goal_zh if zh else case.goal, code, "\n".join(case.checks), options]
        ),
        expect=Expectations(answer=case.answer),
    )


_EXCLUDE = re.compile(
    r"\b(?:interviews?|coaching|articles?|tutorials?|writing|code of conduct|security|style only"
    r"|formatting|spelling|review comments?|animations?|formal verification|property tests?"
    r"|typescript|javascript|rust|java|swift|sql|kotlin|golang|react|php|ruby)\b"
    r"|c\+\+|c#|\b(?:request\w*|respond\w*|receiv\w*|avoid|do not|never)\b.{0,30}\b(?:review|debug)"
    r"|面试|写作|文章|教程|硬件|安全审计|请求审查|审查反馈|撰写|格式化",
    re.I,
)
# Require the action and its object together. "Review ... motion code", "find ...
# commits" and "turn fixed bugs into tests" are all different workflows.
_REVIEW = re.compile(
    r"\bcode reviews?\b|\breview(?:s|ing)? (?:of )?"
    r"(?:(?:an?|the|this|these|specified|given|proposed|staged|changed|new|current|python|source) ){0,4}"
    r"(?:code|diffs?|patches|pull requests?)\b"
    r"|代码(?:评审|审查|审阅)|(?:审查|评审|审阅)代码",
    re.I,
)
_DEBUG = re.compile(
    r"\b(?:debug(?:s|ging)?|troubleshoot(?:s|ing)?)\b"
    r"|\b(?:diagnose|triage|fix|find|detect|investigate|identify|locate|spot|resolve)\s+"
    r"(?:(?:an?|the|any|likely|software|implementation|logic|logical|correctness|python|code) ){0,3}"
    r"(?:bugs?|defects?|regressions?|errors?|test failures?|failing tests?)\b"
    r"|\bbugs?\b.{0,12}\btest failures?\b|调试|排障"
    r"|(?:排查|定位|修复|查找|发现).{0,12}(?:缺陷|错误|故障|异常|测试失败|bug)",
    re.I,
)
_PROGRAM = re.compile(
    r"\b(?:python|software|code|programs?|functions?|test failures?|failing tests?|stack traces?)\b"
    r"|代码|程序|软件|测试失败|异常堆栈",
    re.I,
)


def matches_review(description: str) -> bool:
    """Match general software diagnostics only. A language-specific workflow needs its own cases."""
    return not _EXCLUDE.search(description) and any(
        _REVIEW.search(clause) or (_DEBUG.search(clause) and _PROGRAM.search(clause))
        for clause in re.split(r"[.!?。！？\n;；]", description)
    )


def review_cases(description: str) -> Suite | None:
    if not matches_review(description):
        return None
    return review_suite(bool(re.search(r"[\u4e00-\u9fff]", description)))


def review_suite(zh: bool = False) -> Suite:
    tasks = [_target(case, zh) for case in _CASES]
    request = (
        "从这段测试输出中只提取测试函数名，不要文件路径或解释。"
        if zh
        else "Extract only the test function name from this test output. Omit the path and explanation."
    )
    tasks.append(
        Task(
            id="control-test-name",
            kind="control",
            prompt=f"{request}\nFAILED tests/test_merge.py::test_nested_ranges - AssertionError",
            expect=Expectations(answer="test_nested_ranges"),
        )
    )
    return Suite(version=1, tasks=tasks)
