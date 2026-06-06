"""
Tests for the unified LangChain chat-model factory (chat_model_factory.py).

These never import the real provider packages: ``_load_provider_class`` is monkeypatched to a
fake recording class, so the env-resolution + dispatch + kwarg-shaping logic is verified without
langchain-anthropic/openai/google-genai installed.
"""

from __future__ import annotations

import os

import pytest

import chat_model_factory as factory


@pytest.fixture(autouse=True)
def _clear_llm_env(monkeypatch):
    """Each test starts with no model/provider env so resolution is deterministic."""
    for var in (
        factory.MODEL_NAME_ENV_VAR,
        factory.ANTHROPIC_API_KEY_ENV_VAR,
        factory.OPENAI_API_KEY_ENV_VAR,
        factory.GEMINI_API_KEY_ENV_VAR,
    ):
        monkeypatch.delenv(var, raising=False)


class _FakeChatModel:
    """Records construction kwargs so tests can assert what the factory passed."""

    last_kwargs: dict = {}

    def __init__(self, **kwargs):
        type(self).last_kwargs = kwargs


def _patch_class(monkeypatch):
    """Route every provider through the recording fake class."""
    monkeypatch.setattr(factory, "_load_provider_class", lambda provider: _FakeChatModel)


# ── resolve_provider_and_key ─────────────────────────────────────────────────


def test_resolve_returns_none_when_no_model(monkeypatch):
    monkeypatch.setenv(factory.ANTHROPIC_API_KEY_ENV_VAR, "sk-ant")
    assert factory.resolve_provider_and_key() == (None, None, None)


def test_resolve_returns_none_when_no_provider_key(monkeypatch):
    monkeypatch.setenv(factory.MODEL_NAME_ENV_VAR, "claude-opus-4-8")
    assert factory.resolve_provider_and_key() == (None, None, None)


def test_resolve_prefers_anthropic(monkeypatch):
    monkeypatch.setenv(factory.MODEL_NAME_ENV_VAR, "claude-opus-4-8")
    monkeypatch.setenv(factory.ANTHROPIC_API_KEY_ENV_VAR, "sk-ant")
    monkeypatch.setenv(factory.OPENAI_API_KEY_ENV_VAR, "sk-oai")
    assert factory.resolve_provider_and_key() == ("anthropic", "claude-opus-4-8", "sk-ant")


def test_resolve_openai_when_only_openai_key(monkeypatch):
    monkeypatch.setenv(factory.MODEL_NAME_ENV_VAR, "gpt-5.4")
    monkeypatch.setenv(factory.OPENAI_API_KEY_ENV_VAR, "sk-oai")
    assert factory.resolve_provider_and_key() == ("openai", "gpt-5.4", "sk-oai")


def test_resolve_gemini_when_only_gemini_key(monkeypatch):
    monkeypatch.setenv(factory.MODEL_NAME_ENV_VAR, "gemini-2.5-pro")
    monkeypatch.setenv(factory.GEMINI_API_KEY_ENV_VAR, "g-key")
    assert factory.resolve_provider_and_key() == ("gemini", "gemini-2.5-pro", "g-key")


# ── build_chat_model dispatch + kwargs ───────────────────────────────────────


def test_build_anthropic_passes_model_and_max_tokens_verbatim(monkeypatch):
    _patch_class(monkeypatch)
    factory.build_chat_model("anthropic", "claude-haiku-4-5", "sk-ant", max_tokens=1024, timeout=30)
    assert _FakeChatModel.last_kwargs == {
        "model": "claude-haiku-4-5",
        "api_key": "sk-ant",
        "max_tokens": 1024,
        "timeout": 30,
    }


def test_build_gemini_uses_google_api_key_and_max_output_tokens(monkeypatch):
    _patch_class(monkeypatch)
    factory.build_chat_model("gemini", "gemini-2.5-pro", "g-key", max_tokens=256, temperature=0.2)
    assert _FakeChatModel.last_kwargs == {
        "model": "gemini-2.5-pro",
        "google_api_key": "g-key",
        "max_output_tokens": 256,
        "temperature": 0.2,
    }


def test_build_openai_uses_max_tokens(monkeypatch):
    _patch_class(monkeypatch)
    factory.build_chat_model("openai", "gpt-5.4", "sk-oai", max_tokens=512)
    assert _FakeChatModel.last_kwargs == {"model": "gpt-5.4", "api_key": "sk-oai", "max_tokens": 512}


def test_unsupported_provider_raises():
    with pytest.raises(ValueError):
        factory._load_provider_class("cohere")


# ── build_chat_model_from_environment ────────────────────────────────────────


def test_from_environment_returns_none_when_unconfigured():
    assert factory.build_chat_model_from_environment() is None


def test_from_environment_builds_for_present_provider(monkeypatch):
    monkeypatch.setenv(factory.MODEL_NAME_ENV_VAR, "claude-opus-4-8")
    monkeypatch.setenv(factory.ANTHROPIC_API_KEY_ENV_VAR, "sk-ant")
    _patch_class(monkeypatch)
    model = factory.build_chat_model_from_environment(max_tokens=2048)
    assert isinstance(model, _FakeChatModel)
    assert _FakeChatModel.last_kwargs["model"] == "claude-opus-4-8"
    assert _FakeChatModel.last_kwargs["max_tokens"] == 2048
