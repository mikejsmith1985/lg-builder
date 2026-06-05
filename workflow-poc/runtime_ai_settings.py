"""Shared resolution of the admin-console AI runtime settings into process environment.

The admin console (Runtime → AI) is the source of truth for which LLM provider/model runs and which
API key to use. The key follows the bring-your-own-key model: a user enters it in the console (stored
as ``RAW_KEY:<base64>`` in ``ai_runtime.credential_reference``) or references a vault-injected env var
(``FORGE_VAULT:SMITHBROS_CLAUDE_API_KEY`` / a bare var name). Either way the key is NEVER baked into
the image or committed.

``apply_runtime_ai_environment_settings`` reads that config and applies it to ``os.environ`` for the
*current process*, so any component that builds its LLM client from the environment
(``build_text_llm_client_from_environment``) picks up the console-selected provider/model/key. Both the
background runner AND the SimHITL bot call this at startup — they run as separate processes, so each
must resolve the key itself; there is no shared in-process env between them.
"""

from __future__ import annotations

import base64
import logging
import os

from admin_console_models import AdminConsoleConfig

logger = logging.getLogger(__name__)

# Maps the console's provider name to the environment variable each provider's client reads.
SUPPORTED_AI_PROVIDER_API_KEY_NAMES = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
}


def apply_runtime_ai_environment_settings(
    active_config: AdminConsoleConfig | None,
) -> tuple[str | None, str | None]:
    """Apply active runtime AI settings so provider/model/key selection follows admin UI config.

    Returns ``(provider, credential_log_label)`` — the label is safe to log (never the key value).
    """
    if active_config is None:
        return None, None

    ai_runtime_config = active_config.runtime.ai_runtime

    # The admin console is the source of truth for the integration mode (REST vs MCP). Apply it to
    # the environment so resolve_integration_mode() — and therefore which Jira/ServiceNow adapter
    # runs — follows the console, overriding any stale INTEGRATION_MODE baked into the container env
    # (e.g. a team.env left on "mcp"). REST is the proven live path; MCP can be re-enabled in the UI.
    configured_integration_mode = ai_runtime_config.integration_mode.strip().lower()
    if configured_integration_mode in ("rest", "mcp"):
        os.environ["INTEGRATION_MODE"] = configured_integration_mode

    configured_provider = ai_runtime_config.ai_provider.strip().lower()
    if configured_provider not in SUPPORTED_AI_PROVIDER_API_KEY_NAMES:
        return None, None

    configured_model_name = ai_runtime_config.model_name.strip()
    if configured_model_name:
        os.environ["MODEL_NAME"] = configured_model_name

    configured_credential_reference = ai_runtime_config.credential_reference.strip()

    selected_provider_api_key_name = SUPPORTED_AI_PROVIDER_API_KEY_NAMES[configured_provider]

    if configured_credential_reference.startswith("RAW_KEY:"):
        # Obfuscated raw key stored in the admin console DB — decode and apply directly.
        encoded_part = configured_credential_reference[len("RAW_KEY:"):]
        raw_api_key = base64.b64decode(encoded_part.encode()).decode()
        os.environ[selected_provider_api_key_name] = raw_api_key
        credential_log_label = "[key: stored]"
    elif configured_credential_reference == "__KEY_STORED__":
        # Sentinel should never reach the resolver, but guard gracefully if it does.
        credential_log_label = "[key: pending]"
    else:
        # Legacy env-var reference (e.g. FORGE_VAULT:SMITHBROS_CLAUDE_API_KEY or a bare VAR_NAME) —
        # the value comes from a vault-injected environment variable in the current process.
        configured_credential_environment_name = (
            configured_credential_reference.split(":")[-1].strip() if configured_credential_reference else None
        )
        if configured_credential_environment_name:
            configured_credential_value = os.getenv(configured_credential_environment_name)
            if configured_credential_value:
                os.environ[selected_provider_api_key_name] = configured_credential_value
        credential_log_label = configured_credential_environment_name

    for provider_name, provider_api_key_name in SUPPORTED_AI_PROVIDER_API_KEY_NAMES.items():
        if provider_name == configured_provider:
            continue
        os.environ.pop(provider_api_key_name, None)

    return configured_provider, credential_log_label
