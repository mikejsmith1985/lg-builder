"""
Unit tests for the PO-answer LLM helpers added to discord_hitl_bot.

Covers: extract_po_questions, build_po_answer_prompt, compose_po_reply.
All tests run against pure module-level functions with no network, no Discord
runtime, and no real LLM — a stub client replaces any real provider.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from discord_hitl_bot import (
    _TESTBOT_STAGE_REPLIES,
    _derive_stage_from_checkpoint_id,
    build_po_answer_prompt,
    compose_po_reply,
    extract_po_questions,
    is_sim_hitl_response_enabled,
)


def _store_with_sim_hitl_toggle(enabled: bool):
    """Build a minimal fake admin-console store exposing the sim_hitl_enabled toggle."""
    active_config = SimpleNamespace(
        runtime=SimpleNamespace(conversation_policy=SimpleNamespace(sim_hitl_enabled=enabled))
    )
    return SimpleNamespace(get_active_config=lambda: active_config)


def test_sim_hitl_response_enabled_when_toggle_on():
    """GIVEN the admin console has SimHITL enabled THEN the bot is allowed to auto-respond."""
    assert is_sim_hitl_response_enabled(_store_with_sim_hitl_toggle(True)) is True


def test_sim_hitl_response_disabled_when_toggle_off():
    """GIVEN an operator turned SimHITL off THEN the bot must stay silent (real human HITL)."""
    assert is_sim_hitl_response_enabled(_store_with_sim_hitl_toggle(False)) is False


def test_sim_hitl_response_disabled_when_store_is_none():
    """GIVEN no store is wired THEN auto-response is disabled (fail safe)."""
    assert is_sim_hitl_response_enabled(None) is False


def test_sim_hitl_response_disabled_when_no_active_config():
    """GIVEN the store returns no active config THEN auto-response is disabled (fail safe)."""
    assert is_sim_hitl_response_enabled(SimpleNamespace(get_active_config=lambda: None)) is False


def test_sim_hitl_response_disabled_on_store_error():
    """GIVEN reading the config raises THEN auto-response is disabled (fail safe — never auto-resolve)."""

    class _ExplodingStore:
        def get_active_config(self):
            raise RuntimeError("store unavailable")

    assert is_sim_hitl_response_enabled(_ExplodingStore()) is False


def test_derive_stage_maps_production_verify_checkpoint_to_reply_stage():
    """The production-verify checkpoint id prefix must resolve to the 'production_verification' reply
    stage, so the testbot selects the verification reply even though the checkpoint task_name
    ('production_waiting_verify') differs from the reply-dictionary key ('production_verification')."""
    resolved_stage = _derive_stage_from_checkpoint_id("production_waiting_verify_20260601_120000_000001")
    assert resolved_stage == "production_verification"
    assert resolved_stage in _TESTBOT_STAGE_REPLIES

# ── Fixtures & stubs ──────────────────────────────────────────────────────────

_CHECKPOINT_MESSAGE_WITH_NUMBERED_QUESTIONS = (
    "Workflow paused at Checkpoint: `waiting_po_input_20260601_120000_000001`\n"
    "Please clarify the following before we proceed:\n"
    "1. What is the target Python version?\n"
    "2) Should the output include a newline at the end?\n"
    "3. Are there any third-party packages allowed?\n"
)

_CHECKPOINT_MESSAGE_NO_QUESTIONS = (
    "Workflow paused at Checkpoint: `waiting_po_input_20260601_120000_000002`\n"
    "Please provide additional details about the requested feature."
)

_FALLBACK_REPLY = "Approved. Static fallback PO reply."


class _StubLlmClientReturnsAnswer:
    """Fake LLM client that returns a canned answer without hitting a network."""

    def generate_text(self, prompt: str) -> str:
        return "Python 3.11+, yes include newline, no third-party packages allowed."


class _StubLlmClientRaises:
    """Fake LLM client that always raises to simulate a network or API failure."""

    def generate_text(self, prompt: str) -> str:
        raise RuntimeError("Simulated LLM failure")


class _StubLlmClientReturnsBlank:
    """Fake LLM client that returns an empty string to simulate a no-content response."""

    def generate_text(self, prompt: str) -> str:
        return "   "


# ── extract_po_questions ──────────────────────────────────────────────────────


def test_extract_po_questions_parses_numbered_list_with_dot_and_paren():
    """extract_po_questions finds all numbered items using both '.' and ')' delimiters."""
    extracted_questions = extract_po_questions(_CHECKPOINT_MESSAGE_WITH_NUMBERED_QUESTIONS)
    assert len(extracted_questions) == 3
    assert extracted_questions[0] == "What is the target Python version?"
    assert extracted_questions[1] == "Should the output include a newline at the end?"
    assert extracted_questions[2] == "Are there any third-party packages allowed?"


def test_extract_po_questions_returns_empty_list_when_no_numbered_lines():
    """extract_po_questions returns [] when the message contains no numbered questions."""
    extracted_questions = extract_po_questions(_CHECKPOINT_MESSAGE_NO_QUESTIONS)
    assert extracted_questions == []


def test_extract_po_questions_returns_empty_list_for_blank_message():
    """extract_po_questions handles an empty string without raising."""
    assert extract_po_questions("") == []


# ── build_po_answer_prompt ────────────────────────────────────────────────────


def test_build_po_answer_prompt_contains_each_question():
    """build_po_answer_prompt includes every extracted question in its output."""
    questions = [
        "What is the target Python version?",
        "Should the output include a newline at the end?",
        "Are there any third-party packages allowed?",
    ]
    prompt_text = build_po_answer_prompt(_CHECKPOINT_MESSAGE_WITH_NUMBERED_QUESTIONS, questions)
    for question in questions:
        assert question in prompt_text


def test_build_po_answer_prompt_contains_persona_instruction():
    """build_po_answer_prompt embeds the Product Owner persona instruction."""
    questions = ["What is the target Python version?"]
    prompt_text = build_po_answer_prompt(_CHECKPOINT_MESSAGE_WITH_NUMBERED_QUESTIONS, questions)
    assert "Product Owner" in prompt_text


def test_build_po_answer_prompt_instructs_concise_one_sentence_answers():
    """build_po_answer_prompt asks the model to keep each answer to ONE concise sentence."""
    questions = ["What is the target Python version?"]
    prompt_text = build_po_answer_prompt(_CHECKPOINT_MESSAGE_WITH_NUMBERED_QUESTIONS, questions)
    assert "ONE concise sentence" in prompt_text


def test_build_po_answer_prompt_includes_checkpoint_context():
    """build_po_answer_prompt embeds the original checkpoint message so the LLM has context."""
    questions = ["What is the target Python version?"]
    prompt_text = build_po_answer_prompt(_CHECKPOINT_MESSAGE_WITH_NUMBERED_QUESTIONS, questions)
    assert "waiting_po_input" in prompt_text


# ── compose_po_reply ──────────────────────────────────────────────────────────


def test_compose_po_reply_returns_llm_answer_when_client_and_questions_present():
    """compose_po_reply returns the LLM-generated answer when a client is provided and questions exist."""
    reply = compose_po_reply(
        _CHECKPOINT_MESSAGE_WITH_NUMBERED_QUESTIONS,
        _StubLlmClientReturnsAnswer(),
        _FALLBACK_REPLY,
    )
    assert reply == "Python 3.11+, yes include newline, no third-party packages allowed."


def test_compose_po_reply_returns_fallback_when_client_is_none():
    """compose_po_reply uses the fallback string when no LLM client is configured."""
    reply = compose_po_reply(
        _CHECKPOINT_MESSAGE_WITH_NUMBERED_QUESTIONS,
        None,
        _FALLBACK_REPLY,
    )
    assert reply == _FALLBACK_REPLY


def test_compose_po_reply_returns_fallback_when_client_raises():
    """compose_po_reply swallows LLM exceptions and returns the fallback string."""
    reply = compose_po_reply(
        _CHECKPOINT_MESSAGE_WITH_NUMBERED_QUESTIONS,
        _StubLlmClientRaises(),
        _FALLBACK_REPLY,
    )
    assert reply == _FALLBACK_REPLY


def test_compose_po_reply_returns_fallback_when_no_questions_found():
    """compose_po_reply uses the fallback when the message contains no numbered questions."""
    reply = compose_po_reply(
        _CHECKPOINT_MESSAGE_NO_QUESTIONS,
        _StubLlmClientReturnsAnswer(),
        _FALLBACK_REPLY,
    )
    assert reply == _FALLBACK_REPLY


def test_compose_po_reply_returns_fallback_when_llm_returns_blank():
    """compose_po_reply uses the fallback when the LLM response is empty or whitespace-only."""
    reply = compose_po_reply(
        _CHECKPOINT_MESSAGE_WITH_NUMBERED_QUESTIONS,
        _StubLlmClientReturnsBlank(),
        _FALLBACK_REPLY,
    )
    assert reply == _FALLBACK_REPLY


def test_compose_po_reply_strips_whitespace_from_llm_answer():
    """compose_po_reply strips leading/trailing whitespace from a valid LLM response."""

    class _StubLlmClientReturnsPaddedAnswer:
        def generate_text(self, prompt: str) -> str:
            return "  Padded answer with spaces.  "

    reply = compose_po_reply(
        _CHECKPOINT_MESSAGE_WITH_NUMBERED_QUESTIONS,
        _StubLlmClientReturnsPaddedAnswer(),
        _FALLBACK_REPLY,
    )
    assert reply == "Padded answer with spaces."
