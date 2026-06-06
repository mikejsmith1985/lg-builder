"""
Lightweight text-generation LLM client for free-text tasks such as reply classification,
question rephrasing, and SimHITL PO answers.

Wraps a LangChain chat model (built by chat_model_factory for whichever provider the runner
selected) behind a stable ``generate_text(prompt) -> str`` contract, so every caller — gap-question
generation, the Discord/SimHITL bots, the reply bridge — is unaffected by the move off hand-rolled
HTTP. Uses the same MODEL_NAME / provider-key environment variables as the validation client so
operators configure exactly one AI provider and it applies across all LLM-backed features.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from chat_model_factory import build_chat_model, resolve_provider_and_key
from observability import start_langfuse_generation

logger = logging.getLogger(__name__)

# Small cap: reply classification and rephrasing need a single word or one sentence.
_MAX_TEXT_OUTPUT_TOKENS = 256
_TEXT_REQUEST_TIMEOUT_SECONDS = 20


def _message_text(message: Any) -> str:
    """Extract plain text from a LangChain AIMessage whose content may be a str or block list."""
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        # Anthropic returns a list of content blocks; concatenate the text ones.
        segments = []
        for block in content:
            if isinstance(block, str):
                segments.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                segments.append(block.get("text", ""))
        return "".join(segments)
    return str(content)


def _message_usage(message: Any) -> dict[str, int]:
    """Map a LangChain message's usage_metadata to the {input, output} shape Langfuse expects."""
    usage_metadata = getattr(message, "usage_metadata", None) or {}
    return {
        "input": usage_metadata.get("input_tokens", 0),
        "output": usage_metadata.get("output_tokens", 0),
    }


class ChatModelTextLlmClient:
    """Generate free-form text via a LangChain chat model, for any configured provider.

    Exposes ``generate_text(prompt) -> str`` — the stable internal contract used across gap-question
    generation, the Discord/SimHITL bots, and reply classification — so swapping the raw-HTTP
    internals for LangChain is transparent to every caller.

    A chat model may be injected (used by tests); in production it is built lazily via
    :func:`chat_model_factory.build_chat_model`, so this module imports cleanly even when a provider
    integration package is absent — the package is only required when its provider is selected.
    """

    def __init__(
        self,
        provider: str,
        model_name: str,
        api_key: str,
        langfuse_client: Optional[Any] = None,
        chat_model: Optional[Any] = None,
    ):
        self.provider = provider
        self.model_name = model_name
        self.api_key = api_key
        self._langfuse_client = langfuse_client
        # Injected by tests; built on first use in production so the module imports without the package.
        self._chat_model = chat_model

    def _build_chat_model(self) -> Any:
        return build_chat_model(
            self.provider,
            self.model_name,
            self.api_key,
            max_tokens=_MAX_TEXT_OUTPUT_TOKENS,
            timeout=_TEXT_REQUEST_TIMEOUT_SECONDS,
        )

    def generate_text(self, prompt: str) -> str:
        """Send a prompt and return the model's plain-text response."""
        langfuse_span = start_langfuse_generation(
            self._langfuse_client,
            generation_name="text-generation",
            model_name=self.model_name,
            model_parameters={"max_tokens": _MAX_TEXT_OUTPUT_TOKENS},
            input_messages=[{"role": "user", "content": prompt}],
        )
        try:
            if self._chat_model is None:
                self._chat_model = self._build_chat_model()
            response_message = self._chat_model.invoke([("human", prompt)])
            answer_text = _message_text(response_message)
            langfuse_span.end(output=answer_text, usage=_message_usage(response_message))
            return answer_text
        except Exception as call_error:
            langfuse_span.end(level="ERROR", status_message=str(call_error))
            raise


# Any provider client exposes the same generate_text contract; the alias documents the type.
TextLlmClient = Any


def build_text_llm_client_from_environment(
    langfuse_client: Optional[Any] = None,
) -> Optional[TextLlmClient]:
    """Build a text-generation LLM client from runtime env config, or None if not configured.

    Provider is selected by which API key is present — Anthropic, then OpenAI, then Gemini.
    Returns None (no LLM call, no token cost) when no model or no provider key is set.

    Pass langfuse_client to emit generation spans to Langfuse for each text call.
    """
    provider, model_name, api_key = resolve_provider_and_key()
    if provider is None:
        return None
    logger.info("Text LLM client using %s model %s.", provider, model_name)
    return ChatModelTextLlmClient(
        provider=provider,
        model_name=model_name,  # type: ignore[arg-type]
        api_key=api_key,  # type: ignore[arg-type]
        langfuse_client=langfuse_client,
    )
