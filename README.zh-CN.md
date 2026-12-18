# SkillAbl8

[English](README.md) · **简体中文** · [PyPI](https://pypi.org/project/skillabl8/) · [命令行指南](docs/guide.zh-CN.md)

**用现在的模型，这个 Skill 值得装吗？换了模型，还值得留吗？**

SkillAbl8 让同一个 Codex 模型把同一道题做两遍。一遍不给任何 Skill，另一遍只给你想测的那一个。它会**按模型给出行动建议**，展示哪些题答得更好、哪些题退步了，以及耗时和 Token 用量的变化。工具不会自动安装、停用或卸载 Skill。

| 你想判断什么 | 用 uv 生成计划 | 完成实测后能看到什么 |
| --- | --- | --- |
| 新发现的 Skill 值得装吗？ | `uvx skillabl8 try ./my-skill -m my-model` | 建议安装、暂缓安装或复查 |
| 已装的 Skill 还值得留吗？ | `uvx skillabl8 audit -m my-model` | 建议保留、复查或考虑移除 |
| 换模型后还需要它吗？ | `uvx skillabl8 audit --from old-model --to new-model` | 收益变化和针对新模型的建议 |

以上命令**只生成计划**。请替换示例路径和模型 ID，[检查题目](#安装之前先试试)后再加 `--run`。如果本机缓存了旧版，可用 `uvx skillabl8@latest --version` 获取最新版。

## 先看一个离线示例

```sh
uvx skillabl8 demo --compare
```

`demo` 离线回放预设的模拟回答。加上 `--compare`，就能并排看三个虚构模型做同一组 12 道题的表现，每道题在两种条件下各答 3 次。无需安装 Codex，也不需要 API 密钥。

![工单分流 Skill 演示。三个模型的通过率分别变化了 +44.4、+8.3 和 −33.3 个百分点。每个方格代表一道题，加号表示改善，圆点表示持平，减号表示退步。](docs/skillabl8-demo.svg)

## 通过率涨了 8.3 个百分点，这个 Skill 留不留？

看中间那行。`atlas-v2` 的通过率从 **80.6% 涨到了 88.9%**，怎么还有三个红格子？

[工单分流 Skill](src/skillabl8/example/ticket-code/SKILL.md) 会把配送延误归到 `SHP-2` 队列。看看第 3 轮里的两道题。

| 你问的问题 | 不给 Skill | 只给 `ticket-code` |
| --- | --- | --- |
| 包裹晚了三天，该转到哪个队列？ | ❌ `SHIPPING` | ✅ `SHP-2` |
| 订单 NW-51 配送延误了，订单号是多少？ | ✅ `NW-51` | ❌ `SHP-2` |

两次都给了正确的队列代码。可只有第一题在问队列。

<details>
<summary><strong>再猜一道。</strong>让它提取「重复扣款 15 EUR」里的货币代码，它会答什么？</summary>

没给 Skill 时，模型答的是 `EUR`。给了 Skill，它答的是 `FIN-4`，负责处理重复扣款的队列。这就是中间那行的最后一个红格子。

想核对原始回答，打开终端底部 `Evidence` 指向的文件，找 `atlas-v2` 第 3 次执行的 `late-parcel`、`order-id` 和 `currency` 三道题。

</details>

12 道题里，4 道改善，5 道持平，3 道退步。平均输入 Token 还多了 26.6%。报告给出的结论是 **证据不足（inconclusive）**。想看看具体哪三道题退步了，可以直接查这次演示的记录。

```sh
uvx skillabl8 report --details
uvx skillabl8 report --html comparison.html
```

在浏览器里打开 `comparison.html`，依次选 **atlas-v2 → Regressed → Passes**。你会看到，提取订单号这道题从 3 次全对变成了只对 2 次。

## 安装之前先试试

`try` 接受本地目录、`SKILL.md`，也可以直接指定公开 GitHub 仓库里的某个 Skill。在任意目录都能试用下面的工单分流示例。

```sh
uvx skillabl8 try github:tsaiggo/skillabl8/src/skillabl8/example/ticket-code --save-suite routing.json
```

这条命令会临时下载仓库压缩包并生成题集，不调用模型。工单示例会生成 **3 道分流题和 1 道干扰题**。干扰题也提到重复付款，但只要求提取编号。分流题的答案来自 Skill 自己，**即使回放全部答对，也只建议复查**。请在私有文件 `routing.json` 里补充工作中新遇到的案例，独立核对答案。题集及其副本都要放在 Skill 目录外。

用 `--sha256` [锁定已检查的候选版本](docs/guide.zh-CN.md#安装前试用)，再用 `--suite routing.json` 复用题目。请只运行可信的 Skill 和题集。

## 两个写作 Skill，能做同一套题吗？

**开发版功能，尚未发布。** 在源码仓库根目录预览公共题库，再把示例路径换成两个本地 Skill。以下命令都不调用模型。

```sh
uv run skillabl8 benchmarks --show writing
uv run skillabl8 audit ./editor-a ./editor-b --benchmark writing --save-plan editors.json
```

两个 Skill 各做相同的 6 道改写题和 2 道干扰题。改客服邮件时，能不能把「周五前告知进度」说清楚，**又不承诺周五修好**？要求照录原话时，能不能忍住不改？每个 Skill 分别与无 Skill 的基线对照。你可以亲自盲评，也可以请模型裁判。写作评分供你判断，自动建议仍是**复查**。

- **多 Agent 与多厂商模型（`--agent`、`--provider`）。** 支持 Codex CLI（默认 `--agent codex`）、Claude Code（`--agent claude`）以及直连多厂商 API（`--agent api`），覆盖 OpenAI、Anthropic（`anthropic:...`）、Gemini（`gemini:...`）及 OpenAI 兼容网关（`--provider openai-compat --base-url ...`）；裁判与出题引擎同样支持跨家族异构模型与 `--retries`。
- **两阶段盲出题引擎（`generate --universal`）。** 支持为**任意 Skill**合成冻结的独立盲评题集（支持文本与视觉模态）：Stage 1 在本地剥离 `SKILL.md` 正文解法、规则清单和示例，生成可审阅/编辑的 `CapabilityBrief`（`--save-brief` / `--brief`）；Stage 2 仅依据该能力摘要盲合成目标题、干扰题与结果导向评分标准，通过反泄露校验后直接接入 `try`、`audit`、盲评表和跨家族 `judge`。
- **Skill 迭代对比（`compare`）。** 面向 Skill 作者验证 `v1 → v2` 改动究竟是正向收益还是退步：支持单命令三臂共享基线实测（`skillabl8 compare ./v1 ./v2 --suite cases.json -m MODEL --run`，比跑两次基线节省 25% 费用并消除基线漂移）以及离线对比历史记录（`compare --from-run RUN_V1 --to-run RUN_V2 --html diff.html`），输出 `ship_v2`、`keep_v1`、`retire_both` 或 `review` 及逐题迁移、触发读取率与 Token/耗时变化。
- **四态结论与「已内化冗余（`retire`）」。** 除 `install`/`keep`、`remove`、`review` 外，当模型基线通过率已 ≥85%、完整读取 Skill 且无增益时，明确给出 `retire`（附 `confidence` 与 `evidence_basis`），直指已被新模型内化的 Skill；公共主观/视觉题及盲合成题经人工盲评或无重合跨家族裁判完整评分后，也可产出带置信度标签的建议。
- **外部评测集导入（`import`）。** 一键将 SkillsBench 目录、Tessl `evals.json`/`tasks.yaml` 或通用 JSONL 评测集导入为带校验和的 SkillAbl8 冻结题集（`skillabl8 import ./dataset -o suite.json`）。
- **Layer 2 可选隔离沙箱（`--sandbox docker|local`）。** 支持通过声明式 `expect.command` 在断网加固的 Docker 容器（或脱敏环境变量的本机临时目录）中运行 `pytest`/`npm test` 与多文件前端构建产物（`capture_html`），离线查看报告时无需重跑容器；用 `skillabl8 sandbox` 查看环境就绪度。
- **六大评测主赛道分类（`--track`）。** 按能力本质将每个 Skill 自动归类为 6 大主赛道（`knowledge` 知识规范、`workflow` 工程流程、`visual` 视觉审美、`prose` 文风写作、`tooling` 工具集成、`meta` 元能力与路由）叠加领域多标签，贯通 `scan --track`、`audit --track`、两阶段盲出题（按赛道定制题型与干扰题）以及 Web 工作台赛道切换；运行 `uv run skillabl8 demo --workbench --html workbench.html` 可离线一键体验完整六赛道矩阵。
- **Web 评测展示台、局域网安全模式与静态导出（`ui`）。** 运行 `skillabl8 ui` 启动全新 React + Tailwind 评测展示台，内置**双向 Magpie Ablation Gate 动画流**（Skill ──► Ablation Gate ──► Model 的 PASS / RETIRE / BLOCK 路由可视化）、**按 Model Provider 分类与动态筛选**、可排序的 **Skill Evaluation Leaderboard 实证榜单**（`Avg Lift`、模型热力标签、`Tokens Δ` 与跨代结论）、**案例证据对比抽屉与完整测试集浏览器**（`/api/case` 与 `/api/suite`），以及收纳在 **`Studio`** 菜单内的三步式 **Check Studio**（支持公共题包、作者自带 `evals.json`、两阶段盲合成免费预览与取消运行）、**Compare**、**Runs**、一键 **LLM Judge** 与带快捷键的文本/视觉 **盲评工作室**、`~/.skillabl8/config.toml` 默认配置持久化及中英文/深浅色切换。加上 `--lan` 即可在局域网开放只读看板（私有证据与所有计费操作均受一次性操作员 Token 保护），或运行 `skillabl8 ui --export site.html` 导出零依赖单文件静态站点。
- **实测容错与显式依赖确认。** `eval --resume RUN_ID` 支持复用已完成配对断点续跑，`--retries N` 仅对 429/5xx/超时退避重试，`--max-tokens N` 控制 Token 上限，`--allow-external` 支持对带外部/工具声明的 Skill 显式确认后评测；视觉渲染同时支持 macOS/Linux 管道与 Windows 回环 CDP。

[按能力选择和组合题库](docs/guide.zh-CN.md#公共基准题库)，查看哪些能自动判分、哪些走文本盲评，以及哪些通过本地隔离无头浏览器渲染 390 px / 1440 px 截图进行视觉盲评（`frontend`）。

## 生成独立题集

**开发版功能，尚未发布。** 在源码仓库根目录用 `uv run` 运行。请把 `./csv-helper` 换成本地将 CSV 转成 JSON、保留字符串的 Skill 目录。

```sh
uv run skillabl8 generate ./csv-helper --seed 42 -o cases.json
uv run skillabl8 audit ./csv-helper --suite cases.json --save-plan audit.json
```

这两步都在本地完成，不调用模型。SkillAbl8 先用结构化记录确定答案，再生成两组都能看到的 CSV。冻结一次题集，就能用同一份题比较不同模型。如果选择模型辅助出题，恰好又测了这个模型，报告会保留它的分数，建议限定为**复查**。[查看适用范围、同类题计票和同模型限制](docs/guide.zh-CN.md#生成独立题集)。

## 试试作者自带的题

**开发版功能，尚未发布。** 在源码仓库根目录运行，把 `./my-skill` 换成带有 `evals.json` 的本地 Skill。

```sh
uv run skillabl8 scan ./my-skill --json
uv run skillabl8 try ./my-skill --author-evals --save-suite author.json
```

`scan`、`try` 和 `audit` 默认汇总发现的作者题，不增加执行次数。上例的 `--author-evals` 单独保存作者题供审阅。分数反映 Skill 在作者示例上的表现，安装和移除建议仍以独立题为依据。[跑通两道示例题、盲评回答、合并两类题集](docs/guide.zh-CN.md#作者题集)。

### 可选的模型裁判

完成含开放式写作题、前端视觉题或作者题的实验后，把 `RUN_ID` 设为实验 ID，`JUDGE_MODEL` 设为裁判模型 ID。先在本地预览调用次数。

```sh
uv run skillabl8 judge "$RUN_ID" -m "$JUDGE_MODEL" --json
```

[正式调用模型裁判](docs/guide.zh-CN.md#可选的模型裁判)可能产生费用。裁判会按相反顺序各看一次两份回答。有分歧或不确定时，整对回答留待复核。裁判评分不改变安装或移除建议。

## 换模型后，哪些 Skill 还值得留？

先查看本地清单，再把 `./my-skill` 换成要测的 Skill 目录。

```sh
uvx skillabl8 audit
uvx skillabl8 audit ./my-skill --save-plan plan.json
uvx skillabl8 audit --plan plan.json --from old-model --to new-model --dry-run
```

最后一条命令用 Codex CLI 检查隔离情况。正式评测时，新旧模型各自做同一套题，分别比较没有 Skill 和只启用目标 Skill 的表现。新模型上的收益变小，仍可能值得**保留**。证据不足时建议**复查**。只有在持续退步且读取证据充分时，才会建议考虑**移除**，并提示先在该模型上复测。目标题退步、干扰题却有改善时，建议先检查题目分组。

付费前请先看计划。禁止隐式调用的 Skill 会被跳过。SkillAbl8 分开展示任务效果和进程读取证据。无论 `SKILL.md` 多长，都会用文件原文核对进程输出。即使两者完全一致，Codex 仍可能在发给模型前截断内容。

`try` 和 `audit` 只有加上 `--run`、指定模型并设置 `CODEX_API_KEY` 才会调用模型。`audit` 还要求指定目录或已审阅的计划。真实评测会向服务端发送内容，可能产生费用。用 `uvx skillabl8 report RUN_ID --details` 检查记录，或加 `--html report.html` 导出报告。[查看判断依据](docs/guide.zh-CN.md#如何判断去留)。

## 换成自己的题集

在项目目录运行 `uvx skillabl8 scan`，从已安装的 Skill 里挑一个，给它[写一份题集](docs/guide.zh-CN.md#编写题集)。写题时想一想，**什么时候希望它帮忙？什么时候希望它别插手？**

比如，给刚才的 Skill 加一句「只有用户明确要求分流时，才返回队列代码」，能减少误判吗？要测改动，用 `eval`。装好 Codex CLI 后，先预检两组环境。

```sh
git clone https://github.com/tsaiggo/skillabl8.git
cd skillabl8/src/skillabl8/example
uvx skillabl8 eval ./ticket-code --suite comparison.yaml --model gpt-5.4 --dry-run
```

```text
Baseline   ✓ No skills
Enabled    ✓ ticket-code only
```

`--dry-run` 会核对两组环境里 Codex 能看到哪些 Skill，并计算执行次数。预检不调用模型，也无法证明模型实际读取了 Skill。

**准备正式评测时**，请确认 Skill 和题集可信，换成账号可用的模型 ID，设置 `CODEX_API_KEY`，再去掉 `--dry-run`。真实评测会向服务端发送任务内容，可能产生 API 费用。上例会安排 24 次 Codex 执行。要判断那句话有没有用，在修改 `ticket-code/SKILL.md` 前后各跑一次相同的题集。

比较升级前后的收益时，用两次 `--model` 指定新旧模型，看同一个 Skill 分别让它们多答对了多少题。在演示里，从 `atlas-v1` 换到 `atlas-v2` 后，Skill 带来的通过率提升从 44.4 个百分点缩小到了 8.3 个百分点。

## 继续探索

- **安装到本机**　运行 `uv tool install skillabl8`（Python 3.12+），以后就可以直接用 `skillabl8`。
- **读懂结果**　[为什么三道题全胜，结论仍是证据不足？](docs/guide.zh-CN.md#判断收益)
- **用自己的数据**　先了解[工作区怎样隔离、哪些记录会留在本机](docs/guide.zh-CN.md#隔离与隐私)。
- **参与开发**　查看[开发指南](docs/guide.zh-CN.md#开发验证)，或[提交问题](https://github.com/tsaiggo/skillabl8/issues)。
