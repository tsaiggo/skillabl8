"""Persistent local defaults for SkillAbl8 CLI and Web Workbench (<data_dir>/config.toml).

API keys and secrets are never stored in config.toml; credentials remain in environment variables.
"""

from __future__ import annotations

import os
import re
import shutil
import tomllib
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator

type AgentDefault = Literal["codex", "claude", "api"]
type ProviderDefault = Literal["", "openai", "anthropic", "gemini", "openai-compat"]
type LanguageCode = Literal["zh", "en"]

_CONFIG_FILENAME = "config.toml"
_MODEL_RE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}")
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_MAX_FAVORITE_MODELS = 12


def detect_default_agent() -> AgentDefault:
    """Pick the most immediately available isolated runner on this machine."""
    if shutil.which("codex"):
        return "codex"
    if shutil.which("claude"):
        return "claude"
    return "api"


def _validate_optional_model(value: str, label: str) -> str:
    clean = value.strip()
    if not clean:
        return ""
    if not _MODEL_RE.fullmatch(clean):
        raise ValueError(f"Invalid {label} model ID.")
    return clean


def _validate_optional_base_url(value: str) -> str:
    clean = value.strip()
    if not clean:
        return ""
    parsed = urlparse(clean)
    scheme = parsed.scheme.lower()
    host = parsed.hostname or ""
    if not host:
        raise ValueError("Invalid base URL. Expected https://host[/path].")
    if scheme == "http" and host not in _LOOPBACK_HOSTS:
        raise ValueError("Plain HTTP base URL requires localhost or 127.0.0.1; use HTTPS.")
    if scheme not in ("http", "https"):
        raise ValueError("Unsupported base URL scheme. Use HTTPS.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Omit credentials, query parameters, and fragments from base URL.")
    return clean.rstrip("/")


class WorkbenchConfig(BaseModel):
    """Non-secret user preferences shared between SkillAbl8 CLI and Web Workbench."""

    model_config = ConfigDict(extra="forbid")

    default_agent: AgentDefault = Field(default_factory=detect_default_agent)
    default_models: list[str] = Field(default_factory=list)
    default_judge_model: str = ""
    default_generator_model: str = ""
    default_provider: ProviderDefault = ""
    default_base_url: str = ""
    default_retries: int = Field(default=2, ge=0, le=5)
    default_runs: int = Field(default=1, ge=1, le=5)
    language: LanguageCode = "zh"

    @field_validator("default_models")
    @classmethod
    def _clean_models(cls, items: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for raw in items:
            clean = raw.strip()
            if not clean:
                continue
            if not _MODEL_RE.fullmatch(clean):
                raise ValueError(f"Invalid model ID: {clean}")
            if clean not in seen:
                seen.add(clean)
                out.append(clean)
        if len(out) > _MAX_FAVORITE_MODELS:
            raise ValueError(f"Save at most {_MAX_FAVORITE_MODELS} default models.")
        return out

    @field_validator("default_judge_model")
    @classmethod
    def _clean_judge(cls, value: str) -> str:
        return _validate_optional_model(value, "judge")

    @field_validator("default_generator_model")
    @classmethod
    def _clean_generator(cls, value: str) -> str:
        return _validate_optional_model(value, "generator")

    @field_validator("default_base_url")
    @classmethod
    def _clean_base_url(cls, value: str) -> str:
        return _validate_optional_base_url(value)


def config_path(root: Path) -> Path:
    return root / _CONFIG_FILENAME


def load_config(root: Path) -> WorkbenchConfig:
    """Load saved workbench defaults, or return auto-detected defaults if not yet saved."""
    path = config_path(root)
    if not path.is_file():
        return WorkbenchConfig()
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"Invalid {path.name}: {exc}") from None
    return WorkbenchConfig.model_validate(raw)


def _toml_str(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _serialize_toml(cfg: WorkbenchConfig) -> str:
    models = ", ".join(_toml_str(m) for m in cfg.default_models)
    lines = [
        "# SkillAbl8 Workbench & CLI defaults.",
        "# Never store API keys here; keep credentials in environment variables.",
        f"default_agent = {_toml_str(cfg.default_agent)}",
        f"default_models = [{models}]",
        f"default_judge_model = {_toml_str(cfg.default_judge_model)}",
        f"default_generator_model = {_toml_str(cfg.default_generator_model)}",
        f"default_provider = {_toml_str(cfg.default_provider)}",
        f"default_base_url = {_toml_str(cfg.default_base_url)}",
        f"default_retries = {cfg.default_retries}",
        f"default_runs = {cfg.default_runs}",
        f"language = {_toml_str(cfg.language)}",
        "",
    ]
    return "\n".join(lines)


def save_config(root: Path, cfg: WorkbenchConfig) -> Path:
    """Atomically write validated workbench preferences with owner-only permissions."""
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    dest = config_path(root)
    text = _serialize_toml(cfg)
    with NamedTemporaryFile(
        dir=root, mode="w", encoding="utf-8", delete=False, prefix=".config-", suffix=".toml"
    ) as handle:
        tmp = Path(handle.name)
        handle.write(text)
        handle.flush()
    os.chmod(tmp, 0o600)
    tmp.replace(dest)
    return dest
