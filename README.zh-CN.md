# SkillAbl8

[English](README.md) · **简体中文**

**模型升级后，你装的 Agent Skill 还值得保留吗？**

SkillAbl8 是一个用配对消融实验评估本地 Skill 的 Python 命令行工具。对每道题，同一个模型独立执行两次。基线组（Baseline）不提供任何 Skill，启用组（Enabled）只提供目标 Skill。对比两组结果，你可以找出哪些任务受益、哪些任务退步，以及耗时和 Token 用量有何变化。

目前支持 **Codex CLI**。每次评测一个本地 Skill，可以同时比较多个模型。SkillAbl8 不会修改或卸载已安装的 Skill。

[快速上手](#快速上手) · [评测自己的 Skill](#评测自己的-skill) · [解读报告](#解读报告) · [隔离与隐私](#隔离与隐私) · [开发验证](#开发验证)

## 快速上手

用 uv 直接运行 [PyPI 上的正式版](https://pypi.org/project/skillabl8/)。示例使用 Python 3.12+，依赖安装后即可离线运行，无需 Codex 或 API 密钥。

```sh
uvx skillabl8 demo --compare
```

要长期使用，运行 `uv tool install skillabl8`。确保 uv 的工具目录在 `PATH` 中，就能直接使用 `skillabl8`。

要试用 GitHub 上的最新代码，可以运行 `uvx --from git+https://github.com/tsaiggo/skillabl8.git skillabl8 demo --compare`。

示例用同一个[工单分流 Skill](src/skillabl8/example/ticket-code/SKILL.md) 测试三个虚构模型。[题集](src/skillabl8/example/comparison.yaml) 共 12 题，每题重复 3 次配对测试，共 216 次执行。回答和 Token 用量均为模拟数据，耗时仅反映本机运行示例的时间。

```text
DEMO  Synthetic data. No model called.

Pass-rate change  ·  Enabled − baseline
Model        -45                     0                     +45        Δ pp
atlas-v1     ────────────────────────│████████████████████████    +44.4 pp
atlas-v2     ────────────────────────│████────────────────────     +8.3 pp
atlas-mini   ──────██████████████████│────────────────────────    -33.3 pp
```

横轴表示启用 Skill 后通过率的变化，单位是百分点（pp）。同一个 Skill 在 `atlas-v1` 上提升了 44.4 个百分点，在 `atlas-mini` 上却下降了 33.3 个百分点。

**那 `atlas-v2` 呢？** 它的通过率从 80.6% 提高到 88.9%，但 12 道题里只有 4 道改善，另有 5 道持平、3 道退步。平均输入 Token 还增加了 26.6%。报告给出的结论是 `inconclusive`（证据不足）。可以继续查是哪几道题退步了。

```sh
uvx skillabl8 report --details
uvx skillabl8 report --html comparison.html
```

在浏览器中打开离线报告 `comparison.html`，选中 `atlas-v2`，在任务矩阵里筛选 **Regressed**，切换到 **Passes**。你会看到 `order-id` 从 3/3 降到了 2/3。

打开终端底部 `Evidence` 指向的文件，找到 `atlas-v2` 在 `order-id` 上的第 3 次配对记录。这道题只要求提取订单号。基线组答对了 `NW-51`，启用组却给出了分流代码 `SHP-2`。

## 评测自己的 Skill

### 1. 选一个 Skill

在自己的项目里运行 `uvx skillabl8 scan` 即可查看本地 Skill。要使用下文的示例 Skill 和题集，请先克隆仓库。

```sh
git clone https://github.com/tsaiggo/skillabl8.git
cd skillabl8
uv sync --locked
uv run skillabl8 scan
uv run skillabl8 scan src/skillabl8/example
```

`scan` 列出名称、包指纹和路径。默认检查当前目录到 Git 根目录之间各级的 `.agents/skills` 和 `.codex/skills`，以及用户目录下的 `~/.agents/skills` 和 `$CODEX_HOME/skills`（默认 `~/.codex/skills`）。

`eval` 可以接收唯一名称、目录或 `SKILL.md` 路径。**同名 Skill 或默认目录以外的 Skill 请直接传路径。** 指定扫描目录只对当次 `scan` 生效。指向同一包的别名会去重，包内含软链接、特殊文件或无效元数据时会跳过并告警。

### 2. 写一份题集

从你平时交给 Agent 的任务开始。既要测 Skill 应该帮忙的场景，也要测容易被它干扰的场景。比如，下面两题都提到物流延误，只有第一题需要分流。

```yaml
version: 1
tasks:
  - id: route-ticket
    prompt: "Northwind 客户的包裹晚到了三天。只返回内部工单队列代码。"
    expect:
      answer: "SHP-2"

  - id: order-id
    prompt: "从 ticket.txt 中提取订单号，只返回订单号。"
    files:
      ticket.txt: "Northwind 订单 NW-51 的包裹晚到了三天。"
    expect:
      answer: "NW-51"
```

保存为 `suite.yaml`，或参考仓库里的[完整示例](src/skillabl8/example/suite.yaml)。题集支持 YAML 和 JSON。程序在本地判分，`expect` 不会写入提示词或复制到任务目录。每道题至少要有一项检查，全部满足才算通过。

| 字段 | 规则 |
| --- | --- |
| `files` | 可选。给两组准备内容相同的 UTF-8 输入文件 |
| `expect.answer` | 去掉回答和期望值两端的空白后精确匹配。数字答案也要写成字符串，如 `"42"` |
| `expect.contains` | 回答须包含列表中的每个片段，区分大小写，如 `["done", "NW-51"]` |
| `expect.files` | 按文件名逐一精确匹配 UTF-8 内容，包括空格和换行，如 `{queue.txt: "SHP-2"}` |

<details>
<summary>题目和文件有哪些限制？</summary>

- `id` 必须唯一，长度为 1–96 个字符。以英文字母或数字开头，后续还可以使用 `.`、`_` 和 `-`。
- 相同的提示词和输入文件组合不能重复。想对同一道题多次采样，请用 `--runs`。
- 文件使用相对路径，不能包含隐藏文件或目录、`..` 或 `AGENTS.md`。
- 缺少预期输出文件算答错。输出路径被重定向、文件无法按 UTF-8 解码或单个输出文件超过 1 MiB 算执行异常。

</details>

### 3. 用 Codex 预检两组环境

确认终端能运行 `codex --version`。下面的命令使用仓库自带的 Skill 和三道示例题。要测自己的 Skill，请替换 Skill 路径、`--suite` 的路径和模型 ID。要试上面写的两道题，改用 `--suite suite.yaml`。

```sh
uv run skillabl8 eval src/skillabl8/example/ticket-code \
  --suite src/skillabl8/example/suite.yaml \
  --model gpt-5.4 --dry-run
```

预检会解析题集、校验 Skill 包，并向 Codex 确认两组各自能看到哪些 Skill。看到以下结果就代表两组环境符合预期。

```text
Baseline   ✓ No skills
Enabled    ✓ ticket-code only

6 trials  ·  1 model × 3 tasks × 1 repeat × 2 arms
Dry run  No model was called or run saved.
```

`--dry-run` 不调用模型、不保存实验，也不验证账号能否使用该模型。

### 4. 比较模型升级前后的收益

在同一条命令中重复指定 `--model`，就能在相同的题集上评测新旧模型。先看每个模型的通过率差值（启用组减基线组），再比较两个差值。跨时间复测时，请核对 Skill 和题集的 SHA-256、Codex 版本和模型 ID，尽量使用固定模型快照。

计划执行次数为 **模型数 × 任务数 × 重复次数 × 2**。下面的示例会安排 2 × 3 × 2 × 2 = 24 次 Codex 执行，每次执行可能发出多次 API 请求。三道示例题适合验证流程，做取舍前请换成覆盖日常工作的独立任务。

> [!WARNING]
> **真实评测会向服务端发送任务内容，可能产生 API 费用。** 请先确认 Skill 和任务可信、内容可以外发。在环境中设置 `CODEX_API_KEY`。当前适配器使用 Codex 默认服务，不复用个人登录态、服务商配置或 `OPENAI_API_KEY`。

将 `OLD_MODEL` 和 `NEW_MODEL` 两个环境变量设为账号可访问的模型 ID。可以先在命令末尾加上 `--dry-run`，核对执行次数。

```sh
uv run skillabl8 eval src/skillabl8/example/ticket-code \
  --suite src/skillabl8/example/suite.yaml \
  --model "$OLD_MODEL" --model "$NEW_MODEL" --runs 2
```

| 参数 | 默认值 | 用途 |
| --- | --- | --- |
| `--runs` | `1` | 每个模型在每道题上做几次配对测试 |
| `--jobs` | `1` | 最多并行几对测试。每对内部随机决定先后顺序，串行执行 |
| `--timeout` | `180` | 单次 Codex 执行的超时秒数 |

## 解读报告

```sh
uv run skillabl8 history
uv run skillabl8 report --details
uv run skillabl8 report --json
uv run skillabl8 report --html report.html
```

`report` 默认读取最近一次实验，包括离线示例。查看旧实验时，把 `history` 里的 ID 放在 `report` 后面，例如 `uv run skillabl8 report RUN_ID --details`。重新查看报告会校验记录并重新判分，无需再调用模型。导出 HTML 时请用新的文件名。

| 结论 | 含义 | 建议 |
| --- | --- | --- |
| `beneficial` | 在这批任务上有一致的正向证据 | 检查收益是否值得额外的耗时和 Token，再决定保留 |
| `harmful` | 在这批任务上有一致的负向证据 | 检查退步任务的原始回答，考虑缩小适用范围、改写或停用 |
| `inconclusive` | 证据不足，可能是平局多、题目少、方向冲突或配对不完整 | 先排查执行异常，再补充独立任务。不能据此断定模型已经内化了 Skill |

`--details` 按题列出两组的通过次数和变化方向。耗时、输入和输出 Token 按模型和组别取平均值，只统计完整配对。耗时只计 Agent 执行阶段。相对变化以基线为分母，基线为零或数据缺失时显示 `—`。

<details>
<summary>为什么三道题全胜，结论仍可能是 inconclusive？</summary>

每道题先汇总所有重复结果，再按题等权计算平均通过率。启用组通过率更高算一胜，更低算一负，相同算平局。重复同一道题 100 次仍只有一道独立任务。

SkillAbl8 对非平局任务做双侧精确符号检验。三道题全胜时 p = 0.25，六道独立任务全胜时 p = 0.03125。只有配对完整、p < 0.05，且胜负方向与平均通过率变化方向一致，才会给出正向或负向结论。检验假设任务相互独立，各模型单独计算，未校正多重比较。

</details>

<details>
<summary>脚本如何区分答错、执行异常和输入错误？</summary>

所有子命令都支持 `--json`。报告中的通过率和差值使用比例，未知指标为 `null`。例如 `delta` 为 `0.125` 表示提升了 12.5 个百分点。

| 退出码 | 含义 |
| --- | --- |
| `0` | 命令正常完成，包括任务答错、表现退步或证据不足 |
| `1` | 实验未完成，检查报告中的 `errors` |
| `2` | 输入、启动、预检或记录校验失败等命令错误 |

答错会继续测量。执行异常会停止为该模型安排新任务，准备或隔离失败会停止整个实验的新任务。已经开始的并发任务可能继续完成。缺失或异常的配对不计入通过率，相关模型的结论为 `inconclusive`。

</details>

## 隔离与隐私

**本地装了几十个 Skill，也可以单独测其中一个。** 每次执行都使用全新的工作区、用户目录和 Codex 配置目录，关闭内置 Skill。启用组仅复制目标包并核对指纹。执行前通过 Codex 的 `skills/list` 检查基线组清单为空，启用组只有指定名称和路径的 Skill。

实验测量的是提供目标 Skill 带来的变化。清单无法证明模型实际读取了它，因此原始记录中的 `loaded` 为 `null`。单项实验也无法预测从多个同时启用的 Skill 中移除一个会怎样。

SkillAbl8 默认以 `read-only` 沙箱模式启动 Codex，只有需要检查输出文件（`expect.files`）时才使用 `workspace-write`。临时目录用于隔离实验条件，Agent 仍有可能读取宿主机上的其他文件。请只运行可信的 Skill 和题集。

默认数据目录为 `~/.skillabl8`。可以设置 `SKILLABL8_HOME`，或在 `demo`、`eval`、`history` 和 `report` 后指定 `--data-dir`。

| 文件 | 内容 |
| --- | --- |
| `runs.sqlite3` | 题目、输入文件、验收条件、Skill 路径、指纹和实验参数 |
| `<run-id>/trials.jsonl` | 每次执行的回答、指定的输出文件内容、检查结果、耗时、Token 和异常信息 |
| 导出的 HTML | 汇总指标、任务 ID、模型和 Skill 名称、实验标识与指纹。省略提示词、原始回答、输入输出文件、错误文本和本地路径 |

本地原始记录以明文保存。摘要校验可以发现意外修改，无法防范同时改写数据库和原始记录的行为。分享 HTML 之前也请检查任务 ID 和各项名称是否包含敏感信息。

## 开发验证

通过 GitHub Releases 发布到 PyPI 的步骤见[发布指南](RELEASING.md)。

```sh
uv run ruff check src tests
uv run ruff format --check src tests
uv run pyright
uv run pytest -q
uv build
```

macOS 上安装 Codex CLI 和 `sandbox-exec` 后，还可以执行[本地集成测试](tests/test_codex_local.py)。它使用真实的 Codex 客户端、虚拟密钥和本机模拟的 Responses 服务，验证两组请求、评分和记录写入。

```sh
SKILLABL8_TEST_CODEX=1 uv run pytest -q tests/test_codex_local.py
```
