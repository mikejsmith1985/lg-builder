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

from observability import start_langfuse_generation
from schemas import ValidationResult

logger = logging.getLogger(__name__)

# Environment variable (set by the runner from admin config) that names the model to use.
MODEL_NAME_ENV_VAR = "MODEL_NAME"
# Provider key env vars: the runner sets exactly ONE of these and clears the others,
# so the present key unambiguously selects the provider for semantic validation.
ANTHROPIC_API_KEY_ENV_VAR = "ANTHROPIC_API_KEY"
OPENAI_API_KEY_ENV_VAR = "OPENAI_API_KEY"
GEMINI_API_KEY_ENV_VAR = "GEMINI_API_KEY"

# Opt-in flag (set by the operator/runner): when its value is "langchain", the Anthropic DoR
# validation path is routed through LangChain's schema-enforced `.with_structured_output()` instead
# of the raw-HTTP client + hand-rolled JSON parsing below. Any other value (or unset) keeps the
# raw-HTTP client as the default, so this is a safe, reversible cutover.
STRUCTURED_OUTPUT_MODE_ENV_VAR = "DOR_STRUCTURED_OUTPUT"
STRUCTURED_OUTPUT_MODE_LANGCHAIN = "langchain"

_ANTHROPIC_MESSAGES_URL = "https://api.anthropic.com/v1/messages"
_ANTHROPIC_VERSION_HEADER = "2023-06-01"
_OPENAI_CHAT_COMPLETIONS_URL = "https://api.openai.com/v1/chat/completions"
# Gemini puts the model in the URL path; the key goes in a header, never in the URL (avoids key leakage in logs).
_GEMINI_GENERATE_CONTENT_URL_TEMPLATE = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)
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


def _extract_openai_text(response_payload: dict[str, Any]) -> str:
    """Return the assistant message content from an OpenAI chat-completions response."""
    choices = response_payload.get("choices") or []
    if not choices:
        return ""
    message = choices[0].get("message") or {}
    return message.get("content", "") or ""


def _extract_gemini_text(response_payload: dict[str, Any]) -> str:
    """Concatenate the text parts from the first candidate of a Gemini generateContent response."""
    candidates = response_payload.get("candidates") or []
    if not candidates:
        return ""
    content_parts = (candidates[0].get("content") or {}).get("parts") or []
    text_segments = [
        part.get("text", "")
        for part in content_parts
        if isinstance(part, dict)
    ]
    return "".join(text_segments)


class AnthropicValidationLlmClient:
    """Judge Definition of Ready using a specific, configured Anthropic model.

    The model name is fixed at construction from runtime config and sent verbatim on
    every request, so the model actually billed is always the one the operator selected.
    """

    def __init__(
        self,
        model_name: str,
        api_key: str,
        system_prompt_template: Optional[str] = None,
        langfuse_client: Optional[Any] = None,
    ):
        self.model_name = model_name
        self.api_key = api_key
        self._system_prompt_template = system_prompt_template or _SYSTEM_PROMPT_TEMPLATE
        self._langfuse_client = langfuse_client

    def generate_validation(self, prompt_text: str, schema_payload: dict[str, Any]) -> dict[str, Any]:
        """Send the DoR prompt to the configured model and return the parsed JSON verdict."""
        system_prompt = self._system_prompt_template.format(schema=json.dumps(schema_payload))
        langfuse_span = start_langfuse_generation(
            self._langfuse_client,
            generation_name="dor-validation",
            model_name=self.model_name,
            model_parameters={"max_tokens": _MAX_VALIDATION_OUTPUT_TOKENS},
            input_messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt_text},
            ],
        )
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
        try:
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
            usage = response_payload.get("usage") or {}
            langfuse_span.end(
                output=answer_text,
                usage={"input": usage.get("input_tokens", 0), "output": usage.get("output_tokens", 0)},
            )
            return json.loads(_strip_json_code_fences(answer_text))
        except Exception as call_error:
            langfuse_span.end(level="ERROR", status_message=str(call_error))
            raise


class OpenAIValidationLlmClient:
    """Judge Definition of Ready using a specific, configured OpenAI chat model.

    Like the Anthropic client, the model name is fixed at construction from runtime config
    and sent verbatim, so the model actually billed is always the one the operator selected.
    """

    def __init__(
        self,
        model_name: str,
        api_key: str,
        system_prompt_template: Optional[str] = None,
        langfuse_client: Optional[Any] = None,
    ):
        self.model_name = model_name
        self.api_key = api_key
        self._system_prompt_template = system_prompt_template or _SYSTEM_PROMPT_TEMPLATE
        self._langfuse_client = langfuse_client

    def generate_validation(self, prompt_text: str, schema_payload: dict[str, Any]) -> dict[str, Any]:
        """Send the DoR prompt to the configured model and return the parsed JSON verdict."""
        system_prompt = self._system_prompt_template.format(schema=json.dumps(schema_payload))
        langfuse_span = start_langfuse_generation(
            self._langfuse_client,
            generation_name="dor-validation",
            model_name=self.model_name,
            model_parameters={"max_tokens": _MAX_VALIDATION_OUTPUT_TOKENS},
            input_messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt_text},
            ],
        )
        request_body = json.dumps(
            {
                # Enforced: exactly the operator-configured model, never a default substitute.
                "model": self.model_name,
                "max_tokens": _MAX_VALIDATION_OUTPUT_TOKENS,
                # Ask for a JSON object so the model returns parseable JSON rather than prose;
                # the system prompt still describes the exact schema to fill.
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt_text},
                ],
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
            answer_text = _extract_openai_text(response_payload)
            usage = response_payload.get("usage") or {}
            langfuse_span.end(
                output=answer_text,
                usage={"input": usage.get("prompt_tokens", 0), "output": usage.get("completion_tokens", 0)},
            )
            return json.loads(_strip_json_code_fences(answer_text))
        except Exception as call_error:
            langfuse_span.end(level="ERROR", status_message=str(call_error))
            raise


class GeminiValidationLlmClient:
    """Judge Definition of Ready using a specific, configured Google Gemini model.

    The model name is fixed at construction from runtime config and is sent verbatim in the
    request URL, so the model actually billed is always the one the operator selected.
    """

    def __init__(
        self,
        model_name: str,
        api_key: str,
        system_prompt_template: Optional[str] = None,
        langfuse_client: Optional[Any] = None,
    ):
        self.model_name = model_name
        self.api_key = api_key
        self._system_prompt_template = system_prompt_template or _SYSTEM_PROMPT_TEMPLATE
        self._langfuse_client = langfuse_client

    def generate_validation(self, prompt_text: str, schema_payload: dict[str, Any]) -> dict[str, Any]:
        """Send the DoR prompt to the configured model and return the parsed JSON verdict."""
        # Gemini has no separate system role; prepend the JSON-only instruction to the user prompt.
        system_prompt = self._system_prompt_template.format(schema=json.dumps(schema_payload))
        combined_prompt = f"{system_prompt}\n\n{prompt_text}"
        langfuse_span = start_langfuse_generation(
            self._langfuse_client,
            generation_name="dor-validation",
            model_name=self.model_name,
            model_parameters={"max_tokens": _MAX_VALIDATION_OUTPUT_TOKENS},
            input_messages=[{"role": "user", "content": combined_prompt}],
        )
        request_body = json.dumps(
            {
                "contents": [{"role": "user", "parts": [{"text": combined_prompt}]}],
                # Bound output so a single low-tier validation call stays cheap and predictable.
                "generationConfig": {"maxOutputTokens": _MAX_VALIDATION_OUTPUT_TOKENS},
            }
        ).encode("utf-8")
        # Enforced: exactly the operator-configured model in the path, never a default substitute.
        request_url = _GEMINI_GENERATE_CONTENT_URL_TEMPLATE.format(model=self.model_name)
        http_request = urllib.request.Request(
            request_url,
            data=request_body,
            method="POST",
            headers={
                "content-type": "application/json",
                # Key travels in a header, not the URL, so it never lands in request logs.
                "x-goog-api-key": self.api_key,
            },
        )
        try:
            with urllib.request.urlopen(
                http_request, timeout=_VALIDATION_REQUEST_TIMEOUT_SECONDS
            ) as response:
                response_payload = json.loads(response.read().decode("utf-8"))

            # Gemini does not echo the model in the body, so log the configured model for auditability.
            logger.info(
                "DoR LLM validation call: configured_model=%s provider=gemini",
                self.model_name,
            )
            answer_text = _extract_gemini_text(response_payload)
            usage = response_payload.get("usageMetadata") or {}
            langfuse_span.end(
                output=answer_text,
                usage={"input": usage.get("promptTokenCount", 0), "output": usage.get("candidatesTokenCount", 0)},
            )
            return json.loads(_strip_json_code_fences(answer_text))
        except Exception as call_error:
            langfuse_span.end(level="ERROR", status_message=str(call_error))
            raise


class LangChainValidationLlmClient:
    """Judge Definition of Ready via LangChain's schema-enforced structured output (Anthropic).

    Functionally equivalent to AnthropicValidationLlmClient — the configured model is sent verbatim,
    output stays bounded, and the same ``dict`` contract is returned to the caller — but the verdict
    is parsed by LangChain into a ValidationResult instead of by hand-rolled markdown-fence stripping
    plus ``json.loads``. That removes the fragile parsing path and lets the schema be enforced at the
    provider via tool-calling.

    A pre-built structured runnable may be injected (used by tests); in production it is constructed
    lazily from ``langchain_anthropic.ChatAnthropic`` so this module still imports cleanly when the
    ``langchain-anthropic`` package is absent — it is only required when this path is selected at runtime.
    """

    def __init__(
        self,
        model_name: str,
        api_key: str,
        system_prompt_template: Optional[str] = None,
        langfuse_client: Optional[Any] = None,
        structured_runnable: Optional[Any] = None,
    ):
        self.model_name = model_name
        self.api_key = api_key
        self._system_prompt_template = system_prompt_template or _SYSTEM_PROMPT_TEMPLATE
        self._langfuse_client = langfuse_client
        # Injected by tests; built on first use in production so the module imports without the package.
        self._structured_runnable = structured_runnable

    def _build_structured_runnable(self) -> Any:
        """Construct the schema-enforced Anthropic runnable (lazy import keeps the package optional)."""
        from langchain_anthropic import ChatAnthropic

        chat_model = ChatAnthropic(
            # Enforced: exactly the operator-configured model, never a default substitute.
            model=self.model_name,
            api_key=self.api_key,
            max_tokens=_MAX_VALIDATION_OUTPUT_TOKENS,
            timeout=_VALIDATION_REQUEST_TIMEOUT_SECONDS,
        )
        # function_calling is the most robust, model-agnostic structured-output method across current
        # Claude models: it forces a single tool call shaped exactly like ValidationResult.
        return chat_model.with_structured_output(ValidationResult, method="function_calling")

    def generate_validation(self, prompt_text: str, schema_payload: dict[str, Any]) -> dict[str, Any]:
        """Send the DoR prompt through the structured runnable and return the parsed verdict as a dict."""
        # The schema text is still rendered into the system prompt for parity with the raw-HTTP client;
        # it reinforces each field's meaning. The actual format is enforced by the structured runnable.
        system_prompt = self._system_prompt_template.format(schema=json.dumps(schema_payload))
        langfuse_span = start_langfuse_generation(
            self._langfuse_client,
            generation_name="dor-validation",
            model_name=self.model_name,
            model_parameters={"max_tokens": _MAX_VALIDATION_OUTPUT_TOKENS},
            input_messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt_text},
            ],
        )
        try:
            if self._structured_runnable is None:
                self._structured_runnable = self._build_structured_runnable()
            # LangChain chat models accept (role, content) tuples; the runnable returns a validated
            # ValidationResult instance, so no fence-stripping or json.loads is needed.
            validation_result = self._structured_runnable.invoke(
                [("system", system_prompt), ("human", prompt_text)]
            )
            logger.info(
                "DoR LLM validation call: configured_model=%s provider=anthropic mode=langchain",
                self.model_name,
            )
            result_payload = validation_result.model_dump()
            langfuse_span.end(output=result_payload)
            return result_payload
        except Exception as call_error:
            langfuse_span.end(level="ERROR", status_message=str(call_error))
            raise


# Any provider client exposes the same generate_validation contract; the union documents the options.
ValidationLlmClient = Any


def build_validation_llm_client_from_environment(
    system_prompt_template: Optional[str] = None,
    langfuse_client: Optional[Any] = None,
) -> Optional[ValidationLlmClient]:
    """Build a DoR validation LLM client from runtime config, or None to use rules only.

    Honors model selection strictly: uses the configured MODEL_NAME and whichever single
    provider key the runner applied (it sets exactly one and clears the others). Provider
    is chosen by which key is present — Anthropic, then OpenAI, then Gemini. Returns None
    (so validation stays deterministic and free) when no model is configured or no provider
    key is present — it never guesses a model or provider.

    Pass langfuse_client to emit generation spans to Langfuse for each validation call.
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
        structured_output_mode = (os.getenv(STRUCTURED_OUTPUT_MODE_ENV_VAR) or "").strip().lower()
        if structured_output_mode == STRUCTURED_OUTPUT_MODE_LANGCHAIN:
            logger.info(
                "Semantic DoR validation enabled with configured model %s "
                "(provider=anthropic, mode=langchain structured output).",
                configured_model_name,
            )
            return LangChainValidationLlmClient(
                model_name=configured_model_name, api_key=anthropic_api_key,
                system_prompt_template=system_prompt_template, langfuse_client=langfuse_client,
            )
        logger.info(
            "Semantic DoR validation enabled with configured model %s (provider=anthropic).",
            configured_model_name,
        )
        return AnthropicValidationLlmClient(
            model_name=configured_model_name, api_key=anthropic_api_key,
            system_prompt_template=system_prompt_template, langfuse_client=langfuse_client,
        )

    openai_api_key = (os.getenv(OPENAI_API_KEY_ENV_VAR) or "").strip()
    if openai_api_key:
        logger.info(
            "Semantic DoR validation enabled with configured model %s (provider=openai).",
            configured_model_name,
        )
        return OpenAIValidationLlmClient(
            model_name=configured_model_name, api_key=openai_api_key,
            system_prompt_template=system_prompt_template, langfuse_client=langfuse_client,
        )

    gemini_api_key = (os.getenv(GEMINI_API_KEY_ENV_VAR) or "").strip()
    if gemini_api_key:
        logger.info(
            "Semantic DoR validation enabled with configured model %s (provider=gemini).",
            configured_model_name,
        )
        return GeminiValidationLlmClient(
            model_name=configured_model_name, api_key=gemini_api_key,
            system_prompt_template=system_prompt_template, langfuse_client=langfuse_client,
        )

    # A model is configured but no provider key is present, so fall back to deterministic rules.
    logger.info(
        "No provider API key present for configured model %s; "
        "Definition of Ready validation will use deterministic rules only.",
        configured_model_name,
    )
    return None
