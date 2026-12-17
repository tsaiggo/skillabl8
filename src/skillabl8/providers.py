"""Unified multi-vendor HTTPS transport for OpenAI, Anthropic, Gemini, and compatible APIs."""

from __future__ import annotations

import base64
import json
import os
import re
import time
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from typing import Final, Literal
from urllib.parse import urlparse

from .evaluators import parse_json
from .scenario_provider import RefusalError, _read_response

type ProviderName = Literal["openai", "anthropic", "gemini", "openai-compat"]

_VALID_PROVIDERS: Final[frozenset[str]] = frozenset(
    {"openai", "anthropic", "gemini", "openai-compat"}
)
_PREFIXES: Final[dict[str, ProviderName]] = {
    "openai": "openai",
    "anthropic": "anthropic",
    "claude": "anthropic",
    "gemini": "gemini",
    "google": "gemini",
    "compat": "openai-compat",
    "openai-compat": "openai-compat",
}
_MODEL_RE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}")
_TRANSIENT_HTTP: Final[frozenset[int]] = frozenset({429, 500, 502, 503, 504})
_MAX_RESPONSE_BYTES: Final[int] = 1024 * 1024
_LOOPBACK_HOSTS: Final[frozenset[str]] = frozenset({"127.0.0.1", "localhost", "::1"})


class TransientProviderError(ValueError):
    """Retryable HTTP 429/5xx or timeout error with secrets redacted."""


@dataclass(frozen=True, slots=True)
class TextPart:
    text: str


@dataclass(frozen=True, slots=True)
class ImagePart:
    data: bytes
    media_type: str = "image/png"


type ContentPart = TextPart | ImagePart


@dataclass(frozen=True, slots=True)
class TextResponse:
    model: str
    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None


def resolve_provider(
    model: str, *, provider: str | None = None, base_url: str | None = None
) -> tuple[ProviderName, str]:
    """Resolve vendor and clean model ID from an explicit flag or vendor:model prefix."""
    if not isinstance(model, str) or not model.strip():
        raise ValueError("Expected a valid model ID.")
    raw = model.strip()
    if provider is not None:
        key = provider.strip().lower()
        if key not in _VALID_PROVIDERS:
            raise ValueError("Unknown provider. Choose openai, anthropic, gemini or openai-compat.")
        prefix, sep, rest = raw.partition(":")
        clean = rest if sep and _PREFIXES.get(prefix.lower()) == key and rest else raw
        return key, clean  # type: ignore[return-value]
    if base_url:
        prefix, sep, rest = raw.partition(":")
        clean = rest if sep and prefix.lower() in ("compat", "openai-compat") and rest else raw
        return "openai-compat", clean
    prefix, sep, rest = raw.partition(":")
    if sep and prefix.lower() in _PREFIXES and rest:
        return _PREFIXES[prefix.lower()], rest
    return "openai", raw


def env_key_name(provider: ProviderName) -> str:
    return {
        "openai": "CODEX_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "gemini": "GEMINI_API_KEY",
        "openai-compat": "SKILLABL8_API_KEY",
    }[provider]


def _validate_base_url(base_url: str) -> tuple[str, str, int | None, str]:
    parsed = urlparse(base_url.strip())
    scheme = parsed.scheme.lower()
    host = parsed.hostname or ""
    if not host:
        raise ValueError("Invalid --base-url. Expected https://host[/path].")
    if scheme == "http" and host not in _LOOPBACK_HOSTS:
        raise ValueError("Plain HTTP --base-url requires localhost or 127.0.0.1; use HTTPS.")
    if scheme not in ("http", "https"):
        raise ValueError("Unsupported --base-url scheme. Use HTTPS.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Omit credentials, query parameters and fragments from --base-url.")
    path = parsed.path.rstrip("/")
    return scheme, host, parsed.port, path


def resolve_api_key(
    provider: ProviderName, *, base_url: str | None = None, purpose: str = "model request"
) -> str:
    """Resolve and validate API credentials for the chosen provider."""
    if provider == "openai":
        key = os.environ.get("CODEX_API_KEY", "").strip()
        if not key or not key.isascii() or not key.isprintable():
            raise ValueError(f"Set CODEX_API_KEY for {purpose}.")
        return key
    if provider == "anthropic":
        key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
        if not key or not key.isascii() or not key.isprintable():
            raise ValueError(f"Set ANTHROPIC_API_KEY for {purpose}.")
        return key
    if provider == "gemini":
        key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
        if not key or not key.isascii() or not key.isprintable():
            raise ValueError(f"Set GEMINI_API_KEY for {purpose}.")
        return key
    # openai-compat
    effective_url = (base_url or os.environ.get("SKILLABL8_BASE_URL", "")).strip()
    if not effective_url:
        raise ValueError("Set --base-url or SKILLABL8_BASE_URL for openai-compat provider.")
    _, host, _, _ = _validate_base_url(effective_url)
    key = (os.environ.get("SKILLABL8_API_KEY") or os.environ.get("OPENAI_API_KEY") or "").strip()
    if not key and host in _LOOPBACK_HOSTS:
        return ""
    if not key or not key.isascii() or not key.isprintable():
        raise ValueError(f"Set SKILLABL8_API_KEY (or OPENAI_API_KEY) for {purpose}.")
    return key


def check_credentials(
    model: str,
    *,
    provider: str | None = None,
    base_url: str | None = None,
    purpose: str = "model request",
) -> ProviderName:
    vendor, _ = resolve_provider(model, provider=provider, base_url=base_url)
    resolve_api_key(vendor, base_url=base_url, purpose=purpose)
    return vendor


def _post(
    scheme: str,
    host: str,
    port: int | None,
    path: str,
    body: bytes,
    headers: dict[str, str],
    *,
    timeout: int,
    purpose: str,
    retries: int,
) -> bytes:
    """Execute one POST request with optional bounded retries on 429/5xx/timeout only."""
    if type(retries) is not int or not 0 <= retries <= 5:
        raise ValueError("Retries must be an integer between 0 and 5.")
    last_error: ValueError | None = None
    for attempt in range(retries + 1):
        if attempt:
            time.sleep(min(8.0, 0.5 * (2 ** (attempt - 1))))
        try:
            if scheme == "http":
                conn = HTTPConnection(host, port, timeout=timeout)
            else:
                conn = (
                    HTTPSConnection(host, port, timeout=timeout)
                    if port is not None
                    else HTTPSConnection(host, timeout=timeout)
                )
            with closing(conn) as connection:
                connection.request("POST", path, body=body, headers=headers)
                with connection.getresponse() as response:
                    status = response.status
                    raw = response.read(_MAX_RESPONSE_BYTES + 1) if status == 200 else b""
        except TimeoutError:
            last_error = TransientProviderError(f"Timed out waiting for {purpose}.")
            continue
        except (OSError, HTTPException, ValueError):
            raise ValueError(f"Could not complete the {purpose} request.") from None
        if status == 200:
            if len(raw) > _MAX_RESPONSE_BYTES:
                raise ValueError("The model response exceeds 1 MiB.")
            return raw
        if status in _TRANSIENT_HTTP:
            last_error = TransientProviderError(
                f"Request failed (HTTP {status}). Retry or check provider rate limits."
            )
            continue
        raise ValueError(f"Request failed (HTTP {status}). Check API access and model.")
    assert last_error is not None
    raise last_error


def _extract_json_object(text: str) -> dict:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        m = re.fullmatch(r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```", cleaned, re.I | re.S)
        if m:
            cleaned = m[1].strip()
    parsed = parse_json(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError
    return parsed


def _build_openai_input(parts: Sequence[ContentPart]) -> str | list[dict]:
    if len(parts) == 1 and isinstance(parts[0], TextPart):
        return parts[0].text
    content: list[dict] = []
    for part in parts:
        if isinstance(part, TextPart):
            content.append({"type": "input_text", "text": part.text})
        else:
            b64 = base64.b64encode(part.data).decode("ascii")
            content.append(
                {
                    "type": "input_image",
                    "image_url": f"data:{part.media_type};base64,{b64}",
                    "detail": "high",
                }
            )
    return [{"role": "user", "content": content}]


def _build_anthropic_content(parts: Sequence[ContentPart]) -> list[dict]:
    content: list[dict] = []
    for part in parts:
        if isinstance(part, TextPart):
            content.append({"type": "text", "text": part.text})
        else:
            b64 = base64.b64encode(part.data).decode("ascii")
            content.append(
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": part.media_type, "data": b64},
                }
            )
    return content


def _build_gemini_parts(parts: Sequence[ContentPart]) -> list[dict]:
    out: list[dict] = []
    for part in parts:
        if isinstance(part, TextPart):
            out.append({"text": part.text})
        else:
            b64 = base64.b64encode(part.data).decode("ascii")
            out.append({"inlineData": {"mimeType": part.media_type, "data": b64}})
    return out


def _build_compat_content(parts: Sequence[ContentPart]) -> str | list[dict]:
    if len(parts) == 1 and isinstance(parts[0], TextPart):
        return parts[0].text
    content: list[dict] = []
    for part in parts:
        if isinstance(part, TextPart):
            content.append({"type": "text", "text": part.text})
        else:
            b64 = base64.b64encode(part.data).decode("ascii")
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{part.media_type};base64,{b64}", "detail": "high"},
                }
            )
    return content


def _strip_additional_props(schema: object) -> object:
    """Gemini responseSchema rejects additionalProperties."""
    if isinstance(schema, dict):
        return {
            k: _strip_additional_props(v) for k, v in schema.items() if k != "additionalProperties"
        }
    if isinstance(schema, list):
        return [_strip_additional_props(v) for v in schema]
    return schema


def _read_anthropic(raw: bytes, fallback_model: str) -> TextResponse:
    data = parse_json(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError
    stop = data.get("stop_reason")
    if stop == "refusal":
        raise RefusalError("The model declined the request.")
    if stop not in ("end_turn", "stop_sequence"):
        raise ValueError
    model = data.get("model") or fallback_model
    if not isinstance(model, str) or not _MODEL_RE.fullmatch(model):
        raise ValueError
    blocks = data.get("content")
    if not isinstance(blocks, list) or not blocks:
        raise ValueError
    texts: list[str] = []
    for b in blocks:
        if isinstance(b, dict) and b.get("type") == "text":
            t = b.get("text")
            if isinstance(t, str):
                texts.append(t)
    if not texts:
        raise ValueError
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    in_tok = usage.get("input_tokens") if isinstance(usage, dict) else None
    out_tok = usage.get("output_tokens") if isinstance(usage, dict) else None
    return TextResponse(
        model=model,
        text="\n".join(texts),
        input_tokens=in_tok if type(in_tok) is int and in_tok >= 0 else None,
        output_tokens=out_tok if type(out_tok) is int and out_tok >= 0 else None,
    )


def _read_gemini(raw: bytes, fallback_model: str) -> TextResponse:
    data = parse_json(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError
    candidates = data.get("candidates")
    if not isinstance(candidates, list) or not candidates or not isinstance(candidates[0], dict):
        raise ValueError
    cand = candidates[0]
    reason = cand.get("finishReason")
    if reason in ("SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"):
        raise RefusalError("The model declined the request.")
    if reason not in ("STOP", None):
        raise ValueError
    content = cand.get("content")
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list) or not parts:
        raise ValueError
    texts: list[str] = []
    for p in parts:
        if isinstance(p, dict):
            t = p.get("text")
            if isinstance(t, str):
                texts.append(t)
    if not texts:
        raise ValueError
    model = data.get("modelVersion") or fallback_model
    if not isinstance(model, str) or not _MODEL_RE.fullmatch(model):
        raise ValueError
    meta = data.get("usageMetadata") if isinstance(data.get("usageMetadata"), dict) else {}
    in_tok = meta.get("promptTokenCount") if isinstance(meta, dict) else None
    out_tok = meta.get("candidatesTokenCount") if isinstance(meta, dict) else None
    return TextResponse(
        model=model,
        text="\n".join(texts),
        input_tokens=in_tok if type(in_tok) is int and in_tok >= 0 else None,
        output_tokens=out_tok if type(out_tok) is int and out_tok >= 0 else None,
    )


def _read_compat(raw: bytes, fallback_model: str) -> TextResponse:
    data = parse_json(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ValueError
    choice = choices[0]
    if choice.get("finish_reason") not in ("stop", None):
        raise ValueError
    msg = choice.get("message")
    if not isinstance(msg, dict):
        raise ValueError
    refusal = msg.get("refusal")
    if isinstance(refusal, str) and refusal.strip():
        raise RefusalError("The model declined the request.")
    text = msg.get("content")
    if not isinstance(text, str):
        raise ValueError
    model = data.get("model") or fallback_model
    if not isinstance(model, str) or not _MODEL_RE.fullmatch(model):
        raise ValueError
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    in_tok = usage.get("prompt_tokens") if isinstance(usage, dict) else None
    out_tok = usage.get("completion_tokens") if isinstance(usage, dict) else None
    return TextResponse(
        model=model,
        text=text,
        input_tokens=in_tok if type(in_tok) is int and in_tok >= 0 else None,
        output_tokens=out_tok if type(out_tok) is int and out_tok >= 0 else None,
    )


def _read_openai_text(raw: bytes) -> TextResponse:
    data = parse_json(raw.decode("utf-8"))
    if (
        not isinstance(data, dict)
        or data.get("status") != "completed"
        or data.get("error") is not None
        or data.get("incomplete_details") is not None
    ):
        raise ValueError
    model = data.get("model")
    output = data.get("output")
    if not isinstance(model, str) or not _MODEL_RE.fullmatch(model) or not isinstance(output, list):
        raise ValueError
    message = None
    for item in output:
        if not isinstance(item, dict):
            raise ValueError
        if item.get("type") == "reasoning" and item.get("status") in (None, "completed"):
            continue
        if (
            message is not None
            or item.get("type") != "message"
            or item.get("role") != "assistant"
            or item.get("phase") not in (None, "final_answer")
            or item.get("status") != "completed"
        ):
            raise ValueError
        message = item
    content = message.get("content") if message else None
    if not isinstance(content, list) or len(content) != 1 or not isinstance(content[0], dict):
        raise ValueError
    part = content[0]
    if part.get("type") == "refusal" and isinstance(part.get("refusal"), str):
        raise RefusalError("The model declined the request.")
    text_val = part.get("text")
    if part.get("type") != "output_text" or not isinstance(text_val, str):
        raise ValueError
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    in_tok = usage.get("input_tokens") if isinstance(usage, dict) else None
    out_tok = usage.get("output_tokens") if isinstance(usage, dict) else None
    return TextResponse(
        model=model,
        text=text_val,
        input_tokens=in_tok if type(in_tok) is int and in_tok >= 0 else None,
        output_tokens=out_tok if type(out_tok) is int and out_tok >= 0 else None,
    )


def request_json(
    model: str,
    parts: Sequence[ContentPart],
    *,
    response_format: dict,
    purpose: str,
    instructions: str | None = None,
    timeout: int = 90,
    provider: str | None = None,
    base_url: str | None = None,
    retries: int = 0,
) -> tuple[str, dict]:
    """Request one structured JSON object across OpenAI, Anthropic, Gemini, or compatible APIs."""
    vendor, clean_model = resolve_provider(model, provider=provider, base_url=base_url)
    if (
        not _MODEL_RE.fullmatch(clean_model)
        or type(timeout) is not int
        or not 1 <= timeout <= 600
        or not parts
    ):
        raise ValueError("Expected a valid model ID and a timeout of 1–600 seconds.")
    key = resolve_api_key(vendor, base_url=base_url, purpose=purpose)

    if vendor == "openai":
        req: dict[str, object] = {
            "model": clean_model,
            "input": _build_openai_input(parts),
            "store": False,
            "max_output_tokens": 8192,
            "text": {"format": response_format},
        }
        if instructions is not None:
            req["instructions"] = instructions
        raw = _post(
            "https",
            "api.openai.com",
            None,
            "/v1/responses",
            json.dumps(req).encode(),
            {"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
            timeout=timeout,
            purpose=purpose,
            retries=retries,
        )
        try:
            return _read_response(raw)
        except RefusalError:
            raise
        except ValueError:
            raise ValueError(f"Expected one complete JSON object for {purpose}.") from None

    if vendor == "anthropic":
        sys_prompt = instructions or ""
        if response_format.get("type") == "json_schema":
            schema_note = (
                "\nReturn ONLY a valid JSON object matching this exact schema (no markdown fences): "
                + json.dumps(response_format["schema"], separators=(",", ":"))
            )
            sys_prompt = (sys_prompt + schema_note).strip()
        req = {
            "model": clean_model,
            "max_tokens": 8192,
            "messages": [{"role": "user", "content": _build_anthropic_content(parts)}],
        }
        if sys_prompt:
            req["system"] = sys_prompt
        raw = _post(
            "https",
            "api.anthropic.com",
            None,
            "/v1/messages",
            json.dumps(req).encode(),
            {
                "Content-Type": "application/json",
                "x-api-key": key,
                "anthropic-version": "2023-06-01",
            },
            timeout=timeout,
            purpose=purpose,
            retries=retries,
        )
        try:
            resp = _read_anthropic(raw, clean_model)
            return resp.model, _extract_json_object(resp.text)
        except RefusalError:
            raise
        except ValueError:
            raise ValueError(f"Expected one complete JSON object for {purpose}.") from None

    if vendor == "gemini":
        gen_cfg: dict[str, object] = {
            "maxOutputTokens": 8192,
            "responseMimeType": "application/json",
        }
        if response_format.get("type") == "json_schema" and "schema" in response_format:
            gen_cfg["responseSchema"] = _strip_additional_props(response_format["schema"])
        req = {
            "contents": [{"role": "user", "parts": _build_gemini_parts(parts)}],
            "generationConfig": gen_cfg,
        }
        if instructions:
            req["systemInstruction"] = {"parts": [{"text": instructions}]}
        raw = _post(
            "https",
            "generativelanguage.googleapis.com",
            None,
            f"/v1beta/models/{clean_model}:generateContent",
            json.dumps(req).encode(),
            {"Content-Type": "application/json", "x-goog-api-key": key},
            timeout=timeout,
            purpose=purpose,
            retries=retries,
        )
        try:
            resp = _read_gemini(raw, clean_model)
            return resp.model, _extract_json_object(resp.text)
        except RefusalError:
            raise
        except ValueError:
            raise ValueError(f"Expected one complete JSON object for {purpose}.") from None

    # openai-compat
    effective_url = (base_url or os.environ.get("SKILLABL8_BASE_URL", "")).strip()
    scheme, host, port, prefix_path = _validate_base_url(effective_url)
    messages: list[dict] = []
    if instructions:
        messages.append({"role": "system", "content": instructions})
    messages.append({"role": "user", "content": _build_compat_content(parts)})
    fmt: dict[str, object] = {"type": "json_object"}
    if response_format.get("type") == "json_schema":
        fmt = {
            "type": "json_schema",
            "json_schema": {
                "name": response_format.get("name", "response"),
                "strict": True,
                "schema": response_format["schema"],
            },
        }
    req = {
        "model": clean_model,
        "messages": messages,
        "max_tokens": 8192,
        "response_format": fmt,
    }
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    raw = _post(
        scheme,
        host,
        port,
        f"{prefix_path}/chat/completions",
        json.dumps(req).encode(),
        headers,
        timeout=timeout,
        purpose=purpose,
        retries=retries,
    )
    try:
        resp = _read_compat(raw, clean_model)
        return resp.model, _extract_json_object(resp.text)
    except RefusalError:
        raise
    except ValueError:
        raise ValueError(f"Expected one complete JSON object for {purpose}.") from None


def request_text(
    model: str,
    prompt: str,
    *,
    instructions: str | None = None,
    timeout: int = 120,
    provider: str | None = None,
    base_url: str | None = None,
    retries: int = 0,
    purpose: str = "direct model evaluation",
) -> TextResponse:
    """Request one text completion across OpenAI, Anthropic, Gemini, or compatible APIs."""
    vendor, clean_model = resolve_provider(model, provider=provider, base_url=base_url)
    if not _MODEL_RE.fullmatch(clean_model) or type(timeout) is not int or not 1 <= timeout <= 600:
        raise ValueError("Expected a valid model ID and a timeout of 1–600 seconds.")
    key = resolve_api_key(vendor, base_url=base_url, purpose=purpose)

    if vendor == "openai":
        req: dict[str, object] = {
            "model": clean_model,
            "input": prompt,
            "store": False,
            "max_output_tokens": 8192,
        }
        if instructions:
            req["instructions"] = instructions
        raw = _post(
            "https",
            "api.openai.com",
            None,
            "/v1/responses",
            json.dumps(req).encode(),
            {"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
            timeout=timeout,
            purpose=purpose,
            retries=retries,
        )
        return _read_openai_text(raw)

    if vendor == "anthropic":
        req = {
            "model": clean_model,
            "max_tokens": 8192,
            "messages": [{"role": "user", "content": prompt}],
        }
        if instructions:
            req["system"] = instructions
        raw = _post(
            "https",
            "api.anthropic.com",
            None,
            "/v1/messages",
            json.dumps(req).encode(),
            {
                "Content-Type": "application/json",
                "x-api-key": key,
                "anthropic-version": "2023-06-01",
            },
            timeout=timeout,
            purpose=purpose,
            retries=retries,
        )
        return _read_anthropic(raw, clean_model)

    if vendor == "gemini":
        req = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"maxOutputTokens": 8192},
        }
        if instructions:
            req["systemInstruction"] = {"parts": [{"text": instructions}]}
        raw = _post(
            "https",
            "generativelanguage.googleapis.com",
            None,
            f"/v1beta/models/{clean_model}:generateContent",
            json.dumps(req).encode(),
            {"Content-Type": "application/json", "x-goog-api-key": key},
            timeout=timeout,
            purpose=purpose,
            retries=retries,
        )
        return _read_gemini(raw, clean_model)

    effective_url = (base_url or os.environ.get("SKILLABL8_BASE_URL", "")).strip()
    scheme, host, port, prefix_path = _validate_base_url(effective_url)
    messages: list[dict] = []
    if instructions:
        messages.append({"role": "system", "content": instructions})
    messages.append({"role": "user", "content": prompt})
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    raw = _post(
        scheme,
        host,
        port,
        f"{prefix_path}/chat/completions",
        json.dumps({"model": clean_model, "messages": messages, "max_tokens": 8192}).encode(),
        headers,
        timeout=timeout,
        purpose=purpose,
        retries=retries,
    )
    return _read_compat(raw, clean_model)
