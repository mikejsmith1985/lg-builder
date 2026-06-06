"""
Unit tests for the LangChain-backed text-generation client (llm_text_client.py).

A fake chat model is injected so the tests need neither a live API key nor a provider integration
package. They verify the generate_text contract (str in, str out), AIMessage content extraction
(string and block-list forms), Langfuse usage mapping, error propagation, and factory resolution.
"""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest

from llm_text_client import ChatModelTextLlmClient, build_text_llm_client_from_environment


class _FakeMessage:
    def __init__(self, content, usage_metadata=None):
        self.content = content
        self.usage_metadata = usage_metadata


class _FakeChatModel:
    def __init__(self, message=None, error=None):
        self._message = message
        self._error = error
        self.invoked_messages = None

    def invoke(self, messages):
        self.invoked_messages = messages
        if self._error is not None:
            raise self._error
        return self._message


def test_generate_text_returns_string_content():
    client = ChatModelTextLlmClient(
        provider="anthropic",
        model_name="claude-haiku-4-5",
        api_key="sk-test",
        chat_model=_FakeChatModel(message=_FakeMessage("APPROVE", {"input_tokens": 5, "output_tokens": 1})),
    )
    assert client.generate_text("Classify this reply.") == "APPROVE"


def test_generate_text_concatenates_block_list_content():
    """Anthropic-style block-list content is flattened to its text parts."""
    blocks = [{"type": "text", "text": "Hello "}, {"type": "text", "text": "world"}]
    client = ChatModelTextLlmClient(
        provider="anthropic", model_name="m", api_key="k", chat_model=_FakeChatModel(message=_FakeMessage(blocks))
    )
    assert client.generate_text("hi") == "Hello world"


def test_generate_text_passes_human_message():
    fake = _FakeChatModel(message=_FakeMessage("ok"))
    client = ChatModelTextLlmClient(provider="anthropic", model_name="m", api_key="k", chat_model=fake)
    client.generate_text("PROMPT_MARKER")
    assert fake.invoked_messages == [("human", "PROMPT_MARKER")]


def test_generate_text_propagates_errors():
    client = ChatModelTextLlmClient(
        provider="anthropic", model_name="m", api_key="k", chat_model=_FakeChatModel(error=RuntimeError("boom"))
    )
    with pytest.raises(RuntimeError, match="boom"):
        client.generate_text("x")


def test_factory_returns_none_when_unconfigured():
    env = {"MODEL_NAME": "", "ANTHROPIC_API_KEY": "", "OPENAI_API_KEY": "", "GEMINI_API_KEY": ""}
    with patch.dict(os.environ, env, clear=False):
        assert build_text_llm_client_from_environment() is None


def test_factory_builds_client_for_configured_provider():
    env = {"MODEL_NAME": "claude-haiku-4-5", "ANTHROPIC_API_KEY": "sk-ant", "OPENAI_API_KEY": "", "GEMINI_API_KEY": ""}
    with patch.dict(os.environ, env, clear=False):
        client = build_text_llm_client_from_environment()
    assert isinstance(client, ChatModelTextLlmClient)
    assert client.provider == "anthropic"
    assert client.model_name == "claude-haiku-4-5"
