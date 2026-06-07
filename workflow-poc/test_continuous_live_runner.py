"""
Tests for the continuous live runner polling and recovery behavior.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
import os
from pathlib import Path
import sys

import pytest

from continuous_live_runner import (
    _apply_runtime_ai_environment_settings,
    _apply_runtime_live_integration_environment_settings,
    _build_hitl_notification_adapter,
    _build_resume_response_from_checkpoint,
    SQLiteActiveWorkflowRunRegistry,
    SQLiteProcessedTicketRegistry,
    _parse_arguments,
    run_continuous_live_runner,
    run_single_poll_iteration,
    wait_for_checkpoint_resolution,
)
from schemas import TicketState, WorkflowStatus
from admin_console_models import (
    AdminConsoleConfig,
    AIRuntimeConfig,
    ConversationPolicyConfig,
    JiraConnectionConfig,
    NotificationChannelConfig,
    RuntimeExperienceConfig,
    ServiceNowConnectionConfig,
)
from admin_console_notifications import ConsoleNotifier, MultiChannelNotifier


def test_resume_response_prepends_approved_marker_for_approved_checkpoint():
    """GIVEN an approved checkpoint whose notes had the approval word stripped WHEN building the
    resume text THEN it starts with 'Approved.' so the orchestrator honors the explicit approval."""
    checkpoint_payload = {
        "approval_status": "approved",
        "approval_notes": "As a developer I want a hello world CLI that prints Hello, World!",
    }
    resume_text = _build_resume_response_from_checkpoint(checkpoint_payload, ["What is the output?"])
    assert resume_text.startswith("Approved.")
    assert "hello world CLI" in resume_text


def test_resume_response_does_not_mark_modified_checkpoint_as_approved():
    """GIVEN a modified checkpoint WHEN building the resume text THEN no approval marker is added
    so the answers feed re-validation rather than being treated as an approval."""
    checkpoint_payload = {
        "approval_status": "modified",
        "approval_notes": "Add an exclamation mark to the greeting.",
    }
    resume_text = _build_resume_response_from_checkpoint(checkpoint_payload, ["What is the output?"])
    assert not resume_text.startswith("Approved.")
    assert "exclamation mark" in resume_text


def test_resume_response_is_none_for_rejected_checkpoint():
    """GIVEN a rejected checkpoint WHEN building the resume text THEN None is returned."""
    checkpoint_payload = {"approval_status": "rejected", "approval_notes": "Out of scope."}
    assert _build_resume_response_from_checkpoint(checkpoint_payload, []) is None


@dataclass
class _FakeTicketState:
    """Fake workflow ticket state for continuous runner tests."""

    po_questions: list[str]
    jira_issue_id: str | None = None
    jira_issue_url: str | None = None


@dataclass
class _FakeExecutionResult:
    """Fake orchestration execution result for continuous runner tests."""

    run_id: str
    route_name: str
    is_interrupted: bool
    ticket_state: _FakeTicketState
    checkpoint_id: str | None = None


class _FakeServiceNowApiClient:
    """Stub ServiceNow client that returns deterministic recent tickets."""

    def __init__(self, recent_ticket_payloads: list[dict]):
        self.recent_ticket_payloads = recent_ticket_payloads

    def fetch_recent_tickets(self, limit: int = 10, query: str = "active=true") -> list[dict]:
        del limit, query
        return self.recent_ticket_payloads


class _FakeServiceNowApiClientWithQueryCapture:
    """Stub ServiceNow client that records the requested query and limit."""

    def __init__(self):
        self.recorded_limit: int | None = None
        self.recorded_query: str | None = None

    def fetch_recent_tickets(self, limit: int = 10, query: str = "active=true") -> list[dict]:
        self.recorded_limit = limit
        self.recorded_query = query
        return []


class _FakeStateSnapshot:
    """Stub LangGraph state snapshot exposing the persisted values and suspension marker."""

    def __init__(self, values: dict):
        self.values = values

    @property
    def next(self) -> tuple:
        # A non-empty `next` means the thread is suspended (paused at a node).
        return ("hitl_pause_node",) if self.values else ()


class _FakeCompiledGraph:
    """Stub compiled graph that serves persisted thread state from the LangGraph checkpointer."""

    def __init__(self, persisted_states: dict[str, dict]):
        self._persisted_states = persisted_states

    async def aget_state(self, config: dict) -> _FakeStateSnapshot:
        run_id = config["configurable"]["thread_id"]
        payload = self._persisted_states.get(run_id)
        values = {"ticket_state": TicketState.model_validate(payload)} if payload else {}
        return _FakeStateSnapshot(values)


class _FakeWorkflowOrchestrator:
    """Stub orchestrator that supports run and optional resume behavior."""

    def __init__(self, persisted_states: dict[str, dict] | None = None):
        self.run_invocations: list[str] = []
        self.resume_invocations: list[str] = []
        # Restart-recovery reads suspended state from the LangGraph checkpointer via the graph.
        self.compiled_workflow_graph = _FakeCompiledGraph(persisted_states or {})

    async def run_workflow(self, ticket_identifier: str, intake_fetch_raw_data: bool = False):
        assert intake_fetch_raw_data is True
        self.run_invocations.append(ticket_identifier)
        if ticket_identifier == "INC-FAIL":
            raise RuntimeError("simulated failure")
        if ticket_identifier == "INC-002":
            return _FakeExecutionResult(
                run_id="run-interrupted",
                route_name="not_ready_path",
                is_interrupted=True,
                ticket_state=_FakeTicketState(po_questions=["What is the SLA?"]),
                checkpoint_id="checkpoint-interrupted",
            )
        return _FakeExecutionResult(
            run_id=f"run-{ticket_identifier}",
            route_name="ready_path",
            is_interrupted=False,
            ticket_state=_FakeTicketState(
                po_questions=[],
                jira_issue_id=f"SBRO-{ticket_identifier[-1]}",
                jira_issue_url=f"https://example.atlassian.net/browse/SBRO-{ticket_identifier[-1]}",
            ),
        )

    async def resume_workflow(self, run_id: str, product_owner_response_text: str):
        self.resume_invocations.append(run_id)
        assert "Questions addressed:" in product_owner_response_text
        return _FakeExecutionResult(
            run_id=run_id,
            route_name="ready_path",
            is_interrupted=False,
            ticket_state=_FakeTicketState(
                po_questions=[],
                jira_issue_id="SBRO-22",
                jira_issue_url="https://example.atlassian.net/browse/SBRO-22",
            ),
        )


class _FakeWorkflowOrchestratorWithSecondInterrupt(_FakeWorkflowOrchestrator):
    """Stub orchestrator that interrupts again after the first human resume."""

    async def resume_workflow(self, run_id: str, product_owner_response_text: str):
        self.resume_invocations.append(run_id)
        assert "Questions addressed:" in product_owner_response_text
        if len(self.resume_invocations) == 1:
            return _FakeExecutionResult(
                run_id=run_id,
                route_name="not_ready_path",
                is_interrupted=True,
                ticket_state=_FakeTicketState(po_questions=["Which regions are in scope?"]),
                checkpoint_id="checkpoint-follow-up",
            )
        return _FakeExecutionResult(
            run_id=run_id,
            route_name="ready_path",
            is_interrupted=False,
            ticket_state=_FakeTicketState(
                po_questions=[],
                jira_issue_id="SBRO-23",
                jira_issue_url="https://example.atlassian.net/browse/SBRO-23",
            ),
        )


@pytest.mark.asyncio
async def test_single_poll_iteration_processes_only_new_tickets():
    """GIVEN processed IDs WHEN polling THEN only unseen tickets are executed."""
    service_now_api_client = _FakeServiceNowApiClient(
        [
            {"number": "INC-001"},
            {"number": "INC-002"},
            {"number": "INC-001"},
        ]
    )
    orchestrator = _FakeWorkflowOrchestrator()
    processed_ticket_identifiers = {"INC-003"}

    iteration_outcomes = await run_single_poll_iteration(
        service_now_api_client=service_now_api_client,
        workflow_orchestrator=orchestrator,
        processed_ticket_identifiers=processed_ticket_identifiers,
        auto_resume_not_ready=True,
        max_auto_resume_attempts=3,
    )

    assert len(iteration_outcomes) == 2
    assert {outcome.ticket_identifier for outcome in iteration_outcomes} == {"INC-001", "INC-002"}
    assert processed_ticket_identifiers == {"INC-001", "INC-002", "INC-003"}
    assert orchestrator.resume_invocations == ["run-interrupted"]


@pytest.mark.asyncio
async def test_single_poll_iteration_uses_configured_query_filter_and_limit():
    """GIVEN poll query settings WHEN iteration runs THEN ServiceNow fetch uses the configured values."""
    service_now_api_client = _FakeServiceNowApiClientWithQueryCapture()
    orchestrator = _FakeWorkflowOrchestrator()
    processed_ticket_identifiers: set[str] = set()

    iteration_outcomes = await run_single_poll_iteration(
        service_now_api_client=service_now_api_client,
        workflow_orchestrator=orchestrator,
        processed_ticket_identifiers=processed_ticket_identifiers,
        auto_resume_not_ready=False,
        poll_ticket_limit=3,
        poll_query_filter="active=true^ORDERBYDESCsys_created_on",
    )

    assert iteration_outcomes == []
    assert service_now_api_client.recorded_limit == 3
    assert service_now_api_client.recorded_query == "active=true^ORDERBYDESCsys_created_on"


def test_parse_arguments_defaults_auto_resume_to_false(monkeypatch):
    """GIVEN no CLI flags WHEN parsing runner arguments THEN auto-resume stays disabled by default."""
    monkeypatch.setattr(sys, "argv", ["continuous_live_runner.py"])

    parsed_arguments = _parse_arguments()

    assert parsed_arguments.auto_resume_not_ready is False


@pytest.mark.asyncio
async def test_single_poll_iteration_leaves_ticket_pending_when_manual_review_has_no_checkpoint_directory():
    """GIVEN interrupted execution WHEN manual review has no shared checkpoint directory THEN the ticket stays pending."""
    service_now_api_client = _FakeServiceNowApiClient([{"number": "INC-002"}])
    orchestrator = _FakeWorkflowOrchestrator()
    processed_ticket_identifiers: set[str] = set()

    iteration_outcomes = await run_single_poll_iteration(
        service_now_api_client=service_now_api_client,
        workflow_orchestrator=orchestrator,
        processed_ticket_identifiers=processed_ticket_identifiers,
        auto_resume_not_ready=False,
    )

    assert iteration_outcomes == []
    assert orchestrator.resume_invocations == []
    assert processed_ticket_identifiers == set()


@pytest.mark.asyncio
async def test_single_poll_iteration_waits_for_human_resume_when_auto_resume_disabled(monkeypatch, tmp_path):
    """GIVEN interrupted execution WHEN a human approves the checkpoint THEN resume is called with human feedback."""
    service_now_api_client = _FakeServiceNowApiClient([{"number": "INC-002"}])
    orchestrator = _FakeWorkflowOrchestrator()
    processed_ticket_identifiers: set[str] = set()

    async def fake_wait_for_checkpoint_resolution(
        checkpoint_directory: str,
        checkpoint_id: str,
        wait_timeout_seconds: float = 300.0,
        poll_interval_seconds: float = 15.0,
        external_resolution_refresh=None,
    ):
        del checkpoint_directory, checkpoint_id, wait_timeout_seconds, poll_interval_seconds, external_resolution_refresh
        return {
            "approval_status": "approved",
            "approval_notes": "Acceptance criteria: keep the SLA under 5 minutes.",
        }

    monkeypatch.setattr(
        "continuous_live_runner.wait_for_checkpoint_resolution",
        fake_wait_for_checkpoint_resolution,
    )

    iteration_outcomes = await run_single_poll_iteration(
        service_now_api_client=service_now_api_client,
        workflow_orchestrator=orchestrator,
        processed_ticket_identifiers=processed_ticket_identifiers,
        auto_resume_not_ready=False,
        checkpoint_directory=str(tmp_path),
    )

    assert len(iteration_outcomes) == 1
    assert iteration_outcomes[0].route_name == "ready_path"
    assert orchestrator.resume_invocations == ["run-interrupted"]


@pytest.mark.asyncio
async def test_wait_for_checkpoint_resolution_uses_external_refresh_callback(tmp_path):
    """GIVEN a pending checkpoint WHEN Discord refresh writes a reply THEN the file resolves."""
    checkpoint_id = "checkpoint-123"
    checkpoint_directory = tmp_path
    checkpoint_file_path = checkpoint_directory / f"{checkpoint_id}.json"
    checkpoint_file_path.write_text(json.dumps({"approval_status": "pending"}), encoding="utf-8")
    refresh_invocations: list[tuple[str, str]] = []

    def refresh_checkpoint_resolution(refresh_checkpoint_directory: str, refresh_checkpoint_id: str) -> bool:
        refresh_invocations.append((refresh_checkpoint_directory, refresh_checkpoint_id))
        checkpoint_payload = json.loads(checkpoint_file_path.read_text(encoding="utf-8"))
        checkpoint_payload["approval_status"] = "approved"
        checkpoint_payload["approval_notes"] = "Acceptance criteria: keep the SLA under 5 minutes."
        checkpoint_file_path.write_text(json.dumps(checkpoint_payload), encoding="utf-8")
        return True

    resolved_checkpoint_payload = await wait_for_checkpoint_resolution(
        checkpoint_directory=str(checkpoint_directory),
        checkpoint_id=checkpoint_id,
        wait_timeout_seconds=0.0,
        poll_interval_seconds=0.01,
        external_resolution_refresh=refresh_checkpoint_resolution,
    )

    assert resolved_checkpoint_payload is not None
    assert resolved_checkpoint_payload["approval_status"] == "approved"
    assert "SLA under 5 minutes" in resolved_checkpoint_payload["approval_notes"]
    assert refresh_invocations == [(str(checkpoint_directory), checkpoint_id)]


@pytest.mark.asyncio
async def test_single_poll_iteration_resumes_persisted_interrupted_workflow_after_restart(monkeypatch, tmp_path):
    """GIVEN a persisted interrupted run WHEN the runner restarts THEN it resumes the same workflow."""
    service_now_api_client = _FakeServiceNowApiClient([])
    persisted_ticket_state = TicketState(
        ticket_id="INC-002",
        raw_title="Need a follow-up answer",
        raw_description="Please clarify the launch date.",
        po_questions=["What is the launch date?"],
        workflow_status=WorkflowStatus.WAITING_PO_INPUT,
        created_timestamp="2026-05-27T19:00:00Z",
        updated_timestamp="2026-05-27T19:00:00Z",
    )
    workflow_orchestrator = _FakeWorkflowOrchestrator(
        persisted_states={
            "run-interrupted": persisted_ticket_state.model_dump(mode="json"),
        }
    )
    processed_ticket_identifiers: set[str] = set()
    active_workflow_run_registry = SQLiteActiveWorkflowRunRegistry(str(tmp_path / "workflow_state.sqlite3"))
    active_workflow_run_registry.upsert_active_run(
        ticket_identifier="INC-002",
        run_id="run-interrupted",
        checkpoint_id="checkpoint-interrupted",
        route_name="not_ready_path",
    )

    async def fake_wait_for_checkpoint_resolution(
        checkpoint_directory: str,
        checkpoint_id: str,
        wait_timeout_seconds: float = 0.0,
        poll_interval_seconds: float = 15.0,
        external_resolution_refresh=None,
    ):
        del checkpoint_directory, checkpoint_id, wait_timeout_seconds, poll_interval_seconds, external_resolution_refresh
        return {
            "approval_status": "approved",
            "approval_notes": "Acceptance criteria: keep the SLA under 5 minutes.",
        }

    monkeypatch.setattr(
        "continuous_live_runner.wait_for_checkpoint_resolution",
        fake_wait_for_checkpoint_resolution,
    )

    iteration_outcomes = await run_single_poll_iteration(
        service_now_api_client=service_now_api_client,
        workflow_orchestrator=workflow_orchestrator,
        processed_ticket_identifiers=processed_ticket_identifiers,
        auto_resume_not_ready=False,
        active_workflow_run_registry=active_workflow_run_registry,
        checkpoint_directory=str(tmp_path),
    )

    assert len(iteration_outcomes) == 1
    assert iteration_outcomes[0].ticket_identifier == "INC-002"
    assert workflow_orchestrator.resume_invocations == ["run-interrupted"]
    assert active_workflow_run_registry.list_active_runs() == []


@pytest.mark.asyncio
async def test_single_poll_iteration_non_blocking_wait_continues_polling_new_tickets(monkeypatch, tmp_path):
    """GIVEN an unresolved active run WHEN wait-forever mode is enabled THEN polling still processes new tickets."""
    service_now_api_client = _FakeServiceNowApiClient([{"number": "INC-001"}])
    workflow_orchestrator = _FakeWorkflowOrchestrator(
        persisted_states={
            "run-interrupted": TicketState(
                ticket_id="INC-002",
                raw_title="Pending review",
                raw_description="Awaiting Product Owner response.",
                po_questions=["What is the launch date?"],
                workflow_status=WorkflowStatus.WAITING_PO_INPUT,
                created_timestamp="2026-05-27T19:00:00Z",
                updated_timestamp="2026-05-27T19:00:00Z",
            ).model_dump(mode="json"),
        }
    )
    processed_ticket_identifiers: set[str] = set()
    active_workflow_run_registry = SQLiteActiveWorkflowRunRegistry(str(tmp_path / "workflow_state.sqlite3"))
    active_workflow_run_registry.upsert_active_run(
        ticket_identifier="INC-002",
        run_id="run-interrupted",
        checkpoint_id="checkpoint-interrupted",
        route_name="not_ready_path",
    )

    async def fake_wait_for_checkpoint_resolution(
        checkpoint_directory: str,
        checkpoint_id: str,
        wait_timeout_seconds: float = 0.0,
        poll_interval_seconds: float = 15.0,
        external_resolution_refresh=None,
    ):
        del checkpoint_directory, checkpoint_id, wait_timeout_seconds, poll_interval_seconds, external_resolution_refresh
        return None

    monkeypatch.setattr(
        "continuous_live_runner.wait_for_checkpoint_resolution",
        fake_wait_for_checkpoint_resolution,
    )

    iteration_outcomes = await run_single_poll_iteration(
        service_now_api_client=service_now_api_client,
        workflow_orchestrator=workflow_orchestrator,
        processed_ticket_identifiers=processed_ticket_identifiers,
        auto_resume_not_ready=False,
        active_workflow_run_registry=active_workflow_run_registry,
        checkpoint_directory=str(tmp_path),
        human_decision_wait_seconds=0.0,
    )

    assert len(iteration_outcomes) == 1
    assert iteration_outcomes[0].ticket_identifier == "INC-001"
    assert active_workflow_run_registry.list_active_runs()[0].ticket_identifier == "INC-002"
    assert "INC-001" in processed_ticket_identifiers


@pytest.mark.asyncio
async def test_single_poll_iteration_skips_recent_ticket_that_already_has_active_run(monkeypatch, tmp_path):
    """GIVEN an unresolved active run WHEN polling returns the same ticket THEN runner does not re-run it."""
    service_now_api_client = _FakeServiceNowApiClient([{"number": "INC-002"}])
    workflow_orchestrator = _FakeWorkflowOrchestrator(
        persisted_states={
            "run-interrupted": TicketState(
                ticket_id="INC-002",
                raw_title="Pending review",
                raw_description="Awaiting Product Owner response.",
                po_questions=["What is the launch date?"],
                workflow_status=WorkflowStatus.WAITING_PO_INPUT,
                created_timestamp="2026-05-27T19:00:00Z",
                updated_timestamp="2026-05-27T19:00:00Z",
            ).model_dump(mode="json"),
        }
    )
    processed_ticket_identifiers: set[str] = set()
    active_workflow_run_registry = SQLiteActiveWorkflowRunRegistry(str(tmp_path / "workflow_state.sqlite3"))
    active_workflow_run_registry.upsert_active_run(
        ticket_identifier="INC-002",
        run_id="run-interrupted",
        checkpoint_id="checkpoint-interrupted",
        route_name="not_ready_path",
    )

    async def fake_wait_for_checkpoint_resolution(
        checkpoint_directory: str,
        checkpoint_id: str,
        wait_timeout_seconds: float = 0.0,
        poll_interval_seconds: float = 15.0,
        external_resolution_refresh=None,
    ):
        del checkpoint_directory, checkpoint_id, wait_timeout_seconds, poll_interval_seconds, external_resolution_refresh
        return None

    monkeypatch.setattr(
        "continuous_live_runner.wait_for_checkpoint_resolution",
        fake_wait_for_checkpoint_resolution,
    )

    iteration_outcomes = await run_single_poll_iteration(
        service_now_api_client=service_now_api_client,
        workflow_orchestrator=workflow_orchestrator,
        processed_ticket_identifiers=processed_ticket_identifiers,
        auto_resume_not_ready=False,
        active_workflow_run_registry=active_workflow_run_registry,
        checkpoint_directory=str(tmp_path),
        human_decision_wait_seconds=0.0,
    )

    assert iteration_outcomes == []
    assert workflow_orchestrator.run_invocations == []
    assert active_workflow_run_registry.list_active_runs()[0].ticket_identifier == "INC-002"


@pytest.mark.asyncio
async def test_single_poll_iteration_keeps_waiting_when_resume_interrupts_again(monkeypatch, tmp_path):
    """GIVEN a resumed workflow interrupts again WHEN human approval continues THEN the new checkpoint is also resolved."""
    service_now_api_client = _FakeServiceNowApiClient([{"number": "INC-002"}])
    workflow_orchestrator = _FakeWorkflowOrchestratorWithSecondInterrupt()
    processed_ticket_identifiers: set[str] = set()
    resolved_checkpoint_payloads = iter(
        [
            {
                "approval_status": "approved",
                "approval_notes": "Acceptance criteria: keep the SLA under 5 minutes.",
            },
            {
                "approval_status": "approved",
                "approval_notes": "Regions: North America only.",
            },
        ]
    )

    async def fake_wait_for_checkpoint_resolution(
        checkpoint_directory: str,
        checkpoint_id: str,
        wait_timeout_seconds: float = 300.0,
        poll_interval_seconds: float = 15.0,
        external_resolution_refresh=None,
    ):
        del checkpoint_directory, checkpoint_id, wait_timeout_seconds, poll_interval_seconds, external_resolution_refresh
        return next(resolved_checkpoint_payloads)

    monkeypatch.setattr(
        "continuous_live_runner.wait_for_checkpoint_resolution",
        fake_wait_for_checkpoint_resolution,
    )

    iteration_outcomes = await run_single_poll_iteration(
        service_now_api_client=service_now_api_client,
        workflow_orchestrator=workflow_orchestrator,
        processed_ticket_identifiers=processed_ticket_identifiers,
        auto_resume_not_ready=False,
        checkpoint_directory=str(tmp_path),
    )

    assert len(iteration_outcomes) == 1
    assert iteration_outcomes[0].route_name == "ready_path"
    assert iteration_outcomes[0].jira_issue_id == "SBRO-23"
    assert workflow_orchestrator.resume_invocations == ["run-interrupted", "run-interrupted"]
    assert processed_ticket_identifiers == {"INC-002"}


@pytest.mark.asyncio
async def test_single_poll_iteration_leaves_ticket_pending_when_follow_up_checkpoint_times_out(monkeypatch, tmp_path):
    """GIVEN a resumed workflow interrupts again WHEN no second approval arrives THEN the ticket stays eligible for a later retry."""
    service_now_api_client = _FakeServiceNowApiClient([{"number": "INC-002"}])
    workflow_orchestrator = _FakeWorkflowOrchestratorWithSecondInterrupt()
    processed_ticket_identifiers: set[str] = set()
    resolved_checkpoint_payloads = iter(
        [
            {
                "approval_status": "approved",
                "approval_notes": "Acceptance criteria: keep the SLA under 5 minutes.",
            },
            None,
        ]
    )

    async def fake_wait_for_checkpoint_resolution(
        checkpoint_directory: str,
        checkpoint_id: str,
        wait_timeout_seconds: float = 300.0,
        poll_interval_seconds: float = 15.0,
        external_resolution_refresh=None,
    ):
        del checkpoint_directory, checkpoint_id, wait_timeout_seconds, poll_interval_seconds, external_resolution_refresh
        return next(resolved_checkpoint_payloads)

    monkeypatch.setattr(
        "continuous_live_runner.wait_for_checkpoint_resolution",
        fake_wait_for_checkpoint_resolution,
    )

    iteration_outcomes = await run_single_poll_iteration(
        service_now_api_client=service_now_api_client,
        workflow_orchestrator=workflow_orchestrator,
        processed_ticket_identifiers=processed_ticket_identifiers,
        auto_resume_not_ready=False,
        checkpoint_directory=str(tmp_path),
        human_decision_wait_seconds=300.0,
        is_auto_reject_enabled=False,
    )

    assert iteration_outcomes == []
    assert workflow_orchestrator.resume_invocations == ["run-interrupted"]
    assert processed_ticket_identifiers == set()


@pytest.mark.asyncio
async def test_single_poll_iteration_auto_rejects_when_follow_up_checkpoint_times_out(monkeypatch, tmp_path):
    """GIVEN follow-up timeout with auto-reject enabled WHEN no decision arrives THEN ticket is marked completed."""
    service_now_api_client = _FakeServiceNowApiClient([{"number": "INC-002"}])
    workflow_orchestrator = _FakeWorkflowOrchestratorWithSecondInterrupt()
    processed_ticket_identifiers: set[str] = set()
    resolved_checkpoint_payloads = iter(
        [
            {
                "approval_status": "approved",
                "approval_notes": "Acceptance criteria: keep the SLA under 5 minutes.",
            },
            None,
        ]
    )

    async def fake_wait_for_checkpoint_resolution(
        checkpoint_directory: str,
        checkpoint_id: str,
        wait_timeout_seconds: float = 300.0,
        poll_interval_seconds: float = 15.0,
        external_resolution_refresh=None,
    ):
        del checkpoint_directory, checkpoint_id, wait_timeout_seconds, poll_interval_seconds, external_resolution_refresh
        return next(resolved_checkpoint_payloads)

    monkeypatch.setattr(
        "continuous_live_runner.wait_for_checkpoint_resolution",
        fake_wait_for_checkpoint_resolution,
    )

    iteration_outcomes = await run_single_poll_iteration(
        service_now_api_client=service_now_api_client,
        workflow_orchestrator=workflow_orchestrator,
        processed_ticket_identifiers=processed_ticket_identifiers,
        auto_resume_not_ready=False,
        checkpoint_directory=str(tmp_path),
        human_decision_wait_seconds=300.0,
        is_auto_reject_enabled=True,
    )

    assert len(iteration_outcomes) == 1
    assert iteration_outcomes[0].ticket_identifier == "INC-002"
    assert workflow_orchestrator.resume_invocations == ["run-interrupted"]
    assert processed_ticket_identifiers == {"INC-002"}


@pytest.mark.asyncio
async def test_single_poll_iteration_does_not_mark_failed_ticket_as_processed():
    """GIVEN workflow failure WHEN polling THEN ticket is not marked as processed."""
    service_now_api_client = _FakeServiceNowApiClient([{"number": "INC-FAIL"}])
    orchestrator = _FakeWorkflowOrchestrator()
    processed_ticket_identifiers: set[str] = set()

    iteration_outcomes = await run_single_poll_iteration(
        service_now_api_client=service_now_api_client,
        workflow_orchestrator=orchestrator,
        processed_ticket_identifiers=processed_ticket_identifiers,
        auto_resume_not_ready=True,
    )

    assert iteration_outcomes == []
    assert processed_ticket_identifiers == set()


@pytest.mark.asyncio
async def test_single_poll_iteration_skips_ticket_already_persisted_in_registry(tmp_path):
    """GIVEN a restart-safe processed ticket registry WHEN polling repeats a ticket THEN the runner skips duplicate work."""
    service_now_api_client = _FakeServiceNowApiClient([{"number": "INC-001"}])
    orchestrator = _FakeWorkflowOrchestrator()
    processed_ticket_identifiers: set[str] = set()
    processed_ticket_registry = SQLiteProcessedTicketRegistry(str(tmp_path / "workflow_state.sqlite3"))
    processed_ticket_registry.mark_ticket_processed("INC-001", "ready_path", "SBRO-1")

    iteration_outcomes = await run_single_poll_iteration(
        service_now_api_client=service_now_api_client,
        workflow_orchestrator=orchestrator,
        processed_ticket_identifiers=processed_ticket_identifiers,
        auto_resume_not_ready=True,
        processed_ticket_registry=processed_ticket_registry,
    )

    assert iteration_outcomes == []
    assert orchestrator.run_invocations == []
    assert processed_ticket_identifiers == {"INC-001"}


@pytest.mark.asyncio
async def test_run_continuous_live_runner_retries_after_poll_failure(monkeypatch, tmp_path, capsys):
    """GIVEN a transient poll failure WHEN the runner loop continues THEN the next iteration still executes."""
    iteration_call_count = 0

    def fake_ensure_live_integration_environment():
        return {
            "can_use_live_integrations": True,
            "missing_required_runtime_items": [],
        }

    class _FakeLiveServiceNowClient:
        """Placeholder live client so the runner can be constructed in isolation."""

    class _FakeLiveWorkflowOrchestrator:
        """Placeholder orchestrator so the runner can be constructed in isolation."""

        def __init__(self, *args, **kwargs):
            del args, kwargs

    async def fake_run_single_poll_iteration(**kwargs):
        nonlocal iteration_call_count
        del kwargs
        iteration_call_count += 1
        if iteration_call_count == 1:
            raise RuntimeError("temporary ServiceNow outage")
        if iteration_call_count == 2:
            raise KeyboardInterrupt()
        raise AssertionError("Runner should stop after the second iteration.")

    async def fake_sleep(seconds: float):
        del seconds
        return None

    monkeypatch.setattr(
        "continuous_live_runner.ensure_live_integration_environment",
        fake_ensure_live_integration_environment,
    )
    monkeypatch.setattr("continuous_live_runner._create_live_service", lambda *args, **kwargs: object())
    monkeypatch.setattr("continuous_live_runner.create_service_now_record_client", lambda: _FakeLiveServiceNowClient())
    monkeypatch.setattr("continuous_live_runner.ServiceNowOutboundIntegration", lambda: object())
    monkeypatch.setattr("continuous_live_runner.SQLiteProcessedTicketRegistry", lambda database_path: object())
    monkeypatch.setattr("continuous_live_runner.LangGraphWorkflowOrchestrator", _FakeLiveWorkflowOrchestrator)
    monkeypatch.setattr("continuous_live_runner.run_single_poll_iteration", fake_run_single_poll_iteration)
    monkeypatch.setattr("continuous_live_runner.asyncio.sleep", fake_sleep)

    await run_continuous_live_runner(
        poll_interval_seconds=1.0,
        auto_resume_not_ready=False,
        checkpoint_directory=str(tmp_path),
    )

    captured_output = capsys.readouterr().out
    assert iteration_call_count == 2
    assert "temporary ServiceNow outage" in captured_output
    assert "Continuous live runner stopped gracefully." in captured_output


@pytest.mark.asyncio
async def test_run_continuous_live_runner_surfaces_mcp_block_reason(monkeypatch, tmp_path):
    """GIVEN MCP mode is selected without MCP tools WHEN runner starts THEN a capability error is raised."""

    def fake_ensure_live_integration_environment():
        return {
            "can_use_live_integrations": False,
            "missing_required_runtime_items": [],
            "mcp_mode_warning": (
                "MCP mode is selected, but the repo-owned Jira and ServiceNow MCP runtime files are not available."
            ),
        }

    monkeypatch.setattr(
        "continuous_live_runner.ensure_live_integration_environment",
        fake_ensure_live_integration_environment,
    )

    with pytest.raises(ValueError, match="MCP mode is selected"):
        await run_continuous_live_runner(
            poll_interval_seconds=1.0,
            auto_resume_not_ready=False,
            checkpoint_directory=str(tmp_path),
        )


@pytest.mark.asyncio
async def test_run_continuous_live_runner_loads_store_before_live_env_check(monkeypatch, tmp_path):
    """GIVEN live env vars are set by store loader WHEN runner starts THEN readiness check sees hydrated values."""
    for environment_name in (
        "JIRA_BASE_URL",
        "JIRA_USERNAME",
        "JIRA_API_TOKEN",
        "SERVICE_NOW_INSTANCE_URL",
        "SERVICE_NOW_USERNAME",
        "SERVICE_NOW_PASSWORD",
        "JIRA_PROJECT_KEY",
    ):
        monkeypatch.delenv(environment_name, raising=False)

    def fake_load_runner_config_from_store():
        os.environ["JIRA_BASE_URL"] = "https://example.atlassian.net"
        os.environ["JIRA_USERNAME"] = "jira-admin"
        os.environ["JIRA_API_TOKEN"] = "jira-token"
        os.environ["SERVICE_NOW_INSTANCE_URL"] = "https://example.service-now.com"
        os.environ["SERVICE_NOW_USERNAME"] = "snow-admin"
        os.environ["SERVICE_NOW_PASSWORD"] = "snow-password"
        os.environ["JIRA_PROJECT_KEY"] = "SBRO"
        return (15.0, 0.0, 0, True, "anthropic", "ANTHROPIC_API_KEY")

    def fake_ensure_live_integration_environment():
        assert os.getenv("JIRA_BASE_URL") == "https://example.atlassian.net"
        assert os.getenv("SERVICE_NOW_INSTANCE_URL") == "https://example.service-now.com"
        return {
            "can_use_live_integrations": True,
            "missing_required_runtime_items": [],
        }

    class _FakeLiveServiceNowClient:
        """Placeholder live client so the runner can be constructed in isolation."""

    class _FakeLiveWorkflowOrchestrator:
        """Placeholder orchestrator so the runner can be constructed in isolation."""

        def __init__(self, *args, **kwargs):
            del args, kwargs

    async def fake_run_single_poll_iteration(**kwargs):
        del kwargs
        raise KeyboardInterrupt()

    async def fake_sleep(seconds: float):
        del seconds
        return None

    monkeypatch.setattr("continuous_live_runner._load_runner_config_from_store", fake_load_runner_config_from_store)
    monkeypatch.setattr(
        "continuous_live_runner.ensure_live_integration_environment",
        fake_ensure_live_integration_environment,
    )
    monkeypatch.setattr("continuous_live_runner._create_live_service", lambda *args, **kwargs: object())
    monkeypatch.setattr("continuous_live_runner.create_service_now_record_client", lambda: _FakeLiveServiceNowClient())
    monkeypatch.setattr("continuous_live_runner.ServiceNowOutboundIntegration", lambda: object())
    monkeypatch.setattr("continuous_live_runner.SQLiteProcessedTicketRegistry", lambda database_path: object())
    monkeypatch.setattr("continuous_live_runner.LangGraphWorkflowOrchestrator", _FakeLiveWorkflowOrchestrator)
    monkeypatch.setattr("continuous_live_runner.run_single_poll_iteration", fake_run_single_poll_iteration)
    monkeypatch.setattr("continuous_live_runner.asyncio.sleep", fake_sleep)

    await run_continuous_live_runner(
        poll_interval_seconds=1.0,
        auto_resume_not_ready=False,
        checkpoint_directory=str(tmp_path),
    )


def test_apply_runtime_ai_environment_settings_sets_selected_provider(monkeypatch):
    """GIVEN runtime config provider selection WHEN applied THEN only selected provider key remains active."""
    monkeypatch.setenv("OPENAI_API_KEY", "openai-live-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "anthropic-old-key")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-old-key")
    config = AdminConsoleConfig(
        config_id="test-config",
        config_name="Test Config",
        runtime=RuntimeExperienceConfig(
            ai_runtime=AIRuntimeConfig(
                ai_provider="openai",
                model_name="gpt-4.1",
                credential_reference="FORGE_VAULT:OPENAI_API_KEY",
            ),
            conversation_policy=ConversationPolicyConfig(),
        )
    )

    selected_provider, credential_reference = _apply_runtime_ai_environment_settings(config)

    assert selected_provider == "openai"
    assert credential_reference == "OPENAI_API_KEY"
    assert os.getenv("MODEL_NAME") == "gpt-4.1"
    assert os.getenv("OPENAI_API_KEY") == "openai-live-key"
    assert os.getenv("ANTHROPIC_API_KEY") is None
    assert os.getenv("GEMINI_API_KEY") is None


def test_apply_runtime_live_integration_environment_settings_sets_missing_env_from_store(monkeypatch):
    """GIVEN missing live integration env vars WHEN store config exists THEN env vars are hydrated from config."""
    hydrated_environment_names = (
        "JIRA_BASE_URL",
        "JIRA_USERNAME",
        "JIRA_API_TOKEN",
        "JIRA_PROJECT_KEY",
        "SERVICE_NOW_INSTANCE_URL",
        "SERVICE_NOW_USERNAME",
        "SERVICE_NOW_PASSWORD",
        "SNOW_DEV_ADMIN_URL",
        "SNOW_DEV_ADMIN_USERNAME",
        "SNOW_DEV_ADMIN_PASSWORD",
    )
    for environment_name in hydrated_environment_names:
        monkeypatch.delenv(environment_name, raising=False)

    active_config = AdminConsoleConfig(
        config_id="live-config",
        config_name="Live Config",
        jira=JiraConnectionConfig(
            base_url="https://example.atlassian.net",
            username="jira-admin",
            api_token="jira-token",
            project_key="SBRO",
        ),
        servicenow=ServiceNowConnectionConfig(
            instance_url="https://example.service-now.com",
            username="snow-admin",
            password="snow-password",
        ),
    )

    try:
        update_summary = _apply_runtime_live_integration_environment_settings(active_config)

        assert update_summary["was_jira_base_url_set_from_store"] is True
        assert update_summary["was_service_now_url_set_from_store"] is True
        assert os.getenv("JIRA_BASE_URL") == "https://example.atlassian.net"
        assert os.getenv("JIRA_USERNAME") == "jira-admin"
        assert os.getenv("JIRA_API_TOKEN") == "jira-token"
        assert os.getenv("JIRA_PROJECT_KEY") == "SBRO"
        assert os.getenv("SERVICE_NOW_INSTANCE_URL") == "https://example.service-now.com"
        assert os.getenv("SERVICE_NOW_USERNAME") == "snow-admin"
        assert os.getenv("SERVICE_NOW_PASSWORD") == "snow-password"
        assert os.getenv("SNOW_DEV_ADMIN_URL") == "https://example.service-now.com"
        assert os.getenv("SNOW_DEV_ADMIN_USERNAME") == "snow-admin"
        assert os.getenv("SNOW_DEV_ADMIN_PASSWORD") == "snow-password"
    finally:
        # The function under test writes directly to os.environ (not via monkeypatch),
        # so monkeypatch cannot auto-restore the newly-added keys. Explicitly unset them
        # to avoid polluting later tests (e.g. runtime_env_bootstrap relies on a clean env).
        for environment_name in hydrated_environment_names:
            os.environ.pop(environment_name, None)


def test_apply_runtime_live_integration_overrides_stale_project_key_with_store_value(monkeypatch):
    """GIVEN a stale JIRA_PROJECT_KEY env value WHEN store config has a different project key THEN the
    admin-console project key wins, so a leftover team.env default cannot misroute issue creation."""
    monkeypatch.setenv("JIRA_PROJECT_KEY", "SDLC")  # stale value, e.g. propagated from team.env
    # Pre-set the other Jira env vars so only the project-key precedence is under test.
    monkeypatch.setenv("JIRA_BASE_URL", "https://preset.atlassian.net")
    monkeypatch.setenv("JIRA_USERNAME", "preset-user")
    monkeypatch.setenv("JIRA_API_TOKEN", "preset-token")

    active_config = AdminConsoleConfig(
        config_id="live-config",
        config_name="Live Config",
        jira=JiraConnectionConfig(
            base_url="https://example.atlassian.net",
            username="jira-admin",
            api_token="jira-token",
            project_key="SBRO",
        ),
    )

    try:
        update_summary = _apply_runtime_live_integration_environment_settings(active_config)
        # The configured project key overrides the stale env value (admin console is authoritative).
        assert os.getenv("JIRA_PROJECT_KEY") == "SBRO"
        assert update_summary["was_jira_project_key_set_from_store"] is True
        # Base URL / credentials are deployment secrets — only filled when missing, so the preset wins.
        assert os.getenv("JIRA_BASE_URL") == "https://preset.atlassian.net"
        assert update_summary["was_jira_base_url_set_from_store"] is False
    finally:
        os.environ.pop("JIRA_PROJECT_KEY", None)


def test_build_hitl_notification_adapter_uses_full_config_channels(monkeypatch):
    """GIVEN full config has enabled stop-notify channel WHEN building adapter THEN full-config channels are used."""
    configured_channels = [
        NotificationChannelConfig(
            channel_name="discord-main",
            platform="discord",
            webhook_url="https://discord.test/webhook",
            is_enabled=True,
            notify_on_stop=True,
        )
    ]
    active_config = AdminConsoleConfig(
        config_id="cfg-live",
        config_name="Live Config",
        notification_channels=configured_channels,
    )

    class _FakeStore:
        def get_active_config(self):
            return active_config

        def list_notification_routes(self):
            return []

    notifier_calls: list[tuple[str, str]] = []

    def fake_create_notifier(platform: str, webhook_url: str):
        notifier_calls.append((platform, webhook_url))
        return object()

    monkeypatch.setattr("continuous_live_runner.AdminConsoleStore", lambda: _FakeStore())
    monkeypatch.setattr("continuous_live_runner.NotifierFactory.create_notifier", fake_create_notifier)

    adapter = _build_hitl_notification_adapter("unused")

    assert isinstance(adapter, MultiChannelNotifier)
    assert notifier_calls == [("discord", "https://discord.test/webhook")]


def test_build_hitl_notification_adapter_falls_back_to_console_when_no_channels(monkeypatch):
    """GIVEN no configured channels WHEN building adapter THEN console fallback is used."""

    class _FakeStore:
        def get_active_config(self):
            return AdminConsoleConfig(
                config_id="cfg-empty",
                config_name="Empty Config",
                notification_channels=[],
            )

        def list_notification_routes(self):
            return []

    monkeypatch.setattr("continuous_live_runner.AdminConsoleStore", lambda: _FakeStore())
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)

    adapter = _build_hitl_notification_adapter("unused")

    assert isinstance(adapter, ConsoleNotifier)


def test_build_hitl_notification_adapter_uses_discord_webhook_env_when_no_channels(monkeypatch):
    """GIVEN no stored channels but DISCORD_WEBHOOK_URL set WHEN building the adapter THEN it
    posts to that Discord webhook (cold-start fallback for the ephemeral-DB deployment)."""
    from admin_console_notifications import DiscordWebhookNotifier

    class _FakeStore:
        def get_active_config(self):
            return AdminConsoleConfig(
                config_id="cfg-empty",
                config_name="Empty Config",
                notification_channels=[],
            )

        def list_notification_routes(self):
            return []

    monkeypatch.setattr("continuous_live_runner.AdminConsoleStore", lambda: _FakeStore())
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.com/api/webhooks/123/abc")

    adapter = _build_hitl_notification_adapter("unused")

    assert isinstance(adapter, DiscordWebhookNotifier)
    assert adapter.webhook_url == "https://discord.com/api/webhooks/123/abc"


def test_apply_runtime_ai_settings_applies_integration_mode_from_store(monkeypatch):
    """The console's ai_runtime.integration_mode is applied to the environment so adapter selection
    follows the UI, overriding a stale container INTEGRATION_MODE (e.g. a team.env left on 'mcp')."""
    import continuous_live_runner as runner
    from types import SimpleNamespace

    monkeypatch.setenv("INTEGRATION_MODE", "mcp")  # stale container value
    config = SimpleNamespace(
        runtime=SimpleNamespace(
            ai_runtime=SimpleNamespace(
                integration_mode="rest",
                ai_provider="anthropic",
                model_name="claude-sonnet-4-6",
                credential_reference="",
            )
        )
    )

    runner._apply_runtime_ai_environment_settings(config)

    assert os.environ["INTEGRATION_MODE"] == "rest"


def test_refresh_rebuilds_validator_and_gap_only_when_ai_config_changes(monkeypatch):
    """GIVEN the runner re-reads AI config each cycle WHEN the configured model/key changes
    THEN BOTH the validator and the gap agent are rebuilt (so a user-entered key takes effect for
    context-relevant DoR questions too), and neither is rebuilt when the config is unchanged."""
    import continuous_live_runner as runner

    class _FakeOrchestrator:
        validator_service = "original-validator"
        gap_service = "original-gap"

    orchestrator = _FakeOrchestrator()

    # The helper re-reads the store then applies env; stub both so we control the resulting env.
    monkeypatch.setattr(
        "continuous_live_runner.AdminConsoleStore",
        lambda *args, **kwargs: type("_S", (), {"get_active_config": lambda self: None})(),
    )

    applied_config = {"model": "", "key": ""}

    def fake_apply(active_config):
        os.environ["MODEL_NAME"] = applied_config["model"]
        if applied_config["key"]:
            os.environ["ANTHROPIC_API_KEY"] = applied_config["key"]
        else:
            os.environ.pop("ANTHROPIC_API_KEY", None)
        return ("anthropic", None)

    monkeypatch.setattr("continuous_live_runner._apply_runtime_ai_environment_settings", fake_apply)

    builds: list = []

    def fake_build_service(agent_type, service_name, **kwargs):
        builds.append(agent_type)
        return f"{service_name}#{len(builds)}"

    monkeypatch.setattr("continuous_live_runner._create_live_service", fake_build_service)

    # First call (no key configured) establishes the signature and rebuilds BOTH services once.
    first_signature = runner._refresh_runtime_ai_configuration(orchestrator, None)
    assert len(builds) == 2
    assert builds == [runner.AgentType.VALIDATOR, runner.AgentType.GAP]
    assert orchestrator.validator_service == "Validator Agent#1"
    assert orchestrator.gap_service == "Gap Agent#2"

    # Unchanged config -> no rebuild of either service.
    second_signature = runner._refresh_runtime_ai_configuration(orchestrator, first_signature)
    assert len(builds) == 2
    assert second_signature == first_signature

    # User enters a key -> signature changes -> both rebuilt so the key takes effect for the gap
    # agent (the cause of the canned DoR questions) as well as the validator.
    applied_config["model"] = "claude-haiku-4-5-20251001"
    applied_config["key"] = "sk-ant-secret-value"
    third_signature = runner._refresh_runtime_ai_configuration(orchestrator, second_signature)
    assert len(builds) == 4
    assert third_signature != second_signature
    assert orchestrator.validator_service == "Validator Agent#3"
    assert orchestrator.gap_service == "Gap Agent#4"


def test_refresh_updates_reply_bridge_llm_client_on_config_change(monkeypatch):
    """GIVEN reply bridges passed to the refresh WHEN the AI config gains a key THEN each bridge's
    llm_text_client is updated to the live client (so a human reply can be classified), and when no
    key is configured the bridge client is cleared to None (deterministic, no LLM call)."""
    import continuous_live_runner as runner

    class _FakeOrchestrator:
        validator_service = "v"
        gap_service = "g"

    class _FakeBridge:
        def __init__(self):
            self.llm_text_client = "stale-startup-client"

    orchestrator = _FakeOrchestrator()
    bridge_a, bridge_b = _FakeBridge(), _FakeBridge()

    monkeypatch.setattr(
        "continuous_live_runner.AdminConsoleStore",
        lambda *args, **kwargs: type("_S", (), {"get_active_config": lambda self: None})(),
    )

    applied = {"model": "claude-sonnet-4-6", "key": "sk-ant-live"}

    def fake_apply(active_config):
        os.environ["MODEL_NAME"] = applied["model"]
        if applied["key"]:
            os.environ["ANTHROPIC_API_KEY"] = applied["key"]
        else:
            os.environ.pop("ANTHROPIC_API_KEY", None)
        return ("anthropic", None)

    monkeypatch.setattr("continuous_live_runner._apply_runtime_ai_environment_settings", fake_apply)
    monkeypatch.setattr("continuous_live_runner._create_live_service", lambda *a, **k: object())
    monkeypatch.setattr(
        "continuous_live_runner.build_text_llm_client_from_environment",
        lambda *a, **k: "live-llm-client",
    )

    # Key present -> bridges get the live client.
    sig = runner._refresh_runtime_ai_configuration(
        orchestrator, None, reply_bridges=[bridge_a, None, bridge_b]
    )
    assert bridge_a.llm_text_client == "live-llm-client"
    assert bridge_b.llm_text_client == "live-llm-client"

    # Key removed -> signature changes -> bridges cleared to None (no LLM => deterministic).
    applied["key"] = ""
    runner._refresh_runtime_ai_configuration(orchestrator, sig, reply_bridges=[bridge_a, bridge_b])
    assert bridge_a.llm_text_client is None
    assert bridge_b.llm_text_client is None


def test_external_dev_mode_flag(monkeypatch):
    """EXTERNAL_DEV_MODE gates the intake→build handoff: when on, the pipeline stops at Ready-for-Dev
    (the real developer builds it); when off/absent, the legacy internal build runs."""
    import continuous_live_runner as runner

    monkeypatch.delenv("EXTERNAL_DEV_MODE", raising=False)
    assert runner._is_external_dev_mode() is False
    for truthy in ("true", "1", "yes", "TRUE"):
        monkeypatch.setenv("EXTERNAL_DEV_MODE", truthy)
        assert runner._is_external_dev_mode() is True
    monkeypatch.setenv("EXTERNAL_DEV_MODE", "false")
    assert runner._is_external_dev_mode() is False
