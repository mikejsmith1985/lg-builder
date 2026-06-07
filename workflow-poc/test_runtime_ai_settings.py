"""
Tests for runtime_ai_settings — resolving the admin-console AI config into the process environment.

This is the shared resolver used by BOTH the background runner and the SimHITL bot so each process
applies the console-selected provider/model/key from the active config. The two key-delivery shapes
matter most: a console-entered RAW_KEY (bring-your-own-key, stored obfuscated in the DB) and a
vault-injected env-var reference (FORGE_VAULT:SMITHBROS_CLAUDE_API_KEY). Neither bakes a raw key into
the image.
"""

from __future__ import annotations

import base64

from admin_console_models import (
    AIRuntimeConfig,
    AdminConsoleConfig,
    ConversationPolicyConfig,
    RuntimeExperienceConfig,
)
from runtime_ai_settings import apply_runtime_ai_environment_settings


def _config(*, provider="anthropic", model="claude-sonnet-4-6", credential_reference=""):
    return AdminConsoleConfig(
        config_id="test-config",
        config_name="Test Config",
        runtime=RuntimeExperienceConfig(
            ai_runtime=AIRuntimeConfig(
                ai_provider=provider,
                model_name=model,
                credential_reference=credential_reference,
            ),
            conversation_policy=ConversationPolicyConfig(),
        ),
    )


def test_none_config_is_a_noop():
    assert apply_runtime_ai_environment_settings(None) == (None, None)


def test_reply_bridge_llm_client_resolves_only_after_env_is_applied(monkeypatch):
    """Regression: the Discord reply bridge resolves its LLM client via
    build_text_llm_client_from_environment(), which needs MODEL_NAME + a provider key in os.environ.
    Those come from the console config via apply_runtime_ai_environment_settings(). The runner must
    apply them BEFORE building the bridge — otherwise the bridge captures a None client and can never
    classify a natural-language reply. This proves: no env => None client; after apply => real client.
    """
    import os
    from llm_text_client import build_text_llm_client_from_environment

    monkeypatch.delenv("MODEL_NAME", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    # Before the console config is applied, the bridge would get no LLM client.
    assert build_text_llm_client_from_environment() is None

    encoded = base64.b64encode(b"sk-ant-from-console").decode()
    apply_runtime_ai_environment_settings(_config(credential_reference=f"RAW_KEY:{encoded}"))

    # After applying, MODEL_NAME + key are present, so the bridge resolves a real client.
    assert os.getenv("MODEL_NAME") == "claude-sonnet-4-6"
    assert build_text_llm_client_from_environment() is not None


def test_raw_key_is_decoded_into_the_provider_env_var(monkeypatch):
    """A console-entered key (RAW_KEY:<base64>) is decoded and applied as ANTHROPIC_API_KEY."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    encoded = base64.b64encode(b"sk-ant-from-console").decode()
    provider, label = apply_runtime_ai_environment_settings(
        _config(credential_reference=f"RAW_KEY:{encoded}")
    )
    import os

    assert provider == "anthropic"
    assert label == "[key: stored]"
    assert os.getenv("ANTHROPIC_API_KEY") == "sk-ant-from-console"
    assert os.getenv("MODEL_NAME") == "claude-sonnet-4-6"


def test_forge_vault_reference_resolves_from_the_injected_env_var(monkeypatch):
    """FORGE_VAULT:SMITHBROS_CLAUDE_API_KEY pulls the value from the vault-injected env var."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("SMITHBROS_CLAUDE_API_KEY", "sk-ant-from-vault")
    provider, label = apply_runtime_ai_environment_settings(
        _config(credential_reference="FORGE_VAULT:SMITHBROS_CLAUDE_API_KEY")
    )
    import os

    assert provider == "anthropic"
    assert label == "SMITHBROS_CLAUDE_API_KEY"
    assert os.getenv("ANTHROPIC_API_KEY") == "sk-ant-from-vault"


def test_key_stored_sentinel_does_not_set_a_key(monkeypatch):
    """The __KEY_STORED__ cold-start sentinel must not fabricate a key."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    provider, label = apply_runtime_ai_environment_settings(
        _config(credential_reference="__KEY_STORED__")
    )
    import os

    assert provider == "anthropic"
    assert label == "[key: pending]"
    assert os.getenv("ANTHROPIC_API_KEY") is None


def test_only_the_selected_provider_key_remains(monkeypatch):
    """Selecting one provider clears the other providers' keys from the env."""
    monkeypatch.setenv("OPENAI_API_KEY", "openai-old")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-old")
    monkeypatch.setenv("SMITHBROS_CLAUDE_API_KEY", "anthropic-live")
    apply_runtime_ai_environment_settings(
        _config(provider="anthropic", credential_reference="FORGE_VAULT:SMITHBROS_CLAUDE_API_KEY")
    )
    import os

    assert os.getenv("ANTHROPIC_API_KEY") == "anthropic-live"
    assert os.getenv("OPENAI_API_KEY") is None
    assert os.getenv("GEMINI_API_KEY") is None


def test_unknown_provider_is_ignored(monkeypatch):
    provider, label = apply_runtime_ai_environment_settings(_config(provider="not-a-provider"))
    assert provider is None and label is None
