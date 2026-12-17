"""Offline intent labels. Eligibility, dependencies and evidence are checked separately."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from .generate import (
    _CSV_TO_JSON,
    _OPEN_ENDED,
    _csv_conflict,
    _documented,
    _manifest,
    detect_dependencies,
)
from .refactor_cases import matches_refactor
from .review_cases import matches_review
from .skills import Skill
from .test_design import matches_design

type TrackId = Literal["knowledge", "workflow", "visual", "prose", "tooling", "meta"]


@dataclass(frozen=True, slots=True)
class TrackSpec:
    id: TrackId
    title: str
    description: str
    internalization_risk: Literal["fast", "medium", "slow", "very_slow", "mixed"]
    default_modality: Literal["text", "visual"]
    recommended_evaluators: tuple[str, ...]


TRACKS: Mapping[TrackId, TrackSpec] = MappingProxyType(
    {
        "knowledge": TrackSpec(
            id="knowledge",
            title="Knowledge & Best Practices",
            description="Framework guidelines, version-specific APIs, coding standards, and domain glossaries.",
            internalization_risk="fast",
            default_modality="text",
            recommended_evaluators=("sandbox", "ast", "blind_review"),
        ),
        "workflow": TrackSpec(
            id="workflow",
            title="Workflow & Process",
            description="Multi-step engineering methodologies, debugging, TDD, code review, refactoring, and structured analysis.",
            internalization_risk="medium",
            default_modality="text",
            recommended_evaluators=("sandbox", "exact", "blind_review"),
        ),
        "visual": TrackSpec(
            id="visual",
            title="Visual & Aesthetic",
            description="UI/UX design taste, typography, responsive layouts, motion craft, diagrams, slides, and visual artifacts.",
            internalization_risk="slow",
            default_modality="visual",
            recommended_evaluators=("visual", "human_review", "llm_judge"),
        ),
        "prose": TrackSpec(
            id="prose",
            title="Prose & Style",
            description="Writing quality, de-slop humanizing, tone control, fact-preserving edits, and communication drafts.",
            internalization_risk="slow",
            default_modality="text",
            recommended_evaluators=("human_review", "llm_judge", "exact"),
        ),
        "tooling": TrackSpec(
            id="tooling",
            title="Tooling & Integration",
            description="External CLIs, REST/MCP APIs, browser automation, cloud resources, and SaaS operations.",
            internalization_risk="very_slow",
            default_modality="text",
            recommended_evaluators=("sandbox", "exact", "blind_review"),
        ),
        "meta": TrackSpec(
            id="meta",
            title="Meta & Routing",
            description="Skill discovery, creation, maintenance, agent orchestration, settings tuning, and task routing.",
            internalization_risk="mixed",
            default_modality="text",
            recommended_evaluators=("exact", "control_interference"),
        ),
    }
)

# Require an action and its object together. A writing skill may mention UI, and a
# UI skill may promise to avoid AI slop. Neither implies it offers the other task.
_PROSE = (
    r"(?:(?:the|your|this|these|existing|draft|ai[- ]generated|marketing|blog|technical|english) ){0,3}"
    r"(?:prose|text|copy|articles?|writing|drafts?|content|posts?|emails?|release notes?)\b"
)
_ZH_PROSE = r"(?:文章|文本|文案|文字|稿件|草稿|邮件|博客)"
_WRITING = re.compile(
    rf"\b(?:writ(?:es?|ing)|draft(?:s|ing)?|compos(?:es?|ing)) {_PROSE}"
    r"|\b(?:copywriting|creative writing|technical writing|improve (?:your )?writing)\b"
    rf"|(?:撰写|编写|创作|写){_ZH_PROSE}|文案创作|创意写作",
    re.I,
)
_EDITING = re.compile(
    rf"\b(?:rewrit(?:es?|ing)|edit(?:s|ing)?|polish(?:es|ing)?) {_PROSE}"
    r"|\b(?:copyediting|copy editing|prose editing|text rewriting)\b"
    rf"|(?:改写|重写|编辑|润色|优化)(?:用户的?|已有的?|中文|英文)?{_ZH_PROSE}"
    rf"|{_ZH_PROSE}(?:改写|润色)",
    re.I,
)
_HUMANIZING = re.compile(
    rf"\b(?:humani[sz](?:es?|ing)|de[- ]?slop) {_PROSE}"
    r"|\b(?:remov(?:es?|ing)|eliminat(?:es?|ing)|strip(?:s|ping)?) "
    r"(?:signs of ai[- ]generated writing|ai[- ]writing patterns?|ai[- ]sounding (?:language|prose)"
    r"|ai (?:patterns?|tells?) (?:in|from) (?:text|prose|writing))\b"
    rf"|\brewrite {_PROSE} to sound (?:more )?(?:human|natural)\b"
    rf"|\brewrite {_PROSE} to remove ai (?:patterns?|tells?|slop)\b"
    rf"|\bmake {_PROSE} sound (?:more )?(?:human|natural)\b",
    re.I,
)
_AI_STYLE = re.compile(
    rf"(?:去除?|去掉|消除|减少|移除)(?:{_ZH_PROSE}中的?)?\s*AI\s*(?:味|腔|写作痕迹|痕迹|风格)", re.I
)

_WEB = (
    r"(?:(?:a|an|beautiful|distinctive|editorial|responsive|modern|polished|production-grade|web|frontend|"
    r"product|user|mobile|react),? ){0,4}"
    r"(?:landing pages?|web ?(?:sites?|pages?|apps?)|interfaces?|dashboards?|ui(?: components?)?|"
    r"frontend(?:s| components?)?)\b"
)
_ZH_WEB = r"(?:前端|网页|网站|页面|落地页|用户界面|界面)"
_VISUAL = re.compile(
    rf"\b(?:re)?design(?:s|ing)? {_WEB}"
    r"|\b(?:front[- ]?end|web|ui|interface|landing page) (?:visual )?(?:re)?design\b"
    r"|\bfront[- ]?end skill for (?:landing pages?|portfolios?|websites?)\b"
    r"|(?:设计|改版)(?:[^，。,.!?\n]{0,8}的)?(?:响应式)?"
    rf"{_ZH_WEB}|{_ZH_WEB}(?:视觉)?设计",
    re.I,
)
_FRONTEND = re.compile(
    rf"\b(?:build(?:s|ing)?|creat(?:es?|ing)|implement(?:s|ing)?|develop(?:s|ing)?) {_WEB}"
    rf"|(?:构建|制作|开发|实现)(?:响应式)?{_ZH_WEB}|前端开发",
    re.I,
)
_RESPONSIVE = re.compile(
    rf"\b(?:mobile[- ]first|responsive (?:layouts?|(?:web )?design|{_WEB}))|响应式|适配移动端",
    re.I,
)
_NATIVE = re.compile(r"\b(?:ios|android|mobile apps?|react native)\b|原生应用", re.I)
_QUALIFIER = re.compile(
    r"\b(?:never|not|avoid|without|don['’]t|doesn['’]t|tutorial|explain|about)\b"
    r"|不(?:要|会|应|负责|支持|用于)|无需|禁止|避免|讲解",
    re.I,
)


@dataclass(frozen=True, slots=True)
class _Intent:
    csv: bool
    code: str
    claims: str
    web: str


@dataclass(frozen=True, slots=True)
class Capability:
    description: str
    _matches: Callable[[_Intent], bool]


def _csv(description: str, body: str) -> bool:
    if not _CSV_TO_JSON.search(description):
        return False
    examples, mappings = _documented(description, body)
    return not _csv_conflict(description, body, examples or mappings)


def _frontend(intent: _Intent) -> bool:
    return bool(_FRONTEND.search(intent.web) or _VISUAL.search(intent.web))


def _humanizing(intent: _Intent) -> bool:
    if _HUMANIZING.search(intent.claims):
        return True
    # “去 AI 味” also occurs in site design briefs, where it describes a visual style.
    return bool(
        _AI_STYLE.search(intent.claims)
        and (not _frontend(intent) or re.search(_ZH_PROSE, intent.claims))
    )


def _editing(intent: _Intent) -> bool:
    return bool(_EDITING.search(intent.claims) or _humanizing(intent))


CAPABILITIES: Mapping[str, Capability] = MappingProxyType(
    {
        "csv": Capability("Convert CSV rows to JSON objects with string values.", lambda i: i.csv),
        "property": Capability(
            "Design property-based tests.", lambda i: matches_design(i.code, property_only=True)
        ),
        "test_design": Capability(
            "Design tests that expose defects.", lambda i: matches_design(i.code)
        ),
        "review": Capability(
            "Review code or diagnose software defects.", lambda i: matches_review(i.code)
        ),
        "refactor": Capability("Refactor Python code.", lambda i: matches_refactor(i.code)),
        "writing": Capability(
            "Draft or revise prose.", lambda i: _editing(i) or bool(_WRITING.search(i.claims))
        ),
        "editing": Capability("Revise existing prose.", _editing),
        "humanizing": Capability("Remove formulaic AI writing patterns.", _humanizing),
        "frontend": Capability("Build or design web interfaces.", _frontend),
        "visual-design": Capability(
            "Design the visual presentation of a web interface.",
            lambda i: bool(_VISUAL.search(i.web)),
        ),
        "responsive": Capability(
            "Adapt interfaces to different viewport sizes.",
            lambda i: _frontend(i) and bool(_RESPONSIVE.search(i.web)),
        ),
    }
)


def classify(skill: Skill) -> list[str]:
    """Return all declared labels in catalog order, without exposing manifest contents."""
    try:
        _, body = _manifest(skill)
    except ValueError:
        return []
    # Only a leading title can add signals. Examples can veto an incompatible
    # CSV contract, but cannot declare an unrelated capability.
    title = re.match(r"\s*#[ \t]+([^\n]{1,120})$", body, re.M)
    purpose = skill.description + ("\n" + title[1] if title else "")
    claims = [
        _QUALIFIER.split(clause, maxsplit=1)[0] for clause in re.split(r"[.!?。！？;；\n]", purpose)
    ]
    intent = _Intent(
        csv=_csv(skill.description, body),
        code="" if _OPEN_ENDED.search(skill.description) else purpose,
        claims="\n".join(claims),
        web="\n".join(clause for clause in claims if not _NATIVE.search(clause)),
    )
    return [slug for slug, capability in CAPABILITIES.items() if capability._matches(intent)]


_META_NAME = re.compile(
    r"(?:^|-)(?:find-skills|skill-creator|skill-installer|skill-maker|automate-me|"
    r"create-(?:formal-)?verification-skill|maintain-(?:formal-)?verification-skill|"
    r"setup-pstack|poteto-help|match-settings|swarm|arena|pray-to-poteto|reflect)$",
    re.I,
)
_META_DESC = re.compile(
    r"\b(?:discover and install (?:agent )?skills|create or update a .* skill|"
    r"install .* skills? into|list, select, and install .* skills|"
    r"spawn n parallel|fan out n parallel|turn/capture my preferences .* into a skill|"
    r"generate a project-local .* skill|keep.* verification skill|"
    r"adjust your own .* settings|route each to a concrete edit on an existing skill)\b"
    r"|创建.*自定义\s*skill|把.*封装成可复用的\s*skill",
    re.I,
)
_TOOLING_NAME = re.compile(
    r"^(?:lark-(?!workflow-)|volcengine-(?:cli|knowledge-search)|notion-api|"
    r"agent-browser|baoyu-url-to-markdown|imagegen|microsoft-foundry|create-statusline|statechart)",
    re.I,
)
_TOOLING_DESC = re.compile(
    r"\b(?:using chrome cdp|via rest calls|using the .* cli\b|openapi|mcp statusline|"
    r"browser automation|fetch any url and convert|create and manage .* cloud resources|"
    r"stream events as ndjson|deploy, evaluate, and manage .* agents|tla\+ model with tlc)\b"
    r"|飞书(?:审批|考勤|多维表格|日历|通讯录|云文档|云空间|即时通讯|邮箱|视频会议|任务|画板|知识库|电子表格|幻灯片|OKR|Markdown|原生\s*OpenAPI)"
    r"|检索.*官方文档",
    re.I,
)
_META_ROUTING = re.compile(
    r"\b(?:route|routing|queue codes?|lookup table|ticket routing|triage .* into)\b|工单分流|路由|队列代码",
    re.I,
)
_VISUAL_EXTRA = re.compile(
    r"\b(?:visual (?:design|art|narrative|arguments?)|ui/ux|typography|color theory|"
    r"diagram|excalidraw|storyboard|html presentations?|slides?|canvas-design|visual art in \.png|"
    r"minimalist-ui|mobile apps?.*design|design (?:like a high-end|systems?)|customer journey map|"
    r"user story map|animation and motion code|animations? that should|impeccable|"
    r"design engineering|ui polish|component design|custom ui \(page)\b"
    r"|正文配图|文章插图|视觉探索|线框图|可交互原型",
    re.I,
)
_PROSE_EXTRA = re.compile(
    r"\b(?:cut ai tells|ai writing patterns?|unslopped prose|technical[- ]writing|"
    r"plain human language|restate (?:the last message|in your own words)|"
    r"press release|positioning statement|problem statement|create clear, concise user stories|"
    r"epic hypothesis|proto-persona|draft .* feedback|catch .* up .* plain words|"
    r"rewrite the prompt|teach the expert words|explain a body of work plainly)\b"
    r"|去\s*ai\s*(?:味|腔)|润色|文案",
    re.I,
)
_KNOWLEDGE_NAME = re.compile(
    r"(?:best-practices|patterns|guidelines|vocabulary|glossary|docs|config|tailwind-css|"
    r"shadcn|java-springboot|java-junit|vitest|nextjs-react-typescript|building-native-ui|"
    r"principle-)",
    re.I,
)
_KNOWLEDGE_DESC = re.compile(
    r"\b(?:best practices|guidelines|reverse-lookup glossary|exact term|"
    r"utility-first framework|configures eslint and prettier|expert in typescript|"
    r"provides comprehensive .* patterns|design tokens|api first-timers)\b",
    re.I,
)
_WORKFLOW_DESC = re.compile(
    r"\b(?:debug(?:ging)?|test[- ]driven|\btdd\b|property[- ]based tests?|refactor(?:ing)?|"
    r"code review|defect|blast radius|invariants?|prune|100x faster|perf measurement|"
    r"troubleshooting|root cause|\brca\b|workshop|facilitat|interview|discovery|"
    r"roadmap|prd\b|prioritization|strategy session|advisor|splitting|walkthrough|"
    r"postmortems?|decision trail|adversarial review|stress test|jobs to be done|"
    r"opportunity solution tree|problem framing|lean ux|tam|calculator|architect|"
    r"playbook|coding playgrounds?|knowledge capture)\b"
    r"|工作流|根因定位|会议纪要整理|日程待办摘要",
    re.I,
)


def classify_tracks(
    skill: Skill,
    *,
    capabilities: list[str] | None = None,
    dependencies: list[str] | None = None,
) -> tuple[TrackId, list[TrackId]]:
    """Classify any skill into one primary evaluation track plus optional secondary tracks."""
    caps = capabilities if capabilities is not None else classify(skill)
    deps = dependencies if dependencies is not None else detect_dependencies(skill)
    name = skill.name.strip()
    desc = skill.description.strip()
    combined = f"{name}\n{desc}"

    is_glossary = bool(
        re.search(r"\b(?:glossary|vocabulary|for naming an effect, not designing)\b", desc, re.I)
    )
    is_tooling_primary = bool(_TOOLING_NAME.search(name) or _TOOLING_DESC.search(desc))
    is_tooling_any = is_tooling_primary or bool(deps)
    is_meta = bool(
        _META_NAME.search(name)
        or _META_DESC.search(desc)
        or (
            not caps
            and not is_tooling_primary
            and not _WORKFLOW_DESC.search(desc)
            and _META_ROUTING.search(desc)
        )
    )
    is_visual = (not is_glossary) and (
        any(c in caps for c in ("frontend", "visual-design", "responsive"))
        or bool(_VISUAL_EXTRA.search(combined))
    )
    is_prose = any(c in caps for c in ("writing", "editing", "humanizing")) or bool(
        _PROSE_EXTRA.search(combined)
    )
    is_knowledge = (
        is_glossary
        or "csv" in caps
        or bool(_KNOWLEDGE_NAME.search(name))
        or bool(_KNOWLEDGE_DESC.search(desc))
    )
    is_workflow = any(c in caps for c in ("review", "refactor", "test_design", "property")) or bool(
        _WORKFLOW_DESC.search(combined)
    )

    # Pure styling/framework knowledge skills (e.g. tailwind-css, shadcn, building-native-ui)
    # should default to `knowledge` unless they explicitly focus on visual taste/aesthetics.
    if (
        is_knowledge
        and is_visual
        and re.search(
            r"(?:tailwind-css|shadcn|building-native-ui|best-practices|guidelines)", name, re.I
        )
    ):
        is_visual_primary = False
    else:
        is_visual_primary = is_visual

    # Resolve primary track in strict semantic precedence.
    primary: TrackId
    if is_meta:
        primary = "meta"
    elif is_tooling_primary:
        primary = "tooling"
    elif is_visual_primary and not (
        re.search(r"(?:workshop|facilitation)", name, re.I) and is_workflow
    ):
        primary = "visual"
    elif is_prose and not (re.search(r"^lark-workflow-", name, re.I)):
        primary = "prose"
    elif is_knowledge and not (
        any(c in caps for c in ("refactor", "review", "property"))
        and not _KNOWLEDGE_NAME.search(name)
    ):
        primary = "knowledge"
    elif is_workflow:
        primary = "workflow"
    elif is_tooling_any:
        primary = "tooling"
    else:
        primary = "workflow"

    matched: list[TrackId] = [primary]
    secondary: tuple[tuple[TrackId, bool], ...] = (
        ("knowledge", is_knowledge),
        ("workflow", is_workflow),
        ("visual", is_visual),
        ("prose", is_prose),
        ("tooling", is_tooling_any),
        ("meta", is_meta),
    )
    for tid, flag in secondary:
        if flag and tid not in matched:
            matched.append(tid)
    return primary, matched


def track_catalog() -> list[dict[str, object]]:
    """Return serializable metadata for all six primary evaluation tracks."""
    return [
        {
            "id": spec.id,
            "title": spec.title,
            "description": spec.description,
            "internalization_risk": spec.internalization_risk,
            "default_modality": spec.default_modality,
            "recommended_evaluators": list(spec.recommended_evaluators),
        }
        for spec in TRACKS.values()
    ]
