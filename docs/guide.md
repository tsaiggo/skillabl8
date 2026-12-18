# SkillAbl8 CLI guide

[Home](../README.md) · **English** · [简体中文](guide.zh-CN.md)

Each pair runs the same task twice on the same model. The **baseline** has no skills available. The **enabled** workspace has only the skill you selected. SkillAbl8 leaves your installed skills untouched.

| Command | Needs Codex CLI | Calls a model | Saves a run |
| --- | --- | --- | --- |
| [`demo`](#offline-demo) | No | No | Yes, simulated |
| [`scan`](#skill-discovery) | No | No | No |
| [`benchmarks`](#shared-benchmarks) (unreleased) | No | No | No |
| [`generate`](#generate-independent-cases) (unreleased) | No | No | Optional private suite |
| `generate --generator MODEL --run -o FILE` (unreleased) | No | Yes, charges may apply | Private suite only |
| `generate --universal` (unreleased) | No | Only with `--run` | Optional Stage 1 brief or frozen blind suite |
| [`compare`](#compare-skill-versions) (unreleased) | Only for live `--dry-run`/`--run` | Only with `--run` | Two linked runs (`v1` & `v2`), optional HTML diff |
| [`import`](#import-external-benchmarks) (unreleased) | No | No | Optional frozen private suite |
| [`sandbox`](#layer-2-execution-sandbox) (unreleased) | No | No | No |
| [`ui`](#web-evaluation-workbench) (unreleased) | No | No | Optional saved blind reviews or static HTML site |
| [`try`](#try-before-installing) | No | No | Only an optional private suite. GitHub sources require a download |
| `try --dry-run` | Yes | No | No |
| `try --run` | Yes | Yes, charges may apply | One candidate run |
| [`audit`](#local-skill-audit) | No | No | Only an optional private plan |
| `audit --dry-run` | Yes | No | No |
| `audit --run` | Yes | Yes, charges may apply | One run per tested skill |
| [`eval --dry-run`](#preflight) | Yes | No | No |
| [`eval`](#live-evaluation) | Yes | Yes, charges may apply | Yes |
| [`history` and `report`](#reports) | No | No | No |
| [`report --review-out` / `--review-in`](#blind-review) (unreleased) | No | No | Private sheet only |
| [`judge RUN_ID -m MODEL`](#optional-llm-judge) (unreleased) | No | No | Preview only |
| `judge RUN_ID -m MODEL --run -o FILE` (unreleased) | No | Yes, charges may apply | Private judge file only |
| `report RUN_ID --judge-in FILE` (unreleased) | No | No | No, optional HTML |

## Installation

The CLI requires Python 3.12+. Use uv to run the published package on demand.

```sh
uvx skillabl8 --version
uvx skillabl8 eval --help
```

To try the latest code from GitHub, run `uvx --from git+https://github.com/tsaiggo/skillabl8.git skillabl8 demo --compare`.

For a persistent installation, run `uv tool install skillabl8`. With uv's tool directory on your `PATH`, replace `uvx skillabl8` with `skillabl8` in the examples.

## Offline demo

```sh
uvx skillabl8 demo
uvx skillabl8 demo --compare
uv run skillabl8 demo --workbench --html workbench.html
```

`demo` uses fixed responses for three tasks. `--compare` switches to [12 tasks](../src/skillabl8/example/comparison.yaml), three fictional models, and three pairs per task per model. That's 216 simulated trials. `--workbench` populates all six evaluation tracks (`knowledge`, `workflow`, `visual`, `prose`, `tooling`, `meta`) plus a `v1 → v2` comparison pair across four fictional models from two providers (`Atlas` and `Orion`) so you can inspect the full Magpie Gate, provider grouping, and Skill Evaluation Leaderboard offline with `skillabl8 ui` or `--html`. The demo runs offline once the dependencies are installed. Timing reflects the local simulation. Token counts in the comparison are synthetic.

## Skill discovery

Run `uvx skillabl8 scan` in your project to list names, paths, and package fingerprints. By default it searches two sets of locations.

- `.agents/skills` and `.codex/skills` in the current directory and each parent up to the Git root. Outside a repository, only the current directory contributes project locations.
- `~/.agents/skills` and `$CODEX_HOME/skills` (usually `~/.codex/skills`).

To follow the rest of this guide with the [ticket routing skill](../src/skillabl8/example/ticket-code/SKILL.md), run the commands from the repository root. If you already have a checkout, skip the first two lines.

```sh
git clone https://github.com/tsaiggo/skillabl8.git
cd skillabl8
uvx skillabl8 scan src/skillabl8/example
```

A custom directory applies only to that scan. `eval` accepts a unique name, directory, or path to `SKILL.md`. Use a path for duplicate names and skills outside the default locations. The scanner deduplicates aliases and warns when it skips packages with invalid metadata, internal symlinks, or special files.

## Try before installing

Start with a local directory or its `SKILL.md`. You can also give the exact directory in a public repository using `github:owner/repo[/path/to/skill][@ref]`. SkillAbl8 never installs or uninstalls a skill.

```sh
uvx skillabl8 try src/skillabl8/example/ticket-code
candidate=github:tsaiggo/skillabl8/src/skillabl8/example/ticket-code
uvx skillabl8 try "$candidate" --save-suite routing.json
```

A GitHub plan downloads a ZIP from GitHub without authentication, stages the selected package temporarily and removes it on exit. The default ref is `HEAD`. Append a commit SHA for a stable revision. Downloads are limited to 16 MiB and 10,000 entries. A selected GitHub package can contain up to 512 files and 8 MiB, including a `SKILL.md` of at most 256 KiB. Links and special files in the selected package are rejected. Use a local copy for private repositories.

Review the skill and the private JSON file before continuing. The example generates three targets and a control. Add independent cases that reflect your work. For `needs_suite`, supply a [custom suite](#task-suites) with at least one target and one control. A suite cannot override an unsupported runtime dependency. Set `SKILL_HASH` to the full SHA-256 printed for the reviewed package and `MODEL` to an accessible model ID.

```sh
uvx skillabl8 try "$candidate" --suite routing.json --sha256 "$SKILL_HASH" -m "$MODEL" --dry-run
```

Each invocation downloads the candidate again. The optional `--sha256` stops a changed package before Codex runs. Preflight checks what Codex can discover. To run a **potentially billable** test, set `CODEX_API_KEY` and replace `--dry-run` with `--run`. Use trusted skills only and review the [isolation limits](#isolation-and-privacy) first. The [execution limit](#local-skill-audit) also applies to `try`.

## Shared benchmarks

**Unreleased.** Use `uv run skillabl8` from the repository root throughout this workflow. The catalog works offline after setup. Replace the example skill directories with your own. Use `--show PACK` to inspect the fixed tasks and grading criteria before choosing.

```sh
uv run skillabl8 benchmarks
uv run skillabl8 benchmarks --show frontend --json
uv run skillabl8 scan ./unslop --json
uv run skillabl8 try ./unslop --benchmark auto --save-suite proposed.json
```

In `scan --json`, every skill includes a primary evaluation `track` (`knowledge`, `workflow`, `visual`, `prose`, `tooling`, or `meta`), all matching `tracks`, fine-grained `capabilities`, and `suggested_benchmarks`. Use `--track TRACK` on `scan` or `audit` to focus on one category (for example, `skillabl8 audit --track knowledge` to review fast-internalizing framework guidelines after a model upgrade). Automatic benchmark selection requires `--benchmark auto` and cannot be combined with named packs. If no suitable pack is available, inspect the reason. SkillAbl8 will not silently switch to the skill's examples.

| Pack | What it tests | How to grade |
| --- | --- | --- |
| `csv` | CSV to JSON with string values | Local JSON check |
| `review`, `refactor` | Diagnose a Python defect or make a specified edit | Local checks |
| `test_design`, `property` | Select failing inputs or a regression property | Local checks |
| `writing` | Six editing tasks and two controls against unnecessary edits | Blind review |
| `humanizing` | Two extra rewrites that preserve voice and facts. Requires `writing` | Blind review |
| `frontend` | Three web design briefs and one control | Visual review (390 px & 1440 px screenshots) |

For two similar skills, name the same pack explicitly. Each gets a separate comparison against the no-skill baseline. At one repeat, the first plan schedules 32 Codex executions per model (2 skills × 8 tasks × 2 arms). Repeat `--benchmark` to combine packs. For a skill like Unslop, the second example adds a diary and a neighborhood invitation to the shared writing tasks.

```sh
uv run skillabl8 audit ./unslop ./editor --benchmark writing --save-plan editors.json
uv run skillabl8 try ./unslop --benchmark writing --benchmark humanizing --save-suite prose.json
```

- **Freeze the comparison.** Keep the files outside the skills. The suite maps each public task to a pack in `benchmark.assignments` and stores blind criteria and control flags in `benchmark.rubrics`. Compare `benchmark.checksum` across suites to verify the same public tasks and criteria. Optional `--author-evals` appends [author cases](#author-evals) outside that checksum.
- **Reuse a reviewed file.** Replace the selection flags with `--plan editors.json` on `audit` or `--suite prose.json` on `try`. Do not combine `--benchmark` with `--plan` or `--suite`. [Generated suites](#generate-independent-cases) remain tied to the original skill.
- **Read the evidence.** After a [live audit](#local-skill-audit), inspect `benchmark_results[model][pack].targets` and `.controls` in `report RUN_ID --json`. Open-ended pairs stay pending until [human review](#blind-review) or an [optional model judge](#optional-llm-judge). Pending pairs are ungraded. Once all pairs on a shared qualitative or visual benchmark are graded by human blind review (`--review-in`) or a complete non-overlapping cross-family LLM judge (`--judge-in`), SkillAbl8 emits a confidence-labeled recommendation (`medium` for ≥6 targets, `low` for 3–5 targets) alongside `evidence_basis`. Author-only suites and same-model judge overlaps stay at `review`.
- **Visual rendering (`frontend`).** Design skills without external runtime dependencies (or explicitly opted in with `--allow-external`) can run `--benchmark frontend` (or `--benchmark auto`). Candidate HTML is never executed during agent trials. When you export a blind review sheet (`--review-out`) or run the optional LLM judge (`judge --run`), SkillAbl8 renders each self-contained HTML response locally in an isolated, script-disabled, network-blocked headless Chromium browser (auto-detected or configured via `SKILLABL8_BROWSER`; using zero-port `--remote-debugging-pipe` on POSIX and loopback `127.0.0.1` CDP WebSocket on Windows) at `390×844` and `1440×900`, capturing PNG screenshots and layout diagnostics (horizontal overflow, clipping, overlaps, and blocked external requests). Selecting a pack never bypasses `allow_implicit_invocation: false`.

Public packs use the same English prompts across skills. Automatic selection of the writing pack requires an editing signal. For a skill that only drafts prose, explicitly select `--benchmark writing` after reviewing the fit.

Store exports outside the skill. Planning checks for public task IDs in bundled files, including renamed copies. That check cannot rule out paraphrased examples or prior model exposure. For a high-impact decision, confirm the result on fresh, independently checked tasks. In the JSON breakdown, `target_reads` and `control_reads` count enabled-arm process reads for completed pairs, including pending reviews. They cannot establish whether the model used the instructions.

## Generate independent cases

**Unreleased.** Use `uv run skillabl8` from the repository root for generation and for every command that reads the frozen suite, plan or resulting run. The current PyPI release predates this format.

Use a skill directory, its `SKILL.md`, or a [public GitHub source](#try-before-installing). With a local source, the following example runs offline after dependencies are installed. Replace `./csv-helper` with your own CSV-to-JSON skill.

```sh
skill=./csv-helper
uv run skillabl8 generate "$skill" --seed 42 --cases 24 --json
uv run skillabl8 generate "$skill" --seed 42 --cases 24 -o cases.json
uv run skillabl8 try "$skill" --suite cases.json
uv run skillabl8 audit "$skill" --suite cases.json --save-plan audit.json
```

Without `-o`, inspect the preview. `--json` prints a summary. Use `-o FILE` or `--output DIR` to freeze a version 1 suite with its answer key and `generation` metadata. A directory gets `suite.json`. Keep the suite outside the skill package. The CLI creates a private file (mode `0600`) and refuses to overwrite it. Check the tasks before testing. Regenerate to change the tasks or skill package. The checksum detects accidental edits.

For skills with multiple automatic checks, `generate --profile` selects one matching ability. A property-testing skill may support both `property` and `test_design`. Use `uv run skillabl8 generate ./bug-to-property-test --profile test_design --seed 42` to preview regression input selection. The other supported profiles are `csv`, `review` and `refactor`. The profile determines the task type. The generated suite stays bound to the skill fingerprint.

### How the answers are checked

| Skill | What the suite checks |
| --- | --- |
| CSV to JSON | Start with string records, encode CSV and check the round trip. A correct JSON answer must preserve the header keys and field values. The grader must reject a known faulty conversion. |
| Property-based tests, such as `bug-to-property-test` | Select a property that accepts every corrected result and catches every faulty result in a bounded input domain. This tests property selection only. |
| Code review, refactoring and general test design | Select and freeze exercises from the existing local bank. Model-assisted generation is unavailable for this bank. |

The two dynamic generators default to eight scenario families and two controls. `--cases` accepts 3–50 tasks, including both controls. Each invocation picks a fresh seed unless you supply `--seed`. Reuse the printed seed to reproduce local cases on the same version. For model-assisted cases, reuse the actual file. If the CLI cannot verify answers independently, supply a [reviewed suite](#task-suites).

The 24 tasks above give 22 targets and two controls. Several inputs with quoted commas can expose different mistakes, but **one family gets one vote** in the sign test. Inspect `generation.families` and the grouped `assessments[model].decision_targets` when variants share a family. Skill read counts still cover individual completed pairs. A family label alone cannot prove independence.

### Optional model suggestions

Set `GENERATOR` to an accessible model ID. Without `--run`, `--generator` only previews the plan. The following command **may incur charges**. It uses `CODEX_API_KEY` to call the OpenAI Responses API directly.

```sh
uv run skillabl8 generate "$skill" --generator "$GENERATOR" --run -o suggested.json
```

The generator receives a built-in capability description, scenario families and parameter constraints. The skill body, original examples and answer key stay local during generation. The model can propose scenario parameters. Local code validates them and computes the answers. It never accepts a model-supplied answer key or executes generated code.

**If the same model suggests and solves the cases**, it may favor familiar inputs or overlook its own weak spots. The report records both the requested generator ID (`generator_model`) and the ID returned by the API (`resolved_model`). A match to either keeps the scores but forces `review` for that model and any upgrade involving it. The other model keeps its own assessment. ID matching cannot recognize every alias, and a different ID cannot guarantee independence. Confirm the result on fresh local cases or independently labeled tasks held out from tuning.

### Two-stage blind universal synthesis

For arbitrary skills that do not match a fixed local oracle (`csv`, `property`, `review`, `refactor`, `test_design`), use `--universal` to synthesize a frozen blind-rubric suite (`oracle: blind_rubric`) with target and control tasks:

```sh
# Stage 1 (free, offline): strip SKILL.md rules/examples into an inspectable CapabilityBrief
uv run skillabl8 generate ./my-skill --universal --save-brief brief.json

# Stage 2 (paid): synthesize independent tasks & outcome rubrics from ONLY the brief
uv run skillabl8 generate ./my-skill --universal --brief brief.json \
  --generator anthropic:claude-sonnet-4-5 --retries 2 --run -o universal.json

# Run with try / audit / eval / compare, then grade via --review-out/--review-in or cross-family judge
uv run skillabl8 try ./my-skill --suite universal.json -m gpt-5.4 --dry-run
```

- **Stage 1 blinding.** By default (`local_stripped`), Stage 1 reads only the sanitized description, capability tags, and non-instructional headings—never `SKILL.md` rules, code blocks, checklists, or examples (`blinded_from: ["skill_body", "examples", "bundled_evals"]`). Pass `--extract-model MODEL` if you want an optional Stage 1 LLM abstractor (still sanitized locally before Stage 2).
- **Stage 2 anti-leakage & multi-vendor.** Stage 2 supports `--provider openai|anthropic|gemini|openai-compat`, `--base-url`, `--retries`, and `--modality auto|text|visual` (assigning 390×844 and 1440×900 visual viewports to targets when visual). Synthesized prompts referencing `SKILL.md`, the skill name, or replaying documented examples are rejected locally before saving.
- **Overlap guards.** If the tested model or LLM judge matches the universal generator model (`generator_model` or `resolved_model`), recommendations are forced to `review`.

### Reuse the frozen suite

Use `audit DIR --suite FILE` for one local skill. The saved plan above embeds the suite. Set the model IDs and check both workspaces with Codex CLI before paying for an evaluation.

```sh
uv run skillabl8 eval "$skill" --suite cases.json -m "$NEW_MODEL" --dry-run
uv run skillabl8 audit --plan audit.json --from "$OLD_MODEL" --to "$NEW_MODEL" --dry-run
```

For a live audit, review the [privacy limits](#isolation-and-privacy), set `CODEX_API_KEY` and replace the final `--dry-run` with `--run`. Read the result with `uv run skillabl8 report RUN_ID --details`. Reusing the saved suite avoids another generator call.

## Author evals

**Unreleased.** Run these examples from the repository root. `scan`, `try` and `audit` summarize available author cases under `author_evals` by default. Discovery adds no trials or model charges. Select the cases with `--author-evals` on `try` or `audit`. The [generate command](#generate-independent-cases) still creates independent cases only.

### Two cases to try offline

This temporary skill has one exact JSON check and one open-ended question for a human or [model judge](#optional-llm-judge). The suite and plan each contain only those two cases.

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

Use the same shell to reuse the saved suite or audit plan **without** `--author-evals`. The first two commands preview the author cases. The last two build a mixed plan with ten independent tasks and two author cases. All four commands run locally without a model.

```sh
uv run skillabl8 try "$skill" --suite "$work/author.json"
uv run skillabl8 audit --plan "$work/reviewed.json" --from old-model --to new-model
uv run skillabl8 generate "$skill" --seed 42 -o "$work/independent.json"
uv run skillabl8 audit "$skill" --suite "$work/independent.json" --author-evals --save-plan "$work/mixed.json"
```

At one repeat, the mixed plan schedules 24 Codex executions per model. Author cases are **descriptive only**. An author-only run yields `review` even if every answer passes. In a mixed run the main scores and recommendations use the independent suite. Check `author_results[model]` for scored, pending and incomplete pairs and any known generator overlap. A matching input across the two sources blocks the merge.

To combine author cases with a [fixed public pack](#shared-benchmarks), use the same temporary skill. These files share the same `benchmark.checksum`. The second also contains the two author cases.

```sh
uv run skillabl8 try "$skill" --benchmark csv --save-suite "$work/public.json"
uv run skillabl8 try "$skill" --benchmark csv --author-evals --save-suite "$work/combined.json"
```

### Where cases come from

The private suite retains declared `split`, `generator_model` or `provenance.model` and short attribution notes such as `provenance.blinded_from`. The report counts declared tune and holdout cases. A null `generator_overlap` means some generator IDs are unknown and no match was detected. Author labels are self-reported.

- Inside the skill, SkillAbl8 looks for `evals/evals.json` and `evals.json`. For `repo/skills/<slug>`, it also checks `repo/evals/<name>/evals.json` and `repo/evals/<name>/<suite>/evals.json`. Both `<name>` and `skill_name` must match the `name` in `SKILL.md`. A GitHub candidate uses the same downloaded archive. Discovery never searches upstream for missing files.
- Declare inputs in the case's `files` list, for example `["fixtures/orders.csv"]`. Only supported UTF-8 data files under `files/` or `fixtures/` beside the dataset are eligible. Links, executable files and reserved names are rejected. Check `skipped` for unusable or duplicate cases.
- Only explicit `expect.answer`, `expect.json_equals` and `expect.python_ast` checks grade locally during the run. Without them, `expected_output`, `expectations` and `assertions` supply private review criteria. SkillAbl8 never runs an author's grading scripts. Author cases test responses only. They cannot verify external tools, services or other runtime dependencies.

### Blind review

Use this workflow for open-ended author cases, [writing benchmarks](#shared-benchmarks), or [frontend visual benchmarks](#shared-benchmarks). For the two-editor plan, substitute `editors.json` for `"$work/reviewed.json"`. Set `work=$(mktemp -d)` for each skill's review sheet and use its own run ID.

**Live runs send content to the model service and may incur charges.** Inspect the skill, inputs and plan first. Use only trusted material. Install Codex CLI and set `CODEX_API_KEY` and `MODEL` to your key and an accessible model ID. To test an upgrade, replace `-m "$MODEL"` with `--from "$OLD_MODEL" --to "$NEW_MODEL"`. You can also run directly with `uv run skillabl8 audit "$skill" --author-evals -m "$MODEL" --run`.

```sh
uv run skillabl8 audit --plan "$work/reviewed.json" -m "$MODEL" --run
```

Set `RUN_ID` to the completed run's ID. Export a new private file outside the skill. It contains prompts, inputs, criteria and verbatim answers. Model and arm labels are hidden, but the text may identify them. For runs containing `frontend` visual tasks, this also renders screenshots locally and writes a companion private offline gallery (`blind.visual.html`, mode `0600`) with side-by-side 390 px / 1440 px screenshots, layout diagnostics, and a button to download the filled JSON sheet.

```sh
uv run skillabl8 report "$RUN_ID" --review-out "$work/blind.json"
```

In every pair set only `A.passed` and `B.passed` to JSON `true` or `false`. Both may pass or fail. Preserve the order and all other fields.

```sh
uv run skillabl8 report "$RUN_ID" --review-in "$work/blind.json" --json
```

The report verifies the original evidence and applies the marks for **this invocation only**. It leaves the saved run unchanged. Keep the completed sheet private and pass it again to reproduce the graded report. Unreviewed pairs stay pending and do not count as failures.

## Optional LLM judge

**Unreleased.** Run from the repository root. The judge reads open-ended [writing and frontend visual benchmarks](#shared-benchmarks) and [author cases](#author-evals) from a complete, verified experiment. It uses the saved answers without rerunning the agent. Automatic checks and recommendations stay unchanged.

An explicit run ID is required. Set `RUN_ID` to the experiment ID and `JUDGE_MODEL` to a model that supports [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs) (and vision inputs when judging `frontend` visual cases). Preview the call budget locally without an API key or browser. Add `--json` for scripting.

```sh
uv run skillabl8 judge "$RUN_ID" -m "$JUDGE_MODEL" --json
```

Budget two calls for each tested model, open-ended case and repeat. For one model and one repeat, the question about leading zeros needs two calls. The JSON check needs none.

- `--max-calls 100` caps requests for this invocation. `--timeout 90` limits each call to 90 seconds. The call cap cannot limit token costs.
- Each text case payload is limited to 1 MiB of serialized UTF-8 and 32 criteria. A nonempty `expected_output` counts as one criterion. Each visual case renders up to 4 viewports (up to 2 MiB per PNG, 10 MiB total request) with scripts and external requests disabled; raw HTML source is not sent to the visual judge.

To inspect the exact case material locally, use `uv run skillabl8 report "$RUN_ID" --review-out blind.json`. Keep this file private.

**The next command may incur charges.** By default it uses `CODEX_API_KEY` (or `OPENAI_API_KEY`) to call the OpenAI Responses API, or you can select another vendor via `--provider openai|anthropic|gemini|openai-compat` (or model prefixes `anthropic:...`, `gemini:...`, `compat:...`, plus `--base-url` for compatible gateways, using `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`/`GOOGLE_API_KEY`, or `OPENAI_API_KEY`). Use `--retries N` to enable bounded exponential backoff retries on transient HTTP 429/5xx or timeout failures. Only the prompt, declared inputs, criteria and both answers are sent as case data. Their text can reveal identities or secrets. Inspect the material and confirm you trust the provider before sending it. Choose a new private output file.

```sh
uv run skillabl8 judge "$RUN_ID" -m "$JUDGE_MODEL" --run -o judge.json
```

Two independent requests show the same candidates in opposite orders, with model and arm labels hidden. Each response gets `pass`, `fail` or `uncertain` for each criterion, with a brief reason. Text passes require a verbatim quote from that answer; visual passes require grounded visual/diagnostic evidence and a successfully rendered page (unrendered responses cannot pass). An answer must pass every criterion in both rounds. Any uncertainty or disagreement leaves the **whole pair pending**. Pending pairs do not count as failures. Offline replay (`--judge-in`) verifies saved text quotes or render diagnostics without launching a browser.

Replay the file offline. Omit `--html graded.html` for terminal output only.

```sh
uv run skillabl8 report "$RUN_ID" --judge-in judge.json --html graded.html
```

Check the requested and returned judge IDs and any overlap warnings for the tested model or a known case generator. Reversing the order cannot rule out shared biases. SkillAbl8 verifies that quotes come from the answers. Check whether each quote actually supports its rating.

`--judge-in` applies to this report only and leaves the original run intact. For a separate [human review](#blind-review), omit `--judge-in`. It cannot be combined with `--review-in` or `--review-out`.

For a private audit, look up a `pair_id` from the judge file's `outcomes` in `blind.json`. In `rounds`, `AB` uses the sheet's answer labels and `BA` swaps them. Criterion numbers start at 1, with a nonempty `expected_output` first, followed by `criteria`. The checksum detects accidental edits. It cannot authenticate the source of an externally supplied file.

### Resume interrupted judging

The first refusal, invalid result, communication error or change in the returned model ID stops judging without automatic retries. Unfinished pairs stay pending. The output file keeps the verified results. If that file is named `partial.json`, use the same run ID and judge model to preview the remaining calls and then resume. **The second command may incur charges.**

```sh
uv run skillabl8 judge "$RUN_ID" -m "$JUDGE_MODEL" --resume partial.json --json
uv run skillabl8 judge "$RUN_ID" -m "$JUDGE_MODEL" --resume partial.json --run -o resumed.json
```

Only a partial file can be resumed. The original stays intact. SkillAbl8 reuses each verified call, including one completed round of a pair. Uncertain or conflicting ratings are complete and never retried. `--max-calls` applies to the remaining requests.

SkillAbl8 saves a private checkpoint before each request. Wait for the original process to exit before resuming. A request interrupted before its response was saved may still be billed and will be sent again on resume.

## Local skill audit

```sh
uvx skillabl8 audit
uvx skillabl8 audit src/skillabl8/example --save-plan plan.json
uvx skillabl8 audit --plan plan.json --details
uvx skillabl8 audit --plan plan.json --from "$OLD_MODEL" --to "$NEW_MODEL" --dry-run
```

The first command searches the [usual directories](#skill-discovery). Supply one or more directories to narrow the search. It works without Codex, keys, or model requests. `--details` expands the skipped entries. `--dry-run` also verifies the empty and single-skill inventories with Codex before inference. Preflight cannot check model access or guarantee a tool will be available.

| Planning result | Next step |
| --- | --- |
| `ready` | Check that the tasks represent your work. Independent suites include at least one nearby control. [Author-only suites](#author-evals) can run without controls. |
| `needs_suite` | No reliable local answer key. Replace `suite: null` in a saved plan with a [version 1 suite](#task-suites) in JSON, including a target and a control. |
| `unsupported` | Structured runtime dependency tags (`mcp_tool`, `credentials`, `browser_automation`, `external_service`, `local_scripts`, `external_cli`), `allow_implicit_invocation: false`, or unreadable/oversized manifest. Inspect `dependencies` and the reason. Pass `--allow-external` to opt in when a skill only references optional external tools; `allow_implicit_invocation: false` cannot be bypassed. |
| `skipped` | The saved plan omits the generated suite by setting it to `null`. |

**Default tasks without an explicit suite, benchmark or author selection.** The offline generator inspects `SKILL.md` up to 256 KiB. It can replay up to 12 documented input/output pairs, two-column examples or routing mappings with short answers or JSON objects/arrays. Replayed examples test recall of those cases. Add unseen tasks to test generalization. The built-in exercises cover CSV to JSON, selecting regression-test inputs, diagnosing small Python defects and making tightly specified Python edits. Each set has six targets and one control. Description and heading matches are heuristic. A diagnosis exercise cannot establish the quality of a repository review. For open-ended writing, select a [shared benchmark](#shared-benchmarks). Visual quality and live integrations require separate evaluation.

The CSV exercise assumes a header row, an array of objects and string values. A conflicting declaration such as rows of arrays, typed numbers or JSON Lines requires a custom suite. Old copies of the incompatible built-in prompts are rejected. Inspect the proposed tasks because free-form descriptions can be ambiguous.

**Review before running.** `--save-plan` creates a new private JSON file outside the packages. It contains absolute paths, fingerprints, prompts, examples and expected answers. Keep it out of version control. Remove entries to narrow the batch or edit unfrozen tasks. Keep the same paths and package fingerprints. A changed skill requires a fresh plan. An edited suite gets a new fingerprint. Ordinary `audit --json` includes names, paths, IDs, hashes and scan diagnostics, omitting skill bodies, prompts and raw responses.

After reviewing the plan, set `CODEX_API_KEY` and replace the model variables with IDs you can access. This command **sends content to the model service and can incur charges**.

```sh
uvx skillabl8 audit --plan plan.json --from "$OLD_MODEL" --to "$NEW_MODEL" --run --json
uvx skillabl8 history
uvx skillabl8 report RUN_ID --details
```

For a single model, use `-m MODEL` in place of the two upgrade flags. A live audit requires explicit directories or `--plan` and a model selection. The default `--max-trials 100` applies to the sum across skills of **tasks × models × repeats × 2**. One Codex execution can involve several API requests. The cap counts executions and cannot limit tokens or spending. Use `--runs`, `--jobs` and `--timeout` to adjust repeats, concurrent pairs within a skill and seconds per execution. All eligible packages pass preflight before the first paid trial. The batch stops after an incomplete experiment. The remaining eligible entries show `not_run`.

### Model upgrades

Pass two distinct IDs with `--from OLD --to NEW`. Each skill gets one run with the same package, tasks, checks and repeats on both models. Repeating `-m` instead produces separate model results without an upgrade recommendation. Each skill is tested independently of all other installed skills.

For each model, **target lift** is the eligible target pass rate with the skill minus the rate without it. `upgrade.change` subtracts the old lift from the new lift. For example, a gain of 30 percentage points on the old model and 10 on the new one yields a change of −20 points. The new model may still benefit. This difference is descriptive. It cannot establish that the model has learned the skill or that the change is statistically significant. The upgrade action follows the new model's evidence. An incomplete comparison yields `review` and a null change. In a finalized run a failing model leaves the other model's complete results and action available. Interrupted, unfinalized runs never support an action.

### Reading the advice

After a run, look at `skills[].decisions[model]` in `try --json` or `audit --json`.

- **Task effect.** `effect` is `beneficial`, `harmful`, `redundant` (high-baseline tie with verified reads), or `inconclusive`. `target_delta` gives the change in pass rate on eligible new target cases, regardless of read status.
- **Read evidence.** `verified_reads`, `partial_reads`, `unknown_reads` and `not_observed_reads` count enabled runs in complete pairs for those same cases. `partial` captures incomplete multi-chunk reads, while `not_observed` indicates the skill was not triggered.
- **Recommendation & confidence.** `action` (`install`/`skip`/`review` for candidates; `keep`/`retire`/`remove`/`review` for installed skills), `confidence` (`high`/`medium`/`low`), `evidence_basis` (`objective`/`human_review`/`llm_judge`/`none`), `internalized`, and `reason` account for task quality, controls and read evidence. For example, `effect` can be `harmful` while `action` is `review` if a changed target lacks a verified read.

Average changes in total tokens (input plus output) and elapsed milliseconds cover complete pairs, including controls. Mixed plans exclude author cases from these averages even though they count toward the execution budget. Missing cost data stays unknown.

| Evidence on the tested model | Candidate | Installed |
| --- | --- | --- |
| Clear target gain with verified reads and no regressions | `install` | `keep` |
| Consistent verified decline without target or control wins | `skip` | `remove` — retest before removing for this model |
| High-baseline tie (`baseline_rate >= 0.85`) across ≥6 distinct new tasks, with verified reads and unchanged, usable controls | `skip` — already internalized | `retire` — model handles tasks natively |
| Complete human blind review or non-overlapping cross-family LLM judge on shared qualitative/visual benchmarks | `install` / `skip` (`medium`/`low` confidence) | `keep` / `retire` / `remove` (`medium`/`low` confidence) |
| [Generator matches the tested model](#optional-model-suggestions) or same-model judge overlap | `review` | `review` |
| Incomplete data, weak checks, zero-baseline ties, untriggered reads, author-only suites, or mixed results | `review` | `review` |

A tie can justify waiting to install. It cannot establish equivalence. No action changes the user's installation. Plans and demos never produce an action. `counts` groups tested skills by model and action. Inspect `skills[].status` for skipped or unsupported entries.

Each tested skill gets a separate `run_id`. `report RUN_ID --json` rechecks the evidence and recomputes `decisions`, `upgrade` and the underlying `assessments` at the top level. The original `skills[].assessments[model]` fields remain available in the batch output. `targets` and `controls` are analyzed separately. Use `benchmark_results` for [public packs](#shared-benchmarks) and `author_results` for [author cases](#author-evals). Read counts include enabled arms of complete pairs only.

#### Which evidence counts?

Only independent, automatically checked targets and controls can support an action. Author cases and blind ratings describe performance without affecting recommendations, even in mixed plans.

- **Independent answers.** The candidate's own examples and routing mappings can demonstrate recall, even if their answers are wrong. A suite containing only replays always yields `review`. Renaming IDs, reordering tasks or editing a control does not turn a recognized example into new evidence. In mixed suites, `task_evidence.replayed` identifies excluded tasks and `assessments[model].decision_targets` reports the remaining targets. Decision lift, verified target counts and upgrade changes use only the new cases. With no eligible targets the decision lift and upgrade change are null. The raw rates in `assessments[model].targets` include replays. Conflicting results warrant review.
- **Distinct inputs.** The CLI checks normalized whitespace and Unicode in prompts and input file contents without changing what the model sees. Suspected duplicates with matching file names block directional conclusions and recommendations. Check `task_evidence.duplicates`. Neither check can recognize every paraphrase or establish independence.
- **Controls.** At least one baseline control must pass. Target gains with a regression require investigation. When targets decline but any control improves, check the task roles before considering removal. An install, keep or remove recommendation also requires complete pairs, stronger checks than substring matching alone and verified reads on changed targets and changes in regressing controls.
- **Compatibility.** The original `assessments` labels are `keep`, `optimize`, `disable` and `insufficient_evidence`. The [sign test](#verdicts) covers all eligible targets regardless of read status. Mixed, replay-only and duplicate groups retain descriptive scores without a group p-value. Old runs lacking the new task checks retain their original scores but cannot justify a new action. Replay never consults the current skill directory.

#### What a verified read means

`visible` records a Codex inventory check. If `agents/openai.yaml` sets `policy.allow_implicit_invocation` to false, or the policy cannot be validated, automatic testing stops for that skill. This check does not guarantee triggering.

`skill_read: verified` means the agent successfully read the staged `SKILL.md` before answering. For Codex (`--agent codex`), SkillAbl8 supports full-file reads, relative workspace paths, native `file_read`/`read_file` items, and complete multi-chunk line ranges covering 100% of `SKILL.md` (partial line coverage is reported as `partial` rather than `unknown`, while mid-line truncations remain rejected). For Claude Code (`--agent claude`), SkillAbl8 parses `stream-json` `Read`, `Skill`, and `Bash` tool calls. For direct API runs (`--agent api`), system-prompt injection is recorded as `api_injected`.

Codex can truncate a tool result after reporting the process output, even for a short file. The event cannot establish what the model received or used. The separate 256 KiB limit applies to task generation and checking for replayed examples. A custom `eval` can score a larger local file, but cannot support a recommendation when those checks are unavailable.

`not_observed` means a complete, interpretable turn showed no read (indicating a trigger/routing miss rather than internalization). `partial` means only part of `SKILL.md` was read. Missing traces, unknown tools and ambiguous paths yield `unknown`. Check `target_reads`, `control_reads`, `reads_by_task`, `control_regressions` and `unverified_changes`.

## Task suites

The [bundled suite](../src/skillabl8/example/suite.yaml) checks a text reply, a file, and an unrelated arithmetic question. For your own suite, include tasks where the skill should help and nearby tasks where it might interfere. Both examples below mention delays. Only one needs a queue code.

```yaml
version: 1
tasks:
  - id: route-ticket
    prompt: "A Northwind parcel is three days late. Return only the internal queue code."
    expect:
      answer: "SHP-2"
  - id: order-id
    kind: control
    prompt: "Extract the order ID from ticket.txt. Return only the ID."
    files:
      ticket.txt: "Northwind order NW-51 is three days late."
    expect:
      answer: "NW-51"
```

Save this as `suite.yaml` and use `--suite suite.yaml` to try it. Suites can be YAML or JSON. Every task needs at least one check. All checks must pass. SkillAbl8 grades locally. Keep the suite and its copies outside the skill package. An explicit suite inside the package, a symlink to it, or a byte-identical copy in the package blocks the run.

The CLI also compares normalized target prompts and input files against bundled JSON or YAML suites under `eval`, `evals`, `evaluation`, `evaluations`, `suite` or `suites`, including files with these stems. The check ignores IDs, order and grading rules. Move the files outside the package if this scan exceeds 128 files or 4 MiB. Inspect other assets for hidden or rewritten answers. Parse errors omit private task contents.

| Field | Rule |
| --- | --- |
| `id` | Unique within the suite. The development version reserves `abl8g-` for generated tasks and `abl8b-` for public benchmarks with provenance. |
| `kind` | `target` by default, or `control` for an adjacent task outside the intended scope |
| `expect.json_equals` | A native JSON value, including explicit `null`. Compares the full response, ignoring object key order while preserving array order and types. Duplicate keys fail. |
| `expect.python_ast` | Complete Python source. Compares syntax trees without executing either snippet. Different implementations can fail even if behavior matches. |
| `files` | Optional UTF-8 input files with identical contents in both workspaces |
| `expect.answer` | Exact match after trimming both strings. Quote numeric answers such as `"42"` |
| `expect.contains` | Every substring in the list must appear in the answer, with matching case |
| `expect.files` | Each named UTF-8 file must match exactly, including spaces and newlines, e.g. `{queue.txt: "SHP-2"}` |

- Use a unique `id` of 1–96 characters. Start with an ASCII letter or digit. Further characters may also include `.`, `_`, and `-`.
- Repeated prompt and input file combinations are rejected. Use `--runs` for repeated samples.
- Use relative paths without hidden files or directories, `..`, `AGENTS.md` or `AGENTS.override.md`.
- A missing output file fails the check. Redirected output paths, invalid UTF-8, and individual output files larger than 1 MiB count as execution errors.

## Preflight

Check that `codex --version` works. This example uses the bundled three-task suite.

```sh
uvx skillabl8 eval src/skillabl8/example/ticket-code \
  --suite src/skillabl8/example/suite.yaml \
  --model gpt-5.4 --dry-run
```

`--dry-run` parses the suite, verifies the package, and checks which skills Codex can discover in each workspace. It cannot verify account access to a model.

```text
Baseline   ✓ No skills
Enabled    ✓ ticket-code only

6 trials  ·  1 model × 3 tasks × 1 repeat × 2 arms
Dry run  No model was called or run saved.
```

## Live evaluation

> [!WARNING]
> Live runs send task content to the service and may incur API charges. Review the [isolation and privacy limits](#isolation-and-privacy) first. Set `CODEX_API_KEY` in your environment. The adapter uses the default Codex service and ignores your personal login, provider settings, and `OPENAI_API_KEY`.

For one model, use the preflight command with an accessible model ID and remove `--dry-run`. To compare an upgrade, set `OLD_MODEL` and `NEW_MODEL` to two distinct model IDs. You can append `--dry-run` to check the planned execution count.

```sh
uvx skillabl8 eval src/skillabl8/example/ticket-code \
  --suite src/skillabl8/example/suite.yaml \
  --model "$OLD_MODEL" --model "$NEW_MODEL" --runs 2
```

Budget for **models × tasks × repeats × 2** executions. The example schedules 2 × 3 × 2 × 2 = 24 Codex executions. Each may make multiple API requests.

| Option | Default | Meaning |
| --- | --- | --- |
| `--agent` | `codex` | Execution runner: `codex` (Codex CLI), `claude` (Claude Code CLI), or `api` (direct HTTP API) |
| `--provider` | auto | Vendor for `--agent api` or `judge`: `openai`, `anthropic`, `gemini`, or `openai-compat` |
| `--base-url` | none | HTTPS (or localhost loopback) endpoint for `openai-compat` gateways |
| `--runs` | `1` | Pairs per task per model |
| `--jobs` | `1` | Maximum concurrent pairs. Trials within a pair run serially in random order |
| `--timeout` | `180` | Seconds allowed for each execution |
| `--retries` | `2` (`0` on `judge`) | Bounded exponential backoff retries on transient HTTP 429/5xx and timeout errors |
| `--max-tokens` | none | Soft budget cap on cumulative tokens; stops scheduling new pairs once reached |
| `--resume RUN_ID` | none | (`eval` only) Reuse completed pairs from an interrupted experiment and run only missing pairs |
| `--allow-external` | off | (`try`/`audit`) Opt in to testing skills flagged with optional external dependency tags |

## Compare skill versions

**Unreleased.** Use `compare` when iterating on a skill (`v1 → v2`) to check whether your edit genuinely improved performance, fixed a regression, improved triggering, or reduced token cost—without regressing controls or hiding underperformance against the no-skill baseline.

```sh
# Plan locally (free): 3 arms × tasks × runs per model (25% cheaper than running baseline twice)
uv run skillabl8 compare ./my-skill-v1 ./my-skill-v2 --suite cases.json

# Preflight isolation for baseline, v1, and v2 (free)
uv run skillabl8 compare ./my-skill-v1 ./my-skill-v2 --suite cases.json -m "$MODEL" --dry-run

# Live 3-arm comparison with shared baseline + offline HTML diff
uv run skillabl8 compare ./my-skill-v1 ./my-skill-v2 --suite cases.json \
  -m "$MODEL" --run --details --html v1-vs-v2.html

# Compare two already-saved runs offline (supports --review-v1/v2 and --judge-v1/v2 for blind suites)
uv run skillabl8 compare --from-run "$RUN_V1" --to-run "$RUN_V2" --details --html diff.html
```

Live comparisons execute randomized `[baseline, v1, v2]` triplets so `baseline` runs once per task/repeat and both `v1` and `v2` are recorded as independently verifiable runs in `Store`. You can also pass `--benchmark PACK`, `--agent codex|claude|api`, `--provider`, `--base-url`, `--retries`, `--max-tokens`, and `--allow-external`.

| Action | Meaning |
| --- | --- |
| `ship_v2` | `v2` significantly outperformed `v1` (or fixed a `v1` regression) with verified reads, zero control regressions, and no harm vs baseline |
| `keep_v1` | `v2` regressed relative to `v1` or became harmful relative to baseline |
| `retire_both` | Baseline already solves the tasks natively on both `v1` and `v2` with verified reads (likely internalized) |
| `review` | Tied, mixed/underpowered signal, control regression, unverified read/trigger drop, generator/judge overlap, or incomplete runs |

## Import external benchmarks

**Unreleased.** Convert community skill evaluation datasets into cryptographically frozen SkillAbl8 suites (`external` manifest) without executing any embedded scripts:

```sh
# Preview offline (auto-detects skillsbench, tessl or jsonl)
uv run skillabl8 import ./skillsbench-tasks

# Freeze to a private suite outside skill directories
uv run skillabl8 import ./tessl-evals/evals.json --format tessl --name tessl-fe -o imported.json
uv run skillabl8 try ./my-skill --suite imported.json -m "$MODEL" --dry-run
```

Supported formats: `skillsbench` (task directories with `instruction.md`/`prompt.md`, optional `files/`/`environment/` fixtures and `task.toml`/`metadata.json`), `tessl` (`evals.json`/`tasks.yaml` with assertions/rubrics or exact checks), and `jsonl` (line-delimited JSON or JSON array). Duplicate prompts are deduplicated and tampering breaks the suite checksum.

## Layer 2 execution sandbox

**Unreleased.** For coding, TDD, or multi-file frontend skills that need real test runners or build commands, declare an opt-in `expect.command` check in a task suite:

```yaml
expect:
  command:
    run: "pytest -q"
    exit_code: 0
    stdout_contains: ["passed"]
    timeout: 60
    image: "python:3.13-slim"
    capture_html: "dist/index.html" # optional built HTML capture for visual review
```

Command checks **never execute by default** (`--sandbox off`). Explicitly opt in with `--sandbox docker` (hardened container: `--network=none`, `--cap-drop=ALL`, `--read-only`, `--memory=512m`, `--cpus=1`, `--pids-limit=128`) or `--sandbox local` (fresh workspace copy with secret env vars stripped and staged skills excluded). Check environment readiness with `uv run skillabl8 sandbox`. Offline `report` re-verifies recorded sandbox verdicts without re-running containers.

## Web evaluation workbench

**Unreleased.** Aggregate every verified experiment in `~/.skillabl8` into an interactive React + Tailwind **Evaluation Workbench** (pre-bundled into a single self-contained HTML asset—zero Node.js required at runtime):

```sh
# Launch loopback-only Web workbench (127.0.0.1:8765)
uv run skillabl8 ui

# Share read-only dashboards on your LAN (operator actions require the printed one-time token)
uv run skillabl8 ui --lan

# Or export a standalone privacy-safe static HTML matrix/leaderboard site
uv run skillabl8 ui --export leaderboard.html
```

By default the server binds strictly to loopback (`127.0.0.1`/`localhost`) with strict CSP headers. With `--lan`, LAN visitors can browse the **Bidirectional Magpie Ablation Gate**, **Model Provider grouping & filtering**, **Skill Evaluation Leaderboard**, demo **Case Evidence Diff / Eval Suite Browser**, **Runs**, and **v1 → v2 Compare** in read-only mode without seeing local paths, host credentials, or private prompts/answers (private `/api/case` and `/api/suite` requests return HTTP `403` until unlocked); unlocking operator mode with the one-time Bearer token enables **Check Studio** (shared packs, author `evals.json`, or two-stage blind universal synthesis with free Stage 1 `CapabilityBrief` preview, live trial feed, and cancellation), **Blind Review**, **LLM Judge**, and persistent defaults saved to `~/.skillabl8/config.toml` (mode `0600`; API keys always stay in environment variables).

Blind grades submitted in Review are saved with mode `0600` (`workbench_review.json`) and immediately recompute calibrated matrix decisions. LLM Judge runs initiated in the workbench (or copied to `<data-dir>/<run-id>/judge.json`) are applied automatically; when both exist, human review takes precedence. Static `--export` (and `/api/export.html`) uses a strict public allowlist—never exporting raw prompts, answers, host environment details, or local paths.

## Reports

```sh
uvx skillabl8 history
uvx skillabl8 report --details
uvx skillabl8 report --json
uvx skillabl8 report --html report.html
```

`history` lists the last 20 experiments by default. Use `--limit` to change the count. `report` checks the evidence and grades the latest experiment again, including demos. To select a run, replace `RUN_ID` in `uvx skillabl8 report RUN_ID --details` with an ID from `history`.

- `--details` shows pass counts and the direction of change for each task. For raw answers, open the file listed under `Evidence`.
- Time and token counts are averages by model and condition over complete pairs. Timing covers agent execution only. Relative changes use the baseline as the denominator. A dash (`—`) indicates missing data or a zero denominator.
- `report` and `demo` accept `--html` with a new `.html` or `.htm` filename. Open it offline, select a model, filter to **Regressed**, and switch to **Passes** to inspect individual tasks.

## Verdicts

Subtract the baseline pass rate from the enabled pass rate for each model. Compare these differences in percentage points (pp) across models. For separate runs, check the skill and suite SHA-256 hashes, Codex version, and model IDs. Prefer fixed model snapshots when available.

| Verdict | How to use it |
| --- | --- |
| `beneficial` | The skill helped on this suite. Weigh the gain against time and token usage |
| `harmful` | The skill hurt performance. Inspect regressions before revising or disabling it |
| `inconclusive` | Check for incomplete pairs, ties, conflicting results, or too few independent tasks. This result cannot establish equivalence or show that the model learned the skill |

Each task gets equal weight after averaging its repeats. A higher pass rate with the skill counts as one task win, a lower rate as one loss. Repeating one task 100 times still yields one independent task. For [generated variants](#how-the-answers-are-checked), the decision uses one vote per scenario family.

The two-sided exact sign test excludes tied tasks. Three wins out of three give p = 0.25. Six wins out of six give p = 0.03125. A directional verdict requires complete pairs, p < 0.05, and agreement between the majority of non-tied tasks and the mean pass-rate change. The test assumes independent tasks. Each model is evaluated separately, without correction for multiple comparisons.

## Isolation and privacy

Each Codex trial gets a fresh workspace, home directory, and Codex profile with bundled skills disabled. SkillAbl8 copies the selected package into the enabled workspace, verifies its fingerprint, and checks `skills/list` before execution. The baseline inventory must be empty. The enabled inventory must contain only the expected skill at the expected path.

The development version removes the package's top-level `evals/`, `evals.json` and recognized byte-for-byte copies of datasets from the enabled copy. Both arms get the task prompt and declared inputs. Inspect other skill files for embedded answers or paraphrases. The original installation stays intact.

The legacy `loaded` field is `true` only for a verified read and `null` otherwise. See [read evidence](#reading-the-advice). A single-skill test cannot predict interactions between multiple skills.

Codex runs in `read-only` sandbox mode unless the task checks `expect.files`, which requires `workspace-write`. The agent may still be able to read other files on the host. Use trusted skills and tasks only.

Local records are plain text under `~/.skillabl8`. To use another directory, set `SKILLABL8_HOME` or pass the same `--data-dir` to `demo`, `try`, `audit`, `eval`, `history`, and `report`. Keep the directory outside the skill package.

| File | Contents |
| --- | --- |
| `runs.sqlite3` | Tasks, input files, expectations, skill paths, candidate references, fingerprints, and run settings |
| `<run-id>/trials.jsonl` | Answers, requested outputs, checks, timings, token counts, and errors for each trial |
| [Blind review sheet](#blind-review) | Private JSON created with mode `0600`. Contains case text, inputs, grading criteria, both replies and any marks you add. Keep it outside version control. |
| [Judge file](#optional-llm-judge) | Private JSON created with mode `0600`. Includes judge IDs, per-criterion ratings, reasons and evidence excerpts. Keep it out of version control. |
| Exported HTML | Decisions, aggregates, task IDs, model and skill names, run metadata, and fingerprints. Omits prompts, raw answers, input and output files, errors, candidate references, and local paths |

Checksums help detect accidental edits. Anyone who can rewrite both the database and trial records can change the checksums. Review names and identifiers before sharing HTML.

## Automation

All subcommands support `--json`. Rates and deltas are fractions. A `delta` of `0.125` means a gain of 12.5 percentage points. Unknown metrics are `null`.

| Exit code | Meaning |
| --- | --- |
| `0` | Command completed, including wrong answers, regressions or inconclusive results. Judge previews and completed judging also return 0, even when ratings disagree. |
| `1` | Incomplete run, or no eligible skills for `try` or `audit` with `--run` or `--dry-run`. For `judge`, a refusal, invalid response, communication failure or model ID change leaves a [verifiable partial file](#resume-interrupted-judging). |
| `2` | Invalid arguments, validation errors, startup failure, failed preflight or inconsistent evidence |

Testing continues after a wrong answer. An execution error stops new trials for that model. A setup or isolation failure stops new trials across the experiment. Work already in progress may finish. Incomplete pairs are excluded from rates and leave the affected model's verdict inconclusive.

## Development

From the repository root, run the checks against the local source.

```sh
uv sync --locked
uv run ruff check src tests
uv run ruff format --check src tests
uv run pyright
uv run pytest -q
uv build
```

On macOS with Codex CLI and `sandbox-exec`, the optional [integration test](../tests/test_codex_local.py) uses a dummy key and a local mock Responses service to check requests, grading, and storage.

```sh
SKILLABL8_TEST_CODEX=1 uv run pytest -q tests/test_codex_local.py
```

See [Releasing SkillAbl8](../RELEASING.md) for the GitHub Releases and PyPI workflow.
