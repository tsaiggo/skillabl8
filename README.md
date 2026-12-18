# SkillAbl8

**English** · [简体中文](https://github.com/tsaiggo/skillabl8/blob/main/README.zh-CN.md) · [PyPI](https://pypi.org/project/skillabl8/) · [CLI guide](https://github.com/tsaiggo/skillabl8/blob/main/docs/guide.md)

**Should I install this skill? Should I still keep it after a model upgrade?**

SkillAbl8 runs the same tasks on your Codex model with and without one skill. It recommends what to do **for that model**, shows where the skill helped or got in the way, and reports the extra time and tokens. It never installs, disables or removes skills.

| Your decision | Plan with uv | After a completed test |
| --- | --- | --- |
| Try a candidate before installing | `uvx skillabl8 try ./my-skill -m my-model` | Install, skip or review |
| Review installed skills | `uvx skillabl8 audit -m my-model` | Keep, review or consider removal |
| Switch models | `uvx skillabl8 audit --from old-model --to new-model` | See how the benefit changed and what to do on the new model |

These commands **plan only**. Replace the example paths and model IDs with your own. [Review the tasks](#try-a-skill-before-installing) before adding `--run`. If you have an older version cached, run `uvx skillabl8@latest --version` to fetch the latest release.

## See it in action offline

```sh
uvx skillabl8 demo --compare
```

`demo` replays fixed answers offline. Add `--compare` to compare three fictional models on 12 tasks, with three attempts per task in each condition. No Codex installation or API key needed.

![Demo of the ticket-code skill. Pass rates change by +44.4 points on atlas-v1, +8.3 on atlas-v2 and −33.3 on atlas-mini. Each square represents one task.](https://raw.githubusercontent.com/tsaiggo/skillabl8/main/docs/skillabl8-demo.svg)

## Up 8.3 percentage points. Would you keep it?

Look at the middle row. On `atlas-v2`, the pass rate goes from **80.6% to 88.9%**. But three of those little squares are red.

The [ticket routing skill](https://github.com/tsaiggo/skillabl8/blob/main/src/skillabl8/example/ticket-code/SKILL.md) knows that late deliveries go to queue `SHP-2`. Compare two tasks from the third attempt on `atlas-v2`.

| Task | No skill | With `ticket-code` |
| --- | --- | --- |
| A parcel is three days late. Which queue? | ❌ `SHIPPING` | ✅ `SHP-2` |
| Delivery delayed for order NW-51. What's the order ID? | ✅ `NW-51` | ❌ `SHP-2` |

The model picked the right queue twice. Only one question asked for a queue.

<details>
<summary><strong>One more.</strong> Ask for the currency in “Duplicate payment of 15 EUR”. Can you guess which code the model returned?</summary>

The baseline returned `EUR`. With the skill available, the model returned `FIN-4`, the queue for duplicate payments. That's the last red square in the middle row.

You can check all three answers in the file listed under `Evidence` in the terminal. Look for `atlas-v2`, repeat `3`, and the task IDs `late-parcel`, `order-id`, and `currency`.

</details>

Across all 12 tasks, four improved, five tied, and three regressed. Average input tokens rose by 26.6%. The verdict is **inconclusive**. You can inspect the three regressions without running the demo again.

```sh
uvx skillabl8 report --details
uvx skillabl8 report --html comparison.html
```

Open `comparison.html` and choose **atlas-v2 → Regressed → Passes**. The order ID task drops from 3/3 to 2/3.

## Try a skill before installing

Point `try` at a local directory, a `SKILL.md`, or one skill in a public GitHub repository. Try the public ticket routing example from any directory.

```sh
uvx skillabl8 try github:tsaiggo/skillabl8/src/skillabl8/example/ticket-code --save-suite routing.json
```

This downloads a temporary archive and creates a suite without calling a model. The ticket skill yields **three routing tasks and one control**. The control mentions a duplicate payment but asks for a reference ID. The three targets replay answers supplied by the skill. **A perfect replay still gets REVIEW.** Add new cases from your work with independently checked answers to the private `routing.json` file. Keep the file and its copies outside the skill directory.

[Review and pin the candidate](https://github.com/tsaiggo/skillabl8/blob/main/docs/guide.md#try-before-installing) with `--sha256` and reuse your cases with `--suite routing.json`. Only run trusted skills and tasks.

## Can two writing skills take the same test?

**Unreleased.** From the repository root, preview the public cases and replace the example paths with two local skills. These commands make no model calls.

```sh
uv run skillabl8 benchmarks --show writing
uv run skillabl8 audit ./editor-a ./editor-b --benchmark writing --save-plan editors.json
```

Both skills get the same six editing tasks and two controls. Can each one make a repair email clearer **without promising a repair by Friday**? Can it leave a transcript alone? Each skill runs separately against a no-skill baseline. Review the answers blind by hand or with an optional model judge. These ratings inform your choice and keep the automatic recommendation at **review**.

- **Multi-agent & multi-vendor (`--agent`, `--provider`).** Test with Codex CLI (`--agent codex`, default), Claude Code (`--agent claude`), or direct HTTPS APIs (`--agent api`) across OpenAI, Anthropic (`anthropic:...`), Gemini (`gemini:...`), and OpenAI-compatible gateways (`--provider openai-compat --base-url ...`). Judge and generator models also support cross-family vendors and `--retries`.
- **Two-stage blind universal synthesis (`generate --universal`).** Synthesize frozen target/control blind-rubric suites (text or visual) for **any** skill: Stage 1 locally strips `SKILL.md` rules, checklists, and examples into an inspectable `CapabilityBrief` (`--save-brief` / `--brief`); Stage 2 synthesizes independent tasks and outcome-based criteria from ONLY that brief, enforces anti-leakage checks, and plugs directly into `try`, `audit`, `report --review-out`, and cross-family `judge`.
- **Skill iteration diffing (`compare`).** Compare `v1 → v2` of your skill head-to-head on the same suite (`skillabl8 compare ./v1 ./v2 --suite cases.json -m MODEL --run`) using randomized **3-arm shared-baseline triplets** (25% cheaper than running baseline twice) or offline across saved runs (`compare --from-run RUN_V1 --to-run RUN_V2 --html diff.html`), emitting `ship_v2`, `keep_v1`, `retire_both`, or `review` with per-task transitions, trigger-read deltas, and cost changes.
- **Four-state decisions & internalization (`retire`).** In addition to `install`/`keep`, `remove`, and `review`, SkillAbl8 reports `retire` (with `confidence` and `evidence_basis`) when a model already passes ≥85% of targets at baseline with verified reads and no lift—flagging skills the new model has internalized. Calibrated human reviews and non-overlapping cross-family LLM judges can emit confidence-labeled decisions for shared qualitative/visual packs and universal blind suites.
- **External benchmark importers (`import`).** Convert SkillsBench directories, Tessl `evals.json` / `tasks.yaml`, or JSONL evals into cryptographically frozen SkillAbl8 suites (`skillabl8 import ./dataset -o suite.json`).
- **Layer 2 opt-in sandbox (`--sandbox docker|local`).** Run declarative `expect.command` test/build checks (`pytest`, `npm test`, or compiled frontend `capture_html`) inside a hardened, network-disabled Docker container (or sanitized local fallback), keeping offline report verification deterministic. Check availability with `skillabl8 sandbox`.
- **Six primary evaluation tracks (`--track`).** Every discovered skill is classified into one of six mechanism-first tracks (`knowledge`, `workflow`, `visual`, `prose`, `tooling`, `meta`) alongside domain tags, guiding universal blind synthesis, `scan --track` / `audit --track` filtering, internalization-risk expectations, and track tabs in the Web workbench. Try all six tracks offline with `uv run skillabl8 demo --workbench --html workbench.html`.
- **Web Evaluation Workbench, LAN Safe Mode & static showcase (`ui`).** Launch the editorial React + Tailwind Web showcase (`skillabl8 ui`) featuring a **Bidirectional Magpie Ablation Gate** (animated Skill ──► Gate ──► Model pass/retire/block routing), **Model Provider grouping & filtering**, a sortable **Skill Evaluation Leaderboard** (`Avg Lift`, heat-coded model chips, `Tokens Δ`, cross-generation verdicts), **Case Evidence Diff & Eval Suite Browser** (`/api/case` and `/api/suite`), plus a **`Studio`** menu for 3-step **Check Studio** (shared packs, author `evals.json`, two-stage blind universal synthesis with Stage 1 brief preview, live event feed, and cancel), **Compare**, **Runs**, one-click **LLM Judge** & keyboard-accelerated text/visual **Blind Review**, persistent `~/.skillabl8/config.toml` defaults, and Chinese/English + Light/Dark themes. Add `--lan` to share read-only dashboards on your LAN while gating all private evidence and paid controls behind a one-time operator token, or run `skillabl8 ui --export site.html` for a zero-dependency static HTML snapshot.
- **Resilience & opt-in dependencies.** Use `--resume RUN_ID` on `eval`, `--retries N` for transient 429/5xx/timeouts, `--max-tokens N` to cap spend, and `--allow-external` to explicitly opt into testing a skill with detected external/tool dependencies on a reviewed suite. Visual rendering uses isolated CDP pipes on macOS/Linux and loopback WebSocket CDP on Windows.

[Choose and combine benchmarks](https://github.com/tsaiggo/skillabl8/blob/main/docs/guide.md#shared-benchmarks) for local checks, text blind review, or local headless Chromium visual review (`frontend` at 390 px and 1440 px).

## Generate independent cases

**Unreleased.** Run from the repository root with `uv run`. Replace `./csv-helper` with a local skill that converts CSV to JSON while preserving strings.

```sh
uv run skillabl8 generate ./csv-helper --seed 42 -o cases.json
uv run skillabl8 audit ./csv-helper --suite cases.json --save-plan audit.json
```

Both steps run locally without a model. SkillAbl8 builds the answer key from structured records, then writes the CSV that both arms receive. Freeze the suite once and reuse it across models. If you opt into model-assisted generation and test the same model, its scores remain visible but its action is **review**. [Supported skills, scenario families and model overlap](https://github.com/tsaiggo/skillabl8/blob/main/docs/guide.md#generate-independent-cases).

## Try the author's own cases

**Unreleased.** From the repository root, point these commands at a local skill with an `evals.json` file.

```sh
uv run skillabl8 scan ./my-skill --json
uv run skillabl8 try ./my-skill --author-evals --save-suite author.json
```

`scan`, `try` and `audit` summarize available cases without adding trials. Here `--author-evals` saves only the author's cases for review. Their scores show how the skill handles its own examples. Installation and removal advice depends on independent cases. [Run a two-case example, grade answers blind and combine both sources](https://github.com/tsaiggo/skillabl8/blob/main/docs/guide.md#author-evals).

### Optional LLM judge

After a run with open-ended writing, frontend visual, or author cases, set `RUN_ID` to the completed run and `JUDGE_MODEL` to the judge's model ID. Preview the number of calls locally.

```sh
uv run skillabl8 judge "$RUN_ID" -m "$JUDGE_MODEL" --json
```

[Live judging](https://github.com/tsaiggo/skillabl8/blob/main/docs/guide.md#optional-llm-judge) may incur charges. The judge sees both answers twice, in opposite orders. Uncertainty or disagreement leaves the pair for review. Judge scores never change installation or removal advice.

## Which installed skills still help?

Start with an inventory, then replace `./my-skill` with the directory of a skill you want to test.

```sh
uvx skillabl8 audit
uvx skillabl8 audit ./my-skill --save-plan plan.json
uvx skillabl8 audit --plan plan.json --from old-model --to new-model --dry-run
```

The last command uses Codex CLI to check isolation. Each model sees the same questions, once with no skills and once with only the selected skill. A smaller gain on the new model can still mean **keep**. Uncertain evidence means **review**. A **remove** suggestion requires consistent verified regressions and calls for a retest on that model. Improvements on controls alongside target losses trigger a review of the task labels.

Check the plan before spending money. Skills that disable implicit invocation are excluded. SkillAbl8 reports the effect on tasks separately from evidence that a process read `SKILL.md`. It checks the output against the file regardless of length. Codex can still shorten the result before the model sees it.

For `try` and `audit`, live tests require `--run`, model IDs and `CODEX_API_KEY`. For `audit`, also give a directory or a reviewed plan. Live tests send content to the service and can incur charges. Inspect a saved result with `uvx skillabl8 report RUN_ID --details` or export it with `--html report.html`. [How decisions work](https://github.com/tsaiggo/skillabl8/blob/main/docs/guide.md#reading-the-advice).

## Try a custom suite

Start with `uvx skillabl8 scan` in your project. Pick a skill and [write a task suite](https://github.com/tsaiggo/skillabl8/blob/main/docs/guide.md#task-suites) with at least one task where it should help and another where it should stay out of the way.

Could a single line fix the routing mistake? Try adding *“Only return a queue code when the user asks you to route a ticket”* to the skill. Use `eval` with Codex CLI to test changes. Start with a dry run.

```sh
git clone https://github.com/tsaiggo/skillabl8.git
cd skillabl8/src/skillabl8/example
uvx skillabl8 eval ./ticket-code --suite comparison.yaml --model gpt-5.4 --dry-run
```

```text
Baseline   ✓ No skills
Enabled    ✓ ticket-code only
```

`--dry-run` checks what Codex can see and counts the planned trials without calling a model. It can't tell you whether the model will read the skill.

**Ready to run it for real?** Use a trusted skill and suite, choose a model you can access, set `CODEX_API_KEY`, and remove `--dry-run`. Task content goes to the service and API charges may apply. The example schedules 24 Codex executions. To measure an edit, run the suite before and after changing `ticket-code/SKILL.md`.

To test an upgrade, pass `--model` twice with different IDs. Compare the skill's effect on each model. In our demo, for example, the gain shrank from **+44.4** to **+8.3** percentage points between `atlas-v1` and `atlas-v2`.

## Keep exploring

- **Install the CLI** with `uv tool install skillabl8` (Python 3.12+), then run `skillabl8` directly.
- **Read the results** in the [verdict guide](https://github.com/tsaiggo/skillabl8/blob/main/docs/guide.md#verdicts), including why three wins out of three can still be inconclusive.
- **Check the boundaries** of [workspace isolation and local storage](https://github.com/tsaiggo/skillabl8/blob/main/docs/guide.md#isolation-and-privacy) before using private tasks.
- **Contribute** with the [development guide](https://github.com/tsaiggo/skillabl8/blob/main/docs/guide.md#development) or [open an issue](https://github.com/tsaiggo/skillabl8/issues).
