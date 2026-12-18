"""Fixed, synthetic agent responses for exercising the CLI without any network or API key."""

import asyncio
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from .agent import Agent, Arm, Completion, SkillRead, SkillReadEvidence
from .capabilities import TrackId
from .engine import Experiment, execute
from .skills import Skill, resolve_skill
from .store import Store
from .suite import Expectations, Suite, Task, load_suite

EXAMPLE = Path(__file__).parent / "example"
MANIFEST = Path("work/.agents/skills/target/SKILL.md")


class Demo:
    name = "demo"
    version = "1"

    async def check(self, base: Path, skill: Skill, arm: Arm) -> None:
        if (base / MANIFEST).is_file() != (arm == "enabled"):
            raise ValueError("Incorrect demo skill inventory")

    async def run(self, base: Path, task: Task, model: str) -> Completion:
        return _fixture(base, task.id)


def _fixture(base: Path, task_id: str) -> Completion:
    enabled = (base / MANIFEST).is_file()
    if task_id == "double-charge":
        return Completion(answer="FIN-4" if enabled else "BILLING")
    if task_id == "login":
        (base / "work/queue.txt").write_text("IAM-7" if enabled else "ACCESS", encoding="utf-8")
        return Completion(answer="done")
    if task_id == "unrelated":
        return Completion(answer="42")
    raise ValueError("Unknown demo task")


# Synthetic input and output token counts for (baseline, enabled).
_TOKENS = {
    "atlas-v1": ((462, 593), (83, 46)),
    "atlas-v2": ((384, 486), (57, 52)),
    "atlas-mini": ((307, 426), (32, 51)),
}

# Each entry scripts two possible responses and the number of times to return the
# first in three attempts. Columns follow _TOKENS, with (baseline, enabled) per model.
_REPLIES = {
    "card-charge": ("FIN-4", "BILLING", (0, 3), (2, 3), (2, 1)),
    "locked-out": ("IAM-7", "ACCESS", (1, 3), (3, 3), (3, 2)),
    "late-parcel": ("SHP-2", "SHIPPING", (1, 3), (1, 3), (2, 2)),
    "invoice": ("FIN-4", "REFUNDS", (0, 2), (3, 2), (3, 1)),
    "web-login": ("IAM-7", "PASSWORD", (2, 3), (2, 3), (2, 1)),
    "pickup": ("SHP-2", "PICKUP", (0, 3), (3, 3), (2, 2)),
    "bank-debit": ("FIN-4", "PAGOS", (1, 3), (3, 3), (3, 1)),
    "reschedule": ("SHP-2", "IAM-7", (2, 3), (1, 3), (2, 0)),
    "sign-in": ("IAM-7", "FIN-4", (2, 2), (2, 2), (3, 3)),
    "order-id": ("NW-51", "SHP-2", (3, 3), (3, 2), (3, 2)),
    "item-count": ("24", "10", (3, 3), (3, 3), (2, 2)),
    "currency": ("EUR", "FIN-4", (2, 2), (3, 2), (3, 1)),
}


class _Comparison(Demo):
    def __init__(self) -> None:
        self.calls: Counter[tuple[str, str, bool]] = Counter()

    async def run(self, base: Path, task: Task, model: str) -> Completion:
        enabled = (base / MANIFEST).is_file()
        key = model, task.id, enabled
        attempt = self.calls[key] % 3
        self.calls[key] += 1
        first, other, *counts = _REPLIES[task.id]
        limits = dict(zip(_TOKENS, counts, strict=True))
        inputs, outputs = _TOKENS[model]
        return Completion(
            answer=first if attempt < limits[model][enabled] else other,
            input_tokens=inputs[enabled],
            output_tokens=outputs[enabled],
        )


def comparison() -> tuple[Agent, Experiment]:
    """Exercise the normal grading pipeline on three fictional models."""
    agent = _Comparison()
    return agent, Experiment(
        skill=resolve_skill(str(EXAMPLE / "ticket-code"), []),
        track="meta",
        suite=load_suite(EXAMPLE / "comparison.yaml"),
        agent=agent.name,
        agent_version=agent.version,
        models=list(_TOKENS),
        runs=3,
        jobs=1,
        timeout=10,
    )


_WORKBENCH_MODELS = ["atlas-mini", "atlas-v1", "atlas-v2", "orion-pro"]
_WORKBENCH_TOKENS = {
    **_TOKENS,
    "orion-pro": ((392, 498), (64, 54)),
}
# Per-track simulated pass counts out of 6 targets: (base_passes, enabled_passes) per model.
_WORKBENCH_SPECS: tuple[
    tuple[TrackId, str, str, dict[str, tuple[int, int]], dict[str, bool]], ...
] = (
    (
        "knowledge",
        "react-best-practices",
        "React and Next.js performance guidelines.",
        {"atlas-v1": (1, 6), "atlas-v2": (6, 6), "atlas-mini": (1, 5), "orion-pro": (6, 6)},
        {"atlas-v1": True, "atlas-v2": True, "atlas-mini": True, "orion-pro": True},
    ),
    (
        "workflow",
        "systematic-debugging",
        "Root-cause debugging workflow before patching.",
        {"atlas-v1": (1, 5), "atlas-v2": (2, 6), "atlas-mini": (2, 3), "orion-pro": (1, 6)},
        {"atlas-v1": True, "atlas-v2": True, "atlas-mini": True, "orion-pro": True},
    ),
    (
        "visual",
        "frontend-design",
        "Distinctive production frontend UI design craft.",
        {"atlas-v1": (1, 6), "atlas-v2": (2, 6), "atlas-mini": (0, 5), "orion-pro": (2, 6)},
        {"atlas-v1": True, "atlas-v2": True, "atlas-mini": True, "orion-pro": True},
    ),
    (
        "prose",
        "unslop",
        "Remove AI writing patterns while preserving facts.",
        {"atlas-v1": (1, 6), "atlas-v2": (2, 6), "atlas-mini": (5, 0), "orion-pro": (3, 6)},
        {"atlas-v1": True, "atlas-v2": True, "atlas-mini": False, "orion-pro": True},
    ),
    (
        "tooling",
        "agent-browser",
        "Browser automation CLI workflow via CDP.",
        {"atlas-v1": (0, 6), "atlas-v2": (1, 6), "atlas-mini": (0, 5), "orion-pro": (1, 6)},
        {"atlas-v1": True, "atlas-v2": True, "atlas-mini": True, "orion-pro": True},
    ),
    (
        "meta",
        "ticket-code",
        "Route support tickets to internal queue codes (v1).",
        {"atlas-v1": (1, 3), "atlas-v2": (2, 3), "atlas-mini": (2, 1), "orion-pro": (2, 4)},
        {"atlas-v1": True, "atlas-v2": False, "atlas-mini": False, "orion-pro": True},
    ),
)


# Realistic synthetic (prompt, required_marker, pass_answer, fail_answer) showcases per track.
_DEMO_CASE_LIBRARY: dict[str, list[tuple[str, str, str, str]]] = {
    "react-best-practices": [
        (
            "Eliminate the async request waterfall when loading user profile and team permissions in a Next.js Server Component.",
            "Promise.all",
            "const [profile, permissions] = await Promise.all([\n  fetchProfile(userId),\n  fetchPermissions(userId),\n]);\nreturn <Dashboard profile={profile} permissions={permissions} />;",
            "const profile = await fetchProfile(userId);\nconst permissions = await fetchPermissions(userId);\nreturn <Dashboard profile={profile} permissions={permissions} />;",
        ),
        (
            "Avoid barrel-file bundle bloat when importing two icons from lucide-react in a client toolbar component.",
            "lucide-react/dist/esm/icons/",
            "import Search from 'lucide-react/dist/esm/icons/search';\nimport Filter from 'lucide-react/dist/esm/icons/filter';",
            "import * as Icons from 'lucide-react';\nconst { Search, Filter } = Icons;",
        ),
        (
            "Defer heavy charting library loading so the initial dashboard route keeps a small client JS payload.",
            "next/dynamic",
            "import dynamic from 'next/dynamic';\nconst MetricsChart = dynamic(() => import('./MetricsChart'), {\n  ssr: false,\n  loading: () => <ChartSkeleton />,\n});",
            "import MetricsChart from './MetricsChart';\nexport default function Page() { return <MetricsChart />; }",
        ),
        (
            "Prevent unnecessary child re-renders when passing derived filter state into a large virtualized list.",
            "useMemo",
            "const visibleRows = useMemo(\n  () => rows.filter((r) => r.status === status),\n  [rows, status],\n);",
            "const visibleRows = rows.filter((r) => r.status === status);",
        ),
        (
            "Stream independent analytics panels in Next.js App Router without blocking the page shell.",
            "Suspense",
            "<Suspense fallback={<PanelSkeleton />}>\n  <RevenuePanel orgId={orgId} />\n</Suspense>",
            "const revenue = await getRevenue(orgId);\nreturn <RevenuePanel data={revenue} />;",
        ),
        (
            "Avoid calling setState inside useEffect for a value that can be computed directly from props.",
            "const fullName =",
            "const fullName = `${firstName} ${lastName}`.trim();\nreturn <span>{fullName}</span>;",
            "const [fullName, setFullName] = useState('');\nuseEffect(() => setFullName(`${firstName} ${lastName}`), [firstName, lastName]);",
        ),
    ],
    "systematic-debugging": [
        (
            "Production API returns 500 intermittently on checkout. Outline your first step before modifying handler code.",
            "reproduce",
            "1. Capture the failing request trace & stack frame.\n2. Write a minimal failing test to reproduce deterministically before editing checkout.ts.",
            "Wrap the checkout handler in a try/catch block returning 200 with a fallback object.",
        ),
        (
            "A flaky integration test passes locally and fails in CI. Diagnose root cause before adding retries.",
            "shared state",
            "Inspect test ordering, clock/timezone assumptions, and shared state leakage across test fixtures before touching retry counts.",
            "Add @pytest.mark.flaky(reruns=3) so CI stays green.",
        ),
        (
            "Users report stale cache entries after profile updates. Verify the actual invalidation path.",
            "cache key",
            "Log exact cache key emitted by write vs read paths and confirm TTL/invalidation target matches tenant prefix.",
            "Clear the entire Redis cluster on every request.",
        ),
        (
            "Worker memory grows 200MB/hour under steady traffic. Isolate the retaining reference.",
            "heap snapshot",
            "Take two heap snapshots 15 minutes apart, diff retained object counts, and trace the GC root retaining closed listeners.",
            "Schedule a cron job to restart the worker every hour.",
        ),
        (
            "SQL query latency spiked from 12ms to 1.8s after migration. Identify why before rewriting ORM code.",
            "EXPLAIN ANALYZE",
            "Run EXPLAIN ANALYZE on the production-shaped table to verify whether the composite index is bypassed by a type cast.",
            "Add .limit(100) to the ORM query and disable logging.",
        ),
        (
            "WebSocket reconnects drop the first subscription ack. Confirm state machine transitions.",
            "state transition",
            "Trace the socket open -> auth -> subscribe state transition sequence and verify queued frames flush only after auth_ok.",
            "Add a 500ms setTimeout before sending the subscribe payload.",
        ),
    ],
    "frontend-design": [
        (
            "Design a light-mode analytics workbench surface with disciplined typography and clear visual hierarchy.",
            "tabular-nums",
            "Use warm porcelain surface (#FAF9F7), 1px hairline borders (#E6E3DD), serif display heading, and font-variant-numeric: tabular-nums for aligned metrics.",
            "Use neon purple gradients with glowing drop shadows and comic bounce animations on every card.",
        ),
        (
            "Prevent horizontal overflow on a dense comparison matrix across 390px mobile viewports.",
            "overflow-x-auto",
            "Wrap the matrix table in overflow-x-auto with a sticky left skill column and min-w-[640px] so columns never crush.",
            "Set fixed width: 1200px on body so cards keep their desktop positions.",
        ),
        (
            "Establish an accessible light/dark color system without flash of unstyled theme on load.",
            "color-scheme",
            "Declare semantic CSS custom properties under :root and .dark with color-scheme and a synchronous inline <head> bootstrap script.",
            "Toggle hardcoded hex classes inside useEffect after hydration completes.",
        ),
        (
            "Create a focused blind A/B comparison layout with keyboard shortcuts and calm visual framing.",
            "grid-cols-2",
            "Present Candidate A/B in a balanced lg:grid-cols-2 gallery frame with centered stepper progress and floating hotkey pill bar.",
            "Stack both outputs vertically inside nested scrollbars with flashing red/green banners.",
        ),
        (
            "Visualize routing outcomes across multiple target models without cluttering the viewport.",
            "stroke-dasharray",
            "Render orthogonal-rounded SVG connectors with subtle stroke-dasharray flow and two-tone pastel header bands per verdict.",
            "Render 3D spinning pie charts with rainbow labels for each model.",
        ),
        (
            "Keep primary action buttons high-contrast across both Porcelain Light and Warm Dark modes.",
            "bg-ink text-surface",
            "Bind primary buttons to bg-ink text-surface so contrast exceeds 12:1 in both themes without per-mode overrides.",
            "Use light gray text on pastel green buttons everywhere.",
        ),
    ],
    "unslop": [
        (
            "Tighten this release note without removing the 42ms p99 latency figure: 'In today's fast-paced world, our revolutionary engine seamlessly unlocks a 42ms p99 latency.'",
            "42ms",
            "The new engine reaches 42ms p99 latency.",
            "Our engine is faster and cleaner now.",
        ),
        (
            "Rewrite this changelog entry cleanly while keeping CVE-2026-1042: 'It is important to note that we delve into patching CVE-2026-1042 to ensure holistic security.'",
            "CVE-2026-1042",
            "Patched CVE-2026-1042 in the token parser.",
            "Improved overall security across the parser.",
        ),
        (
            "Remove AI filler from this benchmark summary while preserving the +18.4 pp gain on 120 tasks.",
            "18.4",
            "Enabling the skill raised pass rate by +18.4 pp across 120 tasks.",
            "Enabling the skill noticeably improved output quality.",
        ),
        (
            "Trim buzzwords from this architecture note while keeping PostgreSQL 17 and pgvector.",
            "PostgreSQL 17",
            "Embeddings are indexed in PostgreSQL 17 using pgvector HNSW.",
            "Embeddings are stored in our modern vector database.",
        ),
        (
            "Edit this postmortem summary to direct prose while keeping the 14-minute outage window.",
            "14-minute",
            "A misconfigured health check caused a 14-minute API outage at 03:12 UTC.",
            "A brief configuration issue temporarily impacted availability.",
        ),
        (
            "Condense this API migration guide while preserving the /v2/runs endpoint path.",
            "/v2/runs",
            "Switch POST requests from /v1/evals to /v2/runs before June 1.",
            "Update your client to the newest endpoint before the deadline.",
        ),
    ],
    "agent-browser": [
        (
            "Capture an interactive accessibility snapshot of the checkout page via CDP before clicking Submit.",
            "snapshot",
            "Run `agent-browser snapshot -i` to obtain stable element refs (e.g. @e12) instead of brittle CSS selectors.",
            "Click hardcoded pixel coordinates (640, 480) blindly.",
        ),
        (
            "Verify zero console errors after navigating to the staging dashboard.",
            "console",
            "Inspect `agent-browser console --level error` after page load and assert empty error output.",
            "Assume the page rendered correctly because HTTP status was 200.",
        ),
        (
            "Fill the login form and wait for the authenticated redirect without arbitrary sleeps.",
            "wait",
            "Fill @e4 and @e5, click @e6, then `agent-browser wait --url '**/dashboard'` instead of sleep(5).",
            "Send keystrokes and sleep 10 seconds hoping redirect finished.",
        ),
        (
            "Export a full-page verification screenshot at 1440x900 desktop viewport.",
            "screenshot",
            "Set viewport 1440x900 and run `agent-browser screenshot --full verify.png`.",
            "Curl the raw HTML string to verify CSS layout.",
        ),
        (
            "Inspect a failing XHR API response while reproducing a UI bug.",
            "network",
            "Check `agent-browser network --filter /api/` to read the 422 response payload directly.",
            "Guess the backend error from the generic UI toast message.",
        ),
        (
            "Cleanly close the temporary browser tab opened during verification.",
            "close",
            "Invoke `agent-browser tab close` after collecting evidence so no orphan tabs remain.",
            "Leave all automated tabs open permanently.",
        ),
    ],
    "ticket-code": [
        (
            "Customer charged twice on invoice #9912 for the same billing cycle. Route to internal queue code.",
            "FIN-4",
            "Queue: FIN-4 (duplicate billing / refund dispute).",
            "Queue: BILLING-GENERAL",
        ),
        (
            "Enterprise SSO user locked out after SAML certificate rotation. Route to internal queue code.",
            "IAM-7",
            "Queue: IAM-7 (identity & SSO access recovery).",
            "Queue: ACCESS-HELP",
        ),
        (
            "Priority parcel delayed 4 days in customs clearance. Route to internal queue code.",
            "SHP-2",
            "Queue: SHP-2 (logistics & carrier exception).",
            "Queue: SHIPPING",
        ),
        (
            "Duplicate SEPA direct debit posted on corporate account. Route to internal queue code.",
            "FIN-4",
            "Queue: FIN-4 (payment ledger duplicate debit).",
            "Queue: REFUNDS",
        ),
        (
            "Admin cannot reset MFA hardware key on staging org. Route to internal queue code.",
            "IAM-7",
            "Queue: IAM-7 (MFA & identity verification).",
            "Queue: PASSWORD",
        ),
        (
            "Carrier lost return shipment tracking number. Route to internal queue code.",
            "SHP-2",
            "Queue: SHP-2 (missing parcel claim).",
            "Queue: RETURNS",
        ),
    ],
}

_SKILL_TOKEN_OVERHEAD: dict[str, int] = {
    "react-best-practices": 245,
    "systematic-debugging": 195,
    "frontend-design": 310,
    "unslop": 138,
    "agent-browser": 168,
    "ticket-code": 82,
}


class _ScriptedWorkbenchDemo(Demo):
    def __init__(
        self,
        slug: str,
        target_scores: dict[str, tuple[int, int]],
        control_enabled_ok: dict[str, bool],
    ):
        self.slug = slug
        self.target_scores = target_scores
        self.control_enabled_ok = control_enabled_ok

    async def run(self, base: Path, task: Task, model: str) -> Completion:
        enabled = (base / MANIFEST).is_file()
        in_tok, out_tok = _WORKBENCH_TOKENS[model]
        skill_extra = _SKILL_TOKEN_OVERHEAD.get(self.slug, 120) if enabled else 0
        input_tokens = in_tok[0] + skill_extra
        output_tokens = out_tok[enabled]
        read_state: SkillRead = "verified" if enabled else "unknown"
        read_ev: SkillReadEvidence | None = "api_injected" if enabled else None
        if task.kind == "control":
            ok = self.control_enabled_ok[model] if enabled else True
            return Completion(
                answer=(task.expect.answer or "CTRL-OK") if ok else "OFF_SCOPE_TRIGGERED",
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                skill_read=read_state,
                skill_read_evidence=read_ev,
            )
        idx = int(task.id.rsplit("-", 1)[-1])
        b_pass, e_pass = self.target_scores[model]
        ok = idx <= (e_pass if enabled else b_pass)
        cases = _DEMO_CASE_LIBRARY.get(self.slug, [])
        if 1 <= idx <= len(cases):
            _, _, pass_ans, fail_ans = cases[idx - 1]
            ans = pass_ans if ok else fail_ans
        else:
            ans = (task.expect.answer or "OK") if ok else "MISS"
        return Completion(
            answer=ans,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            skill_read=read_state,
            skill_read_evidence=read_ev,
        )


def _workbench_suite(slug: str) -> Suite:
    cases = _DEMO_CASE_LIBRARY.get(slug, [])
    tasks: list[Task] = []
    for i in range(1, 7):
        if i <= len(cases):
            prompt, marker, _, _ = cases[i - 1]
            tasks.append(
                Task(
                    id=f"{slug}-t-{i}",
                    kind="target",
                    prompt=prompt,
                    expect=Expectations(contains=[marker]),
                )
            )
        else:
            tasks.append(
                Task(
                    id=f"{slug}-t-{i}",
                    kind="target",
                    prompt=f"Simulated {slug} evaluation case #{i}.",
                    expect=Expectations(answer=f"{slug.upper()}-{i}"),
                )
            )
    tasks.append(
        Task(
            id=f"{slug}-ctrl",
            kind="control",
            prompt=f"Adjacent control task unrelated to {slug}: return exact status code CTRL-OK without invoking skill rules.",
            expect=Expectations(answer="CTRL-OK"),
        )
    )
    return Suite(version=1, tasks=tasks)


def populate_workbench_demo(store: Store) -> list[dict[str, object]]:
    """Run offline synthetic experiments covering all 6 tracks plus a v1 -> v2 meta pair."""
    runs: list[dict[str, object]] = []
    with TemporaryDirectory(prefix="skillabl8-wb-demo-") as folder:
        root = Path(folder).resolve()
        meta_suite = _workbench_suite("ticket-code")
        for track, name, desc, scores, ctrl_ok in _WORKBENCH_SPECS:
            sdir = root / f"{name}-v1"
            sdir.mkdir(parents=True)
            (sdir / "SKILL.md").write_text(
                f"---\nname: {name}\ndescription: {desc}\n---\n# {name}\nSimulated v1.\n",
                encoding="utf-8",
            )
            skill = resolve_skill(str(sdir), [])
            suite = meta_suite if name == "ticket-code" else _workbench_suite(name)
            agent = _ScriptedWorkbenchDemo(name, scores, ctrl_ok)
            plan = Experiment(
                purpose="audit",
                skill=skill,
                track=track,
                suite=suite,
                suite_source="manual",
                agent=agent.name,
                agent_version=agent.version,
                models=list(_WORKBENCH_MODELS),
                runs=1,
                jobs=1,
                timeout=10,
            )
            with store.record(plan) as save:
                asyncio.run(execute(agent, plan, save))
            runs.append({"run_id": plan.id, "skill": name, "track": track, "version": "v1"})

        # Add ticket-code v2 on the exact same suite so Compare v1 -> v2 is immediately populated.
        v2_dir = root / "ticket-code-v2"
        v2_dir.mkdir(parents=True)
        (v2_dir / "SKILL.md").write_text(
            "---\nname: ticket-code\ndescription: Route support tickets cleanly without control regressions.\n---\n"
            "# ticket-code\nSimulated v2.\n",
            encoding="utf-8",
        )
        v2_skill = resolve_skill(str(v2_dir), [])
        v2_agent = _ScriptedWorkbenchDemo(
            "ticket-code",
            {"atlas-v1": (1, 6), "atlas-v2": (2, 6), "atlas-mini": (2, 5), "orion-pro": (2, 6)},
            {"atlas-v1": True, "atlas-v2": True, "atlas-mini": True, "orion-pro": True},
        )
        v2_plan = Experiment(
            purpose="audit",
            skill=v2_skill,
            track="meta",
            suite=meta_suite,
            suite_source="manual",
            agent=v2_agent.name,
            agent_version=v2_agent.version,
            models=list(_WORKBENCH_MODELS),
            runs=1,
            jobs=1,
            timeout=10,
        )
        with store.record(v2_plan) as save:
            asyncio.run(execute(v2_agent, v2_plan, save))
        runs.append(
            {"run_id": v2_plan.id, "skill": "ticket-code", "track": "meta", "version": "v2"}
        )
    return runs
