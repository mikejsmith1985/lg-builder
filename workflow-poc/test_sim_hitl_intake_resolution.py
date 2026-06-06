"""Tests for the runner's in-process SimHITL resolution of the intake (waiting_po_input) gate.

These cover the fix that lets the runner answer an intake Definition-of-Ready gate itself — with a
genuine LLM Product-Owner reply and deterministic fallback — when the admin-console SimHITL toggle is
on, instead of depending on the fragile Discord gateway-bot reply chain. Build/production already
resolve in-process; this brings intake to parity so a pushed ticket runs through to production.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

import continuous_live_runner as runner


# ── Fakes ─────────────────────────────────────────────────────────────────────


@dataclass
class _FakeTicketState:
    po_questions: list[str]
    normalized_data: object | None = None
    raw_title: str = "Need a calculator"
    raw_description: str = "Build a calculator app that adds two numbers."


@dataclass
class _FakeExecutionResult:
    run_id: str
    route_name: str
    is_interrupted: bool
    ticket_state: _FakeTicketState
    checkpoint_id: str | None = None


class _CompletingOrchestrator:
    """Orchestrator stub that completes (no further interrupt) on the first resume."""

    def __init__(self):
        self.resume_texts: list[str] = []

    async def resume_workflow(self, run_id: str, product_owner_response_text: str):
        self.resume_texts.append(product_owner_response_text)
        return _FakeExecutionResult(
            run_id=run_id,
            route_name="ready_path",
            is_interrupted=False,
            ticket_state=_FakeTicketState(po_questions=[], jira_issue_id=None)
            if False
            else _FakeTicketState(po_questions=[]),
        )


class _FakeTextLlmClient:
    def __init__(self, text: str):
        self._text = text

    def generate_text(self, prompt: str) -> str:  # noqa: D401 - stub
        return self._text


# ── _generate_sim_hitl_intake_answer ──────────────────────────────────────────


def test_generate_answer_falls_back_to_deterministic_without_client(monkeypatch):
    """No LLM client → deterministic Product-Owner answer, led with an explicit approval."""
    monkeypatch.setattr(runner, "_get_sim_hitl_text_llm_client", lambda: None)
    answer = runner._generate_sim_hitl_intake_answer(
        _FakeTicketState(po_questions=["What number format is required?"])
    )
    assert answer.startswith("Approved.")
    # Deterministic body carries the acceptance-criteria scaffold the validator keys off.
    assert "Acceptance criteria" in answer


def test_generate_answer_uses_llm_when_available(monkeypatch):
    """An LLM client present → its genuine answer is used, still led with an approval prefix."""
    monkeypatch.setattr(
        runner, "_get_sim_hitl_text_llm_client", lambda: _FakeTextLlmClient("Add two integers 0-9 and show the sum.")
    )
    answer = runner._generate_sim_hitl_intake_answer(
        _FakeTicketState(po_questions=["What should the calculator do?"])
    )
    assert answer.startswith("Approved.")
    assert "Add two integers" in answer


def test_generate_answer_is_explicit_approval(monkeypatch):
    """The generated reply must satisfy the orchestrator's explicit-approval bypass."""
    from langgraph_orchestrator import _is_explicit_po_approval

    monkeypatch.setattr(runner, "_get_sim_hitl_text_llm_client", lambda: None)
    answer = runner._generate_sim_hitl_intake_answer(_FakeTicketState(po_questions=["Q?"]))
    assert _is_explicit_po_approval(answer)


# ── _maybe_sim_hitl_intake_answer gating ──────────────────────────────────────


def test_maybe_skips_non_intake_checkpoint(monkeypatch):
    monkeypatch.setattr(runner, "_is_sim_hitl_intake_enabled", lambda: True)
    result = runner._maybe_sim_hitl_intake_answer(
        checkpoint_id="build_waiting_pr_review_123",
        ticket_state=_FakeTicketState(po_questions=["Q?"]),
        rounds_used=0,
    )
    assert result is None


def test_maybe_skips_when_sim_hitl_disabled(monkeypatch):
    monkeypatch.setattr(runner, "_is_sim_hitl_intake_enabled", lambda: False)
    result = runner._maybe_sim_hitl_intake_answer(
        checkpoint_id="waiting_po_input_123",
        ticket_state=_FakeTicketState(po_questions=["Q?"]),
        rounds_used=0,
    )
    assert result is None


def test_maybe_skips_when_round_cap_reached(monkeypatch):
    monkeypatch.setattr(runner, "_is_sim_hitl_intake_enabled", lambda: True)
    result = runner._maybe_sim_hitl_intake_answer(
        checkpoint_id="waiting_po_input_123",
        ticket_state=_FakeTicketState(po_questions=["Q?"]),
        rounds_used=runner.DEFAULT_MAX_SIM_HITL_INTAKE_ROUNDS,
    )
    assert result is None


def test_maybe_answers_intake_gate_when_enabled(monkeypatch):
    monkeypatch.setattr(runner, "_is_sim_hitl_intake_enabled", lambda: True)
    monkeypatch.setattr(runner, "_get_sim_hitl_text_llm_client", lambda: None)
    result = runner._maybe_sim_hitl_intake_answer(
        checkpoint_id="waiting_po_input_20260606_120000_000000",
        ticket_state=_FakeTicketState(po_questions=["Q?"]),
        rounds_used=0,
    )
    assert result is not None
    assert result.startswith("Approved.")


# ── Integration through _resolve_interrupted_execution ────────────────────────


@pytest.mark.asyncio
async def test_resolve_auto_answers_intake_and_completes(monkeypatch):
    """An interrupted intake run resumes in-process and completes when SimHITL is on."""
    monkeypatch.setattr(runner, "_is_sim_hitl_intake_enabled", lambda: True)
    monkeypatch.setattr(runner, "_get_sim_hitl_text_llm_client", lambda: None)

    orchestrator = _CompletingOrchestrator()
    interrupted = _FakeExecutionResult(
        run_id="run-intake",
        route_name="not_ready_path",
        is_interrupted=True,
        ticket_state=_FakeTicketState(po_questions=["What is the expected output?"]),
        checkpoint_id="waiting_po_input_20260606_120000_000000",
    )

    selected, was_auto_resumed, should_mark_processed = await runner._resolve_interrupted_execution(
        ticket_identifier="INC-INTAKE",
        initial_execution=interrupted,
        workflow_orchestrator=orchestrator,
        auto_resume_not_ready=False,
        checkpoint_directory="/tmp/does-not-matter",
        human_decision_wait_seconds=0.0,
    )

    assert was_auto_resumed is True
    assert selected.is_interrupted is False
    assert should_mark_processed is True
    assert len(orchestrator.resume_texts) == 1
    assert orchestrator.resume_texts[0].startswith("Approved.")


@pytest.mark.asyncio
async def test_resolve_leaves_intake_when_sim_hitl_off(monkeypatch):
    """SimHITL off → the runner does NOT auto-answer; the gate is left for the human path."""
    monkeypatch.setattr(runner, "_is_sim_hitl_intake_enabled", lambda: False)

    orchestrator = _CompletingOrchestrator()
    interrupted = _FakeExecutionResult(
        run_id="run-intake",
        route_name="not_ready_path",
        is_interrupted=True,
        ticket_state=_FakeTicketState(po_questions=["What is the expected output?"]),
        checkpoint_id="waiting_po_input_20260606_120000_000000",
    )

    # human_decision_wait_seconds<=0 with auto_resume off → non-blocking human-review check returns
    # the still-interrupted execution without resuming (no in-process auto-answer happened).
    selected, was_auto_resumed, should_mark_processed = await runner._resolve_interrupted_execution(
        ticket_identifier="INC-INTAKE",
        initial_execution=interrupted,
        workflow_orchestrator=orchestrator,
        auto_resume_not_ready=False,
        checkpoint_directory="/tmp/does-not-matter",
        human_decision_wait_seconds=0.0,
    )

    assert was_auto_resumed is False
    assert selected.is_interrupted is True
    assert should_mark_processed is False
    assert orchestrator.resume_texts == []
