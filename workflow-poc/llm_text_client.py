"""
Lightweight text-generation LLM client for free-text tasks such as reply classification
and question rephrasing.

Uses the same MODEL_NAME / provider-key environment variables as the validation client
so operators configure exactly one AI provider and it applies across all LLM-backed
features without additional settings.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request
from typing import Any, Optional

from observability import start_langfuse_generation

logger = logging.getLogger(__name__)

# Shared env-var names — same as llm_validation_client so one admin-console setting covers both.
MODEL_NAME_ENV_VAR = "MODEL_NAME"
ANTHROPIC_API_KEY_ENV_VAR = "ANTHROPIC_API_KEY"
OPENAI_API_KEY_ENV_VAR = "OPENAI_API_KEY"
GEMINI_API_KEY_ENV_VAR = "GEMINI_API_KEY"

_ANTHROPIC_MESSAGES_URL = "https://api.anthropic.com/v1/messages"
_ANTHROPIC_VERSION_HEADER = "2023-06-01"
_OPENAI_CHAT_COMPLETIONS_URL = "https://api.openai.com/v1/chat/completions"
_GEMINI_GENERATE_CONTENT_URL_TEMPLATE = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)
# Small cap: reply classification and rephrasing need a single word or one sentence.
_MAX_TEXT_OUTPUT_TOKENS = 256
_TEXT_REQUEST_TIMEOUT_SECONDS = 20


class AnthropicTextLlmClient:
    """Generate free-form text using a specific, configured Anthropic model."""

    def __init__(self, model_name: str, api_key: str, langfuse_client: Optional[Any] = None):
        self.model_name = model_name
        self.api_key = api_key
        self._langfuse_client = langfuse_client

    def generate_text(self, prompt: str) -> str:
        """Send a prompt and return the model's plain-text response."""
        langfuse_span = start_langfuse_generation(
            self._langfuse_client,
            generation_name="text-generation",
            model_name=self.model_name,
            model_parameters={"max_tokens": _MAX_TEXT_OUTPUT_TOKENS},
            input_messages=[{"role": "user", "content": prompt}],
        )
        request_body = json.dumps(
            {
                "model": self.model_name,
                "max_tokens": _MAX_TEXT_OUTPUT_TOKENS,
                "messages": [{"role": "user", "content": prompt}],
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
        try:
            with urllib.request.urlopen(http_request, timeout=_TEXT_REQUEST_TIMEOUT_SECONDS) as response:
                response_payload = json.loads(response.read().decode("utf-8"))
            content_blocks = response_payload.get("content") or []
            answer_text = "".join(
                block.get("text", "")
                for block in content_blocks
                if isinstance(block, dict) and block.get("type") == "text"
            )
            usage = response_payload.get("usage") or {}
            langfuse_span.end(
                output=answer_text,
                usage={"input": usage.get("input_tokens", 0), "output": usage.get("output_tokens", 0)},
            )
            return answer_text
        except Exception as call_error:
            langfuse_span.end(level="ERROR", status_message=str(call_error))
            raise


class OpenAITextLlmClient:
    """Generate free-form text using a specific, configured OpenAI chat model."""

    def __init__(self, model_name: str, api_key: str, langfuse_client: Optional[Any] = None):
        self.model_name = model_name
        self.api_key = api_key
        self._langfuse_client = langfuse_client

    def generate_text(self, prompt: str) -> str:
        """Send a prompt and return the model's plain-text response."""
        langfuse_span = start_langfuse_generation(
            self._langfuse_client,
            generation_name="text-generation",
            model_name=self.model_name,
            model_parameters={"max_tokens": _MAX_TEXT_OUTPUT_TOKENS},
            input_messages=[{"role": "user", "content": prompt}],
        )
        request_body = json.dumps(
            {
                "model": self.model_name,
                "max_tokens": _MAX_TEXT_OUTPUT_TOKENS,
                "messages": [{"role": "user", "content": prompt}],
            }
        ).encode("utf-8")
        http_request = urllib.request.Request(
            _OPENAI_CHAT_COMPLETIONS_URL,
            data=request_body,
            method="POST",
            headers={
                "content-type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
        )
        try:
            with urllib.request.urlopen(http_request, timeout=_TEXT_REQUEST_TIMEOUT_SECONDS) as response:
                response_payload = json.loads(response.read().decode("utf-8"))
            choices = response_payload.get("choices") or []
            answer_text = "" if not choices else ((choices[0].get("message") or {}).get("content", "") or "")
            usage = response_payload.get("usage") or {}
            langfuse_span.end(
                output=answer_text,
                usage={"input": usage.get("prompt_tokens", 0), "output": usage.get("completion_tokens", 0)},
            )
            return answer_text
        except Exception as call_error:
            langfuse_span.end(level="ERROR", status_message=str(call_error))
            raise


class GeminiTextLlmClient:
    """Generate free-form text using a specific, configured Google Gemini model."""

    def __init__(self, model_name: str, api_key: str, langfuse_client: Optional[Any] = None):
        self.model_name = model_name
        self.api_key = api_key
        self._langfuse_client = langfuse_client

    def generate_text(self, prompt: str) -> str:
        """Send a prompt and return the model's plain-text response."""
        langfuse_span = start_langfuse_generation(
            self._langfuse_client,
            generation_name="text-generation",
            model_name=self.model_name,
            model_parameters={"max_tokens": _MAX_TEXT_OUTPUT_TOKENS},
            input_messages=[{"role": "user", "content": prompt}],
        )
        request_body = json.dumps(
            {
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"maxOutputTokens": _MAX_TEXT_OUTPUT_TOKENS},
            }
        ).encode("utf-8")
        request_url = _GEMINI_GENERATE_CONTENT_URL_TEMPLATE.format(model=self.model_name)
        http_request = urllib.request.Request(
            request_url,
            data=request_body,
            method="POST",
            headers={
                "content-type": "application/json",
                "x-goog-api-key": self.api_key,
            },
        )
        try:
            with urllib.request.urlopen(http_request, timeout=_TEXT_REQUEST_TIMEOUT_SECONDS) as response:
                response_payload = json.loads(response.read().decode("utf-8"))
            candidates = response_payload.get("candidates") or []
            parts = [] if not candidates else ((candidates[0].get("content") or {}).get("parts") or [])
            answer_text = "".join(part.get("text", "") for part in parts if isinstance(part, dict))
            usage = response_payload.get("usageMetadata") or {}
            langfuse_span.end(
                output=answer_text,
                usage={"input": usage.get("promptTokenCount", 0), "output": usage.get("candidatesTokenCount", 0)},
            )
            return answer_text
        except Exception as call_error:
            langfuse_span.end(level="ERROR", status_message=str(call_error))
            raise


TextLlmClient = Any


def build_text_llm_client_from_environment(
    langfuse_client: Optional[Any] = None,
) -> Optional[TextLlmClient]:
    """Build a text-generation LLM client from runtime env config, or None if not configured.

    Provider is selected by which API key is present — Anthropic, then OpenAI, then Gemini.
    Returns None (no LLM call, no token cost) when no model or no provider key is set.

    Pass langfuse_client to emit generation spans to Langfuse for each text call.
    """
    configured_model_name = (os.getenv(MODEL_NAME_ENV_VAR) or "").strip()
    if not configured_model_name:
        return None

    anthropic_api_key = (os.getenv(ANTHROPIC_API_KEY_ENV_VAR) or "").strip()
    if anthropic_api_key:
        logger.info("Text LLM client using Anthropic model %s.", configured_model_name)
        return AnthropicTextLlmClient(model_name=configured_model_name, api_key=anthropic_api_key, langfuse_client=langfuse_client)

    openai_api_key = (os.getenv(OPENAI_API_KEY_ENV_VAR) or "").strip()
    if openai_api_key:
        logger.info("Text LLM client using OpenAI model %s.", configured_model_name)
        return OpenAITextLlmClient(model_name=configured_model_name, api_key=openai_api_key, langfuse_client=langfuse_client)

    gemini_api_key = (os.getenv(GEMINI_API_KEY_ENV_VAR) or "").strip()
    if gemini_api_key:
        logger.info("Text LLM client using Gemini model %s.", configured_model_name)
        return GeminiTextLlmClient(model_name=configured_model_name, api_key=gemini_api_key, langfuse_client=langfuse_client)

    return None
