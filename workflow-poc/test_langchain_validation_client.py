"""
Unit tests for the LangChain-backed Definition of Ready validation client.

The validation client uses LangChain structured output for ANY configured provider. These tests
inject a fake structured runnable so they need neither a live API key nor the provider integration
packages installed, and verify: the (system, human) message shape, the caller-compatible dict
contract, error propagation, model-selection enforcement, and rules-only fallback when unconfigured.
"""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest

from llm_validation_client import (
    StructuredValidationLlmClient,
    build_validation_llm_client_from_environment,
)
from schemas import ValidationResult


class _FakeStructuredRunnable:
    """Stand-in for ``chat_model.with_structured_output(ValidationResult)``.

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
    client = StructuredValidationLlmClient(
        provider="anthropic",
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
    client = StructuredValidationLlmClient(
        provider="anthropic", model_name="claude-sonnet-4-6", api_key="sk-test", structured_runnable=fake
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
    client = StructuredValidationLlmClient(
        provider="anthropic",
        model_name="claude-sonnet-4-6",
        api_key="sk-test",
        structured_runnable=_FakeStructuredRunnable(error=boom),
    )

    with pytest.raises(RuntimeError, match="provider unavailable"):
        client.generate_validation("prompt", {"properties": {}})


def _provider_env(**overrides: str) -> dict:
    """Base environment that selects the Anthropic provider for DoR validation."""
    env = {
        "MODEL_NAME": "claude-sonnet-4-6",
        "ANTHROPIC_API_KEY": "sk-anthropic",
        "OPENAI_API_KEY": "",
        "GEMINI_API_KEY": "",
    }
    env.update(overrides)
    return env


def test_factory_builds_structured_client_for_anthropic():
    """The factory returns a StructuredValidationLlmClient for the configured Anthropic model."""
    with patch.dict(os.environ, _provider_env(), clear=False):
        client = build_validation_llm_client_from_environment()
    assert isinstance(client, StructuredValidationLlmClient)
    assert client.provider == "anthropic"
    assert client.model_name == "claude-sonnet-4-6"


def test_factory_builds_structured_client_for_openai():
    """When only an OpenAI key is present, the factory selects the OpenAI provider."""
    env = _provider_env(MODEL_NAME="gpt-5.4", ANTHROPIC_API_KEY="", OPENAI_API_KEY="sk-oai")
    with patch.dict(os.environ, env, clear=False):
        client = build_validation_llm_client_from_environment()
    assert isinstance(client, StructuredValidationLlmClient)
    assert client.provider == "openai"


def test_factory_returns_none_when_unconfigured():
    """No model configured → None, so validation stays deterministic with no LLM call."""
    env = _provider_env(MODEL_NAME="", ANTHROPIC_API_KEY="")
    with patch.dict(os.environ, env, clear=False):
        client = build_validation_llm_client_from_environment()
    assert client is None
