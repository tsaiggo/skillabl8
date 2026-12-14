# Single-skill isolation in Docker Sandboxes

This experiment gives each arm a fresh local microVM and runs an actual Codex or
OpenCode CLI against a scripted HTTP server inside that VM. The only user skill
added to the enabled arm is the public [ticket-code fixture](../../src/skillabl8/example/ticket-code/SKILL.md).
The experiment exercises discovery, loading and cleanup. Its scripted answers
cannot measure whether a model benefits from the skill.

## Reproduce

Run from the repository root with Python 3.12+, [Docker Sandboxes](https://docs.docker.com/ai/sandboxes/install/)
and uv. Tested on Apple silicon with sbx v0.56.0. Docker sign-in and initial
network policy setup are separate host steps. On a fresh installation, sign in
with `sbx login` and initialize a policy with `sbx policy init deny-all`.
That last command sets a persistent local sbx default. Leave existing policies
alone. The probe adds an explicit deny rule to each disposable sandbox.

```sh
python3 tools/sbx_poc/verify.py > sbx-evidence.json
```

Use `--sbx /absolute/path/to/sbx` for a temporary CLI or `--harness codex` /
`--harness opencode` for a single pair. The script uses no cloud VMs and needs
no model account. It stops if sbx reports configured OpenAI credentials. Use a
clean sbx setup for this experiment and keep existing credentials in place.

The host needs network access for Docker sign-in, image downloads and a clean
Linux Python runtime for the OpenCode image. uv installs the runtime in a
temporary directory. The script streams the interpreter and standard library
over stdin. Codex uses the Python already in its image. No workspace, host
agent profile, or credentials directory is mounted.

## Acceptance criteria

- Each pair has different VM IDs, identical image digests, CLI versions and
  built-in skill lists. The script checks for empty host and runtime mounts,
  disabled skill sharing, an empty static MCP configuration and explicit
  network denies for three model-related destinations.
- Before asking a question, the probe creates an unrelated skill in each VM,
  requires the harness to discover it, verifies rejection, then removes it.
  Only the exact expected names and manifest paths are accepted. OpenCode 2
  can return an incomplete list at startup, so the probe waits for its three
  built-ins and checks the removal on the same private server used for the turn.
- A baseline receives no fixture file and must make no skill read. With the
  fixture enabled, the stub requests a tool call only after seeing the skill
  advertised. It returns its scripted code only when the tool result contains
  all three routing entries. The probe independently checks the actual CLI
  event and the fixture file digest.
- A host-only file and environment marker must be invisible inside the guest.
  The file and host Codex login status must remain unchanged. Each VM is
  removed in a finally block, then checked against the sandbox list.
  Progress and generated sandbox names go to stderr. Only a complete run
  produces a JSON report on stdout.

## Observed in the local run

| CLI in guest | User skills, baseline → enabled | Built-ins in both arms | Required event |
| --- | --- | --- | --- |
| Codex 0.177.3 | none → ticket-code | none | Successful `cat` of the exact manifest with byte-for-byte output |
| OpenCode 2.5.1 | none → ticket-code | browser, opencode, report | Native `skill` call with the correct ID, directory and full body |

The host reported ChatGPT login before and after the run. Both unconfigured
Codex guests reported logged out before the test profile was created. Docker
sign-in alone did not supply model authentication. [Docker's OAuth setup](https://docs.docker.com/ai/sandboxes/agents/codex/)
is a separate authorization flow. Live inference, token refresh, subscription
usage and the behavior of untrusted third-party scripts remain untested.

The VMs expose a guest Docker socket. These checks cover specific mounts,
markers and policy decisions. They do not constitute a security audit or a
packet capture. Image updates can change the built-in inventory or event
schema. An unexpected result should block the run until reviewed.

Run the offline regression tests with `uv run --locked pytest -q tests/test_sbx*.py`.
They use loopback and simulated sbx responses and require no Docker sign-in.
