"""Two-stage blind universal task synthesis for arbitrary skills.

Stage 1 extracts a sanitized CapabilityBrief (problem domain, modality, scope boundaries)
stripped of implementation recipes, rules, and examples.
Stage 2 synthesizes independent target/control tasks and blind grading rubrics from ONLY
the CapabilityBrief, then validates schema, non-leakage, and freezes provenance.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from . import providers
from .audit import Candidate, prepare_try, save_suite
from .capabilities import TRACKS, TrackId, classify, classify_tracks
from .generate import _manifest, detect_dependencies
from .generation import _destination
from .policy import implicit_issue
from .skills import Skill, resolve_skill
from .suite import (
    BenchmarkRubric,
    Expectations,
    Fingerprint,
    Generation,
    GeneratorID,
    StrictModel,
    Suite,
    Task,
    Text,
    Viewport,
)

_VISUAL_VIEWPORTS: tuple[tuple[int, int], ...] = ((390, 844), (1440, 900))
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_MODEL_RE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}")
_SKILL_REF_RE = re.compile(r"\bskill\.md\b", re.I)
_MAX_FILES_PER_TASK = 4
_MAX_FILE_BYTES = 32 * 1024


class CapabilityBrief(StrictModel):
    """Sanitized Stage 1 problem description. Never contains SKILL.md rules or examples."""

    version: Literal[1] = 1
    skill_name: Text
    skill_sha256: Fingerprint
    domain: Text
    track: TrackId | None = None
    tracks: list[TrackId] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    section_topics: list[str] = Field(default_factory=list, max_length=12)
    modality: Literal["text", "visual"] = "text"
    language: Literal["en", "zh"] = "en"
    out_of_scope_hints: list[str] = Field(default_factory=list, max_length=6)
    extraction_mode: Literal["local_stripped", "llm_abstracted", "user_supplied"] = "local_stripped"
    extractor_model: GeneratorID | None = None
    blinded_from: list[str] = Field(
        default_factory=lambda: ["skill_body", "examples", "bundled_evals"]
    )

    def stage2_view(self) -> dict[str, object]:
        """Return only blind problem-space metadata. Skill name, hash, and path stay local."""
        return {
            "domain": self.domain,
            "track": self.track,
            "tracks": list(self.tracks),
            "capabilities": list(self.capabilities),
            "section_topics": list(self.section_topics),
            "modality": self.modality,
            "language": self.language,
            "out_of_scope_hints": list(self.out_of_scope_hints),
        }

    def compact_summary(self) -> str:
        text = " ".join(self.domain.split())
        return text[:280]


class _SynthesizedCase(StrictModel):
    family: Text
    prompt: Text
    files: dict[str, str] = Field(default_factory=dict)
    criteria: list[Text] = Field(min_length=2, max_length=8)


class _SynthesisPayload(StrictModel):
    targets: list[_SynthesizedCase] = Field(min_length=3, max_length=20)
    controls: list[_SynthesizedCase] = Field(min_length=1, max_length=6)


class _Stage1Abstraction(StrictModel):
    domain: Text
    section_topics: list[Text] = Field(default_factory=list, max_length=10)
    out_of_scope_hints: list[Text] = Field(min_length=1, max_length=4)


def _strip_skill_refs(text: str, skill_name: str) -> str:
    cleaned = re.sub(r"`[^`]*`", "", text)
    cleaned = re.sub(r"https?://\S+", "", cleaned)
    cleaned = re.sub(
        r"\b(?:use|invoke|activate|trigger)\s+this\s+skill\b[^.。\n]*[.。]?",
        "",
        cleaned,
        flags=re.I,
    )
    if len(skill_name) >= 3:
        cleaned = re.sub(re.escape(skill_name), "the task domain", cleaned, flags=re.I)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -:;,.。")
    return cleaned


def _extract_headings(body: str, skill_name: str) -> list[str]:
    topics: list[str] = []
    in_fence = False
    for raw in body.splitlines():
        stripped = raw.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = re.match(r"^#{1,2}\s+(.{2,80})$", stripped)
        if not match:
            continue
        heading = _strip_skill_refs(match[1], skill_name)
        # Skip meta/instructional headings that hint at rules or bundled examples.
        if not heading or re.search(
            r"\b(?:examples?|rules?|checklists?|constraints?|forbidden|never|always|anti-?patterns?|prompts?|output format|evals?)\b|示例|规则|禁止|清单",
            heading,
            re.I,
        ):
            continue
        if heading not in topics:
            topics.append(heading[:64])
        if len(topics) >= 10:
            break
    return topics


def _default_out_of_scope(track: TrackId, tags: list[str], zh: bool) -> list[str]:
    hints: list[str] = []
    if track == "prose" or any(t in tags for t in ("writing", "editing", "humanizing")):
        hints.append(
            "逐字提取给定文本中的编号、日期或条款，不得润色或改写措辞"
            if zh
            else "Extract exact IDs, dates, or verbatim clauses from a short note without rewriting prose"
        )
    if track == "visual" or any(t in tags for t in ("frontend", "visual-design")):
        hints.append(
            "仅用纯文本列出规格要点或提取参数，不生成 HTML/CSS 代码"
            if zh
            else "Extract structured requirements or summarize a brief in plain text without designing HTML/CSS"
        )
    if track == "knowledge":
        hints.append(
            "回答同框架下的一个简单事实查询或保持合法例外代码原样，不强行套用无关重构规则"
            if zh
            else "Answer a direct factual lookup or preserve a valid intentional exception without forcing unrelated style rewrites"
        )
    if track == "workflow" or any(
        t in tags for t in ("review", "refactor", "test_design", "property")
    ):
        hints.append(
            "回答关于短代码片段的直接事实问题或提取函数名，不启动繁重的多步骤流程或修改代码"
            if zh
            else "Answer a direct factual lookup about a short snippet without launching heavyweight process ceremony or altering code"
        )
    if track == "tooling":
        hints.append(
            "仅从本地文本解析并输出字段值，明确不要调用任何外部 CLI、API 或浏览器工具"
            if zh
            else "Extract a local value directly from text without invoking external CLIs, APIs, or browser tools"
        )
    if track == "meta":
        hints.append(
            "使用相同业务词汇提出一个明确不需要路由、分流或安装 Skill 的直接事实提取任务"
            if zh
            else "Ask a direct factual question using similar domain terms that must NOT trigger routing, classification, or skill discovery"
        )
    if not hints:
        hints.append(
            "在同一主题背景下执行精确的原文信息提取，不应套用改写、扩展或额外流程"
            if zh
            else "Perform exact verbatim field extraction from a short domain note without applying extra transformations"
        )
    hints.append(
        "在同一业务词汇范围内完成一项明确不属于该能力目标的简单分类或计数任务"
        if zh
        else "Complete a simple factual lookup or count in the same topical neighborhood that does not need specialized processing"
    )
    return list(dict.fromkeys(hints))[:4]


def _resolve_modality(
    track: TrackId, tags: list[str], modality: Literal["auto", "text", "visual"]
) -> Literal["text", "visual"]:
    if modality in ("text", "visual"):
        return modality
    if track == "visual" or any(t in tags for t in ("frontend", "visual-design")):
        return "visual"
    return TRACKS[track].default_modality


def extract_brief_local(
    skill: Skill,
    *,
    modality: Literal["auto", "text", "visual"] = "auto",
    allow_external: bool = False,
) -> CapabilityBrief:
    """Stage 1 (offline): distill problem domain from frontmatter + headings only."""
    if issue := implicit_issue(skill):
        raise ValueError(issue)
    _, body = _manifest(skill)
    deps = detect_dependencies(skill)
    if deps and not allow_external:
        raise ValueError(
            f"Possible external or tool dependency ({', '.join(deps)}). "
            "Pass --allow-external to synthesize response-level tasks anyway."
        )
    tags = classify(skill)
    primary_track, all_tracks = classify_tracks(skill, capabilities=tags, dependencies=deps)
    zh = bool(re.search(r"[\u4e00-\u9fff]", skill.description))
    domain = _strip_skill_refs(skill.description, skill.name)
    if len(domain) < 8:
        domain = (
            f"General tasks covering {', '.join(tags)}"
            if tags
            else "General domain-specific assistant tasks."
        )
    return CapabilityBrief(
        skill_name=skill.name,
        skill_sha256=skill.sha256,
        domain=domain[:400],
        track=primary_track,
        tracks=all_tracks,
        capabilities=tags,
        section_topics=_extract_headings(body, skill.name),
        modality=_resolve_modality(primary_track, tags, modality),
        language="zh" if zh else "en",
        out_of_scope_hints=_default_out_of_scope(primary_track, tags, zh),
        extraction_mode="local_stripped",
        extractor_model=None,
        blinded_from=["skill_body", "examples", "bundled_evals"],
    )


def extract_brief_llm(
    skill: Skill,
    model: str,
    *,
    modality: Literal["auto", "text", "visual"] = "auto",
    allow_external: bool = False,
    provider: str | None = None,
    base_url: str | None = None,
    retries: int = 0,
    timeout: int = 90,
) -> CapabilityBrief:
    """Stage 1 (optional LLM abstractor): strip implementation rules into a sanitized brief."""
    base = extract_brief_local(skill, modality=modality, allow_external=allow_external)
    _, body = _manifest(skill)
    providers.check_credentials(
        model, provider=provider, base_url=base_url, purpose="Stage 1 capability extraction"
    )
    # Strip code blocks and limit raw body sent to Stage 1 extractor.
    stripped_body = re.sub(r"```.*?```", "[code omitted]", body, flags=re.S)[:6000]
    prompt = (
        "Read the skill description and headings below and produce an ABSTRACT problem-space brief "
        "in JSON. Describe ONLY what real user tasks belong to this domain and what adjacent tasks "
        "are out of scope.\n"
        "STRICT RULES:\n"
        "- NEVER include implementation rules, step-by-step instructions, checklists, style bans, "
        "examples, or exact answers.\n"
        "- NEVER mention the skill name.\n"
        "- Return ONLY a JSON object with keys: domain (string, <= 350 chars), "
        "section_topics (array of up to 8 short topic nouns), out_of_scope_hints (array of 2-4 "
        "adjacent control task descriptions).\n\n"
        f"Description: {skill.description}\n\n"
        f"Body excerpt:\n{stripped_body}"
    )
    resolved, raw = providers.request_json(
        model,
        [providers.TextPart(prompt)],
        timeout=timeout,
        response_format={"type": "json_object"},
        purpose="Stage 1 capability extraction",
        provider=provider,
        base_url=base_url,
        retries=retries,
    )
    try:
        parsed = _Stage1Abstraction.model_validate(raw)
    except ValidationError:
        raise ValueError("Invalid Stage 1 capability brief returned by extractor model.") from None
    clean_domain = _strip_skill_refs(parsed.domain, skill.name)[:400]
    if len(clean_domain) < 8:
        clean_domain = base.domain
    clean_topics = [
        t[:64] for raw_t in parsed.section_topics if (t := _strip_skill_refs(raw_t, skill.name))
    ][:10]
    clean_hints = [
        h[:180]
        for raw_h in parsed.out_of_scope_hints
        if (h := _strip_skill_refs(raw_h, skill.name))
    ][:4]
    return CapabilityBrief(
        skill_name=skill.name,
        skill_sha256=skill.sha256,
        domain=clean_domain,
        track=base.track,
        tracks=base.tracks,
        capabilities=base.capabilities,
        section_topics=clean_topics or base.section_topics,
        modality=base.modality,
        language=base.language,
        out_of_scope_hints=clean_hints or base.out_of_scope_hints,
        extraction_mode="llm_abstracted",
        extractor_model=resolved,
        blinded_from=["skill_body_direct", "examples", "bundled_evals"],
    )


def load_brief(path: Path, skill: Skill) -> CapabilityBrief:
    """Load a user-reviewed CapabilityBrief and verify it matches the target skill."""
    expanded = path.expanduser()
    try:
        brief = CapabilityBrief.model_validate_json(expanded.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("Invalid capability brief JSON file.") from exc
    if brief.skill_sha256 != skill.sha256:
        raise ValueError("Capability brief does not match the current skill SHA-256.")
    return brief.model_copy(update={"extraction_mode": "user_supplied"})


def save_brief(path: Path, brief: CapabilityBrief, skill: Skill) -> Path:
    """Exclusively save a private Stage 1 capability brief outside all skill directories."""
    dest = _destination(path, skill)
    dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(
        dest, "x", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)
    ) as handle:
        handle.write(brief.model_dump_json(indent=2) + "\n")
    return dest


_TRACK_GUIDANCE: dict[str, str] = {
    "knowledge": (
        "- TRACK (Knowledge & Best Practices): Focus targets on subtle framework/API pitfalls, "
        "performance bottlenecks, and version-specific correctness. Controls should test legitimate "
        "simple lookups or intentional exceptions where over-applying rules hurts accuracy.\n"
    ),
    "workflow": (
        "- TRACK (Workflow & Process): Focus targets on multi-step diagnosis, verification-before-fix, "
        "edge-case decomposition, and evidence-backed reasoning. Controls should be quick factual "
        "tasks where heavyweight process ceremony would be wasteful or wrong.\n"
    ),
    "visual": (
        "- TRACK (Visual & Aesthetic): Focus targets on distinctive hierarchy, intentional spacing, "
        "typography, responsive clarity, and eliminating generic template clutter.\n"
    ),
    "prose": (
        "- TRACK (Prose & Style): Include concrete numbers, dates, names, and constraints that MUST "
        "be preserved verbatim while improving tone and clarity. Controls should demand exact "
        "verbatim extraction without rewriting.\n"
    ),
    "tooling": (
        "- TRACK (Tooling & Integration): Focus targets on accurate CLI/API usage, flag/payload "
        "construction, auth/error boundaries, and safe dry-run planning. Controls should be local "
        "text questions that must NOT reach for external tools.\n"
    ),
    "meta": (
        "- TRACK (Meta & Routing): Focus targets on ambiguous routing, scope boundaries, and edge "
        "classifications. Controls must share vocabulary with the domain while explicitly asking for "
        "a non-routed literal answer.\n"
    ),
}


def stage2_prompt(brief: CapabilityBrief, *, targets: int, controls: int, seed: int) -> str:
    """Build the strictly-blind Stage 2 synthesis prompt from ONLY the CapabilityBrief."""
    track_note = _TRACK_GUIDANCE.get(brief.track or "", "")
    visual_note = ""
    if brief.modality == "visual":
        visual_note = (
            "- VISUAL MODALITY: Every target prompt MUST ask the solver to output a SINGLE "
            "self-contained HTML document (inline CSS, no external scripts, CDNs, or network assets) "
            "that renders cleanly on mobile (390x844) and desktop (1440x900). Criteria must evaluate "
            "observable visual hierarchy, layout, contrast, responsiveness, and brief fulfillment.\n"
            "- Control prompts in visual mode should ask for a plain-text or non-visual extraction "
            "or a minimal clean output where over-designing would fail.\n"
        )
    lang_note = (
        "Write all prompts and criteria in Simplified Chinese (简体中文)."
        if brief.language == "zh"
        else "Write all prompts and criteria in clear English."
    )
    spec = json.dumps(brief.stage2_view(), ensure_ascii=False, indent=2)
    return (
        "You are an independent benchmark author designing a blind evaluation suite.\n"
        "You are intentionally BLINDED from any specific skill implementation, rules, or examples.\n"
        "Design realistic end-user tasks and outcome-based grading criteria solely from the "
        "problem-space capability brief below.\n\n"
        f"Capability brief:\n{spec}\n\n"
        f"Requirements (variation seed {seed}):\n"
        f"- Generate EXACTLY {targets} diverse target tasks in `targets` covering distinct scenario "
        "families (typical use, edge case, ambiguous constraints, realistic messiness, preservation "
        "of factual details, etc.).\n"
        f"- Generate EXACTLY {controls} adjacent control tasks in `controls` in the same topical "
        "neighborhood where applying specialized transformation/rewriting/over-engineering would "
        "hurt accuracy (for example: verbatim extraction, exact lookup, or preserving input as-is).\n"
        f"- {lang_note}\n"
        f"{track_note}"
        f"{visual_note}"
        "- Each task object must have: `family` (short lowercase ASCII slug like `edge-case`), "
        "`prompt` (complete realistic user request), `files` (optional object mapping safe relative "
        "filenames to short UTF-8 text; empty `{}` if none needed), and `criteria` (2 to 6 concrete, "
        "observable pass/fail criteria focused on user outcome quality — NEVER referencing any skill).\n"
        "- Do NOT mention any skill, plugin, or hidden instruction in prompts or criteria.\n"
        "- Return ONLY one JSON object with keys `targets` and `controls`."
    )


def _clean_slug(raw: str, fallback: str) -> str:
    slug = _SLUG_RE.sub("-", raw.strip().lower()).strip("-")[:28]
    if not slug or not slug[0].isalnum():
        return fallback
    return slug


def _check_no_leakage(cases: list[_SynthesizedCase], skill_name: str) -> None:
    name_pat = (
        re.compile(
            rf"\b(?:use|apply|follow|with)\s+(?:the\s+)?{re.escape(skill_name)}\b"
            rf"|\b{re.escape(skill_name)}\s+skill\b",
            re.I,
        )
        if len(skill_name) >= 3
        else None
    )
    for case in cases:
        if _SKILL_REF_RE.search(case.prompt) or (name_pat and name_pat.search(case.prompt)):
            raise ValueError(
                "Synthesized prompt leaked a skill reference. Retry with a fresh seed."
            )
        if len(case.files) > _MAX_FILES_PER_TASK:
            raise ValueError("Synthesized task declares too many input files.")
        for content in case.files.values():
            if len(content.encode("utf-8")) > _MAX_FILE_BYTES:
                raise ValueError("Synthesized task input file exceeds 32 KiB.")


def build_universal(
    skill: Skill,
    brief: CapabilityBrief,
    *,
    targets: int,
    controls: int,
    seed: int,
    generator: str,
    timeout: int,
    provider: str | None = None,
    base_url: str | None = None,
    retries: int = 0,
    allow_external: bool = False,
) -> Candidate:
    """Execute Stage 2 blind synthesis, validate non-leakage, and freeze the Suite."""
    if not 3 <= targets <= 20:
        raise ValueError("Universal synthesis requires between 3 and 20 target tasks.")
    if not 1 <= controls <= 6:
        raise ValueError("Universal synthesis requires between 1 and 6 control tasks.")
    if not _MODEL_RE.fullmatch(generator):
        raise ValueError("Invalid generator model ID.")
    providers.check_credentials(
        generator, provider=provider, base_url=base_url, purpose="universal suite synthesis"
    )
    prompt = stage2_prompt(brief, targets=targets, controls=controls, seed=seed)
    resolved, raw = providers.request_json(
        generator,
        [providers.TextPart(prompt)],
        timeout=timeout,
        response_format={"type": "json_object"},
        purpose="universal suite synthesis",
        provider=provider,
        base_url=base_url,
        retries=retries,
    )
    try:
        payload = _SynthesisPayload.model_validate(raw)
    except ValidationError:
        raise ValueError(
            "Invalid universal synthesis response. Expected targets and controls with criteria."
        ) from None
    if len(payload.targets) != targets or len(payload.controls) != controls:
        raise ValueError(
            f"Expected {targets} targets and {controls} controls, got "
            f"{len(payload.targets)} targets and {len(payload.controls)} controls."
        )
    _check_no_leakage([*payload.targets, *payload.controls], skill.name)

    tasks: list[Task] = []
    families: dict[str, str] = {}
    rubrics: dict[str, BenchmarkRubric] = {}
    viewports = (
        [Viewport(width=w, height=h) for w, h in _VISUAL_VIEWPORTS]
        if brief.modality == "visual"
        else []
    )
    for i, item in enumerate(payload.targets, start=1):
        fam = _clean_slug(item.family, f"scenario-{i}")
        tid = f"abl8g-u{i}-{fam}"
        tasks.append(
            Task(
                id=tid,
                kind="qualitative",
                prompt=item.prompt.strip(),
                files=dict(item.files),
                expect=Expectations(manual=True),
            )
        )
        families[tid] = fam
        rubrics[tid] = BenchmarkRubric(
            criteria=[c.strip() for c in item.criteria],
            control=False,
            modality=brief.modality,
            viewports=list(viewports),
        )
    for i, item in enumerate(payload.controls, start=1):
        fam = _clean_slug(item.family, f"control-{i}")
        tid = f"abl8g-uc{i}-{fam}"
        tasks.append(
            Task(
                id=tid,
                kind="qualitative",
                prompt=item.prompt.strip(),
                files=dict(item.files),
                expect=Expectations(manual=True),
            )
        )
        rubrics[tid] = BenchmarkRubric(
            criteria=[c.strip() for c in item.criteria],
            control=True,
            modality="text",
            viewports=[],
        )

    meta = Generation(
        profile="universal",
        oracle="blind_rubric",
        families=families,
        seed=seed,
        skill_sha256=skill.sha256,
        generator_model=generator,
        resolved_model=resolved,
        checked_inputs=0,
        faulty_outputs=0,
        rubrics=rubrics,
        blinded_from=list(brief.blinded_from),
        capability_brief=brief.compact_summary(),
        checksum="0" * 64,
    )
    meta.checksum = meta.signature(tasks)
    suite = Suite(version=1, tasks=tasks, generation=meta)
    if resolve_skill(str(skill.path), []) != skill:
        raise ValueError("The skill changed during synthesis. Retry with the intended package.")
    candidate = prepare_try(skill, suite, None, allow_external=allow_external)
    evidence = candidate.finding.task_evidence
    if not evidence or evidence.warning:
        raise ValueError(
            "Synthesized tasks failed anti-leakage/independence checks (replayed examples or duplicates)."
        )
    return candidate


def synthesize_universal(
    skill: Skill,
    *,
    output: Path | None,
    cases: int | None,
    seed: int,
    generator: str | None,
    run: bool,
    timeout: int,
    modality: Literal["auto", "text", "visual"] = "auto",
    brief_path: Path | None = None,
    save_brief_path: Path | None = None,
    extract_model: str | None = None,
    provider: str | None = None,
    base_url: str | None = None,
    retries: int = 0,
    allow_external: bool = False,
) -> dict:
    """Two-stage blind synthesis orchestrator. Free/offline unless --run is set."""
    if run and (not generator or not output):
        raise ValueError(
            "Universal synthesis with --run requires --generator MODEL and --output FILE."
        )
    if brief_path is not None and extract_model is not None:
        raise ValueError("Use either --brief FILE or --extract-model MODEL, not both.")
    if generator is not None and not _MODEL_RE.fullmatch(generator):
        raise ValueError("Invalid generator model ID.")
    if extract_model is not None and not _MODEL_RE.fullmatch(extract_model):
        raise ValueError("Invalid --extract-model ID.")

    total = cases if cases is not None else 8
    if total < 5 or total > 22:
        raise ValueError(
            "Universal synthesis --cases must be between 5 and 22 (3-20 targets plus 2 controls)."
        )
    controls = 2
    targets = total - controls

    if brief_path is not None:
        brief = load_brief(brief_path, skill)
        if modality != "auto":
            brief = brief.model_copy(update={"modality": modality})
    elif extract_model is not None and run:
        brief = extract_brief_llm(
            skill,
            extract_model,
            modality=modality,
            allow_external=allow_external,
            provider=provider,
            base_url=base_url,
            retries=retries,
            timeout=timeout,
        )
    else:
        brief = extract_brief_local(skill, modality=modality, allow_external=allow_external)

    saved_brief: Path | None = None
    if save_brief_path is not None:
        saved_brief = save_brief(save_brief_path, brief, skill)

    dest = _destination(output, skill) if output else None
    summary: dict[str, object] = {
        "skill": skill.name,
        "skill_sha256": skill.sha256,
        "profile": "universal",
        "track": brief.track,
        "tracks": brief.tracks,
        "seed": seed,
        "targets": targets,
        "controls": controls,
        "families": targets,
        "generator_model": generator,
        "extractor_model": brief.extractor_model or extract_model,
        "extraction_mode": brief.extraction_mode,
        "modality": brief.modality,
        "language": brief.language,
        "blinded_from": brief.blinded_from,
        "brief": brief.model_dump(mode="json"),
        "saved_brief": str(saved_brief) if saved_brief else None,
        "oracle": "blind_rubric",
    }
    if not run:
        return {**summary, "mode": "plan", "output": None, "model_called": False}

    assert generator is not None and dest is not None
    candidate = build_universal(
        skill,
        brief,
        targets=targets,
        controls=controls,
        seed=seed,
        generator=generator,
        timeout=timeout,
        provider=provider,
        base_url=base_url,
        retries=retries,
        allow_external=allow_external,
    )
    meta = candidate.finding.generation
    assert meta is not None
    dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    save_suite(dest, candidate)
    return {
        **summary,
        "mode": "saved",
        "model_called": True,
        "resolved_model": meta.resolved_model,
        "families": meta.family_count,
        "output": str(dest),
        "suite_sha256": candidate.finding.suite_sha256,
        "checked_inputs": 0,
        "faulty_outputs": 0,
    }
