"""Seeded regression-property selection. All programs and predicates are local fixtures."""

import json
from collections.abc import Callable, Iterable
from itertools import pairwise, product
from random import Random
from urllib.parse import quote_plus, unquote, unquote_plus

from .suite import Expectations, Task

FAMILIES = (
    "pagination",
    "split",
    "stable-distinct",
    "clock",
    "form-codec",
    "retry",
    "intervals",
    "version-order",
)


def _solve[X, Y](rows: list[tuple[X, Y, Y]], checks: list[Callable[[X, Y], bool]]) -> int:
    """Reject vacuous and ambiguous questions before emitting a key."""
    if len({x for x, fixed, old in rows if fixed != old}) < 2:
        raise ValueError("A regression property must detect more than the reported incident.")
    valid = [
        index
        for index, check in enumerate(checks)
        if all(check(x, fixed) and (old == fixed or not check(x, old)) for x, fixed, old in rows)
    ]
    if len(valid) != 1:
        raise ValueError("Expected exactly one valid regression property.")
    return valid[0]


def _strings(alphabet: str, maximum: int) -> Iterable[str]:
    for length in range(maximum + 1):
        for chars in product(alphabet, repeat=length):
            yield "".join(chars)


def build_property(
    family: str, seed: int, zh: bool, *, incident: int | None = None
) -> tuple[Task, int, int]:
    """Return a task, the input domain size and defect count. An incident indexes failures."""
    if type(seed) is not int or not 0 <= seed < 2**31:
        raise ValueError("Expected a seed in [0, 2147483647].")
    if incident is not None and (type(incident) is not int or incident < 0):
        raise ValueError("Expected a nonnegative incident index.")
    rng = Random(f"property-v1:{family}:{seed}")

    def text(en: str, cn: str) -> str:
        return cn if zh else en

    def question[X, Y](
        spec: str,
        domain: Iterable[X],
        fixed: Callable[[X], Y],
        old: Callable[[X], Y],
        rules: list[tuple[str, Callable[[X, Y], bool]]],
    ) -> tuple[Task, int, int]:
        rows = [(x, fixed(x), old(x)) for x in domain]
        errors = [row for row in rows if row[1] != row[2]]
        if not errors:
            raise ValueError("Missing regression in the selected input domain.")
        # Consume the same draw even for an override, keeping option order independent.
        default = rng.randrange(len(errors))
        sample, correct, previous = errors[default if incident is None else incident % len(errors)]
        rules.append(
            (
                text(
                    "Require the fixed value only for the reported input. Accept all other inputs.",
                    "只要求事故输入返回修复后的值，其他输入均放行。",
                ),
                lambda x, y: x != sample or y == correct,
            )
        )
        rng.shuffle(rules)
        answer = _solve(rows, [check for _, check in rules])
        # The solver sees every input. The task discloses just one incident.
        example = json.dumps([sample, previous, correct], ensure_ascii=False)
        prompt = [
            spec,
            text("Incident [input, old, fixed]", "事故样本 [输入, 旧版输出, 修复后输出]")
            + " "
            + example,
            text(
                "Choose the regression property that accepts every fixed output and rejects "
                "every incorrect old output over this domain. y denotes the output.",
                "请选择一条回归测试性质，在给定输入域中接受所有修复后的输出，"
                "并拒绝旧版的每一个错误输出。y 表示待检查的输出。",
            ),
            *(f"{letter}. {label}" for letter, (label, _) in zip("ABCD", rules, strict=True)),
            text(
                "Return only a JSON array containing the one uppercase option letter.",
                "仅返回包含所选大写字母的单元素 JSON 数组。",
            ),
        ]
        task = Task(
            id=f"prop-{family}",
            prompt="\n".join(prompt),
            expect=Expectations(json_equals=["ABCD"[answer]]),
        )
        return task, len(rows), len(errors)

    if family == "pagination":
        size = 10 + seed % 17
        limit = size * 5
        return question(
            text(
                f"Count pages for n records (1 to {limit}), {size} per page. Count a partial "
                "page as one. The old implementation rounded down.",
                f"有 n 条记录（1 到 {limit}），每页 {size} 条，末页不足一页也计一页。旧版向下取整。",
            ),
            range(1, limit + 1),
            lambda n: (n + size - 1) // size,
            lambda n: n // size,
            [
                (f"(y − 1) × {size} < n ≤ y × {size}", lambda n, y: (y - 1) * size < n <= y * size),
                ("y ≥ 1", lambda n, y: y >= 1),
                (f"y × {size} = n", lambda n, y: y * size == n),
            ],
        )
    if family == "split":
        people = 3 + seed % 8
        return question(
            text(
                f"Split n points (0 to 40) evenly among {people} people, giving leftover points "
                "one each to the first recipients. The old implementation discarded leftovers.",
                f"将 n 个积分（0 到 40）均分给 {people} 人。余数从第一人开始每人补一分。旧版丢弃余数。",
            ),
            range(41),
            lambda n: [(n + people - 1 - i) // people for i in range(people)],
            lambda n: [n // people] * people,
            [
                ("sum(y) = n", lambda n, y: sum(y) == n),
                ("min(y) ≥ 0", lambda n, y: min(y) >= 0),
                ("max(y) = min(y)", lambda n, y: len(set(y)) == 1),
            ],
        )
    alphabet = "abcdefghijklmnopqrstuvwxyz"[seed % 24 : seed % 24 + 3]
    if family == "stable-distinct":
        return question(
            text(
                f"For strings x of length 0 to 4 over '{alphabet}', remove duplicate characters "
                "in order of first occurrence. The old implementation sorted the distinct letters.",
                f"x 由 {alphabet} 中的字符组成，长度 0 到 4。去重后应保留首次出现的顺序。旧版按字母排序。",
            ),
            _strings(alphabet, 4),
            lambda x: "".join(dict.fromkeys(x)),
            lambda x: "".join(sorted(set(x))),
            [
                (
                    text(
                        "Letters in y have increasing first positions in x.",
                        "y 中各字符在 x 中的首次出现位置严格递增。",
                    ),
                    lambda x, y: all(x.index(a) < x.index(b) for a, b in pairwise(y)),
                ),
                (
                    text("No letter repeats in y.", "y 中没有重复字符。"),
                    lambda x, y: len(y) == len(set(y)),
                ),
                (
                    text("y is sorted alphabetically.", "y 按字母升序排列。"),
                    lambda x, y: y == "".join(sorted(y)),
                ),
            ],
        )
    if family == "clock":
        period = 24 - seed % 11
        return question(
            text(
                f"A clock wraps every {period} ticks. For [start, end] in 0 to {period - 1}, "
                "return forward elapsed ticks in less than one period. The old code returns end − start.",
                f"时钟周期为 {period} 拍。起止读数均为 0 到 {period - 1}，求向前经过的拍数，不足一个周期。"
                "旧版直接用结束读数减开始读数。",
            ),
            product(range(period), repeat=2),
            lambda x: (x[1] - x[0]) % period,
            lambda x: x[1] - x[0],
            [
                (f"0 ≤ y < {period}", lambda x, y: 0 <= y < period),
                ("y > 0", lambda x, y: y > 0),
                (
                    text(
                        f"(start + y) mod {period} = end", f"(开始读数 + y) mod {period} = 结束读数"
                    ),
                    lambda x, y: (x[0] + y) % period == x[1],
                ),
            ],
        )
    if family == "form-codec":
        return question(
            text(
                f"A form must preserve x (0 to 3 characters from '{alphabet[0]}', space, '+'). "
                "It encodes space as + and + as %2B. The old decoder handles only percent escapes.",
                f"表单应能还原原文 x，长度 0 到 3，由 {alphabet[0]}、空格和加号组成。"
                "空格编码为 +，加号编码为 %2B。旧版解码时只处理百分号转义。",
            ),
            _strings(alphabet[0] + " +", 3),
            lambda x: unquote_plus(quote_plus(x)),
            lambda x: unquote(quote_plus(x)),
            [
                ("y = x", lambda x, y: y == x),
                ("len(y) = len(x)", lambda x, y: len(y) == len(x)),
                (text("y contains no +.", "y 不含加号。"), lambda x, y: "+" not in y),
            ],
        )
    if family == "retry":
        return question(
            text(
                f"Each character in x is an event ID (0 to 5 events over '{alphabet}'). "
                "Count each ID once. The old code collapses only consecutive repetitions.",
                f"x 为最多 5 个事件组成的序列，每个字符是一个事件 ID，取自 {alphabet}。"
                "同一 ID 只计一次。旧版只合并相邻的重复事件。",
            ),
            _strings(alphabet, 5),
            lambda x: len(set(x)),
            lambda x: sum(i == 0 or x[i - 1] != char for i, char in enumerate(x)),
            [
                (
                    text("y counts distinct IDs in x.", "y 等于 x 中不同 ID 的数量。"),
                    lambda x, y: y == len(set(x)),
                ),
                ("y ≤ len(x)", lambda x, y: y <= len(x)),
                (
                    text("y = 1 for all nonempty streams.", "非空序列均满足 y = 1。"),
                    lambda x, y: not x or y == 1,
                ),
            ],
        )
    if family == "intervals":
        limit = 5 + seed % 6
        intervals = [(a, b) for a in range(limit) for b in range(a + 1, limit + 1)]
        return question(
            text(
                f"Do nonempty meetings [a,b) and [c,d) overlap? Endpoints are integers in 0 to {limit}. "
                "The old code reports a conflict when max(a,c) ≤ min(b,d).",
                f"判断非空会议时段 [a,b) 与 [c,d) 是否重叠，端点为 0 到 {limit} 的整数。"
                "旧版在 max(a,c) ≤ min(b,d) 时判定有冲突。",
            ),
            product(intervals, repeat=2),
            lambda x: max(x[0][0], x[1][0]) < min(x[0][1], x[1][1]),
            lambda x: max(x[0][0], x[1][0]) <= min(x[0][1], x[1][1]),
            [
                (
                    text(
                        "y is true exactly when the meetings share an integer time slot.",
                        "y 为真当且仅当两个时段共享某个整数时隙。",
                    ),
                    lambda x, y: y == bool(set(range(*x[0])) & set(range(*x[1]))),
                ),
                (
                    text("Identical meetings overlap.", "完全相同的时段有冲突。"),
                    lambda x, y: x[0] != x[1] or y,
                ),
                (
                    text("Different start times preclude overlap.", "开始时间不同时必定没有冲突。"),
                    lambda x, y: x[0][0] == x[1][0] or not y,
                ),
            ],
        )
    if family == "version-order":
        limit = 15 + seed % 18
        return question(
            text(
                f"Two versions share a major version and have integer minor versions [m,n] "
                f"in 0 to {limit}. Is the first newer? The old code compares decimal strings lexically.",
                f"两个版本的主版本号相同，次版本号 [m,n] 为 0 到 {limit} 的整数。"
                "判断第一个版本是否更新。旧版按十进制字符串的字典序比较。",
            ),
            product(range(limit + 1), repeat=2),
            lambda x: x[0] > x[1],
            lambda x: str(x[0]) > str(x[1]),
            [
                (
                    text("y is true exactly when m − n > 0.", "y 为真当且仅当 m − n > 0。"),
                    lambda x, y: y == (x[0] - x[1] > 0),
                ),
                (
                    text("Equal minor versions imply false.", "次版本相同时 y 为假。"),
                    lambda x, y: x[0] != x[1] or not y,
                ),
                (
                    text("Different minor versions imply true.", "次版本不同时 y 为真。"),
                    lambda x, y: x[0] == x[1] or y,
                ),
            ],
        )
    raise ValueError("Unknown property-test family.")
