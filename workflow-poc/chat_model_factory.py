"""
Unified LangChain chat-model factory.

Single entry point that turns the runner-applied runtime configuration (the MODEL_NAME
env var plus exactly one provider API key) into a LangChain ``BaseChatModel``. This
replaces the per-feature hand-rolled HTTP client factories (validation / text / streaming),
so every LLM-backed feature speaks to providers through the framework — gaining streaming
(``.astream()``), structured output (``.with_structured_output()``), tool calling
(``.bind_tools()``), and consistent retry/timeout behavior for free.

Model selection is ENFORCED, identical to the previous clients: the configured model name
is passed verbatim and never substituted, so an operator who picks a low-tier model is never
silently billed for a more expensive one. Provider is chosen by which single key the runner
applied (it sets exactly one and clears the others): Anthropic, then OpenAI, then Gemini.

Provider integration packages are imported LAZILY so this module imports cleanly even when an
integration wheel is absent (e.g. local dev installs only langchain-core); the import is only
required when that provider is actually selected at runtime. Tests monkeypatch
``_load_provider_class`` to inject a fake chat model without needing the real package.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Optional, Tuple

logger = logging.getLogger(__name__)

# Shared env-var names — identical to llm_validation_client / llm_text_client so a single
# admin-console AI setting drives every LLM-backed feature.
MODEL_NAME_ENV_VAR = "MODEL_NAME"
ANTHROPIC_API_KEY_ENV_VAR = "ANTHROPIC_API_KEY"
OPENAI_API_KEY_ENV_VAR = "OPENAI_API_KEY"
GEMINI_API_KEY_ENV_VAR = "GEMINI_API_KEY"

PROVIDER_ANTHROPIC = "anthropic"
PROVIDER_OPENAI = "openai"
PROVIDER_GEMINI = "gemini"


def resolve_provider_and_key() -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Resolve (provider, model_name, api_key) from runtime env, or (None, None, None).

    Returns (None, None, None) when no model is configured or no provider key is present, so
    callers fall back to deterministic behavior with no LLM call (and no token cost). Never
    guesses a model or provider.
    """
    model_name = (os.getenv(MODEL_NAME_ENV_VAR) or "").strip()
    if not model_name:
        return None, None, None

    anthropic_api_key = (os.getenv(ANTHROPIC_API_KEY_ENV_VAR) or "").strip()
    if anthropic_api_key:
        return PROVIDER_ANTHROPIC, model_name, anthropic_api_key

    openai_api_key = (os.getenv(OPENAI_API_KEY_ENV_VAR) or "").strip()
    if openai_api_key:
        return PROVIDER_OPENAI, model_name, openai_api_key

    gemini_api_key = (os.getenv(GEMINI_API_KEY_ENV_VAR) or "").strip()
    if gemini_api_key:
        return PROVIDER_GEMINI, model_name, gemini_api_key

    return None, None, None


def _load_provider_class(provider: str) -> Any:
    """Lazily import and return the LangChain chat-model class for ``provider``.

    Kept as a separate seam so the integration package is imported only when its provider is
    selected, and so tests can monkeypatch it to inject a fake chat model.
    """
    if provider == PROVIDER_ANTHROPIC:
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic
    if provider == PROVIDER_OPENAI:
        from langchain_openai import ChatOpenAI

        return ChatOpenAI
    if provider == PROVIDER_GEMINI:
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI
    raise ValueError(f"Unsupported LLM provider: {provider!r}")


def build_chat_model(
    provider: str,
    model_name: str,
    api_key: str,
    *,
    max_tokens: Optional[int] = None,
    temperature: Optional[float] = None,
    timeout: Optional[float] = None,
) -> Any:
    """Construct a LangChain ``BaseChatModel`` for the given provider.

    The same model object serves every interaction style: ``.invoke()`` for text,
    ``.astream()`` for streaming, ``.with_structured_output(Schema)`` for schema-enforced JSON,
    and ``.bind_tools()`` for tool calling. The configured model is passed verbatim.
    """
    chat_model_class = _load_provider_class(provider)

    if provider == PROVIDER_GEMINI:
        # Gemini's LangChain wrapper uses google_api_key + max_output_tokens (not max_tokens).
        kwargs: dict[str, Any] = {"model": model_name, "google_api_key": api_key}
        if max_tokens is not None:
            kwargs["max_output_tokens"] = max_tokens
    else:
        kwargs = {"model": model_name, "api_key": api_key}
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens

    if temperature is not None:
        kwargs["temperature"] = temperature
    if timeout is not None:
        kwargs["timeout"] = timeout

    return chat_model_class(**kwargs)


def build_chat_model_from_environment(
    *,
    max_tokens: Optional[int] = None,
    temperature: Optional[float] = None,
    timeout: Optional[float] = None,
) -> Optional[Any]:
    """Build a chat model from runtime env config, or None when no provider is configured.

    Returns None (so the caller stays deterministic with no LLM call / no token cost) when no
    model name or provider key is present — never guesses a model or provider.
    """
    provider, model_name, api_key = resolve_provider_and_key()
    if provider is None:
        return None
    logger.info("Chat model resolved: provider=%s model=%s.", provider, model_name)
    return build_chat_model(
        provider,
        model_name,  # type: ignore[arg-type]
        api_key,  # type: ignore[arg-type]
        max_tokens=max_tokens,
        temperature=temperature,
        timeout=timeout,
    )
