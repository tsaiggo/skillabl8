"""Scenario proposals and the shared, single-request OpenAI Responses transport."""

import json
import os
import re
from contextlib import closing
from http.client import HTTPException, HTTPSConnection

from .evaluators import parse_json

_MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}")
_MAX_RESPONSE_BYTES = 1024 * 1024


class RefusalError(ValueError):
    """A complete, explicit provider refusal, without the provider's private text."""


def _read_response(raw: bytes) -> tuple[str, dict]:
    """Accept one completed final answer, never a tool call or partial text."""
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
    if not isinstance(model, str) or not _MODEL.fullmatch(model) or not isinstance(output, list):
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
    if not isinstance(content, list) or len(content) != 1:
        raise ValueError
    part = content[0]
    if not isinstance(part, dict):
        raise ValueError
    if part.get("type") == "refusal" and isinstance(part.get("refusal"), str):
        raise RefusalError("The model declined the request.")
    if part.get("type") != "output_text" or "refusal" in part:
        raise ValueError
    text = part.get("text")
    if not isinstance(text, str):
        raise ValueError
    result = parse_json(text)
    if not isinstance(result, dict):
        raise ValueError
    return model, result


def _request_json(
    model: str,
    prompt: str | list[dict],
    *,
    timeout: int,
    connection_type: type[HTTPSConnection],
    response_format: dict,
    purpose: str,
    instructions: str | None = None,
) -> tuple[str, dict]:
    """One fixed endpoint, no tools, no redirects, no retries, no saved responses."""
    key = os.environ.get("CODEX_API_KEY", "").strip()
    if not key or not key.isascii() or not key.isprintable():
        raise ValueError(f"Set CODEX_API_KEY for {purpose}.")
    if (
        not isinstance(model, str)
        or not _MODEL.fullmatch(model)
        or type(timeout) is not int
        or not 1 <= timeout <= 600
    ):
        raise ValueError("Expected a valid model ID and a timeout of 1–600 seconds.")
    request = {
        "model": model,
        "input": prompt,
        "store": False,
        "max_output_tokens": 8192,
        "text": {"format": response_format},
    }
    if instructions is not None:
        request["instructions"] = instructions
    body = json.dumps(request).encode()
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
    try:
        with closing(connection_type("api.openai.com", timeout=timeout)) as connection:
            connection.request("POST", "/v1/responses", body=body, headers=headers)
            with connection.getresponse() as response:
                status = response.status
                raw = response.read(_MAX_RESPONSE_BYTES + 1) if status == 200 else b""
    except (OSError, HTTPException, ValueError):
        raise ValueError(f"Could not complete the {purpose} request.") from None
    if status != 200:
        raise ValueError(f"Request failed (HTTP {status}). Check API access and model.")
    if len(raw) > _MAX_RESPONSE_BYTES:
        raise ValueError("The model response exceeds 1 MiB.")
    try:
        return _read_response(raw)
    except RefusalError:
        raise
    except ValueError:
        raise ValueError(f"Expected one complete JSON object for {purpose}.") from None


def propose(
    model: str,
    prompt: str,
    *,
    timeout: int = 90,
    provider: str | None = None,
    base_url: str | None = None,
    retries: int = 0,
) -> tuple[str, dict]:
    """Return the resolved model ID and untrusted JSON. The caller checks the scenario schema."""
    if "JSON" not in prompt:
        raise ValueError("The generator prompt must explicitly request JSON.")
    from . import providers

    vendor, _ = providers.resolve_provider(model, provider=provider, base_url=base_url)
    if vendor == "openai" and provider is None and base_url is None and retries == 0:
        return _request_json(
            model,
            prompt,
            timeout=timeout,
            connection_type=HTTPSConnection,
            response_format={"type": "json_object"},
            purpose="scenario generation",
        )
    return providers.request_json(
        model,
        [providers.TextPart(prompt)],
        timeout=timeout,
        response_format={"type": "json_object"},
        purpose="scenario generation",
        provider=provider,
        base_url=base_url,
        retries=retries,
    )
