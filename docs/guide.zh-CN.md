# SkillAbl8 命令行指南

[返回首页](../README.zh-CN.md) · [English](guide.md) · **简体中文**

每次配对测试都让同一个模型独立完成两次相同的任务。**基线组（Baseline）** 不提供任何 Skill，**启用组（Enabled）** 只提供选中的 Skill。SkillAbl8 不会修改已安装的 Skill。

| 命令 | 需要 Codex CLI | 调用模型 | 保存实验 |
| --- | --- | --- | --- |
| [`demo`](#离线演示) | 否 | 否 | 是，使用模拟数据 |
| [`scan`](#查找技能) | 否 | 否 | 否 |
| [`try`](#安装前试用) | 否 | 否 | 可单独保存私有题集。GitHub 来源需要联网下载 |
| `try --dry-run` | 是 | 否 | 否 |
| `try --run` | 是 | 是，可能收费 | 候选 Skill 一份 |
| [`audit`](#本地体检) | 否 | 否 | 可单独保存私有计划 |
| `audit --dry-run` | 是 | 否 | 否 |
| `audit --run` | 是 | 是，可能收费 | 每个参测 Skill 一份 |
| [`eval --dry-run`](#预检) | 是 | 否 | 否 |
| [`eval`](#真实评测) | 是 | 是，可能收费 | 是 |
| [`history` 和 `report`](#查看报告) | 否 | 否 | 否 |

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
```

`demo` 用固定的模拟回答跑三道题。加上 `--compare`，三个虚构模型会分别在 [12 道题](../src/skillabl8/example/comparison.yaml)上各做三次配对测试，共模拟执行 216 次。安装依赖后即可离线运行。耗时反映本机运行模拟程序的时间，多模型示例中的 Token 用量也是模拟数据。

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
| `ready` | 检查题目是否代表真实工作。每份题集至少含一道相近的干扰题，检查 Skill 是否会在无关任务上插手。 |
| `needs_suite` | 缺少可靠的标准答案。将计划中的 `suite: null` 替换为 JSON 格式的[版本 1 题集](#编写题集)，至少各有一道目标题和干扰题。 |
| `unsupported` | 可能依赖外部服务、脚本、浏览器、凭据，或清单无法读取、文件过大。查看具体原因。编辑计划不能绕过这项检查。 |
| `skipped` | 计划中将自动生成的题集设成了 `null`，本次跳过。 |

**题目从哪来？** 本地生成器读取不超过 256 KiB 的 `SKILL.md`，可回放最多 12 组明确的输入输出、两列表格或路由映射。输出支持短答案、JSON 对象或数组。回放只能说明示例本身的表现，建议再补未出现过的案例。内置题集覆盖 CSV 转 JSON、挑选能暴露缺陷的测试输入、诊断 Python 小片段中的错误、按明确要求重构 Python。每组 6 道目标题、1 道干扰题。描述和标题匹配可能有误，短代码诊断无法代表完整的仓库评审。开放式写作、视觉质量和实际接入外部服务都需要另行设计评测。

CSV 练习假定第一行是表头，结果为对象数组，所有字段保留字符串。若声明要求按行返回数组、输出数字类型或 JSON Lines 等冲突格式，需要提供自定义题集。旧版计划中不匹配的内置题也会被拦截。自然语言描述可能有歧义，请先审题。

**先审题再运行。** `--save-plan` 在 Skill 目录外新建私有 JSON 文件，包含绝对路径、指纹、提示词、示例和参考答案。请勿提交到版本库。可以删除不想测的条目、改题或补题。保留原路径和包指纹，Skill 有变化就重新生成计划。改题会改变题集指纹。普通 `audit --json` 保留名称、路径、标识、指纹和扫描提示，省略 Skill 正文、提示词和原始回答。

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

- **任务效果。** `effect` 分为改善（`beneficial`）、退步（`harmful`）和方向不明确（`inconclusive`）。`target_delta` 表示符合条件的新目标题在启用 Skill 后的通过率变化，统计时不按读取情况筛选。
- **读取证据。** `verified_reads`、`unknown_reads` 和 `not_observed_reads` 分别统计已核实、无法确认和未观察到读取的次数，只计入这些新题完整配对中的启用组。当前 Codex 适配器的 `model_delivery` 始终为 `unknown`。
- **行动建议。** `action` 和 `reason` 综合考虑题目质量、干扰题表现和读取证据。例如，某道目标题从通过变为失败，但无法核实该次读取。即使整体 `effect` 为 `harmful`，`action` 仍是 `review`。

报告还会给出平均每次执行的总 Token 数（输入加输出）和耗时（毫秒）变化。统计覆盖所有完整配对，含干扰题。缺失的指标记为未知，开销由你结合预算权衡。

| 该模型上的证据 | 待安装 | 已安装 |
| --- | --- | --- |
| 目标题收益明确、读取证据充分，没有任务退步 | `install` 建议安装 | `keep` 建议保留 |
| 目标题持续退步，目标题和干扰题都没有改善，读取证据充分 | `skip` 暂缓安装 | `remove` 考虑移除，先在该模型上复测 |
| 至少 6 道不同的新目标题每次配对都打平，读取均已核实，干扰题有效且表现不变 | `skip` 暂缓安装 | `review` 复查 |
| 数据不全、验收太弱、方向不明确或改善与退步并存 | `review` 复查 | `review` 复查 |

平局可以作为暂缓安装的理由，无法证明两种条件等价。所有建议都不会改动已安装的 Skill。计划和演示不生成行动建议。`counts` 按模型与建议统计数量，另看 `skills[].status` 了解跳过或不支持的条目。

每个参测 Skill 都有独立的 `run_id`。用 `report RUN_ID --json` 重新检查证据，复算的 `decisions`、`upgrade` 和底层分析 `assessments` 位于报告顶层。批量输出仍保留 `skills[].assessments[模型名]`。`targets` 和 `controls` 分开统计。历史报告的 `summaries` 仍覆盖全部题目。读取计数只包含完整配对的启用组。

#### 哪些证据可以用于决策

- **独立核对答案。** Skill 自带的示例和路由表只能验证模型能否复述，即使答案本身有错，复述也可能得满分。只有回放题时始终建议 `review`。改题号、换顺序或改干扰题，已识别的回放题仍会被排除。混合题集用 `task_evidence.replayed` 标记排除项，`assessments[模型名].decision_targets` 显示剩余目标题的统计。用于决策的收益、已核实的目标读取次数和升级差值只看新题。没有合格目标题时，收益和升级差值为 `null`。原始统计 `assessments[模型名].targets` 仍包含回放题。新题与回放题结论冲突时建议复查。
- **检查重复输入。** CLI 比较提示词和输入文件内容时，会统一空白和 Unicode 表示，实际发给模型的文本保持原样。文件名一致且输入疑似重复时，保留分数，停止方向判断和去留建议。可查看 `task_evidence.duplicates`。重复检测和回放识别都无法覆盖所有同义改写，也无法自动证明任务相互独立。
- **检查干扰题。** 至少一次基线干扰题需要通过。目标题改善但有任务退步时需要排查。目标题整体退步但只要有干扰题改善，先复查任务分组，暂缓移除。给出安装、保留或移除建议还要求配对完整、每题都有比子串匹配更严格的检查。通过情况有变化的目标题配对和退步干扰题中有变化的配对，需要核实读取记录。
- **历史兼容。** `assessments` 保留原有的 `keep`、`optimize`、`disable` 和 `insufficient_evidence`。[符号检验](#判断收益)纳入所有符合条件的目标题，不按读取情况筛选。含回放题或疑似重复题的整体分数仅作描述，不给出整体 p 值。缺少新版题目检查记录的旧实验仍可查看分数，不能给出新的去留建议。回放不依赖当前磁盘上的 Skill。

#### 核实读取能说明什么

`visible` 记录 Codex 的清单检查结果。若 `agents/openai.yaml` 中的 `policy.allow_implicit_invocation` 为 false，或无法验证该策略，会阻止自动测试该 Skill。通过清单检查也无法保证实际触发。

`skill_read: verified` 表示在 Agent 回答前，受支持的命令通过绝对路径成功读取了隔离副本中的 `SKILL.md`。无论文件多长，SkillAbl8 都会比对**进程输出**和隔离副本的 SHA-256。只输出部分内容或有明确截断信号时，这次读取无法通过核验。支持 `cat`、`head -n N` 和 `sed -n '1,Np'` 等形式。仅保存证据类型，不保存命令输出。

即使文件很短，Codex 也可能在报告进程输出后截断工具结果。单凭该事件无法确认模型收到或采用了多少内容。另有一项 256 KiB 的限制用于生成题目和检查示例回放。对于更大的本地文件，使用自定义题集的 `eval` 仍可评分，但因无法核查题目来源，不能据此给出去留建议。

`not_observed` 表示完整且可解释的回合里没观察到读取。缺少记录、未知工具、只读到一部分或路径不明确时标为 `unknown`。可查看 `target_reads`、`control_reads`、`reads_by_task`、`control_regressions` 和 `unverified_changes`。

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
| `--runs` | `1` | 每个模型在每道题上做几次配对测试 |
| `--jobs` | `1` | 最多并行几对测试。每对内部随机决定先后顺序，串行执行 |
| `--timeout` | `180` | 单次 Codex 执行的超时秒数 |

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

每道题先汇总重复结果，再按题等权计算平均通过率。启用组通过率更高算一胜，更低算一负。重复同一道题 100 次仍然只有一道独立任务。

双侧精确符号检验会排除平局。三道题全胜时 p = 0.25，六道题全胜时 p = 0.03125。只有配对完整、p < 0.05，且胜负方向与平均通过率变化方向一致，才会给出正向或负向结论。检验假设任务相互独立，各模型单独计算，未校正多重比较。

## 隔离与隐私

每次运行 Codex 都使用全新的工作区、用户目录和 Codex 配置目录，并关闭内置 Skill。SkillAbl8 只将目标包复制到启用组工作区，校验指纹，再于执行前查询 `skills/list`。基线组清单必须为空，启用组必须只有指定名称和路径的 Skill。

兼容字段 `loaded` 仅在[有可靠读取证据](#如何判断去留)时为 `true`，其他情况均为 `null`。单项实验无法预测多个 Skill 同时启用时的相互影响。

SkillAbl8 默认以 `read-only` 沙箱模式运行 Codex。只有检查输出文件（`expect.files`）时才使用 `workspace-write`。Agent 仍有可能读取宿主机上的其他文件。请只运行可信的 Skill 和题集。

本地记录以明文保存在 `~/.skillabl8`。要使用其他目录，可以设置 `SKILLABL8_HOME`，也可以给 `demo`、`try`、`audit`、`eval`、`history` 和 `report` 指定相同的 `--data-dir`。数据目录必须位于 Skill 包之外。

| 文件 | 内容 |
| --- | --- |
| `runs.sqlite3` | 题目、输入文件、验收条件、Skill 路径、候选来源、指纹和实验参数 |
| `<run-id>/trials.jsonl` | 每次执行的回答、指定的输出文件内容、检查结果、耗时、Token 和异常信息 |
| 导出的 HTML | 行动建议、汇总指标、任务 ID、模型和 Skill 名称、实验标识与指纹。省略提示词、原始回答、输入输出文件、错误文本、候选来源和本地路径 |

摘要校验可以发现意外修改。有权限同时改写数据库和原始记录的人也能修改摘要。分享 HTML 前请检查任务 ID 和各项名称是否含有敏感信息。

## 脚本调用

所有子命令都支持 `--json`。通过率和差值使用比例，例如 `delta` 为 `0.125` 表示提升 12.5 个百分点。未知指标为 `null`。

| 退出码 | 含义 |
| --- | --- |
| `0` | 命令正常完成，包括任务答错、表现退步或证据不足 |
| `1` | 实验未完成，或 `try`、`audit` 加 `--run` 或 `--dry-run` 时没有可测项。查看各项状态和已保存报告的 `errors` |
| `2` | 命令错误，包括输入、启动、预检或记录校验失败 |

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
