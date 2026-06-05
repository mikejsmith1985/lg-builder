"""
Unit tests for the LangChain-backed Definition of Ready validation client.

These prove the LangChain structured-output path is a drop-in for the raw-HTTP Anthropic client:
it honors the same `generate_validation(prompt, schema) -> dict` contract, returns a payload the
orchestrator can `ValidationResult.model_validate()`, and is selected only behind the
`DOR_STRUCTURED_OUTPUT=langchain` opt-in flag. A fake structured runnable is injected so the tests
need neither a live API key nor the `langchain-anthropic` package installed.
"""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest

from llm_validation_client import (
    AnthropicValidationLlmClient,
    LangChainValidationLlmClient,
    build_validation_llm_client_from_environment,
)
from schemas import ValidationResult


class _FakeStructuredRunnable:
    """Stand-in for `ChatAnthropic.with_structured_output(ValidationResult)`.

    Records the messages it was invoked with and returns a preset ValidationResult (mirroring how
    LangChain returns a validated model instance), or raises a preset error to exercise the failure path.
    """

    def __init__(self, result: ValidationResult | None = None, error: Exception | None = None) -> None:
        self._result = result
        self._error = error
        self.invoked_messages: list | None = None

    def invoke(self, messages):
        self.invoked_messages = messages
        if self._error is not None:
            raise self._error
        return self._result


def _sample_validation_result() -> ValidationResult:
    return ValidationResult(
        is_ready=True,
        business_value_found=True,
        user_persona_identified=True,
        acceptance_criteria_explicit=False,
        system_constraints_identified=False,
        missing_criteria=["acceptance criteria not testable"],
        justification="Business outcome is clear and a persona is named.",
    )


def test_generate_validation_returns_caller_compatible_dict():
    """The client returns the model's dict, and that dict round-trips back to a ValidationResult."""
    expected = _sample_validation_result()
    client = LangChainValidationLlmClient(
        model_name="claude-sonnet-4-6",
        api_key="sk-test",
        structured_runnable=_FakeStructuredRunnable(result=expected),
    )

    payload = client.generate_validation("Validate this ticket against the Definition of Ready.", {"properties": {}})

    assert isinstance(payload, dict)
    assert payload == expected.model_dump()
    # The orchestrator does exactly this — proving the swap is transparent to the caller.
    assert ValidationResult.model_validate(payload) == expected


def test_generate_validation_invokes_runnable_with_system_and_human_messages():
    """The configured prompt reaches the runnable as a (system, human) message pair."""
    fake = _FakeStructuredRunnable(result=_sample_validation_result())
    client = LangChainValidationLlmClient(
        model_name="claude-sonnet-4-6", api_key="sk-test", structured_runnable=fake
    )

    client.generate_validation("PROMPT_BODY_MARKER", {"properties": {}})

    assert fake.invoked_messages is not None
    roles = [role for role, _ in fake.invoked_messages]
    assert roles == ["system", "human"]
    human_text = fake.invoked_messages[1][1]
    assert human_text == "PROMPT_BODY_MARKER"


def test_generate_validation_propagates_runnable_errors():
    """A runnable failure surfaces to the caller (the orchestrator catches it for the rules fallback)."""
    boom = RuntimeError("provider unavailable")
    client = LangChainValidationLlmClient(
        model_name="claude-sonnet-4-6",
        api_key="sk-test",
        structured_runnable=_FakeStructuredRunnable(error=boom),
    )

    with pytest.raises(RuntimeError, match="provider unavailable"):
        client.generate_validation("prompt", {"properties": {}})


def _anthropic_env(**overrides: str) -> dict:
    """Base environment that selects the Anthropic provider for DoR validation."""
    env = {
        "MODEL_NAME": "claude-sonnet-4-6",
        "ANTHROPIC_API_KEY": "sk-anthropic",
        "OPENAI_API_KEY": "",
        "GEMINI_API_KEY": "",
        "DOR_STRUCTURED_OUTPUT": "",
    }
    env.update(overrides)
    return env


def test_factory_selects_langchain_client_when_flag_set():
    """With the opt-in flag, the factory returns the LangChain client for the configured model."""
    with patch.dict(os.environ, _anthropic_env(DOR_STRUCTURED_OUTPUT="langchain"), clear=False):
        client = build_validation_llm_client_from_environment()
    assert isinstance(client, LangChainValidationLlmClient)
    assert client.model_name == "claude-sonnet-4-6"


def test_factory_flag_is_case_insensitive():
    """The flag comparison is case-insensitive so 'LangChain' also selects the path."""
    with patch.dict(os.environ, _anthropic_env(DOR_STRUCTURED_OUTPUT="LangChain"), clear=False):
        client = build_validation_llm_client_from_environment()
    assert isinstance(client, LangChainValidationLlmClient)


def test_factory_defaults_to_raw_http_client_without_flag():
    """Default (flag unset) keeps the raw-HTTP Anthropic client — the cutover is opt-in and reversible."""
    with patch.dict(os.environ, _anthropic_env(), clear=False):
        client = build_validation_llm_client_from_environment()
    assert isinstance(client, AnthropicValidationLlmClient)
