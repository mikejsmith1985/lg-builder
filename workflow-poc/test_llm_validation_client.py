"""
Unit tests for the LLM-backed Definition of Ready validation client.

Cover model-selection enforcement (the configured model is always used and never
substituted), JSON parsing, and the rules-only fallback when nothing is configured.
"""

from __future__ import annotations

import json
import os
from unittest.mock import patch

from llm_validation_client import (
    AnthropicValidationLlmClient,
    build_validation_llm_client_from_environment,
)


class _FakeHTTPResponse:
    """Minimal urllib response stand-in usable inside a with-block."""

    def __init__(self, body: str, status: int = 200) -> None:
        self._body = body.encode("utf-8")
        self.status = status

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exception_details):
        return False


def _anthropic_text_response(json_answer: dict, model: str) -> str:
    """Build an Anthropic Messages API response whose text block is the JSON verdict."""
    return json.dumps(
        {
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": [{"type": "text", "text": json.dumps(json_answer)}],
        }
    )


def test_client_sends_exactly_the_configured_model():
    """GIVEN a client configured for a specific model WHEN it validates THEN that exact
    model id is what gets sent to the provider (no default/high-tier substitution)."""
    captured = {}

    def fake_urlopen(request, timeout):
        del timeout
        captured["model"] = json.loads(request.data.decode("utf-8"))["model"]
        return _FakeHTTPResponse(
            _anthropic_text_response({"is_ready": True, "missing_criteria": []}, "claude-haiku-4-5-20251001")
        )

    client = AnthropicValidationLlmClient(model_name="claude-haiku-4-5-20251001", api_key="k")
    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        result = client.generate_validation("Judge this. Definition of Ready.", {"properties": {}})

    assert captured["model"] == "claude-haiku-4-5-20251001"
    assert result["is_ready"] is True


def test_client_parses_json_wrapped_in_code_fences():
    """GIVEN a model that wraps its JSON in ```json fences WHEN parsed THEN the fences are stripped."""
    fenced = "```json\n{\"is_ready\": false, \"missing_criteria\": [\"Business Value\"]}\n```"
    response_body = json.dumps(
        {"model": "claude-haiku-4-5-20251001", "content": [{"type": "text", "text": fenced}]}
    )

    client = AnthropicValidationLlmClient(model_name="claude-haiku-4-5-20251001", api_key="k")
    with patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(response_body)):
        result = client.generate_validation("prompt", {"properties": {}})

    assert result["is_ready"] is False
    assert result["missing_criteria"] == ["Business Value"]


def test_factory_returns_client_when_model_and_anthropic_key_configured():
    """GIVEN MODEL_NAME + ANTHROPIC_API_KEY set WHEN building THEN a client bound to that model is returned."""
    with patch.dict(os.environ, {"MODEL_NAME": "claude-haiku-4-5-20251001", "ANTHROPIC_API_KEY": "k"}):
        client = build_validation_llm_client_from_environment()
    assert isinstance(client, AnthropicValidationLlmClient)
    assert client.model_name == "claude-haiku-4-5-20251001"


def test_factory_returns_none_when_no_model_configured():
    """GIVEN no MODEL_NAME WHEN building THEN None is returned so validation stays rules-only (no LLM cost)."""
    env_without_model = {k: v for k, v in os.environ.items() if k != "MODEL_NAME"}
    env_without_model["ANTHROPIC_API_KEY"] = "k"
    with patch.dict(os.environ, env_without_model, clear=True):
        client = build_validation_llm_client_from_environment()
    assert client is None


def test_factory_returns_none_when_no_anthropic_key():
    """GIVEN a model but no Anthropic key WHEN building THEN None is returned (no guessed model/provider)."""
    env_without_key = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    env_without_key["MODEL_NAME"] = "claude-haiku-4-5-20251001"
    with patch.dict(os.environ, env_without_key, clear=True):
        client = build_validation_llm_client_from_environment()
    assert client is None
