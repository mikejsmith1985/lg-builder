"""
Shared pytest fixtures for the workflow-poc test suite.

Keeps tests deterministic and free of accidental network/LLM calls. Semantic Definition-of-
Ready validation calls a real AI provider whenever a provider API key and MODEL_NAME are
present in the environment. Without isolation, an ambient ANTHROPIC_API_KEY / OPENAI_API_KEY /
GEMINI_API_KEY in a developer's shell would make integration tests hit the live API — making
them flaky, slow, and costly. This module clears those variables by default so tests exercise
the deterministic rule-based path; tests that intentionally drive a provider set the variables
themselves via patch.dict, which overrides this clearing within the test body.
"""

import pytest

# AI provider credentials + model selector that, when present, trigger a real validation call.
_AI_PROVIDER_ENVIRONMENT_VARIABLES = (
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "MODEL_NAME",
)


@pytest.fixture(autouse=True)
def isolate_ai_provider_environment(monkeypatch):
    """Clear AI provider keys/model so tests default to deterministic rule-based validation."""
    for environment_variable_name in _AI_PROVIDER_ENVIRONMENT_VARIABLES:
        monkeypatch.delenv(environment_variable_name, raising=False)
