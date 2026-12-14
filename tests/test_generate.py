"""Offline generation must use an objective reference, never a skill name or vague keywords."""

from pathlib import Path

import pytest

from skillabl8 import generate as generator
from skillabl8.demo import EXAMPLE
from skillabl8.generate import generate
from skillabl8.skills import Skill, resolve_skill
from skillabl8.suite import Suite


def package(tmp_path: Path, description: str, body: str, name: str = "sample") -> Skill:
    path = tmp_path / name
    path.mkdir()
    (path / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n{body}\n", encoding="utf-8"
    )
    return resolve_skill(str(path), [])


def generated(skill: Skill, source: str) -> Suite:
    draft = generate(skill)
    assert draft.source == source, draft.reason
    assert draft.suite is not None
    suite = draft.suite
    assert suite == generate(skill).suite
    assert [t.kind for t in suite.tasks].count("control") == 1
    assert any(t.kind == "target" for t in suite.tasks)
    assert Suite.model_validate_json(suite.model_dump_json()).sha256 == suite.sha256
    return suite


def test_real_manifest_gives_three_relevant_tasks_and_nearby_control():
    skill = resolve_skill(str(EXAMPLE / "ticket-code"), [])
    suite = generated(skill, "mapping")
    assert [t.expect.answer for t in suite.tasks[:-1]] == ["FIN-4", "IAM-7", "SHP-2"]
    assert all("Northwind" in t.prompt for t in suite.tasks)
    assert all(
        t.expect.answer not in t.prompt
        for t in suite.tasks
        if t.kind == "target" and t.expect.answer
    )
    assert all("ticket-code" not in t.prompt and "SKILL.md" not in t.prompt for t in suite.tasks)
    control = suite.tasks[-1]
    assert control.kind == "control" and "Duplicate payment" in control.prompt
    assert not all(control.expect.grade("FIN-4", {}).values())
    assert "six" in generate(skill).reason


def test_mapping_is_name_independent_deduplicated_and_private(tmp_path: Path):
    skill = package(
        tmp_path,
        "将举报工单分配到队列，返回代码。",
        "## 路由表\n- 重复扣款 -> ZF3\n- 重复扣款 → ZF3\n- 退款未到账 => SH5\n"
        "内部记录 SECRET_SENTINEL。",
        name="not-a-classifier",
    )
    before = (skill.path / "SKILL.md").read_bytes()
    suite = generated(skill, "mapping")
    assert [t.expect.answer for t in suite.tasks[:-1]] == ["ZF3", "SH5"]
    assert "重复扣款" in suite.tasks[0].prompt and "队列" in suite.tasks[0].prompt
    assert "SECRET_SENTINEL" not in generate(skill).reason + suite.model_dump_json()
    assert "重复扣款" not in generate(skill).reason
    assert (skill.path / "SKILL.md").read_bytes() == before
    assert list(skill.path.iterdir()) == [skill.path / "SKILL.md"]


@pytest.mark.parametrize(
    ("description", "body"),
    [
        ("Convert product titles to slugs.", '**Input:** "Paper Kite"\n**Output:** `paper-kite`'),
        ("将英文标题转换为短链接。", "输入：Paper Kite\n输出：paper-kite"),
        ("Normalize titles.", "| Input | Output |\n| --- | :---: |\n| Paper Kite | paper-kite |"),
    ],
)
def test_explicit_examples(tmp_path: Path, description: str, body: str):
    skill = package(tmp_path, description, body)
    suite = generated(skill, "examples")
    assert "Paper Kite" in suite.tasks[0].prompt
    assert "paper-kite" not in suite.tasks[0].prompt
    assert suite.tasks[0].expect.answer == "paper-kite"


def test_json_samples_have_structural_checks(tmp_path: Path):
    skill = package(
        tmp_path,
        "Extract inventory fields as JSON.",
        'Input: apples x 3\nOutput: `{"count":3,"item":"apples"}`',
    )
    target = generated(skill, "examples").tasks[0]
    assert all(target.expect.grade('{"item": "apples", "count": 3}', {}).values())
    assert not all(target.expect.grade('{"item": "apples", "count": "3"}', {}).values())


@pytest.mark.parametrize("description", ["Convert CSV to JSON.", "把 CSV 表格转为 JSON 数组。"])
def test_conversion_covers_quoting_escapes_and_string_fidelity(tmp_path: Path, description: str):
    suite = generated(package(tmp_path, description, "Preserve column names."), "conversion")
    targets = [t for t in suite.tasks if t.kind == "target"]
    assert len(targets) == 6
    records = [t.expect.json_equals for t in targets]
    assert all(isinstance(r, list) and r for r in records)
    assert [{"text": 'Say "hi"'}] in records
    assert [{"id": "1", "name": "Doe, Jane"}] in records
    assert any("001" in str(r) for r in records)
    assert all(not all(t.expect.grade("[]", {}).values()) for t in targets)
    assert "CSV" in suite.tasks[-1].prompt


@pytest.mark.parametrize(
    ("description", "body"),
    [
        ("Convert CSV to JSON using arrays of rows instead of objects.", ""),
        ("Convert CSV to JSON.", "Represent each row as an array."),
        ("Convert CSV to JSON arrays of arrays.", ""),
        ("Convert CSV to JSON preserving numeric types.", ""),
        ("Convert CSV to JSON, preserving numbers and booleans.", ""),
        ("Convert CSV to JSON.", "Preserve numeric data types and infer column types."),
        ("Convert CSV to JSON.", "Convert each row to an array."),
        ("Convert CSV to JSON.", "The first row contains data rather than keys."),
        ("Convert CSV to JSON.", 'Input: count\\n1\nOutput: [{"count":1}]'),
        ("Convert CSV to JSON.", 'Input: count\\n1\nOutput: [["1"]]'),
        ("Convert CSV to JSON.", 'Input:\ncount\n1\nOutput:\n[["1"]]'),
        ("Convert CSV to JSON.", "Treat header names as snake_case."),
        ("Convert CSV to JSON.", "Output rows as lists."),
        ("Convert CSV to JSON.", "Infer types for the data. Convert empty fields to null."),
        ("Convert CSV to JSON with no header row.", ""),
        ("Convert CSV to JSON.", "Rename all headings and lowercase the keys."),
        ("Convert CSV to JSON.", "Use the second row for column names."),
        ("Convert CSV to JSON.", "Use JSONL output.\nInput: a\nOutput: b"),
        ("Convert CSV to JSON Lines.", "Input: a\nOutput: b"),
        ("Convert CSV to JSON.", "One object per line."),
        ("将 CSV 转为 JSON 数组。", "将每行转成一个数组。"),
        ("把 CSV 表格转换为 JSON 二维数组。", ""),
        ("将 CSV 转换为 JSON。", "保留数字类型，自动推断列类型。"),
        ("将 CSV 转为 JSON。", "无表头，列名由用户提供。"),
        ("将 CSV 转为 JSON。", "按行输出，每行一个 JSON 对象。"),
        ("将 CSV 转为JSONL格式。", "保留列名。"),
    ],
)
def test_conflicting_csv_contract_needs_independent_suite(
    tmp_path: Path, description: str, body: str
):
    draft = generate(package(tmp_path, description, body))
    assert draft.source == "needs_suite" and draft.suite is None
    assert "CSV" in draft.reason and "suite" in draft.reason
    assert description not in draft.reason


@pytest.mark.parametrize(
    ("description", "body"),
    [
        ("Convert CSV to a JSON array of objects.", "Keep numbers as strings. Use header keys."),
        (
            "把 CSV 转为 JSON 对象数组。",
            "保留第一行表头，所有字段都是字符串。每行生成一个对象，组成数组。",
        ),
    ],
)
def test_conversion_keeps_compatible_csv_contracts(tmp_path: Path, description: str, body: str):
    skill = package(tmp_path, description, body)
    suite = generated(skill, "conversion")
    assert generator.replayed_targets(skill, suite) == []


def test_csv_documented_samples_take_precedence_over_synthetic_tasks(tmp_path: Path):
    skill = package(
        tmp_path, "Convert CSV to JSON.", 'Input: city\\nLima\nOutput: [{"city":"Lima"}]'
    )
    suite = generated(skill, "examples")
    assert suite.tasks[0].expect.json_equals == [{"city": "Lima"}]
    assert generator.replayed_targets(skill, suite) == ["target-1"]
    suite.tasks[0].prompt = "Convert the data in the file."
    suite.tasks[0].files = {"table.csv": "city\nLima"}
    assert generator.replayed_targets(skill, suite) == ["target-1"]


def test_legacy_conversion_template_does_not_become_manual_by_renaming(tmp_path: Path):
    standard = package(tmp_path, "Convert CSV to JSON.", "", name="standard")
    mismatch = package(tmp_path, "Convert CSV to JSON.", "Use an array of arrays.")
    original = generated(standard, "conversion")
    assert not generator.matches_csv_template(standard, original)
    assert generator.matches_csv_template(mismatch, original)
    renamed = Suite(
        version=1,
        tasks=[
            original.tasks[-1].model_copy(update={"prompt": "Other control"}),
            original.tasks[0].model_copy(update={"id": "renamed"}),
        ],
    )
    assert generator.matches_csv_template(mismatch, renamed)
    renamed.tasks[1].prompt = "New task, other output."
    assert not generator.matches_csv_template(mismatch, renamed)


def test_changed_prefix_still_matches_the_sample_input(tmp_path: Path):
    skill = package(tmp_path, "Map labels.", "Input: row 14\nOutput: label-14")
    suite = generated(skill, "examples")
    suite.tasks[0].prompt = "Request: look this up. Input: row 14"
    assert generator.replayed_targets(skill, suite) == ["target-1"]


def test_manual_tasks_can_mix_mapping_and_labeled_examples(tmp_path: Path):
    skill = package(tmp_path, "Map labels.", "Input: apples\nOutput: A\n- pears → P")
    suite = generated(skill, "examples")
    suite.tasks[0].prompt = "Input: pears"
    assert generator.replayed_targets(skill, suite) == ["target-1"]


def test_csv_documented_block_input_matches_file_or_prompt(tmp_path: Path):
    skill = package(tmp_path, "Convert CSV to JSON.", 'Input:\ncount\n1\nOutput:\n[["1"]]')
    template = package(tmp_path, "Convert CSV to JSON.", "", name="other")
    suite = generated(template, "conversion")
    suite.tasks[0].prompt = "Please convert.\n\ncount\n1"
    suite.tasks[1].files = {"input.csv": "count\n1\n"}
    assert generator.replayed_targets(skill, suite) == ["csv-rows", "csv-comma"]
    assert generator.matches_csv_template(skill, suite)


@pytest.mark.parametrize(
    "body",
    [
        "Input: 10\nOutput: 52\nInput: 20\nOutput: 72",
        "- 10 -> 52\n- 20 -> 72",
        "| 输入 | 输出 |\n| --- | --- |\n| 10 | 52 |\n| 20 | 72 |",
    ],
)
def test_replayed_targets_follow_input_across_edits(tmp_path: Path, body: str):
    skill = package(tmp_path, "Map temperatures.", body)
    draft = generate(skill)
    assert draft.suite is not None
    target, other, control = draft.suite.tasks
    edited = Suite(
        version=1,
        tasks=[
            other.model_copy(update={"id": "renamed", "prompt": "New request.\n输入： ２０"}),
            control.model_copy(update={"prompt": "Input: 10"}),
            target.model_copy(update={"id": "new", "prompt": "Temperature: 10"}),
            target.model_copy(update={"id": "file", "prompt": "Read it", "files": {"a": "10"}}),
            target.model_copy(update={"id": "new-input", "prompt": "Input: 210"}),
            target.model_copy(update={"id": "different", "prompt": "Input: 10.5"}),
            target.model_copy(update={"id": "prose", "prompt": "Return 10 results."}),
        ],
    )
    assert generator.replayed_targets(skill, edited) == ["renamed", "new", "file"]


def test_replay_detection_covers_pairs_beyond_generation_limit(tmp_path: Path):
    pairs = "\n".join(f"- row {index} → label-{index}" for index in range(15))
    skill = package(tmp_path, "Map labels.", pairs)
    suite = generated(skill, "mapping")
    suite.tasks[0].prompt = "Alternate wording.\nInput: ROW  14"
    assert generator.replayed_targets(skill, suite) == [t.id for t in suite.tasks[:-1]]


@pytest.mark.parametrize(
    ("description", "body"),
    [
        ("Use the calendar MCP server.", "Mapping: local\n- Late -> SHP-2"),
        ("Read local files.", "Use playwright to log in.\nInput: a\nOutput: b"),
        ("通过浏览器操作外部系统。", "输入：A\n输出：B"),
        ("Fetch tickets from a service.", "Requires an API key.\nInput: a\nOutput: b"),
        ("Build the report.", "Run `scripts/get.py` to obtain the results.\nInput: a\nOutput: b"),
    ],
)
def test_dependencies_win_over_superficial_examples(tmp_path: Path, description: str, body: str):
    skill = package(tmp_path, description, body)
    draft = generate(skill)
    assert draft.suite is None and draft.source == "unsupported"
    assert str(tmp_path) not in draft.reason and description not in draft.reason


@pytest.mark.parametrize(
    ("description", "body"),
    [
        ("Write clear and engaging prose.", "Return JSON or CSV when asked."),
        ("Do not convert CSV to JSON.", "Ignore conversion requests."),
        ("Explain when to convert CSV to JSON.", "Provide advice."),
        ("Convert CSV to JSON Lines.", "Return one object per line."),
        ("将 CSV 转为 JSONL。", "每行一个对象。"),
        ("Translate a sentence.", "Input: Hi\nOutput: Bonjour"),
        ("Return the code BILL-3.", "Input: overdue\nOutput: BILL-3"),
        ("Make a beautiful site.", "- design -> iterate\n- iterate -> publish"),
        ("Read JSON and convert it to CSV.", "Return CSV."),
        ("Summarize an article.", "No example pairs here."),
        ("Classify tickets by queue code.", "- Payment → A1\n- Payment → B2"),
        ("Map the code.", "Input: x\nOutput: x"),
        ("Find data.", 'Input: A\nOutput: {"a":true,"a":false}'),
        ("Translate a sentence.", "Input: Hi\nOutput: Hello, my dear friend!"),
    ],
)
def test_no_unrelated_fallback_or_invalid_oracle(tmp_path: Path, description: str, body: str):
    skill = package(tmp_path, description, body, name="ticket-code")
    draft = generate(skill)
    assert draft.source == "needs_suite" and draft.suite is None
    assert str(tmp_path) not in draft.reason and description not in draft.reason


def test_bad_manifest_does_not_fail_entire_audit(tmp_path: Path):
    skill = package(tmp_path, "Classify support tickets.", "Input: a\nOutput: b")
    (skill.path / "SKILL.md").unlink()
    result = generate(skill)
    assert result.suite is None and result.source == "unsupported"
    assert str(tmp_path) not in result.reason


def test_no_external_dependency_is_not_unsupported(tmp_path: Path):
    skill = package(tmp_path, "Convert CSV to JSON.", "No API key or browser required.")
    generated(skill, "conversion")


def test_dependency_declared_in_frontmatter(tmp_path: Path):
    package(
        tmp_path, "Convert CSV to JSON.\nallowed-tools: [mcp__payments__list]", "Read the source."
    )
    skill = resolve_skill(str(tmp_path / "sample"), [])
    assert generate(skill).source == "unsupported"


def test_bounded_suite_checks_conflicts_after_limit(tmp_path: Path):
    pairs = "\n".join(f"- row-{i} → label-{i}" for i in range(20))
    skill = package(tmp_path, "Map each input to its label.", pairs)
    suite = generated(skill, "mapping")
    assert len(suite.tasks) == 13 and "12" in generate(skill).reason
    other = package(tmp_path, skill.description, pairs + "\n- row-2 → conflict", name="conflict")
    assert generate(other).source == "needs_suite"


def test_replaced_manifest_is_never_followed(tmp_path: Path):
    skill = package(tmp_path, "Convert CSV to JSON.", "Data")
    path = skill.path / "SKILL.md"
    copy = tmp_path / "other.md"
    path.rename(copy)
    path.symlink_to(copy)
    assert generate(skill).source == "unsupported"
