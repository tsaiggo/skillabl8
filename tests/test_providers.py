"""Multi-vendor JSON and multimodal provider transport, routing, and transient retry."""

from __future__ import annotations

import io
import json
from http.client import HTTPException
from unittest.mock import Mock

import pytest

from skillabl8 import judge_provider, providers, scenario_provider

_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00"
    b"\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82"
)
_SCHEMA = {
    "type": "json_schema",
    "name": "grade",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {"ok": {"type": "boolean"}},
        "required": ["ok"],
        "additionalProperties": False,
    },
}


class _Resp(io.BytesIO):
    def __init__(self, body: bytes, status: int = 200):
        super().__init__(body)
        self.status = status


def test_parse_model_spec_routes_vendor_prefixes_and_overrides() -> None:
    assert providers.resolve_provider("gpt-5.4") == ("openai", "gpt-5.4")
    assert providers.resolve_provider("openai:gpt-5.4") == ("openai", "gpt-5.4")
    assert providers.resolve_provider("anthropic:claude-sonnet-4-5") == (
        "anthropic",
        "claude-sonnet-4-5",
    )
    assert providers.resolve_provider("gemini:gemini-2.5-pro") == ("gemini", "gemini-2.5-pro")
    assert providers.resolve_provider("compat:deepseek-chat") == ("openai-compat", "deepseek-chat")
    assert providers.resolve_provider("claude-sonnet-4-5", provider="anthropic") == (
        "anthropic",
        "claude-sonnet-4-5",
    )
    with pytest.raises(ValueError):
        providers.resolve_provider("gpt-5.4", provider="unknown-vendor")


def test_anthropic_provider_handles_text_and_multimodal_images(monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ant-secret")
    body = {
        "model": "claude-sonnet-4-5-20260901",
        "stop_reason": "end_turn",
        "content": [{"type": "text", "text": '{"ok": true}'}],
    }
    conn = Mock()
    conn.return_value.getresponse.return_value = _Resp(json.dumps(body).encode())
    monkeypatch.setattr(providers, "HTTPSConnection", conn)

    parts = [
        providers.TextPart("Grade this"),
        providers.ImagePart(_PNG, "image/png"),
    ]
    resolved, result = providers.request_json(
        "anthropic:claude-sonnet-4-5",
        parts,
        response_format=_SCHEMA,
        instructions="Return JSON only.",
        purpose="blind visual grading",
        timeout=30,
    )
    assert resolved == "claude-sonnet-4-5-20260901"
    assert result == {"ok": True}
    conn.assert_called_once_with("api.anthropic.com", timeout=30)
    args = conn.return_value.request.call_args
    assert args.args == ("POST", "/v1/messages")
    assert args.kwargs["headers"]["x-api-key"] == "ant-secret"
    assert args.kwargs["headers"]["anthropic-version"] == "2023-06-01"
    sent = json.loads(args.kwargs["body"])
    assert sent["model"] == "claude-sonnet-4-5"
    assert sent["system"]
    content = sent["messages"][0]["content"]
    assert content[0] == {"type": "text", "text": "Grade this"}
    assert content[1]["type"] == "image"
    assert content[1]["source"]["media_type"] == "image/png"


def test_gemini_provider_handles_text_and_multimodal_images(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "gem-secret")
    body = {
        "modelVersion": "gemini-2.5-pro-001",
        "candidates": [
            {
                "finishReason": "STOP",
                "content": {"role": "model", "parts": [{"text": '{"ok": true}'}]},
            }
        ],
    }
    conn = Mock()
    conn.return_value.getresponse.return_value = _Resp(json.dumps(body).encode())
    monkeypatch.setattr(providers, "HTTPSConnection", conn)

    resolved, result = providers.request_json(
        "gemini:gemini-2.5-pro",
        [providers.TextPart("Check"), providers.ImagePart(_PNG, "image/png")],
        response_format=_SCHEMA,
        instructions="Be strict.",
        purpose="blind visual grading",
        timeout=25,
    )
    assert resolved == "gemini-2.5-pro-001"
    assert result == {"ok": True}
    conn.assert_called_once_with("generativelanguage.googleapis.com", timeout=25)
    args = conn.return_value.request.call_args
    assert args.args == ("POST", "/v1beta/models/gemini-2.5-pro:generateContent")
    assert args.kwargs["headers"]["x-goog-api-key"] == "gem-secret"
    sent = json.loads(args.kwargs["body"])
    assert sent["generationConfig"]["responseMimeType"] == "application/json"
    assert sent["contents"][0]["parts"][1]["inlineData"]["mimeType"] == "image/png"


def test_openai_compat_provider_validates_base_url_and_handles_chat_completions(
    monkeypatch,
) -> None:
    monkeypatch.setenv("SKILLABL8_API_KEY", "compat-secret")
    body = {
        "model": "deepseek-chat-v3",
        "choices": [
            {"finish_reason": "stop", "message": {"role": "assistant", "content": '{"ok": true}'}}
        ],
    }
    http_conn = Mock()
    http_conn.return_value.getresponse.return_value = _Resp(json.dumps(body).encode())
    monkeypatch.setattr(providers, "HTTPConnection", http_conn)

    resolved, result = providers.request_json(
        "compat:deepseek-chat",
        [providers.TextPart("Check"), providers.ImagePart(_PNG, "image/png")],
        response_format=_SCHEMA,
        instructions="Return JSON.",
        purpose="blind grading",
        timeout=20,
        base_url="http://127.0.0.1:11434/v1",
    )
    assert resolved == "deepseek-chat-v3"
    assert result == {"ok": True}
    http_conn.assert_called_once_with("127.0.0.1", 11434, timeout=20)
    args = http_conn.return_value.request.call_args
    assert args.args == ("POST", "/v1/chat/completions")
    assert args.kwargs["headers"]["Authorization"] == "Bearer compat-secret"

    # Plain HTTP to non-loopback host must be rejected.
    with pytest.raises(ValueError, match="HTTPS"):
        providers.request_json(
            "compat:deepseek-chat",
            [providers.TextPart("Check")],
            response_format=_SCHEMA,
            purpose="blind grading",
            base_url="http://remote.example.com/v1",
        )


def test_transient_retry_retries_429_and_503_but_never_401_or_refusal(monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ant-secret")
    monkeypatch.setattr(providers.time, "sleep", lambda _s: None)
    ok_body = json.dumps(
        {
            "model": "claude-sonnet-4-5",
            "stop_reason": "end_turn",
            "content": [{"type": "text", "text": '{"ok": true}'}],
        }
    ).encode()
    conn = Mock()
    conn.return_value.getresponse.side_effect = [
        _Resp(b"rate limited", status=429),
        _Resp(b"unavailable", status=503),
        _Resp(ok_body, status=200),
    ]
    monkeypatch.setattr(providers, "HTTPSConnection", conn)

    resolved, result = providers.request_json(
        "anthropic:claude-sonnet-4-5",
        [providers.TextPart("Hi")],
        response_format=_SCHEMA,
        purpose="blind grading",
        retries=2,
    )
    assert resolved == "claude-sonnet-4-5" and result == {"ok": True}
    assert conn.call_count == 3

    # 401 must NOT retry even with retries=3.
    conn.reset_mock()
    conn.return_value.getresponse.side_effect = [_Resp(b"bad key", status=401)]
    with pytest.raises(ValueError, match="HTTP 401"):
        providers.request_json(
            "anthropic:claude-sonnet-4-5",
            [providers.TextPart("Hi")],
            response_format=_SCHEMA,
            purpose="blind grading",
            retries=3,
        )
    assert conn.call_count == 1

    # Anthropic refusal must raise RefusalError without retrying.
    conn.reset_mock()
    refusal = json.dumps(
        {
            "model": "claude-sonnet-4-5",
            "stop_reason": "refusal",
            "content": [{"type": "text", "text": "private refusal"}],
        }
    ).encode()
    conn.return_value.getresponse.side_effect = [_Resp(refusal, status=200)]
    with pytest.raises(scenario_provider.RefusalError) as err:
        providers.request_json(
            "anthropic:claude-sonnet-4-5",
            [providers.TextPart("Hi")],
            response_format=_SCHEMA,
            purpose="blind grading",
            retries=3,
        )
    assert "private refusal" not in str(err.value)
    assert conn.call_count == 1


def test_judge_provider_routes_non_openai_models_through_providers(monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ant-secret")
    verdict = {
        "A": [{"index": 1, "verdict": "pass", "reason": "Good.", "evidence": "ok"}],
        "B": [{"index": 1, "verdict": "fail", "reason": "Bad.", "evidence": ""}],
    }
    body = {
        "model": "claude-sonnet-4-5",
        "stop_reason": "end_turn",
        "content": [{"type": "text", "text": json.dumps(verdict)}],
    }
    conn = Mock()
    conn.return_value.getresponse.return_value = _Resp(json.dumps(body).encode())
    monkeypatch.setattr(providers, "HTTPSConnection", conn)
    payload = {"prompt": "Test", "files": {}, "criteria": ["Be ok"], "A": "ok", "B": "no"}
    resolved, raw = judge_provider.evaluate("anthropic:claude-sonnet-4-5", payload, timeout=20)
    assert resolved == "claude-sonnet-4-5" and raw == verdict
    conn.assert_called_once_with("api.anthropic.com", timeout=20)


def test_network_exception_redacts_secrets_and_respects_retries(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "gem-secret")
    monkeypatch.setattr(providers.time, "sleep", lambda _s: None)
    conn = Mock()
    conn.return_value.getresponse.side_effect = TimeoutError("gem-secret leaked")
    monkeypatch.setattr(providers, "HTTPSConnection", conn)
    with pytest.raises(providers.TransientProviderError) as err:
        providers.request_json(
            "gemini:gemini-2.5-pro",
            [providers.TextPart("Hi")],
            response_format=_SCHEMA,
            purpose="blind grading",
            retries=1,
        )
    assert "gem-secret" not in str(err.value)
    assert conn.call_count == 2

    conn.reset_mock()
    conn.return_value.getresponse.side_effect = HTTPException("gem-secret")
    with pytest.raises(ValueError) as err2:
        providers.request_json(
            "gemini:gemini-2.5-pro",
            [providers.TextPart("Hi")],
            response_format=_SCHEMA,
            purpose="blind grading",
            retries=0,
        )
    assert "gem-secret" not in str(err2.value)
    assert conn.call_count == 1
