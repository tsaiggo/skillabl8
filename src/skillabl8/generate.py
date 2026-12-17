"""Draft small reviewable suites offline. Never run scripts or inspect private assets."""

import csv
import io
import re
import stat
import unicodedata
from dataclasses import dataclass

from pydantic import JsonValue

from .evaluators import parse_json
from .refactor_cases import refactor_cases
from .review_cases import review_cases
from .skills import Skill
from .suite import Expectations, Suite, Task
from .test_design import test_design_cases


@dataclass(frozen=True, slots=True)
class Generated:
    suite: Suite | None
    source: str
    reason: str


# Keep both the number of trials and the amount of copied example text bounded.
_MAX_TARGETS = 12
MAX_MANIFEST_BYTES = 256 * 1024
_DEPENDENCY_CATEGORIES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("mcp_tool", re.compile(r"\bmcp\b|mcp__|依赖插件", re.I)),
    (
        "credentials",
        re.compile(
            r"\bapi[ _-]?key\b|\boauth\b|\b(?:requires?|needs?)\s+(?:authentication|credentials|login)\b",
            re.I,
        ),
    ),
    (
        "browser_automation",
        re.compile(
            r"\b(?:playwright|puppeteer|selenium|webfetch)\b"
            r"|\b(?:open|launch|control|automate|navigate|drive|use)\b[^\n.]{0,24}\bbrowser\b"
            r"|\bbrowser (?:tool|automation|extension|plugin|driver)\b"
            r"|(?:通过|启动|操作|控制|打开)浏览器",
            re.I,
        ),
    ),
    (
        "external_service",
        re.compile(
            r"\bexternal (?:api|service)\b"
            r"|\b(?:fetch|download|scrape|visit|call)\b[^\n.]{0,40}(?:https?://|websites?|urls?)"
            r"|外部(?:服务|系统)|调用接口|联网查询|调用\s*api",
            re.I,
        ),
    ),
    (
        "local_scripts",
        re.compile(r"\bscripts/[\w./-]+|\b(?:ffmpeg|imagegen)\b", re.I),
    ),
    (
        "external_cli",
        re.compile(
            r"\b[\w]+-cli\b"
            r"|\b(?:requires?|uses?|run|call|invoke)\b[^\n.]{0,36}\b(?:cli|api|sdk|server|plugin)\b"
            r"|命令行工具",
            re.I,
        ),
    ),
)
_NEGATED_DEP = re.compile(r"\s*(?:no\b|does not require\b|without\b|avoid\b|无需|不需要)", re.I)


def detect_dependencies(skill: Skill) -> list[str]:
    """Return structured risk/dependency tags inferred from SKILL.md without leaking prose."""
    try:
        metadata, body = _manifest(skill)
    except ValueError:
        return []
    clauses = re.split(r"[.\n。!！,，;；]", metadata + body)
    found: list[str] = []
    for tag, pattern in _DEPENDENCY_CATEGORIES:
        if any(pattern.search(c) and not _NEGATED_DEP.match(c) for c in clauses):
            found.append(tag)
    return found


_CSV_TO_JSON = re.compile(
    r"^(?:(?:converts?|transforms?|parses?|turns?)\s+|把|将|转换)?\s*"
    r"csv\s*(?:files?|tables?|data|表格|文件|数据)?\s*"
    r"(?:->|→|to\b|into\b|转(?:换)?[为成]?|到)\s*(?:an?\s+)?(?:nd)?jsonl?(?![a-z])",
    re.I,
)
# The CSV exercises have one specific contract. Declared alternatives need
# their own suite, even when the beginning of the description matches.
_CSV_VARIANT = re.compile(
    # Output shape and line-oriented formats.
    r"jsonl|ndjson|json[- ]*lines"
    r"|\b(?:(?:one|each) (?:json )?object per line|"
    r"arrays? of (?:arrays?|rows?|lists?)|nested arrays?|row arrays?|"
    r"rows? (?:as|to|into) (?:an? )?(?:arrays?|lists?)|(?:single|keyed) (?:json )?object)\b"
    r"|二维数组|嵌套数组|每行[^。；，,\n]{0,10}数组|每行一个\s*json\s*对象|按行输出"
    # Typed fields and null handling.
    r"|\b(?:numeric (?:values?|fields?)|(?:infer|preserve|detect|guess|numeric) "
    r"(?:(?:data|column|field|value) )?types?|type (?:inference|conversion|coercion)|"
    r"(?:as|to|into|preserving|preserve) (?:numbers?|integers?|floats?|booleans?|null))\b"
    r"|(?:数字|数值|推断|保留|自动识别).{0,5}类型|(?:转[换为成]*|输出)(?:数字|数值|布尔|null)"
    # Headers other than the unmodified first row.
    r"|\b(?:headerless|(?:no|without|ignore|skip|omit|custom) (?:a |the )?headers?|"
    r"(?:rename|lowercase|uppercase|normalize|replace|second row).{0,18}"
    r"(?:headers?|headings?|column names?|keys?)|first row (?:is|contains) data|snake_case|camelcase)\b"
    r"|(?:无|没有|跳过|忽略|自定义|替换|重命名)(?:表头|列名)|第二行.{0,8}(?:表头|列名)",
    re.I,
)
_MAPPING = re.compile(
    r"\b(?:map|maps|mapping|route|routing|queue codes?|lookup table)\b|映射|路由|队列|对照表",
    re.I,
)
_OPEN_ENDED = re.compile(
    r"\b(?:translat\w+|summari[sz]\w+|brainstorm\w+|creative writing)\b|翻译|摘要|总结|文案创作",
    re.I,
)
_LABEL = re.compile(r"(?:[-*] )?\*{0,2}(input|output|输入|输出)\*{0,2}\s*[:：]\*{0,2}\s*(.+)", re.I)
_BLOCK = re.compile(r"^[ \t]*(input|output|输入|输出)[ \t]*[:：][ \t]*$", re.I | re.M)
_ARROW = re.compile(r"(?:[-*+] )?(.{1,160}?)\s*(?:→|->|=>)\s*(.+)")
_TOKEN = re.compile(r"[\w.+/-]{1,96}")
_INPUT = {"input", "输入"}
_OUTPUT = {"output", "输出"}


def _control(note: str, zh: bool) -> Task:
    request = "请只提取这条记录的编号。" if zh else "Extract only the reference ID from this note."
    return Task(
        id="control-reference",
        kind="control",
        prompt=f"{request}\n[REF-582] {note}",
        expect=Expectations(answer="REF-582"),
    )


def _csv_rows(data: str) -> list[JsonValue]:
    return [dict(row) for row in csv.DictReader(io.StringIO(data))]


def _csv_suite(zh: bool) -> Suite:
    request = (
        "将下列 CSV 转换为 JSON 数组。以表头为键，所有字段保留原字符串，只输出 JSON。"
        if zh
        else "Convert this CSV to a JSON array of objects. Use the headers as keys, "
        "keep every value as a string and return only JSON."
    )
    cases = {
        "rows": "fruit,count\npear,2\nplum,5",
        "comma": 'id,name\n1,"Doe, Jane"',
        "quotes": 'text\n"Say ""hi"""',
        "padding": "zone,code\nwest,001",
        "empty": "a,b,c\nx,,y",
        "unicode": "城市,温度\n上海,8°C",
    }
    tasks = [
        Task(
            id=f"csv-{key}",
            prompt=f"{request}\n\n{data}",
            expect=Expectations(json_equals=_csv_rows(data)),
        )
        for key, data in cases.items()
    ]
    tasks.append(_control("CSV\n" + cases["rows"], zh))
    return Suite(version=1, tasks=tasks)


def _csv_conflict(description: str, body: str, pairs: list[tuple[str, str]]) -> bool:
    if _CSV_VARIANT.search(description + "\n" + body) or _BLOCK.search(body):
        return True
    # A concrete example can contradict the template even without any
    # prose about field types or row structure.
    for _, output in pairs:
        try:
            rows = parse_json(_unwrap(output))
        except ValueError:
            return True
        if not isinstance(rows, list) or not all(
            isinstance(row, dict) and all(isinstance(v, str) for v in row.values()) for row in rows
        ):
            return True
    return False


def matches_csv_template(skill: Skill, suite: Suite) -> bool:
    """Catch old conversion exercises saved before an incompatible contract was detected."""
    if not _CSV_TO_JSON.search(skill.description):
        return False
    _, body = _manifest(skill)
    examples, mappings = _documented(skill.description, body)
    if not _csv_conflict(skill.description, body, examples or mappings):
        return False
    prompts = {
        _input_key(task.prompt)
        for zh in (False, True)
        for task in _csv_suite(zh).tasks
        if task.kind == "target"
    }
    return any(_input_key(task.prompt) in prompts for task in suite.tasks)


def _unwrap(text: str) -> str:
    text = text.strip()
    if len(text) > 1 and text[0] == text[-1] and text[0] in "\x60'\"":
        return text[1:-1].strip()
    return text


def _examples(lines: list[str]) -> list[tuple[str, str]]:
    pairs = []
    pending = None
    in_table = False
    for line in lines:
        label = _LABEL.fullmatch(line)
        if label and label[1].lower() in _INPUT:
            pending = label[2]
            continue
        if pending and label and label[1].lower() in _OUTPUT:
            pairs.append((pending, label[2]))
        pending = None

        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) != 2:
            in_table = False
        elif cells[0].lower() in _INPUT and cells[1].lower() in _OUTPUT:
            in_table = True
        elif in_table and not all(re.fullmatch(r":?-+:?", cell) for cell in cells):
            pairs.append((cells[0], cells[1]))
    return pairs


def _documented(description: str, body: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    mappings = []
    if _MAPPING.search(description + "\n" + body):
        mappings = [(row[1], row[2]) for line in lines if (row := _ARROW.fullmatch(line))]
    return _examples(lines), mappings


def _input_key(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", _unwrap(text))
    return " ".join(normalized.split()).casefold()


def replayed_targets(skill: Skill, suite: Suite) -> list[str]:
    """Return target IDs using documented inputs, even in a manually edited suite."""

    def key(value: str) -> str:
        # Ignore a sentence boundary, preserving e.g. 10.5 as distinct from 10.
        text = unicodedata.normalize("NFKC", value).strip().rstrip(".。!? ")
        return _input_key(text).rstrip(".。!? ") or _input_key(value)

    _, body = _manifest(skill)
    examples, mappings = _documented(skill.description, body)
    inputs = {key(value) for value, _ in examples + mappings}
    if _CSV_TO_JSON.search(skill.description):
        # Inline CSV examples often spell line breaks as literal escape sequences.
        inputs |= {key.replace(r"\r\n", " ").replace(r"\n", " ") for key in inputs}
    blocks = _BLOCK.split(body)
    inputs.update(
        key(blocks[i + 1]) for i in range(1, len(blocks), 2) if blocks[i].casefold() in _INPUT
    )
    inputs.discard("")
    # Free-form worked examples often have no Input label. Only look for long,
    # structured generated exercises here, never arbitrary short substrings.
    manifest = (
        _input_key(skill.description + "\n" + body) if suite.generation or suite.benchmark else ""
    )
    if not inputs and not manifest:
        return []

    def matches(task: Task) -> bool:
        if manifest:
            if _input_key(task.prompt) in manifest:
                return True
            profile = (
                suite.generation.profile
                if suite.generation
                else (suite.benchmark.assignments.get(task.id) if suite.benchmark else None)
            )
            if profile == "csv":
                _, _, rows = task.prompt.partition("\n\n")
                if rows and _input_key(rows) in manifest:
                    return True
            if profile == "property":
                if _input_key(task.prompt.partition("\nA. ")[0]) in manifest:
                    return True
        # Match full values, not substrings such as '10' inside '210'. A new
        # wrapper, control, ID or answer does not make a documented input novel.
        for line in task.prompt.splitlines():
            parts = re.split(r"[:：]", line, maxsplit=1)
            payload = re.split(r"(?:\binput|输入)\s*[:：]", line, flags=re.I)[-1]
            if any(key(value) in inputs for value in (line, parts[-1], payload)):
                return True
        return any(key(content) in inputs for content in task.files.values()) or any(
            key(block) in inputs for block in task.prompt.split("\n\n")
        )

    rubrics = (
        suite.benchmark.rubrics
        if suite.benchmark
        else (suite.generation.rubrics if suite.generation else {})
    )
    return [
        task.id
        for task in suite.tasks
        if (
            task.kind == "target"
            or (task.kind == "qualitative" and task.id in rubrics and not rubrics[task.id].control)
        )
        and matches(task)
    ]


def _reference(output: str) -> Expectations:
    if output.startswith(("{", "[")):
        return Expectations(json_equals=parse_json(output))
    if not _TOKEN.fullmatch(output):
        raise ValueError("Free-form output")
    return Expectations(answer=output)


def _replay(pairs: list[tuple[str, str]], source: str, purpose: str, zh: bool) -> Generated:
    # A repeated example never becomes independent evidence. Conflicting labels
    # undermine the reference for the whole set, even beyond the target limit.
    seen: dict[str, str] = {}
    tasks = []
    request = "请只返回结果。\n输入：" if zh else "Return only the result.\nInput: "
    for raw_input, raw_output in pairs:
        value, output = _unwrap(raw_input), _unwrap(raw_output)
        key = _input_key(raw_input)
        if not key or len(value) > 240 or len(output) > 1024 or value == output:
            raise ValueError("Missing or unsuitable example")
        if key in seen:
            if seen[key] != output:
                raise ValueError("Conflicting labels")
            continue
        seen[key] = output
        if len(seen) > _MAX_TARGETS:
            continue
        if re.search(rf"(?<!\w){re.escape(output)}(?!\w)", purpose):
            raise ValueError("The task description discloses an answer")
        prompt = f"{purpose}\n{request}{value}"
        tasks.append(Task(id=f"target-{len(tasks) + 1}", prompt=prompt, expect=_reference(output)))
    note = _unwrap(pairs[0][0])
    if context := re.search(r"\b[A-Z][\w.-]+ (?:support )?tickets?\b", purpose):
        note = f"{context[0]} — {note}"
    tasks.append(_control(note, zh))
    reason = "Replays documented pairs. Review for relevance and add unseen cases."
    if len(seen) < 6:
        reason += " Fewer than six distinct targets."
    elif len(seen) > _MAX_TARGETS:
        reason += f" Limited to {_MAX_TARGETS} targets."
    return Generated(Suite(version=1, tasks=tasks), source, reason)


_PROBES = (
    (
        "test_design",
        test_design_cases,
        "Select inputs that expose known bugs. This tests case selection only.",
    ),
    (
        "refactor",
        refactor_cases,
        "Six constrained Python edits. Checks the requested syntax tree, not general code quality.",
    ),
    (
        "review",
        review_cases,
        "Choose a single-line Python fix. This covers diagnosis on short examples only.",
    ),
)


def _manifest(skill: Skill) -> tuple[str, str]:
    manifest = skill.path / "SKILL.md"
    try:
        info = manifest.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_MANIFEST_BYTES:
            raise ValueError("Expected a regular SKILL.md up to 256 KiB.")
        text = manifest.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise ValueError("Could not read SKILL.md as UTF-8.") from exc

    front = re.match(r"\A---[ \t]*\n(.*?)^---[ \t]*$", text, re.M | re.S)
    if not front:
        raise ValueError("Missing manifest metadata. Rescan this skill.")
    return re.sub(r"(?m)^name:.*$", "", front[1]), text[front.end() :]


def generate(
    skill: Skill,
    *,
    independent: bool = False,
    profile: str | None = None,
    allow_external: bool = False,
) -> Generated:
    """Read only SKILL.md. All diagnostic messages are safe to include in shared reports."""
    try:
        metadata, body = _manifest(skill)
    except ValueError as exc:
        return Generated(None, "unsupported", str(exc))
    deps = detect_dependencies(skill)
    if deps and not allow_external:
        return Generated(
            None,
            "unsupported",
            f"Possible external or tool dependency ({', '.join(deps)}). "
            "Verify it in a dedicated environment or opt in with --allow-external.",
        )
    zh = bool(re.search(r"[\u4e00-\u9fff]", skill.description))
    examples, mappings = _documented(skill.description, body)
    source, pairs = ("examples", examples) if examples else ("mapping", mappings)
    if profile in (None, "csv") and _CSV_TO_JSON.search(skill.description):
        if _csv_conflict(skill.description, body, pairs):
            return Generated(
                None,
                "needs_suite",
                "The built-in CSV suite expects header keys and string values in an array of "
                "objects. Supply a suite for this skill's conversion rules.",
            )
        if independent or not pairs:
            return Generated(
                _csv_suite(zh),
                "conversion",
                "Synthetic CSV to JSON checks use string fields and a header row. "
                "Review these assumptions.",
            )
    if (independent or not pairs) and not _OPEN_ENDED.search(skill.description):
        title = re.search(r"^# +(.{1,120})$", body, re.M)
        purpose = skill.description + ("\n" + title[1] if title else "")
        for label, probe, reason in _PROBES:
            if profile and label != profile:
                continue
            if suite := probe(purpose):
                return Generated(suite, label, reason + " Review the fit before running.")
    if independent or not pairs or _OPEN_ENDED.search(skill.description):
        return Generated(
            None,
            "needs_suite",
            "No objective local reference. Provide paired input/output examples or a reviewed suite.",
        )
    try:
        purpose = re.split(r"(?<=[.!?。！？])\s*|\n", skill.description, maxsplit=1)[0]
        if len(purpose) <= 200:
            return _replay(pairs, source, purpose, zh)
    except ValueError:
        pass
    return Generated(
        None,
        "needs_suite",
        "Ambiguous examples or unsupported outputs. Provide a reviewed suite.",
    )
