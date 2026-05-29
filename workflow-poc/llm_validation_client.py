"""
LLM-backed Definition of Ready validation client.

Provides a StructuredValidationLlmClient implementation that asks the
admin-configured AI provider/model to judge a ticket against the Definition of
Ready and return a JSON object matching the ValidationResult schema.

Model selection is ENFORCED from runtime configuration: the request always uses
exactly the configured model (the MODEL_NAME the runner applies from admin config)
and the provider key the runner applied. If neither is configured, the factory
returns None so validation falls back to deterministic rules and NO LLM call (and
no token cost) is incurred. The client never substitutes a default/high-tier model,
so an operator who selects a low-tier model (e.g. Haiku) can never be silently
billed for a more expensive one.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request
from typing import Any, Optional

logger = logging.getLogger(__name__)

# Environment variable (set by the runner from admin config) that names the model to use.
MODEL_NAME_ENV_VAR = "MODEL_NAME"
ANTHROPIC_API_KEY_ENV_VAR = "ANTHROPIC_API_KEY"

_ANTHROPIC_MESSAGES_URL = "https://api.anthropic.com/v1/messages"
_ANTHROPIC_VERSION_HEADER = "2023-06-01"
# Bounded output so a single DoR validation call on a low-tier model stays cheap and predictable.
_MAX_VALIDATION_OUTPUT_TOKENS = 1024
_VALIDATION_REQUEST_TIMEOUT_SECONDS = 30

_SYSTEM_PROMPT_TEMPLATE = (
    "You are a strict Definition of Ready (DoR) validator for software work intake. "
    "Judge whether the ticket genuinely satisfies each DoR criterion based on MEANING, "
    "not on the presence of specific keywords — a clearly stated business outcome counts "
    "as Business Value even if the word 'ROI' is absent. Respond with ONLY a JSON object "
    "that conforms to this schema, with no prose and no markdown code fences:\n{schema}"
)


def _strip_json_code_fences(text: str) -> str:
    """Remove ```json ... ``` fences a model may wrap around its JSON answer."""
    stripped_text = text.strip()
    if stripped_text.startswith("```"):
        # Drop the opening fence line (``` or ```json) and any closing fence.
        lines = stripped_text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        stripped_text = "\n".join(lines).strip()
    return stripped_text


def _extract_anthropic_text(response_payload: dict[str, Any]) -> str:
    """Concatenate the text blocks from an Anthropic Messages API response."""
    content_blocks = response_payload.get("content") or []
    text_segments = [
        block.get("text", "")
        for block in content_blocks
        if isinstance(block, dict) and block.get("type") == "text"
    ]
    return "".join(text_segments)


class AnthropicValidationLlmClient:
    """Judge Definition of Ready using a specific, configured Anthropic model.

    The model name is fixed at construction from runtime config and sent verbatim on
    every request, so the model actually billed is always the one the operator selected.
    """

    def __init__(self, model_name: str, api_key: str):
        self.model_name = model_name
        self.api_key = api_key

    def generate_validation(self, prompt_text: str, schema_payload: dict[str, Any]) -> dict[str, Any]:
        """Send the DoR prompt to the configured model and return the parsed JSON verdict."""
        system_prompt = _SYSTEM_PROMPT_TEMPLATE.format(schema=json.dumps(schema_payload))
        request_body = json.dumps(
            {
                # Enforced: exactly the operator-configured model, never a default substitute.
                "model": self.model_name,
                "max_tokens": _MAX_VALIDATION_OUTPUT_TOKENS,
                "system": system_prompt,
                "messages": [{"role": "user", "content": prompt_text}],
            }
        ).encode("utf-8")
        http_request = urllib.request.Request(
            _ANTHROPIC_MESSAGES_URL,
            data=request_body,
            method="POST",
            headers={
                "content-type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": _ANTHROPIC_VERSION_HEADER,
            },
        )
        with urllib.request.urlopen(
            http_request, timeout=_VALIDATION_REQUEST_TIMEOUT_SECONDS
        ) as response:
            response_payload = json.loads(response.read().decode("utf-8"))

        # Log the model the provider reports it used so cost/model selection is auditable.
        model_actually_used = response_payload.get("model", "")
        logger.info(
            "DoR LLM validation call: configured_model=%s provider_reported_model=%s",
            self.model_name,
            model_actually_used,
        )
        answer_text = _extract_anthropic_text(response_payload)
        return json.loads(_strip_json_code_fences(answer_text))


def build_validation_llm_client_from_environment() -> Optional[AnthropicValidationLlmClient]:
    """Build a DoR validation LLM client from runtime config, or None to use rules only.

    Honors model selection strictly: uses the configured MODEL_NAME and the Anthropic key
    the runner applied. Returns None (so validation stays deterministic and free) when no
    model is configured or no Anthropic key is present — it never guesses a model.
    """
    configured_model_name = (os.getenv(MODEL_NAME_ENV_VAR) or "").strip()
    if not configured_model_name:
        logger.info(
            "No %s configured; Definition of Ready validation will use deterministic rules only.",
            MODEL_NAME_ENV_VAR,
        )
        return None

    anthropic_api_key = (os.getenv(ANTHROPIC_API_KEY_ENV_VAR) or "").strip()
    if anthropic_api_key:
        logger.info(
            "Semantic DoR validation enabled with configured model %s.", configured_model_name
        )
        return AnthropicValidationLlmClient(
            model_name=configured_model_name, api_key=anthropic_api_key
        )

    # Only Anthropic is wired for semantic validation today; other providers fall back to rules.
    logger.info(
        "No Anthropic key present for configured model %s; "
        "Definition of Ready validation will use deterministic rules only.",
        configured_model_name,
    )
    return None
