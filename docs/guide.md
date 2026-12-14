# SkillAbl8 CLI guide

[Home](../README.md) · **English** · [简体中文](guide.zh-CN.md)

Each pair runs the same task twice on the same model. The **baseline** has no skills available. The **enabled** workspace has only the skill you selected. SkillAbl8 leaves your installed skills untouched.

| Command | Needs Codex CLI | Calls a model | Saves a run |
| --- | --- | --- | --- |
| [`demo`](#offline-demo) | No | No | Yes, simulated |
| [`scan`](#skill-discovery) | No | No | No |
| [`try`](#try-before-installing) | No | No | Only an optional private suite. GitHub sources require a download |
| `try --dry-run` | Yes | No | No |
| `try --run` | Yes | Yes, charges may apply | One candidate run |
| [`audit`](#local-skill-audit) | No | No | Only an optional private plan |
| `audit --dry-run` | Yes | No | No |
| `audit --run` | Yes | Yes, charges may apply | One run per tested skill |
| [`eval --dry-run`](#preflight) | Yes | No | No |
| [`eval`](#live-evaluation) | Yes | Yes, charges may apply | Yes |
| [`history` and `report`](#reports) | No | No | No |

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
```

`demo` uses fixed responses for three tasks. `--compare` switches to [12 tasks](../src/skillabl8/example/comparison.yaml), three fictional models, and three pairs per task per model. That's 216 simulated trials. The demo runs offline once the dependencies are installed. Timing reflects the local simulation. Token counts in the comparison are synthetic.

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
| `ready` | Check that the generated tasks represent your work. Each suite includes at least one nearby control that the skill should leave alone. |
| `needs_suite` | No reliable local answer key. Replace `suite: null` in a saved plan with a [version 1 suite](#task-suites) in JSON, including a target and a control. |
| `unsupported` | Possible external service, script, browser, credential or other runtime dependency, or unreadable/oversized manifest. Inspect the reason. A plan cannot bypass this check. |
| `skipped` | The saved plan omits the generated suite by setting it to `null`. |

**Where the tasks come from.** The offline generator inspects `SKILL.md` up to 256 KiB. It can replay up to 12 documented input/output pairs, two-column examples or routing mappings with short answers or JSON objects/arrays. Replayed examples test recall of those cases. Add unseen tasks to test generalization. The built-in exercises cover CSV to JSON, selecting regression-test inputs, diagnosing small Python defects and making tightly specified Python edits. Each set has six targets and one control. Description and heading matches are heuristic. A diagnosis exercise cannot establish the quality of a repository review. Open-ended writing, visual quality and actual integrations need their own evaluation.

The CSV exercise assumes a header row, an array of objects and string values. A conflicting declaration such as rows of arrays, typed numbers or JSON Lines requires a custom suite. Old copies of the incompatible built-in prompts are rejected. Inspect the proposed tasks because free-form descriptions can be ambiguous.

**Review before running.** `--save-plan` creates a new private JSON file outside the packages. It contains absolute paths, fingerprints, prompts, examples and expected answers. Keep it out of version control. Remove entries to narrow the batch or edit the tasks. Keep the same paths and package fingerprints. A changed skill requires a fresh plan. An edited suite gets a new fingerprint. Ordinary `audit --json` includes names, paths, IDs, hashes and scan diagnostics, omitting skill bodies, prompts and raw responses.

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

- **Task effect.** `effect` is `beneficial`, `harmful` or `inconclusive`. `target_delta` gives the change in pass rate on eligible new target cases, regardless of read status.
- **Read evidence.** `verified_reads`, `unknown_reads` and `not_observed_reads` count enabled runs in complete pairs for those same cases. `model_delivery` stays `unknown` with the current Codex adapter.
- **Recommendation.** `action` and `reason` account for task quality, controls and read evidence. For example, `effect` can be `harmful` while `action` is `review` if a changed target lacks a verified read.

Average changes in total tokens (input plus output) and elapsed milliseconds cover all complete pairs, including controls. Missing cost data stays unknown. Weigh those changes against your budget.

| Evidence on the tested model | Candidate | Installed |
| --- | --- | --- |
| Clear target gain with verified reads and no regressions | `install` | `keep` |
| Consistent verified decline without target or control wins | `skip` | `remove` — retest before removing for this model |
| Every target pair tied across at least six distinct new tasks, with verified reads and unchanged, usable controls | `skip` — defer installation | `review` |
| Incomplete data, weak checks, inconclusive or mixed results | `review` | `review` |

A tie can justify waiting to install. It cannot establish equivalence. No action changes the user's installation. Plans and demos never produce an action. `counts` groups tested skills by model and action. Inspect `skills[].status` for skipped or unsupported entries.

Each tested skill gets a separate `run_id`. `report RUN_ID --json` rechecks the evidence and recomputes `decisions`, `upgrade` and the underlying `assessments` at the top level. The original `skills[].assessments[model]` fields remain available in the batch output. `targets` and `controls` are analyzed separately. The existing `summaries` in a saved report still cover the full suite. Read counts include enabled arms of complete pairs only.

#### Which evidence counts?

- **Independent answers.** The candidate's own examples and routing mappings can demonstrate recall, even if their answers are wrong. A suite containing only replays always yields `review`. Renaming IDs, reordering tasks or editing a control does not turn a recognized example into new evidence. In mixed suites, `task_evidence.replayed` identifies excluded tasks and `assessments[model].decision_targets` reports the remaining targets. Decision lift, verified target counts and upgrade changes use only the new cases. With no eligible targets the decision lift and upgrade change are null. The raw rates in `assessments[model].targets` include replays. Conflicting results warrant review.
- **Distinct inputs.** The CLI checks normalized whitespace and Unicode in prompts and input file contents without changing what the model sees. Suspected duplicates with matching file names block directional conclusions and recommendations. Check `task_evidence.duplicates`. Neither check can recognize every paraphrase or establish independence.
- **Controls.** At least one baseline control must pass. Target gains with a regression require investigation. When targets decline but any control improves, check the task roles before considering removal. An install, keep or remove recommendation also requires complete pairs, stronger checks than substring matching alone and verified reads on changed targets and changes in regressing controls.
- **Compatibility.** The original `assessments` labels are `keep`, `optimize`, `disable` and `insufficient_evidence`. The [sign test](#verdicts) covers all eligible targets regardless of read status. Mixed, replay-only and duplicate groups retain descriptive scores without a group p-value. Old runs lacking the new task checks retain their original scores but cannot justify a new action. Replay never consults the current skill directory.

#### What a verified read means

`visible` records a Codex inventory check. If `agents/openai.yaml` sets `policy.allow_implicit_invocation` to false, or the policy cannot be validated, automatic testing stops for that skill. This check does not guarantee triggering.

`skill_read: verified` means a supported command successfully read the staged `SKILL.md` by absolute path before the agent answered. SkillAbl8 compares the SHA-256 hash of the **process output** with that of the staged file, regardless of length. A partial match or explicit truncation signal cannot verify a read. Supported commands include `cat`, `head -n N` and `sed -n '1,Np'`. The CLI records the evidence type without saving the command output.

Codex can truncate a tool result after reporting the process output, even for a short file. The event cannot establish what the model received or used. The separate 256 KiB limit applies to task generation and checking for replayed examples. A custom `eval` can score a larger local file, but cannot support a recommendation when those checks are unavailable.

`not_observed` means a complete, interpretable turn showed no read. Missing traces, unknown tools, partial reads and ambiguous paths yield `unknown`. Check `target_reads`, `control_reads`, `reads_by_task`, `control_regressions` and `unverified_changes`.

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
| `--runs` | `1` | Pairs per task per model |
| `--jobs` | `1` | Maximum concurrent pairs. Trials within a pair run serially in random order |
| `--timeout` | `180` | Seconds allowed for each Codex execution |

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

Each task gets equal weight after averaging its repeats. A higher pass rate with the skill counts as one task win, a lower rate as one loss. Repeating one task 100 times still yields one independent task.

The two-sided exact sign test excludes tied tasks. Three wins out of three give p = 0.25. Six wins out of six give p = 0.03125. A directional verdict requires complete pairs, p < 0.05, and agreement between the majority of non-tied tasks and the mean pass-rate change. The test assumes independent tasks. Each model is evaluated separately, without correction for multiple comparisons.

## Isolation and privacy

Each Codex trial gets a fresh workspace, home directory, and Codex profile with bundled skills disabled. SkillAbl8 copies the selected package into the enabled workspace, verifies its fingerprint, and checks `skills/list` before execution. The baseline inventory must be empty. The enabled inventory must contain only the expected skill at the expected path.

The legacy `loaded` field is `true` only for a verified read and `null` otherwise. See [read evidence](#reading-the-advice). A single-skill test cannot predict interactions between multiple skills.

Codex runs in `read-only` sandbox mode unless the task checks `expect.files`, which requires `workspace-write`. The agent may still be able to read other files on the host. Use trusted skills and tasks only.

Local records are plain text under `~/.skillabl8`. To use another directory, set `SKILLABL8_HOME` or pass the same `--data-dir` to `demo`, `try`, `audit`, `eval`, `history`, and `report`. Keep the directory outside the skill package.

| File | Contents |
| --- | --- |
| `runs.sqlite3` | Tasks, input files, expectations, skill paths, candidate references, fingerprints, and run settings |
| `<run-id>/trials.jsonl` | Answers, requested outputs, checks, timings, token counts, and errors for each trial |
| Exported HTML | Decisions, aggregates, task IDs, model and skill names, run metadata, and fingerprints. Omits prompts, raw answers, input and output files, errors, candidate references, and local paths |

Checksums help detect accidental edits. Anyone who can rewrite both the database and trial records can change the checksums. Review names and identifiers before sharing HTML.

## Automation

All subcommands support `--json`. Rates and deltas are fractions. A `delta` of `0.125` means a gain of 12.5 percentage points. Unknown metrics are `null`.

| Exit code | Meaning |
| --- | --- |
| `0` | Command completed, including wrong answers, regressions, or inconclusive results |
| `1` | Incomplete run, or no eligible skills for `try` or `audit` with `--run` or `--dry-run`. Inspect the per-skill status and saved report errors. |
| `2` | Command error, including invalid input, startup failure, failed preflight, or inconsistent evidence |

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
