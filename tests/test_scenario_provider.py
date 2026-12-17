"""Simulate Responses API traffic without sending prompts or spending credits."""

import io
import json
from http.client import HTTPException

import pytest

from skillabl8 import scenario_provider as provider

MODEL = "gpt-6.3-astra"
SNAPSHOT = MODEL + "-2026-12-01"
PROMPT = "Return JSON for PRIVATE_BRIEF"
KEY = "private-credential"
TEXT = {"type": "output_text", "text": '{"families": ["pagination"]}'}
MESSAGE = {"type": "message", "role": "assistant", "status": "completed", "content": [TEXT]}
REASONING = {"type": "reasoning", "summary": []}
BODY = {"status": "completed", "model": SNAPSHOT, "output": [REASONING, MESSAGE]}
VALID = json.dumps(BODY).encode()


class FakeResponse(io.BytesIO):
    status = 200


@pytest.fixture
def transport(monkeypatch):
    monkeypatch.setenv("CODEX_API_KEY", KEY)

    class Connection:
        calls = []
        response = FakeResponse(VALID)

        def __init__(self, host, *, timeout):
            assert host == "api.openai.com" and timeout == 33
            self.closed = False
            self.calls.append(self)

        def request(self, method, path, body, headers):
            self.request_data = method, path, json.loads(body), headers

        def getresponse(self):
            return self.response

        def close(self):
            self.closed = True

    monkeypatch.setattr(provider, "HTTPSConnection", Connection)
    return Connection


def test_stateless_generation_returns_resolved_model_and_object(transport):
    assert provider.propose(MODEL, PROMPT, timeout=33) == (SNAPSHOT, {"families": ["pagination"]})
    (connection,) = transport.calls
    assert connection.closed and connection.response.closed
    method, path, body, headers = connection.request_data
    assert (method, path) == ("POST", "/v1/responses")
    assert headers["Authorization"] == f"Bearer {KEY}"
    assert headers["Content-Type"] == "application/json"
    assert body["model"] == MODEL and body["input"] == PROMPT
    assert body["store"] is False and not body.get("tools")
    assert body["text"] == {"format": {"type": "json_object"}}
    assert 0 < body["max_output_tokens"] <= 16384
    assert KEY not in json.dumps(body)


def test_only_codex_api_key_and_valid_model_request(transport, monkeypatch):
    monkeypatch.delenv("CODEX_API_KEY")
    monkeypatch.setenv("OPENAI_API_KEY", KEY)
    with pytest.raises(ValueError, match="CODEX_API_KEY"):
        provider.propose(MODEL, PROMPT)
    monkeypatch.setenv("CODEX_API_KEY", KEY)
    with pytest.raises(ValueError, match="JSON"):
        provider.propose(MODEL, "PRIVATE_BRIEF")
    with pytest.raises(ValueError):
        provider.propose("name\nbad", PROMPT)
    with pytest.raises(ValueError):
        provider.propose(MODEL, PROMPT, timeout=0)
    assert not transport.calls


def test_final_answer_with_optional_reasoning(transport):
    output = [{**MESSAGE, "phase": "final_answer"}]
    transport.response = FakeResponse(json.dumps({**BODY, "output": output}).encode())
    assert provider.propose(MODEL, PROMPT, timeout=33)[0] == SNAPSHOT


@pytest.mark.parametrize(
    "change",
    [
        {"status": "failed"},
        {"status": "incomplete"},
        {"incomplete_details": {"reason": "max_output_tokens"}},
        {"error": {"message": "PRIVATE_BODY"}},
        {"model": ""},
        {"model": None},
        {"model": "PRIVATE_BODY\nmore"},
        {"output": []},
        {"output": [MESSAGE, MESSAGE]},
        {"output": [None, MESSAGE]},
        {"output": [{"type": "function_call"}, MESSAGE]},
        {"output": [{**REASONING, "status": "incomplete"}, MESSAGE]},
        {"output": [{**MESSAGE, "phase": "commentary"}]},
        {"output": [{**MESSAGE, "role": "user"}]},
        {"output": [{**MESSAGE, "status": "incomplete"}]},
        {"output": [{**MESSAGE, "content": [{"type": "refusal", "refusal": "PRIVATE_BODY"}]}]},
        {"output": [{**MESSAGE, "content": [TEXT, {"type": "refusal"}]}]},
        {"output": [{**MESSAGE, "content": [TEXT, TEXT]}]},
        {"output": [{**MESSAGE, "content": []}]},
        {"output": [{**MESSAGE, "content": [None]}]},
        {"output": [{**MESSAGE, "content": [{**TEXT, "text": None}]}]},
        {"output": [{**MESSAGE, "content": [{**TEXT, "text": "[]"}]}]},
        {"output": [{**MESSAGE, "content": [{**TEXT, "text": '{"a":0,"a":1}'}]}]},
        {"output": [{**MESSAGE, "content": [{**TEXT, "text": '{"a":NaN}'}]}]},
        {"output": [{**MESSAGE, "content": [{**TEXT, "text": "PRIVATE_BODY"}]}]},
    ],
)
def test_unusable_generation_is_rejected_without_disclosing_content(transport, change):
    transport.response = FakeResponse(json.dumps({**BODY, **change}).encode())
    with pytest.raises(ValueError) as caught:
        provider.propose(MODEL, PROMPT, timeout=33)
    assert "PRIVATE" not in str(caught.value) and KEY not in str(caught.value)


@pytest.mark.parametrize(
    "raw", [b"null", b"\xff", b'{"status":"failed",' + VALID[1:], VALID + b" " * 2**20]
)
def test_corrupt_or_oversized_response(transport, raw):
    transport.response = FakeResponse(raw)
    with pytest.raises(ValueError):
        provider.propose(MODEL, PROMPT, timeout=33)
    assert transport.response.closed


@pytest.mark.parametrize("status", [302, 401, 429, 500])
def test_http_error_no_redirect_no_retry(transport, status):
    transport.response = FakeResponse((KEY + PROMPT).encode())
    transport.response.status = status
    with pytest.raises(ValueError, match=f"HTTP {status}") as caught:
        provider.propose(MODEL, PROMPT, timeout=33)
    assert "PRIVATE" not in str(caught.value) and KEY not in str(caught.value)
    assert len(transport.calls) == 1 and transport.calls[0].closed


@pytest.mark.parametrize("exc", [TimeoutError, HTTPException, OSError])
def test_transport_failure_is_private(transport, exc):
    def fail(self):
        raise exc(KEY + PROMPT)

    transport.getresponse = fail
    with pytest.raises(ValueError) as caught:
        provider.propose(MODEL, PROMPT, timeout=33)
    assert "PRIVATE" not in str(caught.value) and KEY not in str(caught.value)
    assert len(transport.calls) == 1 and transport.calls[0].closed
