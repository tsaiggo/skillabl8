# SkillAbl8

模型升级后，哪些本地 Agent Skill 还值得保留？SkillAbl8 用同一个模型做两轮独立测试，一轮不提供任何 Skill，一轮只提供目标 Skill。你可以逐题比较通过率、耗时和 token 用量，再决定保留、调整或停用。

当前版本为 Python CLI，支持 Codex。每次评测一个 Skill，可以同时指定多个模型。扫描和评测均不修改已安装的 Skill。

## 先跑一个离线示例

项目使用 Python 3.12+ 和 uv，开发环境默认 3.13。在仓库根目录运行以下命令。

```sh
uv sync --locked
uv run skillabl8 demo
uv run skillabl8 report --details
uv run skillabl8 scan
```

`demo` 用固定的模拟回答跑完三道题，涵盖文本、文件和一道无关任务。两组一共六次执行，共两胜一平。虽然通过率从 33.3% 上升到 100%，独立任务仍太少，结论是 `inconclusive`。这组数据只用来验证流程，运行时无需 Codex 或密钥。

## 比较多个模型

```sh
uv run skillabl8 demo --compare --html comparison.html
uv run skillabl8 report --details
```

`--compare` 使用三个虚构模型，分别对 12 道题做三次配对测试。216 条执行记录经过正常的判分和存储流程。回答和 Token 用量均为模拟数据，耗时来自本机运行示例的时间。

终端总览用同一条零轴展示各模型的通过率变化。向右表示提升，向左表示退步，单位是百分点（pp）。`--details` 逐题显示两组的通过次数和变化方向。耗时与 Token 的相对变化以基线为分母，基线为零或数据缺失时显示 `—`。

在浏览器中直接打开 `comparison.html` 即可使用离线交互报告。点击模型行查看该模型的胜负分布和资源用量，切换上方指标比较各模型的耗时及 Token 用量。任务矩阵中选择 `Regressed` 可只看当前模型退步的题，切到 `Passes` 可对照每道题的原始通过次数。筛选不改变评分或统计结论。

## 用自己的 Skill

1. 用 `scan` 查名称和路径。默认扫描当前目录到 Git 根目录沿途的 `.agents/skills` 和 `.codex/skills`，以及 `~/.agents/skills`、`$CODEX_HOME/skills`（默认 `~/.codex/skills`）。也可直接运行 `uv run skillabl8 scan ~/my-skills`。这份清单只覆盖扫描路径，Codex 插件缓存等其他位置可以手动指定。
2. 选定一个 Skill。可用唯一名称、目录或 `SKILL.md` 路径。同名包请指定路径。指向同一个包的别名会去重。包内部含软链接、特殊文件或无效元数据时会跳过并告警。
3. 根据自己的工作任务编写题集。用日常表达写提示词，放入明确的验收条件，也加入几道容易被该 Skill 干扰的相邻任务。请避免把同一道题改几个字后当成独立证据。
4. 先做预检，再按需要运行真实评测。

以下预检使用仓库自带的 [Skill](src/skillabl8/example/ticket-code/SKILL.md) 和 [题集](src/skillabl8/example/suite.yaml)，要求 PATH 中有 Codex CLI。

```sh
uv run skillabl8 eval src/skillabl8/example/ticket-code \
  --suite src/skillabl8/example/suite.yaml \
  --model gpt-5.4 --dry-run
```

`--dry-run` 解析题集，校验包内容，在两个临时工作区分别查询 Codex 的 Skill 清单，打印计划执行次数。它不调用模型、不保存实验，也不验证该模型是否对你的账号开放。

**真实评测会向服务端发送任务内容，并可能产生 API 费用。** 先在运行环境中设置 `CODEX_API_KEY`，用自己可用的模型 ID 替换示例，确认题集和 Skill 可以交给模型处理，再去掉 `--dry-run`。当前适配器使用 Codex 的默认服务，不复用用户登录态、个人 provider 配置或通用 `OPENAI_API_KEY`。

```sh
uv run skillabl8 eval src/skillabl8/example/ticket-code \
  --suite src/skillabl8/example/suite.yaml \
  --model gpt-5.4 --runs 2 --jobs 1 --timeout 180
```

- 多次指定 `--model` 可在同一份题集上分别测量新旧模型。检查各模型自身的启用组与基线组差值。跨时间复测请核对 Skill 和题集的 SHA-256、Codex 版本和模型 ID，尽量使用固定模型快照。
- 计划执行次数为模型数 × 任务数 × `--runs` × 2。一次 Codex 执行可能产生多次 API 请求。`--jobs` 控制同时运行的任务对数，同一对内随机决定先后顺序。`--timeout` 是每次 Codex 执行的秒数上限。
- 模型执行出错会停止为该模型安排新任务。准备或隔离失败会停止整个实验的新任务。已经开始的并发任务可能继续完成。正常答错会继续测量。

## 题集格式

支持 YAML 和 JSON。题目 ID 唯一，重复的提示词和输入文件组合会被拒绝。要重复抽样请使用 `--runs`。

```yaml
version: 1
tasks:
  - id: classify
    prompt: "Northwind ticket: my account is locked. Return only the internal queue code."
    expect:
      answer: IAM-7
  - id: file-routing
    prompt: "Classify the Northwind ticket in input.txt. Write just the code to queue.txt without a newline and reply done."
    files:
      input.txt: "My parcel is late."
    expect:
      contains: ["done"]
      files:
        queue.txt: SHP-2
```

每题必须提供至少一项检查，所有检查通过才算成功。

| 字段 | 含义 |
| --- | --- |
| `files` | 在两组工作区放入相同的 UTF-8 输入文件 |
| `expect.answer` | 去掉回答和期望值两端的空白后精确匹配 |
| `expect.contains` | 回答须包含列表中的每个片段，区分大小写 |
| `expect.files` | 逐个核对指定 UTF-8 文件，包括空格和换行。缺失算未通过，重定向、非法编码或单文件超过 1 MiB 算执行异常 |

文件名使用相对路径，不允许隐藏目录、路径穿越或 `AGENTS.md`。评分条件由本地程序读取，不拼入模型提示词，也不复制到任务目录。只有需要检查输出文件时才启用 Codex 的 workspace-write 模式，其他任务使用 read-only。

## 查看与解读结果

```sh
uv run skillabl8 history
uv run skillabl8 report --details
uv run skillabl8 report --json
uv run skillabl8 report --html report.html
# 查看指定的旧实验
uv run skillabl8 report RUN_ID --details
```

所有子命令均支持 `--json`。报告按模型展示通过率、启用减基线的百分点差、每个任务的胜负、平均耗时和 token 用量。JSON 中的通过率和差值使用比例，未知指标为 `null`。耗时只计 Agent 执行阶段。缺失或执行异常的配对不参与均值，相关模型的结论标为证据不足。

`report --html` 从已保存的实验重新校验并导出，无需再次调用模型。导出需要新的文件名，可以与 `--json` 同时使用。HTML 只包含展示所需的统计结果、任务 ID、模型与 Skill 名称和实验标识等元数据，不包含原始回答、提示词、输入输出文件、错误文本或证据路径。分享前仍请检查各项名称和标识。

| 结果 | 如何使用 |
| --- | --- |
| `beneficial` | 在这批任务中观察到一致收益。检查多花的时间和 token 是否可以接受 |
| `harmful` | 观察到一致退步。先查看逐题结果和回答，再决定调整或停用 |
| `inconclusive` | 证据不足。平局、样本太少、方向冲突或配对缺失都可能导致此结果 |

先按任务汇总重复结果，每道任务权重相同。以每题通过率的变化方向做双侧精确符号检验，平局不参与检验。仅当 p < 0.05、方向与平均差值一致且配对完整时才给出方向结论。检验假设任务相互独立，各模型分别计算，未校正多重比较。重复一题一百次仍只算一道题。无显著差异不能证明能力等价或模型已经内化了 Skill。

**证据边界**　每一次执行都创建独立的工作区和 Codex 配置目录。通过 `skills/list` 复核基线为空、启用组只有指定路径的 Skill。这里测量提供该 Skill 的效果，无法据此确认模型实际读取了它，原始记录保留 `loaded: null`。这也无法反映多个 Skill 同时安装时的交互。

## 数据与隐私

默认保存到 `~/.skillabl8`，可通过 `SKILLABL8_HOME` 或 `--data-dir` 指定其他目录。SQLite 中保存任务、验收条件、Skill 路径、指纹和实验参数，各次回答、指定的输出文件内容和检查结果保存在 `<run-id>/trials.jsonl`。报告会重新判分并校验摘要，用于发现意外修改。摘要无法防范能同时改写数据库和证据文件的人。

只评测可信的任务和 Skill，注意清理输入与包内的敏感数据。临时工作区用于隔离实验条件，仍可能存在宿主机文件读取权限。请保护本地原始记录，不要直接公开包含私有内容的目录。

退出码为 `0` 表示命令正常完成（包括答错或证据不足），`1` 表示实验未完成，`2` 表示输入、启动、预检或证据校验失败。

## 开发验证

```sh
uv run ruff check src tests
uv run ruff format --check src tests
uv run pyright
uv run pytest -q
uv build
```

macOS 上安装 Codex 和 sandbox-exec 后可额外执行以下集成测试。测试使用真实客户端和本机模拟 Responses 服务，只允许访问临时监听端口，使用虚拟密钥，验证两组请求、评分和落盘结果。

```sh
SKILLABL8_TEST_CODEX=1 uv run pytest -q tests/test_codex_local.py
```
