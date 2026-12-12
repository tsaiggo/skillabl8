# SkillAbl8

**English** · [简体中文](https://github.com/tsaiggo/skillabl8/blob/main/README.zh-CN.md)

**Which agent skills are still worth keeping after a model upgrade?**

SkillAbl8 is a Python CLI that tests a local skill on tasks you choose. For each task, it runs the same model twice in separate workspaces. The **baseline** has no skills available. The **enabled** run has only the skill you're testing. Compare pass rates, inspect regressions, and see how much time and how many tokens the skill adds or saves.

SkillAbl8 currently supports **Codex CLI**. You can test one skill across multiple models in a single experiment. Your installed skills stay untouched.

[Quick start](#quick-start) · [Test your own skill](#test-your-own-skill) · [Read the report](#read-the-report) · [Isolation and privacy](#isolation-and-privacy) · [Development](#development)

## Quick start

Run the [PyPI release](https://pypi.org/project/skillabl8/) with uv. The demo uses Python 3.12+ and runs offline after setup. No Codex installation or API key is needed.

```sh
uvx skillabl8 demo --compare
```

To keep the CLI on your machine, run `uv tool install skillabl8`. Once uv’s tool directory is on your `PATH`, use `skillabl8` directly.

To try the latest code on GitHub, run `uvx --from git+https://github.com/tsaiggo/skillabl8.git skillabl8 demo --compare`.

The demo tests a [ticket routing skill](https://github.com/tsaiggo/skillabl8/blob/main/src/skillabl8/example/ticket-code/SKILL.md) on three fictional models. Each model runs three pairs per task across [12 tasks](https://github.com/tsaiggo/skillabl8/blob/main/src/skillabl8/example/comparison.yaml), for 216 trials. Responses and token counts are simulated. Timings reflect the local simulation.

```text
DEMO  Synthetic data. No model called.

Pass-rate change  ·  Enabled − baseline
Model        -45                     0                     +45        Δ pp
atlas-v1     ────────────────────────│████████████████████████    +44.4 pp
atlas-v2     ────────────────────────│████────────────────────     +8.3 pp
atlas-mini   ──────██████████████████│────────────────────────    -33.3 pp
```

The same skill raises the pass rate by 44.4 percentage points (pp) on `atlas-v1` and lowers it by 33.3 points on `atlas-mini`.

**What about `atlas-v2`?** Its pass rate rises from 80.6% to 88.9%, but only four tasks improve. Five tie and three get worse. Average input tokens increase by 26.6%. The verdict is `inconclusive`. Let's look at one of the regressions.

```sh
uvx skillabl8 report --details
uvx skillabl8 report --html comparison.html
```

Open `comparison.html` in a browser. Select `atlas-v2`, filter the task matrix to **Regressed**, then switch to **Passes**. The `order-id` task drops from 3/3 to 2/3.

To see what went wrong, open the file listed under `Evidence` in the terminal. Find the third pair for `atlas-v2` on `order-id`. The task asked for an order ID. The baseline returned `NW-51`. With the skill available, the model returned the routing code `SHP-2` instead.

## Test your own skill

### 1. Choose a skill

Run `uvx skillabl8 scan` in your project to find local skills. To follow the examples below with the bundled skill and task suite, clone the repository first.

```sh
git clone https://github.com/tsaiggo/skillabl8.git
cd skillabl8
uv sync --locked
uv run skillabl8 scan
uv run skillabl8 scan src/skillabl8/example
```

`scan` lists skill names, package fingerprints, and paths. By default it checks `.agents/skills` and `.codex/skills` from the current directory up to the Git root, plus `~/.agents/skills` and `$CODEX_HOME/skills` (usually `~/.codex/skills`).

Pass a unique name, a directory, or a path to `SKILL.md` to `eval`. **Use a path for duplicate names or skills outside the default search locations.** Custom scan directories apply only to that invocation. The scanner deduplicates aliases to the same package and warns when it skips packages with invalid metadata, internal symlinks, or special files.

### 2. Write a task suite

Include both tasks where the skill should help and tasks where it might get in the way. Both examples below mention a late delivery. Only the first calls for a routing code.

```yaml
version: 1
tasks:
  - id: route-ticket
    prompt: "A Northwind parcel is three days late. Return only the internal queue code."
    expect:
      answer: "SHP-2"

  - id: order-id
    prompt: "Extract the order ID from ticket.txt. Return only the ID."
    files:
      ticket.txt: "Northwind order NW-51 is three days late."
    expect:
      answer: "NW-51"
```

Save this as `suite.yaml` or start from the [bundled suite](https://github.com/tsaiggo/skillabl8/blob/main/src/skillabl8/example/suite.yaml). SkillAbl8 accepts YAML and JSON. It grades results locally and keeps `expect` out of the prompt and task workspace. Each task needs at least one check, and every check must pass.

| Field | Behavior |
| --- | --- |
| `files` | Optional UTF-8 input files, identical in both workspaces |
| `expect.answer` | Exact match after trimming both strings. Quote numeric answers such as `"42"` |
| `expect.contains` | All listed substrings must appear in the answer, with matching case. Example `["done", "NW-51"]` |
| `expect.files` | Exact UTF-8 contents for each output file, including whitespace and newlines. Example `{queue.txt: "SHP-2"}` |

<details>
<summary>Task IDs, repeated inputs, and file limits</summary>

- Each `id` must be unique and 1–96 characters long. Start with an ASCII letter or digit. Subsequent characters can also include `.`, `_`, and `-`.
- The same prompt and input files cannot appear twice. Use `--runs` for repeated samples.
- Use relative paths without hidden files or directories, `..`, or `AGENTS.md`.
- A missing output file fails the check. A redirected path, invalid UTF-8, or an output file over 1 MiB counts as an execution error.

</details>

### 3. Check both workspaces with Codex

Make sure `codex --version` works in your shell. The command below uses the bundled skill and three sample tasks. To try the two tasks above, change the suite argument to `--suite suite.yaml`.

```sh
uv run skillabl8 eval src/skillabl8/example/ticket-code \
  --suite src/skillabl8/example/suite.yaml \
  --model gpt-5.4 --dry-run
```

The preflight parses the suite, verifies the skill package, and asks Codex which skills it can discover in each workspace.

```text
Baseline   ✓ No skills
Enabled    ✓ ticket-code only

6 trials  ·  1 model × 3 tasks × 1 repeat × 2 arms
Dry run  No model was called or run saved.
```

A dry run skips inference and saves no experiment. It cannot verify whether your account has access to the model.

### 4. Compare models before and after an upgrade

Repeat `--model` to test both models on the same suite. For each model, subtract the baseline pass rate from the enabled pass rate. Compare those two differences to see how the value of the skill changed. For runs on different dates, check the skill and suite SHA-256 hashes, Codex version, and model IDs. Use fixed model snapshots when available.

Plan for **models × tasks × repeats × 2** Codex executions. The example below schedules 2 × 3 × 2 × 2 = 24 executions. Each can make multiple API requests. Use the three sample tasks to check the setup, then switch to independent tasks that reflect your own work.

> [!WARNING]
> **Live evaluations send task content to the service and may incur API charges.** Use trusted skills and tasks, review the data you are sending, and set `CODEX_API_KEY` in your environment. The adapter uses the default Codex service. It ignores your personal login, provider settings, and `OPENAI_API_KEY`.

Set `OLD_MODEL` and `NEW_MODEL` to model IDs your account can access. Replace the skill and suite paths with your own. Append `--dry-run` to check the trial count first.

```sh
uv run skillabl8 eval src/skillabl8/example/ticket-code \
  --suite src/skillabl8/example/suite.yaml \
  --model "$OLD_MODEL" --model "$NEW_MODEL" --runs 2
```

| Option | Default | Meaning |
| --- | --- | --- |
| `--runs` | `1` | Pairs per task per model |
| `--jobs` | `1` | Maximum concurrent pairs. The two trials in each pair run serially in random order |
| `--timeout` | `180` | Time limit in seconds for each Codex execution |

## Read the report

```sh
uv run skillabl8 history
uv run skillabl8 report --details
uv run skillabl8 report --json
uv run skillabl8 report --html report.html
```

`report` defaults to the most recent experiment, including demos. To revisit an older run, copy its ID from `history` and run `uv run skillabl8 report RUN_ID --details`. SkillAbl8 checks the saved evidence and grades it again locally without calling a model. Choose a new filename for each HTML export.

| Verdict | What it means | What to check next |
| --- | --- | --- |
| `beneficial` | The skill consistently helped across these tasks | Weigh the improvement against time and token usage |
| `harmful` | The skill consistently hurt performance across these tasks | Inspect the failed answers before narrowing the skill's scope, rewriting it, or disabling it |
| `inconclusive` | Too few independent tasks, ties, conflicting results, or incomplete pairs can leave the direction uncertain | Check execution errors, then add independent tasks. This result alone cannot tell you whether the model has learned the skill |

`--details` shows pass counts and the direction of change for each task. Time and token counts are averages for each model and condition, computed from complete pairs. Timing covers agent execution only. Relative changes use the baseline as the denominator. A dash (`—`) means the baseline was zero or data was unavailable.

<details>
<summary>Why can three wins out of three still be inconclusive?</summary>

SkillAbl8 averages repeats within each task, then gives every task equal weight. A higher pass rate with the skill counts as one task win. A lower rate counts as one loss. Repeating a task 100 times still gives you one independent task.

A two-sided exact sign test excludes tied tasks. Three wins out of three give p = 0.25. Six wins out of six give p = 0.03125. A directional verdict requires complete pairs, p < 0.05, and agreement between the direction of the task wins and the mean pass-rate change. The test assumes independent tasks. Each model is evaluated separately, with no correction for multiple comparisons.

</details>

<details>
<summary>JSON output and exit codes for scripts</summary>

Every subcommand accepts `--json`. Pass rates and differences are fractions in JSON. For example, a `delta` of `0.125` means an increase of 12.5 percentage points. Unknown metrics are `null`.

| Exit code | Meaning |
| --- | --- |
| `0` | The command completed, including runs with wrong answers, regressions, or inconclusive results |
| `1` | The run is incomplete. Check `errors` in the report |
| `2` | The command failed, for example during input validation, startup, preflight, or evidence verification |

A wrong answer is a valid result and testing continues. An execution error stops new work for that model. A setup or isolation failure stops new work across the experiment. Trials already in progress may finish. Missing or failed pairs are excluded from the rates and leave the affected model's verdict inconclusive.

</details>

## Isolation and privacy

**You can test one skill even if you have dozens installed.** Every trial gets a fresh workspace, home directory, and Codex profile with bundled skills disabled. SkillAbl8 copies only the selected package into the enabled workspace and verifies its fingerprint. Before execution, it calls `skills/list` to confirm that Codex finds no skills in the baseline and exactly the expected skill name and path in the enabled workspace.

The experiment measures the effect of making a skill available. Discovery cannot confirm that the model read the skill, so the evidence records `loaded: null`. Testing a single skill also cannot predict what happens when you remove it from a larger set of active skills.

SkillAbl8 starts Codex in `read-only` sandbox mode unless the task checks output files through `expect.files`, in which case it uses `workspace-write`. The agent may still be able to read files elsewhere on the host. Only run trusted tasks and skills.

Data defaults to `~/.skillabl8`. Set `SKILLABL8_HOME` or pass `--data-dir` to `demo`, `eval`, `history`, or `report` to use a different directory.

| File | Contents |
| --- | --- |
| `runs.sqlite3` | Tasks, inputs, expected results, skill paths, fingerprints, and experiment settings |
| `<run-id>/trials.jsonl` | Individual answers, requested output files, checks, timings, token counts, and errors |
| Exported HTML | Aggregates, task IDs, model and skill names, run metadata, and fingerprints. Excludes prompts, raw answers, input and output files, error text, and local paths |

Local records are stored in plain text. Checksums help detect accidental edits. Someone who can rewrite both the database and the trial records can also change the checksums. Review identifiers and names before sharing an HTML report.

## Development

See the [release guide](https://github.com/tsaiggo/skillabl8/blob/main/RELEASING.md) for the GitHub Releases and PyPI publishing workflow.

```sh
uv run ruff check src tests
uv run ruff format --check src tests
uv run pyright
uv run pytest -q
uv build
```

On macOS with Codex CLI and `sandbox-exec` available, run the optional [integration test](https://github.com/tsaiggo/skillabl8/blob/main/tests/test_codex_local.py). It uses the real Codex client, a dummy key, and a local mock Responses service to verify requests, scoring, and storage.

```sh
SKILLABL8_TEST_CODEX=1 uv run pytest -q tests/test_codex_local.py
```
