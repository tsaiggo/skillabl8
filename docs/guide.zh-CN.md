# SkillAbl8 命令行指南

[返回首页](../README.zh-CN.md) · [English](guide.md) · **简体中文**

每次配对测试都让同一个模型独立完成两次相同的任务。**基线组（Baseline）** 不提供任何 Skill，**启用组（Enabled）** 只提供选中的 Skill。SkillAbl8 不会修改已安装的 Skill。

| 命令 | 需要 Codex CLI | 调用模型 | 保存实验 |
| --- | --- | --- | --- |
| [`demo`](#离线演示) | 否 | 否 | 是，使用模拟数据 |
| [`scan`](#查找技能) | 否 | 否 | 否 |
| [`benchmarks`](#公共基准题库)（开发版） | 否 | 否 | 否 |
| [`generate`](#生成独立题集)（开发版） | 否 | 否 | 可单独保存私有题集 |
| `generate --generator MODEL --run -o FILE`（开发版） | 否 | 是，可能收费 | 只保存私有题集 |
| `generate --universal`（开发版） | 否 | 仅 `--run` 收费 | 可选保存 Stage 1 摘要或冻结盲评题集 |
| [`compare`](#对比-skill-版本迭代)（开发版） | 仅实测 `--dry-run`/`--run` 需要 | 仅 `--run` 收费 | 保存关联的 `v1`/`v2` 实验，可选导出 HTML 对比 |
| [`import`](#导入外部评测集)（开发版） | 否 | 否 | 可选保存冻结私有题集 |
| [`sandbox`](#layer-2-隔离执行沙箱)（开发版） | 否 | 否 | 否 |
| [`ui`](#本地-web-测评工作台)（开发版） | 否 | 否 | 可选保存盲评结果或导出静态 HTML 榜单 |
| [`try`](#安装前试用) | 否 | 否 | 可单独保存私有题集。GitHub 来源需要联网下载 |
| `try --dry-run` | 是 | 否 | 否 |
| `try --run` | 是 | 是，可能收费 | 候选 Skill 一份 |
| [`audit`](#本地体检) | 否 | 否 | 可单独保存私有计划 |
| `audit --dry-run` | 是 | 否 | 否 |
| `audit --run` | 是 | 是，可能收费 | 每个参测 Skill 一份 |
| [`eval --dry-run`](#预检) | 是 | 否 | 否 |
| [`eval`](#真实评测) | 是 | 是，可能收费 | 是 |
| [`history` 和 `report`](#查看报告) | 否 | 否 | 否 |
| [`report --review-out` / `--review-in`](#人工盲评)（开发版） | 否 | 否 | 仅私密盲评表 |
| [`judge RUN_ID -m MODEL`](#可选的模型裁判)（开发版） | 否 | 否 | 仅预览 |
| `judge RUN_ID -m MODEL --run -o FILE`（开发版） | 否 | 是，可能收费 | 仅私密裁判文件 |
| `report RUN_ID --judge-in FILE`（开发版） | 否 | 否 | 否，可选导出 HTML |

## 安装

SkillAbl8 需要 Python 3.12+。通过 uv 可以按需运行已发布的版本。

```sh
uvx skillabl8 --version
uvx skillabl8 eval --help
```

想试试 GitHub 上的最新代码，运行 `uvx --from git+https://github.com/tsaiggo/skillabl8.git skillabl8 demo --compare`。

要长期使用，运行 `uv tool install skillabl8`。确保 uv 的工具目录在 `PATH` 中后，就可以将下文的 `uvx skillabl8` 换成 `skillabl8`。

## 离线演示

```sh
uvx skillabl8 demo
uvx skillabl8 demo --compare
uv run skillabl8 demo --workbench --html workbench.html
```

`demo` 用固定的模拟回答跑三道题。加上 `--compare`，三个虚构模型会分别在 [12 道题](../src/skillabl8/example/comparison.yaml)上各做三次配对测试，共模拟执行 216 次。加上 `--workbench`，会在本地写入覆盖全部六大主赛道（`knowledge`、`workflow`、`visual`、`prose`、`tooling`、`meta`）、两大虚构厂商（`Atlas` 与 `Orion` 共 4 个模型）与一组 `v1 → v2` 对比的 7 条模拟实验，可直接配合 `skillabl8 ui` 或 `--html` 离线浏览完整双向 Ablation Gate 与实证榜单。安装依赖后即可离线运行。耗时反映本机运行模拟程序的时间，多模型示例中的 Token 用量也是模拟数据。

## 查找技能

在自己的项目里运行 `uvx skillabl8 scan` 即可查看 Skill 名称、路径和包指纹。默认搜索以下两类位置。

- 项目目录。从当前目录到 Git 根目录，逐级查找 `.agents/skills` 和 `.codex/skills`。在仓库外运行时，项目范围仅包括当前目录。
- 用户目录。查找 `~/.agents/skills` 以及 `$CODEX_HOME/skills`（默认是 `~/.codex/skills`）。

下文以仓库自带的[工单分流 Skill](../src/skillabl8/example/ticket-code/SKILL.md) 为例。请在仓库根目录运行命令。已有本地仓库时可跳过前两行。

```sh
git clone https://github.com/tsaiggo/skillabl8.git
cd skillabl8
uvx skillabl8 scan src/skillabl8/example
```

指定目录只对本次 `scan` 生效。`eval` 可以接收唯一名称、目录或 `SKILL.md` 路径。遇到同名 Skill 或默认目录以外的 Skill，请直接传路径。扫描时，同一个包的别名会去重。元数据无效或内部含软链接、特殊文件的包会被跳过，并显示警告。

## 安装前试用

`try` 接受本地目录、`SKILL.md` 路径，也可以用 `github:owner/repo[/path/to/skill][@ref]` 指定公开仓库里的某个 Skill。SkillAbl8 不会安装或卸载 Skill。

```sh
uvx skillabl8 try src/skillabl8/example/ticket-code
candidate=github:tsaiggo/skillabl8/src/skillabl8/example/ticket-code
uvx skillabl8 try "$candidate" --save-suite routing.json
```

GitHub 模式在生成计划时就会匿名下载仓库 ZIP，将指定的包解到临时目录，退出时清理。默认使用 `HEAD`，可以在末尾追加 `@提交哈希` 固定版本。下载上限为 16 MiB、10,000 个归档条目。选中的 GitHub 包最多 512 个文件、8 MiB，其中 `SKILL.md` 不超过 256 KiB，包内不能有链接或特殊文件。私有仓库可使用本地副本。

先检查 Skill 和私有 JSON 题集。示例只有 3 道目标题和 1 道干扰题，建议补充真实工作中遇到的独立案例。遇到 `needs_suite` 可以提供[自定义题集](#编写题集)，至少各含一道目标题和干扰题。自定义题集不能绕过运行环境限制。将 `SKILL_HASH` 设为审阅时打印的完整 SHA-256，`MODEL` 设为账号可用的模型 ID。

```sh
uvx skillabl8 try "$candidate" --suite routing.json --sha256 "$SKILL_HASH" -m "$MODEL" --dry-run
```

每次调用都会重新下载候选包。加上可选的 `--sha256` 后，若包内容变化，会在启动 Codex 前中止。预检查验 Codex 能发现哪些 Skill。要执行**可能收费**的实测，请先确认 Skill 可信并了解[隔离边界](#隔离与隐私)，再设置 `CODEX_API_KEY`，将 `--dry-run` 换成 `--run`。下文的[执行上限](#本地体检)也适用于 `try`。

## 公共基准题库

**开发版功能，尚未发布。** 以下流程都在源码仓库根目录用 `uv run skillabl8` 操作。装好依赖后可离线查看题库。把示例路径换成本地 Skill 目录，用 `--show 题库名` 先看固定题目和评分标准。

```sh
uv run skillabl8 benchmarks
uv run skillabl8 benchmarks --show frontend --json
uv run skillabl8 scan ./unslop --json
uv run skillabl8 try ./unslop --benchmark auto --save-suite proposed.json
```

`scan --json` 会为每个 Skill 输出一级评测主赛道 `track`（`knowledge`、`workflow`、`visual`、`prose`、`tooling`、`meta`）、匹配的 `tracks`、细分能力标签 `capabilities` 与 `suggested_benchmarks`。可在 `scan` 或 `audit` 上加 `--track 赛道名` 按类别筛选（例如模型升级后执行 `skillabl8 audit --track knowledge` 优先排查最容易被内化的框架规范类 Skill）。需显式传 `--benchmark auto` 才会自动选库，不能同时指定题库名。找不到合适题库时，请查看原因，工具不会悄悄换成 Skill 自带的示例。

| 题库 | 测什么 | 如何评分 |
| --- | --- | --- |
| `csv` | CSV 转 JSON，字段值保留字符串 | 本地核对 JSON |
| `review`、`refactor` | 诊断 Python 缺陷或按要求修改代码 | 本地自动检查 |
| `test_design`、`property` | 挑选能暴露缺陷的测试输入，或能检出回归的性质 | 本地自动检查 |
| `writing` | 6 道改写题，另有 2 道干扰题检查过度改写 | 盲评 |
| `humanizing` | 在 `writing` 基础上加 2 道题，考察能否保留语气和事实 | 盲评 |
| `frontend` | 3 道网页设计题和 1 道干扰题 | 视觉盲评（390 px 与 1440 px 截图） |

要让两个相近的 Skill 做同一套题，可以明确指定题库。每个 Skill 单独与无 Skill 的基线比较。按第一份计划实测时，每个模型测一轮需要 32 次 Codex 执行（2 个 Skill × 8 道题 × 2 组）。重复指定 `--benchmark` 可以组合题库。例如测 Unslop 这类 Skill 时，第二条命令会在通用写作题之外加一篇日记和一封邻里邀请。

```sh
uv run skillabl8 audit ./unslop ./editor --benchmark writing --save-plan editors.json
uv run skillabl8 try ./unslop --benchmark writing --benchmark humanizing --save-suite prose.json
```

- **冻结题集。** 文件保存在 Skill 目录外。题集里的 `benchmark.assignments` 记录每道公共题来自哪个题库，`benchmark.rubrics` 记录盲评标准和干扰题标记。核对各题集的 `benchmark.checksum`，确认公共题目和评分标准一致。用 `--author-evals` 追加的[作者题](#作者题集)不计入这个校验和。
- **复用文件。** 审阅后去掉选题参数，改用 `audit --plan editors.json` 或 `try ./unslop --suite prose.json`。`--benchmark` 不能与 `--plan` 或 `--suite` 同用。[自动生成的题集](#生成独立题集)仍与原 Skill 绑定。
- **查看证据。** [实际运行](#本地体检)后，用 `report RUN_ID --json` 查看 `benchmark_results[模型名][题库名].targets` 和 `.controls`。开放题等待[人工盲评](#人工盲评)或[模型裁判](#可选的模型裁判)，待评不算失败。当公共写作或视觉题库的全部配对由人工盲评（`--review-in`）或无重合的跨模型家族 LLM 裁判（`--judge-in`）评完后，SkillAbl8 会附带 `confidence`（≥6 道目标题为 `medium`，3–5 道为 `low`）和 `evidence_basis` 输出明确建议。纯作者题集和同模型裁判重合仍固定为 `review`。
- **视觉渲染与评分（`frontend`）。** 无外部运行依赖（或显式加 `--allow-external`）的前端设计 Skill 可直接使用 `--benchmark frontend`（或 `--benchmark auto`）。Agent 答题阶段不会执行候选 HTML。在导出盲评表（`--review-out`）或运行视觉裁判（`judge --run`）时，SkillAbl8 会在隔离、禁用脚本且阻断外网的无头 Chromium 浏览器（自动发现本机 Chrome/Chromium/Edge，或通过 `SKILLABL8_BROWSER` 指定；POSIX 使用零端口 `--remote-debugging-pipe`，Windows 使用本地回环 `127.0.0.1` CDP WebSocket）中按 `390×844` 与 `1440×900` 渲染每个单文件 HTML，采集 PNG 截图与布局诊断（水平溢出、元素裁剪、重叠、被拦截的外部请求数）。选库不能绕过 `allow_implicit_invocation: false`。

公共题库对各个 Skill 使用同一组英文题。自动选择写作题需要识别到编辑能力。只声明能创作文章的 Skill，可以审阅题目后显式指定 `--benchmark writing`。

导出的文件请保存在 Skill 目录之外。规划时会检查包内文件是否包含公共题目 ID，改名副本也在检查范围内。这个检查无法排除改写过的样例或模型以前接触过题目的可能。重要决策建议再用独立核验的新题复测。JSON 分项结果中的 `target_reads` 和 `control_reads` 统计已完成配对中启用组的进程读取证据，包括待评题。它们无法证明模型采用了指令。

## 生成独立题集

**开发版功能，尚未发布。** 当前 PyPI 版本不支持这种冻结题集。请在源码仓库根目录用 `uv run skillabl8` 生成题集，后续读取这份题集、计划和实验记录时也用同一版本。

可以传入 Skill 目录、它的 `SKILL.md`，或[公开 GitHub 来源](#安装前试用)。把 `./csv-helper` 换成你自己的 CSV 转 JSON Skill。使用本地目录且装好依赖后，下面几步都能离线运行。

```sh
skill=./csv-helper
uv run skillabl8 generate "$skill" --seed 42 --cases 24 --json
uv run skillabl8 generate "$skill" --seed 42 --cases 24 -o cases.json
uv run skillabl8 try "$skill" --suite cases.json
uv run skillabl8 audit "$skill" --suite cases.json --save-plan audit.json
```

省略 `-o` 时只预览，`--json` 输出摘要。用 `-o FILE` 或 `--output DIR` 冻结版本 1 题集，连同答案和 `generation` 来源信息一起保存。指定目录时文件名为 `suite.json`。题集须放在 Skill 包外，文件权限为 `0600`，已有文件不会被覆盖。实测前先审题。改题或更换 Skill 版本时请重新生成，校验和可发现意外修改。

同一个 Skill 支持多项自动检查时，可以用 `generate --profile` 选择其中一项。例如，属性测试 Skill 可能同时支持 `property` 和 `test_design`。运行 `uv run skillabl8 generate ./bug-to-property-test --profile test_design --seed 42` 可单独预览回归测试输入选择题。还支持 `csv`、`review` 和 `refactor`。指定能力后生成的题集仍与该 Skill 的指纹绑定。

### 如何核对答案

| Skill 类型 | 实际检查内容 |
| --- | --- |
| CSV 转 JSON | 先构造字符串记录，编码为 CSV 再回读核对。正确的 JSON 必须保留表头键名和原始字段值。评分器还要能拒绝一份已知的错误转换结果。 |
| 属性测试，例如 `bug-to-property-test` | 在给定的有限输入范围内，选出一条能接受所有修复结果、抓住每个错误结果的性质。这里只测辨认性质的能力。 |
| 代码审查、重构、一般测试设计 | 从已有的本地题库离线选题并冻结，不支持模型辅助出题。 |

前两类默认各有 8 个场景族、2 道干扰题。`--cases` 是含 2 道干扰题在内的总题数，范围为 3–50。每次默认随机选种子，同一版本可用 `--seed` 指定上次显示的种子，复现本地生成的题目。模型辅助出题时请复用保存的文件。如果 CLI 无法独立核对答案，请提供[自行核验的题集](#编写题集)。

上例的 24 道题中有 22 道目标题、2 道干扰题。多道「引号内含逗号」的 CSV 题能暴露不同错误，但在符号检验中**同一场景族只投一票**。有同族变体时，可用 `generation.families` 查看分组，用 `assessments[模型名].decision_targets` 查看分组后的决策依据。Skill 读取次数仍按实际完成的配对统计。场景标签本身无法证明题目互相独立。

### 可选的模型辅助出题

将 `GENERATOR` 设为账号可用的模型 ID。只指定 `--generator` 而不加 `--run` 时，仅预览计划。下面的命令**可能产生费用**，会用 `CODEX_API_KEY` 直接调用 OpenAI Responses API。

```sh
uv run skillabl8 generate "$skill" --generator "$GENERATOR" --run -o suggested.json
```

出题模型收到的是内置的能力描述、场景族和参数限制。生成期间，Skill 正文、原始示例和答案都留在本机。模型只提议场景参数，由本地程序校验参数并计算答案。程序不接受模型提供的答案，也不执行模型生成的代码。

**同一个模型出题又答题时**，题目可能偏向它熟悉的输入，遗漏它容易出错的场景。报告记录请求时指定的生成模型 ID（`generator_model`）和接口实际返回的 ID（`resolved_model`）。只要被测模型匹配其中之一，报告就会保留分数，但该模型和涉及它的升级对比都只能建议 `review`。另一个模型保留自己的单独判断。ID 匹配无法识别所有别名，换一个模型也不能保证无偏。建议再用本地新题，或用独立标注、从未参与调优的留出题复测。

### 两阶段盲出题引擎（任意 Skill）

对于不在固定本地题库（`csv`、`property`、`review`、`refactor`、`test_design`）范围内的任意 Skill，可使用 `--universal` 合成冻结的独立盲评题集（`oracle: blind_rubric`），自动包含目标题与干扰题：

```sh
# Stage 1（免费离线）：剥离 SKILL.md 正文规则和示例，生成可审阅的 CapabilityBrief
uv run skillabl8 generate ./my-skill --universal --save-brief brief.json

# Stage 2（可能收费）：仅基于该能力摘要盲合成独立题目与结果导向评分标准
uv run skillabl8 generate ./my-skill --universal --brief brief.json \
  --generator anthropic:claude-sonnet-4-5 --retries 2 --run -o universal.json

# 直接用于 try / audit / eval / compare，随后走 --review-out/--review-in 或跨家族 LLM Judge
uv run skillabl8 try ./my-skill --suite universal.json -m gpt-5.4 --dry-run
```

- **Stage 1 盲化隔离。** 默认（`local_stripped`）仅从清洗后的描述、能力标签与非指令标题提炼问题域，绝不把 `SKILL.md` 规则清单、代码块或示例传给 Stage 2（`blinded_from: ["skill_body", "examples", "bundled_evals"]`）。如需模型辅助抽象，可显式传 `--extract-model MODEL`（结果仍会经过本地清洗）。
- **Stage 2 多厂商与反泄露校验。** 支持 `--provider openai|anthropic|gemini|openai-compat`、`--base-url`、`--retries` 与 `--modality auto|text|visual`（视觉模式自动为目标题配置 390×844 与 1440×900 视口）。若生成题面泄露 `SKILL.md`/Skill 名称或复述了包内示例，本地校验会直接拦截拒绝。
- **同源重合保护。** 被测模型或 LLM 裁判与盲合成出题模型重合时，系统强制限定为 `review`。

### 复用冻结题集

`audit DIR --suite FILE` 一次指定一个本地 Skill。上面保存的计划已经包含题集。填入模型 ID 后，先用 Codex CLI 预检两个工作区。

```sh
uv run skillabl8 eval "$skill" --suite cases.json -m "$NEW_MODEL" --dry-run
uv run skillabl8 audit --plan audit.json --from "$OLD_MODEL" --to "$NEW_MODEL" --dry-run
```

正式评测前，请先阅读[隐私限制](#隔离与隐私)，设置 `CODEX_API_KEY`，再将最后一条命令的 `--dry-run` 换成 `--run`。用 `uv run skillabl8 report RUN_ID --details` 查看报告。复用已保存的题集不会再次请求出题模型。

## 作者题集

**开发版功能，尚未发布。** 请从源码仓库根目录运行以下示例。`scan`、`try` 和 `audit` 默认在 `author_evals` 中汇总发现的作者题，不增加执行次数或模型费用。在 `try` 或 `audit` 上加 `--author-evals` 才会选用这些题。[`generate`](#生成独立题集) 仍只生成独立题。

### 离线试两道题

下面的临时 Skill 有两道题。第一道要求输出精确的 JSON，第二道可由人工或[模型裁判](#可选的模型裁判)判断解释是否正确。保存的题集和计划各自只包含这两道题。

```sh
work=$(mktemp -d "${TMPDIR:-/tmp}/skillabl8.XXXXXXXX")
skill="$work/csv-helper"
mkdir -p "$skill/evals"
cat > "$skill/SKILL.md" <<'SKILL'
---
name: csv-helper
description: Convert CSV to JSON.
---
Return an array of objects. Keep every value as a string.
SKILL
cat > "$skill/evals/evals.json" <<'JSON'
{
  "skill_name": "csv-helper",
  "evals": [
    {"id": 1, "prompt": "Convert CSV to JSON. Return JSON only.\nid\n007",
     "expect": {"json_equals": [{"id": "007"}]}},
    {"id": 2, "prompt": "Why keep CSV code 007 as text?",
     "expected_output": "Preserve the leading zeros.",
     "expectations": ["Mention what would be lost by converting to a number."]}
  ]
}
JSON
uv run skillabl8 scan "$skill" --json
uv run skillabl8 try "$skill" --author-evals --save-suite "$work/author.json"
uv run skillabl8 audit "$skill" --author-evals --save-plan "$work/reviewed.json"
```

在同一个终端继续操作，复用已保存的题集或计划时**去掉 `--author-evals`**。前两条命令预览作者题，后两条生成一份含 10 道独立题、2 道作者题的混合计划。四条命令都在本地运行，不调用模型。

```sh
uv run skillabl8 try "$skill" --suite "$work/author.json"
uv run skillabl8 audit --plan "$work/reviewed.json" --from old-model --to new-model
uv run skillabl8 generate "$skill" --seed 42 -o "$work/independent.json"
uv run skillabl8 audit "$skill" --suite "$work/independent.json" --author-evals --save-plan "$work/mixed.json"
```

每题测一轮，混合计划就为每个模型安排 24 次 Codex 执行。**作者题只描述表现**，单测作者题即使全部答对，也只建议 `review`。混合评测的主报告和去留判断只使用独立题集。查看 `author_results[模型名]` 可了解已评分、待评和未完成的配对，以及已知的出题模型是否与被测模型相同。两份题集出现相同输入时会拒绝合并。

要看作者题与[固定公共题](#公共基准题库)如何一起使用，可以沿用这个临时 Skill，分别保存两份题集。两者的 `benchmark.checksum` 相同，第二份另外包含两道作者题。

```sh
uv run skillabl8 try "$skill" --benchmark csv --save-suite "$work/public.json"
uv run skillabl8 try "$skill" --benchmark csv --author-evals --save-suite "$work/combined.json"
```

### 从哪里找题

私有题集会保留作者声明的 `split`、`generator_model` 或 `provenance.model`，以及 `provenance.blinded_from` 等简短来源说明。报告会统计作者标记为调优和留出的题数。若某些题没有声明出题模型且其余题均未匹配，`generator_overlap` 为 `null`。这些标记来自作者，未做独立核验。

- 包内查找 `evals/evals.json` 和 `evals.json`。若 Skill 在 `repo/skills/<slug>`，还会查找 `repo/evals/<name>/evals.json` 和 `repo/evals/<name>/<suite>/evals.json`。其中 `<name>` 与文件中的 `skill_name` 都须匹配 `SKILL.md` 声明的 `name`。GitHub 候选只查同一份下载归档，缺少题集时不会自动联网追溯。
- 在题目的 `files` 数组里声明输入，例如 `["fixtures/orders.csv"]`。仅支持题集文件旁 `files/` 或 `fixtures/` 下允许的 UTF-8 数据文件。链接、可执行文件和保留名称会被拒绝。用 `skipped` 查看不可用或重复的题目数量。
- 实验中只有显式的 `expect.answer`、`expect.json_equals`、`expect.python_ast` 会在本地自动判分。缺少精确检查时，`expected_output`、`expectations` 和 `assertions` 只作为私密盲评依据。SkillAbl8 不执行作者提供的评分脚本。作者题只考察回答，无法验证外部工具、服务或其他运行依赖。

### 人工盲评

开放式作者题、[公共写作题](#公共基准题库)和[前端视觉题](#公共基准题库)共用以下流程。使用上面的双 Skill 计划时，将 `"$work/reviewed.json"` 换成 `editors.json`，为每个 Skill 分别设置 `work=$(mktemp -d)`，用对应的实验 ID 导出盲评表。

**真实评测会向模型服务发送内容，可能产生费用。** 先检查 Skill、输入和计划，只运行可信内容。装好 Codex CLI，将 `CODEX_API_KEY` 和 `MODEL` 分别设为密钥和可用模型 ID。要比较升级，把 `-m "$MODEL"` 换成 `--from "$OLD_MODEL" --to "$NEW_MODEL"`。也可以用 `uv run skillabl8 audit "$skill" --author-evals -m "$MODEL" --run` 直接评测。

```sh
uv run skillabl8 audit --plan "$work/reviewed.json" -m "$MODEL" --run
```

把 `RUN_ID` 设为已完成的实验 ID。在 Skill 包外新建私密盲评表，其中含提示词、输入、判分标准和回答原文。表里隐藏了模型和组别标签，但文本本身可能透露身份。若实验包含 `frontend` 视觉题，还会自动调用本机隔离无头浏览器渲染截图，并在同目录生成私密离线视觉盲评页（`blind.visual.html`，权限 `0600`），可并排查看 390 px / 1440 px 截图和布局诊断，并一键导出填好的 JSON 盲评表。

```sh
uv run skillabl8 report "$RUN_ID" --review-out "$work/blind.json"
```

每对回答只填写 `A.passed` 和 `B.passed`，值为 JSON 布尔值 `true` 或 `false`。两份回答可以同时通过或同时失败。保留原有顺序和其他字段。

```sh
uv run skillabl8 report "$RUN_ID" --review-in "$work/blind.json" --json
```

报告会核对原始证据，评分**仅对本次命令有效**，不会改写已保存的实验。请私密保管填好的表格，再次查看评分时重新传入。未评配对会标为待评，不计入失败。

## 可选的模型裁判

**开发版功能，尚未发布。** 请从源码仓库根目录运行。实验完成并通过证据校验后，可用模型裁判（LLM Judge）评阅[公共写作题、前端视觉题](#公共基准题库)和开放式[作者题](#作者题集)。裁判直接使用保存的回答，无需重跑 Agent。自动检查和去留建议不受影响。

`RUN_ID` 必须指定为要评阅的实验 ID。把 `JUDGE_MODEL` 设为支持 [OpenAI 结构化输出](https://developers.openai.com/api/docs/guides/structured-outputs)的模型 ID（评阅 `frontend` 视觉题时需支持视觉图片输入）。本地预览调用预算无需 API 密钥或浏览器，加 `--json` 方便脚本读取。

```sh
uv run skillabl8 judge "$RUN_ID" -m "$JUDGE_MODEL" --json
```

每个被测模型、每道开放题、每次重复都对应一对回答，每对需要两次调用。上例只测一个模型且每题测一轮时，解释前导零的题需要两次调用，JSON 检查无需裁判。

- 默认本次命令最多调用 100 次（`--max-calls 100`），每次超时 90 秒（`--timeout 90`）。次数上限无法限定 Token 费用。
- 每次发送的文本案例数据按 UTF-8 序列化后最多 1 MiB，最多含 32 条评分标准。非空的 `expected_output` 算一条。视觉案例在本地禁用脚本并阻断外网渲染，每张 PNG 不超过 2 MiB、单次请求不超过 10 MiB，且不向视觉裁判发送原始 HTML 源码。

可先用 `uv run skillabl8 report "$RUN_ID" --review-out blind.json` 在本地查看将要发送的题目和回答。请妥善保管这份文件。

**下一条命令可能产生费用。** 默认使用 `CODEX_API_KEY`（或 `OPENAI_API_KEY`）直接请求 OpenAI Responses API；也可以通过 `--provider openai|anthropic|gemini|openai-compat`（或模型前缀 `anthropic:...`、`gemini:...`、`compat:...`，兼容网关可配 `--base-url`）切换到 Anthropic（`ANTHROPIC_API_KEY`）、Gemini（`GEMINI_API_KEY`/`GOOGLE_API_KEY`）或兼容网关。加 `--retries N` 可在遇到 429/5xx 或超时等瞬态错误时有上限退避重试。发送的案例数据仅含题面、声明的输入、评分标准和两份回答。文本本身可能透露身份或秘密。发送前请检查内容并确认信任服务方。选择一个新文件私密保存裁判结果。

```sh
uv run skillabl8 judge "$RUN_ID" -m "$JUDGE_MODEL" --run -o judge.json
```

两次独立请求隐藏模型和组别标签，按相反顺序展示同一对候选结果。裁判对每份结果的每条标准给出 `pass`、`fail` 或 `uncertain`，附简短理由。文本题判为通过时必须引用原文作为证据；视觉题基于渲染截图与布局诊断给出视觉依据，且未成功渲染的回答不能判为通过。只有两轮都满足全部标准，回答才算通过。只要有一项不确定或两轮结果不一致，**整对回答都留待复核**。待评不算失败。离线回放（`--judge-in`）会校验已保存的引文或渲染诊断，无需再次启动浏览器。

用下面的命令离线回放。只看终端输出时，去掉 `--html graded.html`。

```sh
uv run skillabl8 report "$RUN_ID" --judge-in judge.json --html graded.html
```

请核对请求和实际返回的裁判模型 ID，留意裁判与被测模型或已知出题模型重合的提示。交换顺序无法排除共同偏差。SkillAbl8 会核对引文是否出自回答，引文能否支持判分仍需自行检查。

`--judge-in` 只影响本次报告，不改写原实验。需要[人工盲评](#人工盲评)时另行运行，`--judge-in` 不能与 `--review-in` 或 `--review-out` 同用。

私下复核某一对判分时，在裁判文件的 `outcomes` 中找到 `pair_id`，再到 `blind.json` 查找对应的题目和回答。`rounds` 中的 `AB` 与盲评表顺序相同，`BA` 则交换两份回答。标准编号从 1 开始，非空的 `expected_output` 排在最前，其后依次是 `criteria`。校验和可以发现意外改动，无法证明外部文件的来源可信。

### 续跑中断的裁判任务

遇到首次拒答、无效结果、通信错误或实际返回的模型 ID 发生变化时，程序立即停止，不自动重试。未完成的配对保留待评状态，输出文件保留已验证的结果。假设这份文件叫 `partial.json`，用同一个实验 ID 和裁判模型先预览剩余调用，再续跑。**第二条命令可能产生费用。**

```sh
uv run skillabl8 judge "$RUN_ID" -m "$JUDGE_MODEL" --resume partial.json --json
uv run skillabl8 judge "$RUN_ID" -m "$JUDGE_MODEL" --resume partial.json --run -o resumed.json
```

只有部分结果文件可以续跑。旧文件保持不变。每次已验证的调用都会复用，包括同一对回答中已完成的一轮。有分歧或不确定的判分属于已完成调用，不会重判。`--max-calls` 只限制本次剩余请求。

每次发请求前都会私密保存当前进度。请等原进程退出后再续跑。若请求已发出但结果未保存就中断，服务方仍可能计费，续跑时会再次发送该请求。

## 本地体检

```sh
uvx skillabl8 audit
uvx skillabl8 audit src/skillabl8/example --save-plan plan.json
uvx skillabl8 audit --plan plan.json --details
uvx skillabl8 audit --plan plan.json --from "$OLD_MODEL" --to "$NEW_MODEL" --dry-run
```

第一条命令扫描[默认目录](#查找技能)，也可以传一个或多个目录限制范围。默认无需 Codex 或密钥，不调用模型。加 `--details` 逐项列出跳过的 Skill。加 `--dry-run` 会用 Codex 核对空清单和仅含目标 Skill 的清单，无法确认模型权限和外部工具是否可用。

| 计划状态 | 如何处理 |
| --- | --- |
| `ready` | 检查题目是否代表真实工作。独立题集至少含一道相近的干扰题。[只测作者题](#作者题集)时允许没有干扰题。 |
| `needs_suite` | 缺少可靠的标准答案。将计划中的 `suite: null` 替换为 JSON 格式的[版本 1 题集](#编写题集)，至少各有一道目标题和干扰题。 |
| `unsupported` | 结构化外部依赖标签（`mcp_tool`、`credentials`、`browser_automation`、`external_service`、`local_scripts`、`external_cli`）、`allow_implicit_invocation: false`，或清单无法读取、文件过大。可查看 `dependencies` 和具体原因。若只是可选外部工具引用，可显式传入 `--allow-external` 继续评测；`allow_implicit_invocation: false` 不可绕过。 |
| `skipped` | 计划中将自动生成的题集设成了 `null`，本次跳过。 |

**未指定题集、公共题库或作者题时，默认如何出题？** 本地生成器读取不超过 256 KiB 的 `SKILL.md`，可回放最多 12 组明确的输入输出、两列表格或路由映射。输出支持短答案、JSON 对象或数组。回放只能说明示例本身的表现，建议再补未出现过的案例。内置题集覆盖 CSV 转 JSON、挑选能暴露缺陷的测试输入、诊断 Python 小片段中的错误、按明确要求重构 Python。每组 6 道目标题、1 道干扰题。描述和标题匹配可能有误，短代码诊断无法代表完整的仓库评审。开放式写作可以选用[公共基准题库](#公共基准题库)，视觉质量和实际接入外部服务需要另行评测。

CSV 练习假定第一行是表头，结果为对象数组，所有字段保留字符串。若声明要求按行返回数组、输出数字类型或 JSON Lines 等冲突格式，需要提供自定义题集。旧版计划中不匹配的内置题也会被拦截。自然语言描述可能有歧义，请先审题。

**先审题再运行。** `--save-plan` 在 Skill 目录外新建私有 JSON 文件，包含绝对路径、指纹、提示词、示例和参考答案。请勿提交到版本库。可以删除不想测的条目，也可以修改或补充未冻结的题目。保留原路径和包指纹，Skill 有变化就重新生成计划。改题会改变题集指纹。普通 `audit --json` 保留名称、路径、标识、指纹和扫描提示，省略 Skill 正文、提示词和原始回答。

检查计划后，设置 `CODEX_API_KEY` 并将两个模型变量替换为账号可用的模型 ID。下面第一条命令**会向模型服务发送内容，可能产生费用**。

```sh
uvx skillabl8 audit --plan plan.json --from "$OLD_MODEL" --to "$NEW_MODEL" --run --json
uvx skillabl8 history
uvx skillabl8 report RUN_ID --details
```

只看一个模型时，用 `-m MODEL` 替换两个升级参数。体检加 `--run` 时需要明确指定目录或 `--plan`，并指定模型。默认上限为 `--max-trials 100`。每个 Skill 按 **题数 × 模型数 × 重复数 × 2** 计算，再累加。单次 Codex 执行可能产生多次 API 请求，上限只约束执行次数，无法限定 Token 或金额。`--runs`、`--jobs` 和 `--timeout` 分别控制重复次数、单个 Skill 内并发配对数和每次执行的秒数。整批可测 Skill 全部通过预检后，才会开始付费调用。实验异常中断会停止后续批次，剩余可测项标为 `not_run`。

### 升级模型后复查

用 `--from OLD --to NEW` 指定两个不同的模型 ID。同一个 Skill 的新旧模型测试保存在同一份记录里，复用相同的包、题目、检查条件和重复次数。重复传入 `-m` 仍可分别查看各模型的结果，不会指定升级方向。各 Skill 独立测试，不加入其他已安装的 Skill。

对每个模型，先算**目标题收益**，即合格目标题在启用组的通过率减去基线组通过率。再用新模型的收益减去旧模型的收益，得到 `upgrade.change`。例如，旧模型提升 30 个百分点，新模型提升 10 个百分点，收益变化为 −20 个百分点。新模型上仍可能值得保留。这个差值用于描述变化，无法证明模型已内化该能力，也未检验差值的统计显著性。升级建议依据新模型的证据生成。对比不完整时建议 `review`，变化值为 `null`。只要本次记录已正常写完，一个模型失败不影响其他模型已完成的单独建议。若整份记录意外中断、未完成校验，则不能据此做决策。

### 如何判断去留

实测后，先看 `try --json` 或 `audit --json` 中的 `skills[].decisions[模型名]`。

- **任务效果。** `effect` 分为改善（`beneficial`）、退步（`harmful`）、已内化冗余（`redundant`，高基线平局且读取已核实）和方向不明确（`inconclusive`）。`target_delta` 表示符合条件的新目标题在启用 Skill 后的通过率变化，统计时不按读取情况筛选。
- **读取证据。** `verified_reads`、`partial_reads`、`unknown_reads` 和 `not_observed_reads` 分别统计已核实、部分读取、无法确认和未触发读取的次数，只计入这些新题完整配对中的启用组。
- **行动建议与置信度。** `action`（候选为 `install`/`skip`/`review`；已安装为 `keep`/`retire`/`remove`/`review`）、`confidence`（`high`/`medium`/`low`）、`evidence_basis`（`objective`/`human_review`/`llm_judge`/`none`）、`internalized` 和 `reason` 综合考虑题目质量、干扰题表现和读取证据。例如，某道目标题从通过变为失败，但无法核实该次读取，即使整体 `effect` 为 `harmful`，`action` 仍是 `review`。

报告还会给出平均每次执行的总 Token 数（输入加输出）和耗时（毫秒）变化。统计覆盖完整配对，含干扰题。混合计划中的作者题计入执行预算，但不参与这些平均值的计算。缺失的指标记为未知。

| 该模型上的证据 | 待安装 | 已安装 |
| --- | --- | --- |
| 目标题收益明确、读取证据充分，没有任务退步 | `install` 建议安装 | `keep` 建议保留 |
| 目标题持续退步，目标题和干扰题都没有改善，读取证据充分 | `skip` 暂缓安装 | `remove` 考虑移除，先在该模型上复测 |
| 高基线平局（`baseline_rate >= 0.85`），至少 6 道新目标题，读取均已核实，干扰题有效且表现不变 | `skip` 已被模型内化 | `retire` 建议退役（模型原生已胜任） |
| 公共写作或视觉题库已完成人工盲评或无重合的跨家族 LLM 裁判 | `install` / `skip`（标注 `medium`/`low` 置信度） | `keep` / `retire` / `remove`（标注 `medium`/`low` 置信度） |
| [出题模型与被测模型相同](#可选的模型辅助出题)或同模型裁判重合 | `review` 复查 | `review` 复查 |
| 数据不全、验收太弱、零基线平局、未触发读取、纯作者题或改善与退步并存 | `review` 复查 | `review` 复查 |

平局可以作为暂缓安装的理由，无法证明两种条件等价。所有建议都不会改动已安装的 Skill。计划和演示不生成行动建议。`counts` 按模型与建议统计数量，另看 `skills[].status` 了解跳过或不支持的条目。

每个参测 Skill 都有独立的 `run_id`。用 `report RUN_ID --json` 重新检查证据，复算的 `decisions`、`upgrade` 和底层分析 `assessments` 位于报告顶层。批量输出仍保留 `skills[].assessments[模型名]`。`targets` 和 `controls` 分开统计。用 `benchmark_results` 了解[各公共题库](#公共基准题库)的表现，用 `author_results` 查看[作者题](#作者题集)。读取计数只包含完整配对的启用组。

#### 哪些证据可以用于决策

只有独立且可自动判分的目标题和干扰题能支持去留建议。作者题和盲评结果只描述表现，在混合计划中也不影响建议。

- **独立核对答案。** Skill 自带的示例和路由表只能验证模型能否复述，即使答案本身有错，复述也可能得满分。只有回放题时始终建议 `review`。改题号、换顺序或改干扰题，已识别的回放题仍会被排除。混合题集用 `task_evidence.replayed` 标记排除项，`assessments[模型名].decision_targets` 显示剩余目标题的统计。用于决策的收益、已核实的目标读取次数和升级差值只看新题。没有合格目标题时，收益和升级差值为 `null`。原始统计 `assessments[模型名].targets` 仍包含回放题。新题与回放题结论冲突时建议复查。
- **检查重复输入。** CLI 比较提示词和输入文件内容时，会统一空白和 Unicode 表示，实际发给模型的文本保持原样。文件名一致且输入疑似重复时，保留分数，停止方向判断和去留建议。可查看 `task_evidence.duplicates`。重复检测和回放识别都无法覆盖所有同义改写，也无法自动证明任务相互独立。
- **检查干扰题。** 至少一次基线干扰题需要通过。目标题改善但有任务退步时需要排查。目标题整体退步但只要有干扰题改善，先复查任务分组，暂缓移除。给出安装、保留或移除建议还要求配对完整、每题都有比子串匹配更严格的检查。通过情况有变化的目标题配对和退步干扰题中有变化的配对，需要核实读取记录。
- **历史兼容。** `assessments` 保留原有的 `keep`、`optimize`、`disable` 和 `insufficient_evidence`。[符号检验](#判断收益)纳入所有符合条件的目标题，不按读取情况筛选。含回放题或疑似重复题的整体分数仅作描述，不给出整体 p 值。缺少新版题目检查记录的旧实验仍可查看分数，不能给出新的去留建议。回放不依赖当前磁盘上的 Skill。

#### 核实读取能说明什么

`visible` 记录 Codex 的清单检查结果。若 `agents/openai.yaml` 中的 `policy.allow_implicit_invocation` 为 false，或无法验证该策略，会阻止自动测试该 Skill。通过清单检查也无法保证实际触发。

`skill_read: verified` 表示在 Agent 回答前已核实读取了隔离副本中的 `SKILL.md`。对 Codex（`--agent codex`），支持整文件读取、工作区相对路径、原生 `file_read`/`read_file` 事件，以及分块合并后完整覆盖 100% 行范围的读取（仅覆盖部分行范围记为 `partial`，行内截断仍拒绝）。对 Claude Code（`--agent claude`），解析 `stream-json` 中的 `Read`、`Skill` 和 `Bash` 工具调用。对直接 API 模式（`--agent api`），系统提示注入记为 `api_injected`。

即使文件很短，Codex 也可能在报告进程输出后截断工具结果。单凭该事件无法确认模型收到或采用了多少内容。另有一项 256 KiB 的限制用于生成题目和检查示例回放。对于更大的本地文件，使用自定义题集的 `eval` 仍可评分，但因无法核查题目来源，不能据此给出去留建议。

`not_observed` 表示完整且可解释的回合里未观察到读取（说明 Skill 未触发/路由失灵，而非模型已内化）。`partial` 表示仅读取了 `SKILL.md` 的部分行。缺少记录、未知工具或路径不明确时标为 `unknown`。可查看 `target_reads`、`control_reads`、`reads_by_task`、`control_regressions` 和 `unverified_changes`。

## 编写题集

[仓库自带的题集](../src/skillabl8/example/suite.yaml) 包含文本回答、文件输出和一道无关的算术题。写自己的题集时，既要测 Skill 应该帮忙的场景，也要测容易被它干扰的场景。比如，下面两题都提到物流延误，只有第一题需要分流。

```yaml
version: 1
tasks:
  - id: route-ticket
    prompt: "Northwind 客户的包裹晚到了三天。只返回内部工单队列代码。"
    expect:
      answer: "SHP-2"
  - id: order-id
    kind: control
    prompt: "从 ticket.txt 中提取订单号，只返回订单号。"
    files:
      ticket.txt: "Northwind 订单 NW-51 的包裹晚到了三天。"
    expect:
      answer: "NW-51"
```

将示例保存为 `suite.yaml`，运行时指定 `--suite suite.yaml`。题集支持 YAML 和 JSON。每题至少要有一项检查，全部满足才算通过。SkillAbl8 在本地判分。请将题集和副本保存在 Skill 包外。显式指定的题集位于包内、软链接指向包内题集或包内有字节完全相同的副本，都会阻止运行。

CLI 还会检查包内 `eval`、`evals`、`evaluation`、`evaluations`、`suite`、`suites` 目录及同名的 JSON 或 YAML 文件。比较经过规范化的目标题提示词和输入文件，忽略题号、顺序和验收条件。此类文件合计超过 128 个或 4 MiB 时，需要先移到包外。其他资源可能含有隐藏或改写的答案，请另外检查。解析错误不回显私有题目正文。

| 字段 | 规则 |
| --- | --- |
| `id` | 题集内唯一。开发版将 `abl8g-` 和 `abl8b-` 前缀分别保留给带有来源信息的自动生成题目和公共基准题。 |
| `kind` | 默认 `target` 为目标题，`control` 为相近但不该受 Skill 干扰的任务 |
| `expect.json_equals` | 原生 JSON 值，支持显式 `null`。比较整个回答，忽略对象键顺序，保留数组顺序和类型，拒绝重复键 |
| `expect.python_ast` | 完整 Python 源码。比较语法树，不执行代码。行为相同但结构不同的实现也可能判错 |
| `files` | 可选。两组工作区使用内容相同的 UTF-8 输入文件 |
| `expect.answer` | 去掉回答和期望值两端的空白后精确匹配。数字答案也要写成字符串，如 `"42"` |
| `expect.contains` | 回答须包含列表中的每个片段，区分大小写 |
| `expect.files` | 逐个核对指定的 UTF-8 输出文件，空格和换行也必须一致，如 `{queue.txt: "SHP-2"}` |

- `id` 必须唯一，长度为 1–96 个字符。以英文字母或数字开头，后续还可以使用 `.`、`_` 和 `-`。
- 相同的提示词和输入文件组合不能重复。多次采样请用 `--runs`。
- 文件使用相对路径，不能包含隐藏文件或目录、`..`、`AGENTS.md` 或 `AGENTS.override.md`。
- 缺少预期输出文件算答错。输出路径被重定向、文件无法按 UTF-8 解码或单个输出文件超过 1 MiB 算执行异常。

## 预检

先确认终端能运行 `codex --version`。以下命令使用仓库自带的三道示例题。

```sh
uvx skillabl8 eval src/skillabl8/example/ticket-code \
  --suite src/skillabl8/example/suite.yaml \
  --model gpt-5.4 --dry-run
```

`--dry-run` 会解析题集、校验 Skill 包，并向 Codex 确认两组各自能看到哪些 Skill。预检无法验证账号能否使用指定模型。

```text
Baseline   ✓ No skills
Enabled    ✓ ticket-code only

6 trials  ·  1 model × 3 tasks × 1 repeat × 2 arms
Dry run  No model was called or run saved.
```

## 真实评测

> [!WARNING]
> 真实评测会向服务端发送任务内容，可能产生 API 费用。请先了解[隔离与隐私](#隔离与隐私)，再在环境中设置 `CODEX_API_KEY`。当前适配器使用 Codex 默认服务，不复用个人登录态、服务商配置或 `OPENAI_API_KEY`。

测一个模型时，在预检命令中换成账号可访问的模型 ID，然后去掉 `--dry-run`。要比较升级前后的表现，将 `OLD_MODEL` 和 `NEW_MODEL` 两个环境变量设为不同的模型 ID。可以先在命令末尾加上 `--dry-run` 核对执行次数。

```sh
uvx skillabl8 eval src/skillabl8/example/ticket-code \
  --suite src/skillabl8/example/suite.yaml \
  --model "$OLD_MODEL" --model "$NEW_MODEL" --runs 2
```

计划执行次数为 **模型数 × 任务数 × 重复次数 × 2**。上例会安排 2 × 3 × 2 × 2 = 24 次 Codex 执行，每次执行可能发出多次 API 请求。

| 参数 | 默认值 | 用途 |
| --- | --- | --- |
| `--agent` | `codex` | 执行器：`codex`（Codex CLI）、`claude`（Claude Code CLI）或 `api`（直连 HTTP API） |
| `--provider` | 自动 | `--agent api` 或 `judge` 的模型厂商：`openai`、`anthropic`、`gemini` 或 `openai-compat` |
| `--base-url` | 无 | `openai-compat` 兼容网关的 HTTPS（或本机回环）地址 |
| `--runs` | `1` | 每个模型在每道题上做几次配对测试 |
| `--jobs` | `1` | 最多并行几对测试。每对内部随机决定先后顺序，串行执行 |
| `--timeout` | `180` | 单次执行的超时秒数 |
| `--retries` | `2`（`judge` 默认 `0`） | 遇到 429/5xx 或超时等瞬态错误时的有上限指数退避重试次数 |
| `--max-tokens` | 无 | 累计 Token 软上限，达到后停止调度新配对 |
| `--resume RUN_ID` | 无 | （仅 `eval`）复用中断实验的已完成配对，仅补跑缺失配对 |
| `--allow-external` | 关闭 | （`try`/`audit`）允许评测带有可选外部依赖标签的 Skill |

## 对比 Skill 版本迭代

**开发版功能，尚未发布。** 开发或优化 Skill（`v1 → v2`）时，用 `compare` 检验新版是否真的提升了任务表现、修复了退步、改善了触发读取率或降低了 Token 成本，同时防止干扰题退步或「v2 比 v1 好但仍不如不装 Skill」。

```sh
# 本地预览（免费）：每模型 3 × 题数 × 重复数（共享基线比跑两次基线节省 25% 费用）
uv run skillabl8 compare ./my-skill-v1 ./my-skill-v2 --suite cases.json

# 预检 baseline、v1、v2 三组隔离环境（免费）
uv run skillabl8 compare ./my-skill-v1 ./my-skill-v2 --suite cases.json -m "$MODEL" --dry-run

# 实测三臂共享基线对比 + 导出私密安全离线 HTML 对比页
uv run skillabl8 compare ./my-skill-v1 ./my-skill-v2 --suite cases.json \
  -m "$MODEL" --run --details --html v1-vs-v2.html

# 离线对比两条已保存的实验（开放/视觉/盲合成题集支持 --review-v1/v2 与 --judge-v1/v2）
uv run skillabl8 compare --from-run "$RUN_V1" --to-run "$RUN_V2" --details --html diff.html
```

实测模式按随机顺序执行 `[baseline, v1, v2]` 三元组：同一道题的 `baseline` 只跑一次并复用到 `v1` 与 `v2` 两条独立可核验的实验记录中。同样支持 `--benchmark PACK`、`--agent codex|claude|api`、`--provider`、`--base-url`、`--retries`、`--max-tokens` 与 `--allow-external`。

| 行动建议 | 含义 |
| --- | --- |
| `ship_v2` | `v2` 相对 `v1` 显著提升（或修复了 `v1` 相对基线的退步），读取证据充分、零干扰题退步且不低于基线 |
| `keep_v1` | `v2` 相对 `v1` 退步，或相对无 Skill 基线变为负收益 |
| `retire_both` | `v1` 和 `v2` 均触发高基线内化退役条件，模型原生已胜任，两版均无需保留 |
| `review` | 打平、样本不足、有改善也有退步、干扰题退步、触发读取率下降、出题/裁判同源重合或实验不完整 |

## 导入外部评测集

**开发版功能，尚未发布。** 将社区或团队已有的评测集离线转换为带防篡改校验和的 SkillAbl8 冻结题集（`external` 清单），导入过程绝不执行任何外部脚本：

```sh
# 离线预览（自动识别 skillsbench / tessl / jsonl）
uv run skillabl8 import ./skillsbench-tasks

# 冻结保存为 Skill 目录外的私有题集
uv run skillabl8 import ./tessl-evals/evals.json --format tessl --name tessl-fe -o imported.json
uv run skillabl8 try ./my-skill --suite imported.json -m "$MODEL" --dry-run
```

支持 `skillsbench`（含 `instruction.md`/`prompt.md`、`files/`/`environment/` 夹具与 `task.toml`/`metadata.json` 的任务目录）、`tessl`（`evals.json`/`tasks.yaml`）以及 `jsonl`（每行一条 JSON 或 JSON 数组）。导入器自动去重并拦截越界路径与软链接。

## Layer 2 隔离执行沙箱

**开发版功能，尚未发布。** 面向需要真实运行单元测试或前端构建命令的工程类 Skill，可在题集中声明 `expect.command`：

```yaml
expect:
  command:
    run: "pytest -q"
    exit_code: 0
    stdout_contains: ["passed"]
    timeout: 60
    image: "python:3.13-slim"
    capture_html: "dist/index.html" # 可选：捕获构建后的单文件 HTML 供视觉复核
```

命令检查**默认关闭（`--sandbox off`）且绝不自动执行**。实测前需显式指定 `--sandbox docker`（断网加固容器：`--network=none`、`--cap-drop=ALL`、`--read-only`、`--memory=512m`、`--cpus=1`、`--pids-limit=128`）或 `--sandbox local`（剥离密钥环境变量与暂存 Skill 目录的独立临时副本）。运行 `uv run skillabl8 sandbox` 查看环境就绪状态。离线 `report` 可直接校验沙箱记录而无需重跑容器。

## Web 测评工作台与局域网安全模式

**开发版功能，尚未发布。** 将 `~/.skillabl8` 中全部已核验实验汇总为全新 React + Tailwind 交互式 **Web 评测工作台**（已编译为单文件内嵌资产，用户运行无需安装 Node.js）：

```sh
# 启动本机回环 Web 工作台（127.0.0.1:8765）
uv run skillabl8 ui

# 局域网安全模式：同网段只读浏览看板，发起评测/盲评/裁判需输入终端打印的一次性 Token
uv run skillabl8 ui --lan

# 或一键导出隐私安全的独立静态 HTML 矩阵/榜单页（可直接离线打开或发布）
uv run skillabl8 ui --export leaderboard.html
```

默认仅绑定 `127.0.0.1`/`localhost` 并启用严格 CSP。开启 `--lan` 后，局域网访客可只读查看 **双向 Magpie Ablation Gate**、**Model Provider 分组筛选**、**Skill Evaluation Leaderboard 实证榜单**、Demo **案例证据对比 / 完整测试集**、**运行记录**与 **`v1 → v2` 对比**，完全不可见本机路径、环境变量和私有实验的题面与回答（私有运行的 `/api/case` 与 `/api/suite` 在未解锁前返回 HTTP `403`）；在 `Studio` 菜单输入终端打印的一次性操作员 Token 后，可解锁 **Check Studio**（支持公共题包、作者自带 `evals.json`、两阶段盲合成含免费 Stage 1 摘要预览、实时试验动态与安全取消）、**人工盲评（快捷键 A/S、K/L）**、**一键 LLM Judge** 与 **`~/.skillabl8/config.toml` 默认配置持久化**（`0600` 权限，绝不落盘 API 密钥）。

盲评打分以 `0600` 权限保存（`workbench_review.json`）并实时重算矩阵结论；工作台发起的 LLM Judge（或存入 `<数据目录>/<run-id>/judge.json` 的裁判结果）会自动计入矩阵，人工盲评优先级高于模型裁判。静态 `--export`（及页面顶栏导出按钮）严格走公开白名单，绝不泄露题面、回答、宿主机环境或本机路径。

## 查看报告

```sh
uvx skillabl8 history
uvx skillabl8 report --details
uvx skillabl8 report --json
uvx skillabl8 report --html report.html
```

`history` 默认列出最近 20 次实验，可用 `--limit` 调整数量。`report` 默认校验最近一次实验的记录并重新判分，包括离线演示。要看旧实验，将 `uvx skillabl8 report RUN_ID --details` 中的 `RUN_ID` 替换为 `history` 列出的实验 ID。

- `--details` 按题列出两组的通过次数和变化方向。原始回答保存在终端底部 `Evidence` 指向的文件中。
- 耗时和 Token 用量按模型和组别取平均值，只统计完整配对。耗时只计 Agent 执行阶段。相对变化以基线为分母，基线为零或数据缺失时显示 `—`。
- `report` 和 `demo` 均可用 `--html` 导出报告，请使用新的 `.html` 或 `.htm` 文件名。在浏览器中离线打开后，选中模型，筛选 **Regressed**，再切换到 **Passes**，就能看到每道退步任务的通过次数。

## 判断收益

先算出每个模型的通过率差值（启用组减基线组），再比较各模型的差值，单位为百分点（pp）。跨时间复测时，请核对 Skill 和题集的 SHA-256、Codex 版本和模型 ID，尽量使用固定模型快照。

| 结论 | 如何使用 |
| --- | --- |
| `beneficial` | 这批任务上有收益。权衡通过率提升、耗时和 Token 用量 |
| `harmful` | 这批任务上出现退步。先检查原始回答，再决定改写或停用 |
| `inconclusive` | 检查配对是否完整、平局是否太多、方向是否冲突、独立任务是否足够。不能据此断定效果等价或模型已内化该 Skill |

每道题先汇总重复结果，再按题等权计算平均通过率。启用组通过率更高算一胜，更低算一负。重复同一道题 100 次仍然只有一道独立任务。对[自动生成的同族变体](#如何核对答案)，决策时每个场景族只投一票。

双侧精确符号检验会排除平局。三道题全胜时 p = 0.25，六道题全胜时 p = 0.03125。只有配对完整、p < 0.05，且胜负方向与平均通过率变化方向一致，才会给出正向或负向结论。检验假设任务相互独立，各模型单独计算，未校正多重比较。

## 隔离与隐私

每次运行 Codex 都使用全新的工作区、用户目录和 Codex 配置目录，并关闭内置 Skill。SkillAbl8 只将目标包复制到启用组工作区，校验指纹，再于执行前查询 `skills/list`。基线组清单必须为空，启用组必须只有指定名称和路径的 Skill。

开发版会从启用组副本中剔除包根目录的 `evals/`、`evals.json` 和识别出的题集原样副本。两组都会收到题目和声明的输入。请检查其他文件里是否嵌入或改写了答案。原安装目录保持不变。

兼容字段 `loaded` 仅在[有可靠读取证据](#如何判断去留)时为 `true`，其他情况均为 `null`。单项实验无法预测多个 Skill 同时启用时的相互影响。

SkillAbl8 默认以 `read-only` 沙箱模式运行 Codex。只有检查输出文件（`expect.files`）时才使用 `workspace-write`。Agent 仍有可能读取宿主机上的其他文件。请只运行可信的 Skill 和题集。

本地记录以明文保存在 `~/.skillabl8`。要使用其他目录，可以设置 `SKILLABL8_HOME`，也可以给 `demo`、`try`、`audit`、`eval`、`history` 和 `report` 指定相同的 `--data-dir`。数据目录必须位于 Skill 包之外。

| 文件 | 内容 |
| --- | --- |
| `runs.sqlite3` | 题目、输入文件、验收条件、Skill 路径、候选来源、指纹和实验参数 |
| `<run-id>/trials.jsonl` | 每次执行的回答、指定的输出文件内容、检查结果、耗时、Token 和异常信息 |
| [盲评表](#人工盲评) | 以 `0600` 权限创建的私密 JSON，包含题面、输入、评分标准、两份回答和你填写的分数。请勿提交到版本库。 |
| [裁判文件](#可选的模型裁判) | 以 `0600` 权限创建的私密 JSON，包含裁判模型 ID、逐项评分、理由和证据摘录。请勿提交到版本库。 |
| 导出的 HTML | 行动建议、汇总指标、任务 ID、模型和 Skill 名称、实验标识与指纹。省略提示词、原始回答、输入输出文件、错误文本、候选来源和本地路径 |

摘要校验可以发现意外修改。有权限同时改写数据库和原始记录的人也能修改摘要。分享 HTML 前请检查任务 ID 和各项名称是否含有敏感信息。

## 脚本调用

所有子命令都支持 `--json`。通过率和差值使用比例，例如 `delta` 为 `0.125` 表示提升 12.5 个百分点。未知指标为 `null`。

| 退出码 | 含义 |
| --- | --- |
| `0` | 命令正常完成，包括任务答错、表现退步或证据不足。裁判预览成功、裁判执行完成都返回 0，含两轮结果有分歧的情况。 |
| `1` | 实验未完成，或 `try`、`audit` 加 `--run` 或 `--dry-run` 时没有可测项。裁判拒答、结果无效、通信失败或实际模型 ID 变化时，会保留[可验证的部分结果文件](#续跑中断的裁判任务)。 |
| `2` | 参数错误、校验失败、启动失败、预检失败或实验记录不一致。 |

答错会继续测量。执行异常会停止为该模型安排新任务，准备或隔离失败会停止整个实验的新任务。已经开始的并发任务可能继续完成。不完整的配对不计入通过率，相关模型的结论为 `inconclusive`。

## 开发验证

在仓库根目录运行以下命令，检查本地源码。

```sh
uv sync --locked
uv run ruff check src tests
uv run ruff format --check src tests
uv run pyright
uv run pytest -q
uv build
```

如果 macOS 上有 Codex CLI 和 `sandbox-exec`，还可以执行[集成测试](../tests/test_codex_local.py)。它使用虚拟密钥和本机模拟的 Responses 服务，验证请求、评分和记录写入。

```sh
SKILLABL8_TEST_CODEX=1 uv run pytest -q tests/test_codex_local.py
```

通过 GitHub Releases 发布到 PyPI 的步骤见[发布指南](../RELEASING.md)。
