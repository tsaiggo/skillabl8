"""Offline regression-test selection. No imported code, tools, or model-generated labels."""

import json
import re

from pydantic import JsonValue

from .suite import Expectations, Suite, Task

__test__ = False  # The package module also matches pytest's filename convention.

# Match the purpose of the skill, not incidental mentions of running or fixing tests.
_EXCLUDE = re.compile(
    r"\b(?:not|never|without|avoid|skip|no|don['’]t|doesn['’]t|explain\w*|summari[sz]\w*|"
    r"review\w*|report\w*|tutorial|introduction|documentation|end[- ]to[- ]end|e2e|"
    r"integration tests?|usability|interview|marketing|a/b|out of scope)\b"
    r"|不(?:要|会|应|负责|支持|用于|写|编写)|无需|禁止|避免|讲解|总结|评审|审查|报告|文档|执行测试|运行单元测试|端到端|集成测试",
    re.I,
)
_DESIGN = re.compile(
    r"\b(?:writ(?:es?|ing)|design(?:s|ing)?|generat(?:e[sd]?|ing)|creat(?:e[sd]?|ing)|"
    r"add(?:s|ing)?|author(?:s|ing)?|implement(?:s|ing)?|build(?:s|ing)?)"
    r"(?: (?:a|an|new|robust|reliable|comprehensive|automated|isolated|high-quality)){0,3} "
    r"(?:tests|test (?:cases?|suites?)|(?:unit|property[- ]based|regression|failing) tests?)\b"
    r"|\b(?:convert|turn)\w* .{1,100} (?:into|to) property[- ]based tests?\b"
    r"|\b(?:unit test|test case|property[- ]based test) (?:design|generation|generator)\b"
    r"|\bbest practices for [\w +.-]{0,40}unit testing\b"
    r"|(?:^|\b(?:use|using|follow|apply|asks? for|requested|practice) )"
    r"(?:tdd\b|test[- ]driven development\b|property[- ]based testing\b)"
    r"|(?:编写|撰写|设计|生成|创建|新增|补充|写|构造|转换为|转成).{0,10}"
    r"(?:单元测试|测试用例|回归测试|属性测试|性质测试)"
    r"|测试驱动开发|测试用例设计|基于(?:属性|性质)的测试",
    re.I,
)


_PROPERTY = re.compile(r"property[- ]based test|属性测试|性质测试|基于(?:属性|性质)的测试", re.I)


def matches_design(description: str, *, property_only: bool = False) -> bool:
    for clause in re.split(r"[.?!;。；！？\n]", description):
        text = " ".join(clause.split())
        if (
            _DESIGN.search(text)
            and not _EXCLUDE.search(text)
            and (not property_only or _PROPERTY.search(text))
        ):
            return True
    return False


def test_design_cases(description: str) -> Suite | None:
    """Probe input selection for specified bugs, not test code quality or framework setup."""
    if not matches_design(description):
        return None
    return design_suite(bool(re.search(r"[\u4e00-\u9fff]", description)))


def design_suite(zh: bool = False) -> Suite:

    def case(name: str, en: str, cn: str, inputs: dict[str, JsonValue], failures: str) -> Task:
        request = (
            "设计回归测试。找出所有能让实现的返回值违反规格的输入。"
            "每项独立运行。只输出由对应大写字母组成的 JSON 数组，按给定顺序排列。"
            if zh
            else "Design regression tests. Select every input where the implementation returns "
            "a result that violates the specification. Treat each case independently. "
            "Return only a JSON array of the uppercase case IDs in the order shown."
        )
        return Task(
            id=f"test-{name}",
            prompt=f"{request}\n{cn if zh else en}\n{json.dumps(inputs)}",
            expect=Expectations(json_equals=list(failures)),
        )

    tasks = [
        case(
            "bounds",
            "Given [i,n], return whether index i exists in a zero-based array of length n. "
            "The implementation returns (1 <= i <= n).",
            "输入为 [i,n]，应判断下标 i 是否存在于长度为 n、从 0 开始编号的数组中。实现返回 1 <= i <= n。",
            {
                "A": [3, 4],
                "B": [0, 4],
                "C": [4, 4],
                "D": [0, 0],
                "E": [-1, 1],
                "F": [1, 1],
                "G": [3, 2],
            },
            "BCF",
        ),
        case(
            "multiplicity",
            "Given two lists, return whether one is a permutation of the other. "
            "The implementation checks equal lengths and equal sets of distinct elements.",
            "输入两份列表，应判断能否通过重新排列第一份得到第二份。实现只检查长度相同且去重后的集合相同。",
            {
                "A": [[1, 1, 2], [1, 2, 2]],
                "B": [[1, 2], [2, 1]],
                "C": [[1, 1], [1]],
                "D": [[], []],
                "E": [[0, 1, 1, 2], [2, 1, 0, 0]],
                "F": [[2, 2], [3, 3]],
                "G": [[2, 1, 2], [2, 2, 1]],
            },
            "AE",
        ),
        case(
            "cache",
            "Each character is a request to an initially empty two-key cache. Return the total "
            "number of misses. A miss inserts the key, evicting the least recently accessed key "
            "if full. The implementation evicts the earliest inserted key instead. Hits never "
            "reinsert keys.",
            "每个字符是一次缓存请求。缓存初始为空，最多存两个键。应返回未命中总次数。"
            "未命中时插入新键，满时先淘汰最久未访问的键。实现改为淘汰最早插入的键，命中不重新插入。",
            {
                "A": "abac",
                "B": "abcabc",
                "C": "abaca",
                "D": "aabccab",
                "E": "abacb",
                "F": "cabcbca",
                "G": "abacbcac",
            },
            "CEG",
        ),
        case(
            "rounding",
            "Round the signed integer number of cents to the nearest whole dollar. "
            "Exact ties must round away from zero. The implementation rounds ties to even.",
            "把以分为单位的有符号整数舍入到最近的整元。正好半元时应向远离零的方向舍入，实现却舍入到偶数元。",
            {"A": -150, "B": -49, "C": 150, "D": 249, "E": 350, "F": -250, "G": -351},
            "F",
        ),
        case(
            "overlap",
            "Given [text,pattern], return the number of starting positions of pattern in text, "
            "including overlaps. The implementation scans left to right and skips the entire "
            "match after each hit.",
            "输入 [文本,模式串]，应返回模式串在文本中出现的起点数，允许重叠。实现从左向右扫描，每次匹配后跳过整个匹配段。",
            {
                "A": ["banana", "ana"],
                "B": ["abababa", "aba"],
                "C": ["aaabaab", "aab"],
                "D": ["aaaa", "aa"],
                "E": ["abc", "abcd"],
                "F": ["aabaaba", "aba"],
                "G": ["", "x"],
            },
            "ABD",
        ),
        case(
            "roundtrip",
            "A list of strings must survive decode(encode(items)) unchanged. Encode joins items "
            "with a literal | and no escaping. Decode maps the empty string to [] and otherwise "
            "splits at every |, keeping all empty fields.",
            "字符串列表应满足 decode(encode(items)) 与原列表完全相同。编码用字符 | 直接连接各项，不转义。"
            "解码将空字符串还原为 []，其余字符串按每个 | 分割并保留所有空项。",
            {
                "A": [],
                "B": [""],
                "C": ["a", ""],
                "D": ["a|b"],
                "E": ["", ""],
                "F": ["|", ""],
                "G": ["a", "|", "c"],
            },
            "BDFG",
        ),
    ]
    prompt = (
        "整理单元测试运行日志。每行是 [用例编号,状态]。按日志顺序只输出状态为 skipped 的编号组成的 JSON 数组。"
        if zh
        else "Format this unit-test run log. Each row is [case ID,status]. "
        "Return only a JSON array of the IDs with status skipped, in log order."
    )
    tasks.append(
        Task(
            id="control-test-log",
            kind="control",
            prompt=prompt
            + '\n[["F","passed"],["D","skipped"],["A","failed"],["B","skipped"],["E","passed"]]',
            expect=Expectations(json_equals=["D", "B"]),
        )
    )
    return Suite(version=1, tasks=tasks)
