"""
LLM-backed Definition of Ready validation client.

Asks the admin-configured AI provider/model to judge a ticket against the Definition of
Ready and returns a dict matching the ValidationResult schema. The verdict is produced via
LangChain's schema-enforced structured output (``.with_structured_output(ValidationResult)``)
for whichever provider the runner selected — Anthropic, OpenAI, or Gemini — so there is no
hand-rolled HTTP, no markdown-fence stripping, and no fragile ``json.loads`` parsing: the schema
is enforced at the provider via tool/function calling and LangChain returns a validated model.

Model selection is ENFORCED from runtime configuration: the request always uses exactly the
configured model (the MODEL_NAME the runner applies from admin config) and the single provider key
the runner applied. If neither is configured, the factory returns None so validation falls back to
deterministic rules and NO LLM call (and no token cost) is incurred. The client never substitutes a
default/high-tier model, so an operator who selects a low-tier model can never be silently billed
for a more expensive one.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

from chat_model_factory import (
    PROVIDER_ANTHROPIC,
    PROVIDER_GEMINI,
    PROVIDER_OPENAI,
    build_chat_model,
    resolve_provider_and_key,
)
from observability import start_langfuse_generation
from schemas import ValidationResult

logger = logging.getLogger(__name__)

# Bounded output so a single DoR validation call on a low-tier model stays cheap and predictable.
_MAX_VALIDATION_OUTPUT_TOKENS = 1024
_VALIDATION_REQUEST_TIMEOUT_SECONDS = 30

# Structured-output method per provider. function_calling forces a single tool call shaped exactly
# like ValidationResult and is the most robust, model-agnostic method for Anthropic and OpenAI.
# Gemini's wrapper picks its own native structured-output method, so we omit it (None) there.
_STRUCTURED_METHOD_BY_PROVIDER = {
    PROVIDER_ANTHROPIC: "function_calling",
    PROVIDER_OPENAI: "function_calling",
    PROVIDER_GEMINI: None,
}

_SYSTEM_PROMPT_TEMPLATE = (
    "You are a strict Definition of Ready (DoR) validator for software work intake. "
    "Judge whether the ticket genuinely satisfies each DoR criterion based on MEANING, "
    "not on the presence of specific keywords — a clearly stated business outcome counts "
    "as Business Value even if the word 'ROI' is absent. Populate every field of the "
    "ValidationResult schema:\n{schema}"
)


class StructuredValidationLlmClient:
    """Judge Definition of Ready via LangChain schema-enforced structured output, any provider.

    The configured model is passed verbatim and output stays bounded. The verdict is returned as a
    plain ``dict`` (``ValidationResult.model_dump()``) so the orchestrator can
    ``ValidationResult.model_validate()`` it — exactly the contract the previous raw-HTTP clients
    exposed, making this a drop-in replacement.

    A pre-built structured runnable may be injected (used by tests); in production it is constructed
    lazily via :func:`chat_model_factory.build_chat_model` so this module imports cleanly even when a
    provider integration package is absent — the package is only required when its provider is
    actually selected at runtime.
    """

    def __init__(
        self,
        provider: str,
        model_name: str,
        api_key: str,
        system_prompt_template: Optional[str] = None,
        langfuse_client: Optional[Any] = None,
        structured_runnable: Optional[Any] = None,
    ):
        self.provider = provider
        self.model_name = model_name
        self.api_key = api_key
        self._system_prompt_template = system_prompt_template or _SYSTEM_PROMPT_TEMPLATE
        self._langfuse_client = langfuse_client
        # Injected by tests; built on first use in production so the module imports without the package.
        self._structured_runnable = structured_runnable

    def _build_structured_runnable(self) -> Any:
        """Construct the schema-enforced runnable for the configured provider/model."""
        chat_model = build_chat_model(
            self.provider,
            self.model_name,
            self.api_key,
            max_tokens=_MAX_VALIDATION_OUTPUT_TOKENS,
            timeout=_VALIDATION_REQUEST_TIMEOUT_SECONDS,
        )
        method = _STRUCTURED_METHOD_BY_PROVIDER.get(self.provider)
        if method:
            return chat_model.with_structured_output(ValidationResult, method=method)
        return chat_model.with_structured_output(ValidationResult)

    def generate_validation(self, prompt_text: str, schema_payload: dict[str, Any]) -> dict[str, Any]:
        """Send the DoR prompt through the structured runnable and return the verdict as a dict."""
        # The schema text is rendered into the system prompt to reinforce each field's meaning; the
        # actual output format is enforced by the structured runnable.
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
                "DoR LLM validation call: configured_model=%s provider=%s mode=langchain",
                self.model_name,
                self.provider,
            )
            result_payload = validation_result.model_dump()
            langfuse_span.end(output=result_payload)
            return result_payload
        except Exception as call_error:
            langfuse_span.end(level="ERROR", status_message=str(call_error))
            raise


# Any provider client exposes the same generate_validation contract; the alias documents the type.
ValidationLlmClient = Any


def build_validation_llm_client_from_environment(
    system_prompt_template: Optional[str] = None,
    langfuse_client: Optional[Any] = None,
) -> Optional[ValidationLlmClient]:
    """Build a DoR validation LLM client from runtime config, or None to use rules only.

    Honors model selection strictly: uses the configured MODEL_NAME and whichever single provider
    key the runner applied. Provider is chosen by which key is present — Anthropic, then OpenAI, then
    Gemini. Returns None (so validation stays deterministic and free) when no model is configured or
    no provider key is present — it never guesses a model or provider.

    Pass langfuse_client to emit generation spans to Langfuse for each validation call.
    """
    provider, model_name, api_key = resolve_provider_and_key()
    if provider is None:
        logger.info(
            "No model/provider configured; Definition of Ready validation will use deterministic rules only."
        )
        return None

    logger.info(
        "Semantic DoR validation enabled with configured model %s (provider=%s, LangChain structured output).",
        model_name,
        provider,
    )
    return StructuredValidationLlmClient(
        provider=provider,
        model_name=model_name,  # type: ignore[arg-type]
        api_key=api_key,  # type: ignore[arg-type]
        system_prompt_template=system_prompt_template,
        langfuse_client=langfuse_client,
    )
