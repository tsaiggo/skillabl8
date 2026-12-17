"""Offline intent labels. Eligibility, dependencies and evidence are checked separately."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from .generate import _CSV_TO_JSON, _OPEN_ENDED, _csv_conflict, _documented, _manifest
from .refactor_cases import matches_refactor
from .review_cases import matches_review
from .skills import Skill
from .test_design import matches_design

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
