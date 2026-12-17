"""Multi-agent factory and direct multi-vendor API runner (OpenAI, Anthropic, Gemini, compat)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Literal

from . import providers
from .agent import Agent, Arm, Completion
from .claude import ClaudeCode
from .codex import Codex
from .policy import implicit_issue
from .skills import Skill
from .suite import Task

type AgentKind = Literal["codex", "claude", "api"]
_MANIFEST = Path(".agents/skills/target/SKILL.md")


class DirectAgent:
    """Run paired baseline vs skill-enabled trials directly via provider HTTPS APIs."""

    name = "api"

    def __init__(
        self,
        *,
        provider: str | None = None,
        base_url: str | None = None,
        retries: int = 0,
    ) -> None:
        self.provider = provider
        self.base_url = base_url
        self.retries = retries
        self.version = f"api:{provider or 'auto'}"

    async def check(self, base: Path, skill: Skill, arm: Arm) -> None:
        if issue := implicit_issue(skill):
            raise ValueError(issue)
        staged = (base / "work" / _MANIFEST).is_file()
        if arm == "baseline" and staged:
            raise ValueError("Baseline contaminated: unexpected skill staged.")
        if arm == "enabled" and not staged:
            raise ValueError("Enabled workspace is missing the staged target skill.")

    async def run(self, base: Path, task: Task, model: str) -> Completion:
        if task.expect.files:
            raise ValueError(
                "Direct API agent does not modify workspace files. Use --agent codex or claude."
            )
        cwd = base / "work"
        manifest = cwd / _MANIFEST
        instructions: str | None = None
        if manifest.is_file():
            instructions = manifest.read_text(encoding="utf-8-sig")
        prompt = task.prompt
        if task.files:
            attachments = []
            for name in sorted(task.files):
                content = (cwd / name).read_text(encoding="utf-8")
                attachments.append(f"--- FILE: {name} ---\n{content}")
            prompt = prompt + "\n\n" + "\n\n".join(attachments)
        resp = await asyncio.to_thread(
            providers.request_text,
            model,
            prompt,
            instructions=instructions,
            provider=self.provider,
            base_url=self.base_url,
            retries=self.retries,
            purpose="paired skill evaluation",
        )
        return Completion(
            answer=resp.text,
            input_tokens=resp.input_tokens,
            output_tokens=resp.output_tokens,
            skill_read="verified" if instructions is not None else "unknown",
            skill_read_evidence="api_injected" if instructions is not None else None,
        )


def build_agent(
    kind: str = "codex",
    *,
    provider: str | None = None,
    base_url: str | None = None,
    retries: int = 0,
) -> Agent:
    """Construct the requested isolated agent runner."""
    clean = kind.strip().lower()
    if clean == "codex":
        return Codex()
    if clean == "claude":
        return ClaudeCode()
    if clean == "api":
        return DirectAgent(provider=provider, base_url=base_url, retries=retries)
    raise ValueError("Unknown --agent. Choose codex, claude or api.")
