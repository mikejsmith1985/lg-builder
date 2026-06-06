"""
TDD RED phase tests for Phase 2 of issue #28 — Build & Production Agent Services.

This file covers BuildAssignmentAgentService, AIPlanningAgentService,
ProductionVerifyAgentService, and MonitoringScanAgentService — none of which
exist yet in build_agent_services.py. Every test in this file is expected to
FAIL with an ImportError until the implementation module is created.

Async pattern: @pytest.mark.asyncio applied at the class level (STRICT mode),
matching the convention used in test_agent_service.py.
"""

import os
from unittest.mock import MagicMock

import pytest

from agent_service import AgentServiceConfig, AgentType
from build_agent_services import (
    AIPlanningAgentService,
    BuildAssignmentAgentService,
    MonitoringScanAgentService,
    ProductionVerifyAgentService,
)
from schemas import ImplementationPlan


# ── Shared fixture ────────────────────────────────────────────────────────────


@pytest.fixture()
def base_build_config() -> AgentServiceConfig:
    """Return a minimal AgentServiceConfig suitable for build-phase agent tests."""
    return AgentServiceConfig(
        service_name="Build Agent",
        agent_type=AgentType.BUILD_ASSIGNMENT,
        version="1.0.0",
        environment="development",
    )


@pytest.fixture()
def base_planning_config() -> AgentServiceConfig:
    """Return a minimal AgentServiceConfig for AI planning agent tests."""
    return AgentServiceConfig(
        service_name="AI Planning Agent",
        agent_type=AgentType.AI_PLANNING,
        version="1.0.0",
        environment="development",
    )


@pytest.fixture()
def base_verify_config() -> AgentServiceConfig:
    """Return a minimal AgentServiceConfig for production verify agent tests."""
    return AgentServiceConfig(
        service_name="Production Verify Agent",
        agent_type=AgentType.PRODUCTION_VERIFY,
        version="1.0.0",
        environment="development",
    )


@pytest.fixture()
def base_monitoring_config() -> AgentServiceConfig:
    """Return a minimal AgentServiceConfig for monitoring scan agent tests."""
    return AgentServiceConfig(
        service_name="Monitoring Scan Agent",
        agent_type=AgentType.MONITORING_SCAN,
        version="1.0.0",
        environment="development",
    )


# ── BuildAssignmentAgentService ────────────────────────────────────────────────


@pytest.mark.asyncio
class TestBuildAssignmentAgentService:
    """Tests for BuildAssignmentAgentService — developer assignment logic."""

    async def test_build_assignment_fixed_mode(self, base_build_config):
        """
        GIVEN assignment_mode='fixed' with a default_developer
        WHEN process_request is called
        THEN the ticket is assigned to the configured developer unchanged.
        """
        from admin_console_models import BuildWorkflowConfig

        fixed_config = BuildWorkflowConfig(
            assignment_mode="fixed",
            default_developer="alice@example.com",
        )
        service = BuildAssignmentAgentService(base_build_config, build_workflow_config=fixed_config)

        request_data = {
            "jira_issue_id": "PROJ-1",
            "jira_issue_url": None,
        }
        result = await service.process_request(request_data)

        assert result["success"] is True
        assert result["assigned_developer"] == "alice@example.com"
        # Mode is surfaced so callers can log/audit how assignment was determined.
        assert result["assignment_mode"] == "fixed"

    async def test_build_assignment_round_robin_cycles_through_roster(self, base_build_config):
        """
        GIVEN assignment_mode='round_robin' with two developers in the roster
        WHEN process_request is called twice on the SAME service instance
        THEN the first call assigns alice and the second call assigns bob
        (confirming the round-robin pointer advances between calls).
        """
        from admin_console_models import BuildWorkflowConfig

        round_robin_config = BuildWorkflowConfig(
            assignment_mode="round_robin",
            developer_roster=("alice@example.com", "bob@example.com"),
        )
        service = BuildAssignmentAgentService(base_build_config, build_workflow_config=round_robin_config)

        first_request = {"jira_issue_id": "PROJ-1", "jira_issue_url": None}
        second_request = {"jira_issue_id": "PROJ-2", "jira_issue_url": None}

        first_result = await service.process_request(first_request)
        second_result = await service.process_request(second_request)

        assert first_result["success"] is True
        assert second_result["success"] is True
        assert first_result["assigned_developer"] == "alice@example.com"
        assert second_result["assigned_developer"] == "bob@example.com"

    async def test_build_assignment_manual_mode_returns_empty_developer(self, base_build_config):
        """
        GIVEN assignment_mode='manual'
        WHEN process_request is called
        THEN the service returns success with an empty assigned_developer
        so a human operator can fill it in via the admin console.
        """
        from admin_console_models import BuildWorkflowConfig

        manual_config = BuildWorkflowConfig(assignment_mode="manual")
        service = BuildAssignmentAgentService(base_build_config, build_workflow_config=manual_config)

        request_data = {"jira_issue_id": "PROJ-3", "jira_issue_url": None}
        result = await service.process_request(request_data)

        assert result["success"] is True
        # Empty string signals "unassigned" to the caller without causing a crash.
        assert result["assigned_developer"] == ""
        assert result["assignment_mode"] == "manual"

    async def test_build_assignment_empty_roster_falls_back_gracefully(self, base_build_config):
        """
        GIVEN assignment_mode='round_robin' with an empty developer_roster
        WHEN process_request is called
        THEN the service returns success with an empty assigned_developer
        (no IndexError or crash — the caller decides how to handle unassigned work).
        """
        from admin_console_models import BuildWorkflowConfig

        empty_roster_config = BuildWorkflowConfig(
            assignment_mode="round_robin",
            developer_roster=(),
        )
        service = BuildAssignmentAgentService(base_build_config, build_workflow_config=empty_roster_config)

        request_data = {"jira_issue_id": "PROJ-4", "jira_issue_url": None}
        result = await service.process_request(request_data)

        assert result["success"] is True
        # Empty string is the safe sentinel — no exception should propagate.
        assert result["assigned_developer"] == ""


    async def test_build_assignment_jql_mode_uses_adapter_roster(self, base_build_config):
        """
        GIVEN assignment_mode='jql' and a jira_adapter whose search_assignees returns
        ['alice@example.com', 'bob@example.com']
        WHEN process_request is called twice
        THEN the service round-robins through the JQL-derived roster and returns each
        developer in turn, proving the dynamic roster drives assignment.
        """
        from unittest.mock import MagicMock
        from admin_console_models import BuildWorkflowConfig

        jql_config = BuildWorkflowConfig(
            assignment_mode="jql",
            jql_roster_query="project = PROJ AND sprint in openSprints() AND assignee is not EMPTY",
            jql_roster_cache_minutes=30,
        )
        mock_adapter = MagicMock()
        mock_adapter.search_assignees = MagicMock(
            return_value=["alice@example.com", "bob@example.com"]
        )

        service = BuildAssignmentAgentService(
            base_build_config,
            build_workflow_config=jql_config,
            jira_adapter=mock_adapter,
        )

        first_result = await service.process_request({"jira_issue_id": "PROJ-10"})
        second_result = await service.process_request({"jira_issue_id": "PROJ-11"})

        assert first_result["success"] is True
        assert first_result["assigned_developer"] == "alice@example.com", (
            f"Expected first assignment 'alice@example.com' but got {first_result['assigned_developer']!r}"
        )
        assert second_result["assigned_developer"] == "bob@example.com", (
            f"Expected second assignment 'bob@example.com' but got {second_result['assigned_developer']!r}"
        )
        assert first_result["assignment_mode"] == "jql"

    async def test_build_assignment_jql_mode_caches_roster_within_ttl(self, base_build_config):
        """
        GIVEN assignment_mode='jql' with a mock adapter
        WHEN process_request is called multiple times within the cache TTL
        THEN search_assignees is called only ONCE (the roster is cached, not re-fetched
        on every assignment).
        """
        from unittest.mock import MagicMock
        from admin_console_models import BuildWorkflowConfig

        jql_config = BuildWorkflowConfig(
            assignment_mode="jql",
            jql_roster_query="project = PROJ AND sprint in openSprints()",
            jql_roster_cache_minutes=30,
        )
        mock_adapter = MagicMock()
        mock_adapter.search_assignees = MagicMock(return_value=["carol@example.com"])

        service = BuildAssignmentAgentService(
            base_build_config,
            build_workflow_config=jql_config,
            jira_adapter=mock_adapter,
        )

        for i in range(5):
            await service.process_request({"jira_issue_id": f"PROJ-{i}"})

        actual_call_count = mock_adapter.search_assignees.call_count
        assert actual_call_count == 1, (
            f"Expected search_assignees called once (cache hit) but was called {actual_call_count} times"
        )

    async def test_build_assignment_jql_mode_falls_back_on_jira_error(self, base_build_config):
        """
        GIVEN assignment_mode='jql' and a jira_adapter that raises on search_assignees
        WHEN process_request is called
        THEN the service returns success with an empty assigned_developer (no crash),
        using the empty fallback roster rather than propagating the Jira error.
        """
        from unittest.mock import MagicMock
        from admin_console_models import BuildWorkflowConfig

        jql_config = BuildWorkflowConfig(
            assignment_mode="jql",
            jql_roster_query="project = PROJ AND sprint in openSprints()",
        )
        mock_adapter = MagicMock()
        mock_adapter.search_assignees = MagicMock(side_effect=RuntimeError("Jira unreachable"))

        service = BuildAssignmentAgentService(
            base_build_config,
            build_workflow_config=jql_config,
            jira_adapter=mock_adapter,
        )

        result = await service.process_request({"jira_issue_id": "PROJ-99"})

        assert result["success"] is True, "Expected success=True even when Jira is unreachable"
        assert result["assigned_developer"] == "", (
            f"Expected empty string fallback but got {result['assigned_developer']!r}"
        )

    async def test_build_assignment_jql_empty_query_returns_empty_developer(self, base_build_config):
        """
        GIVEN assignment_mode='jql' but jql_roster_query is an empty string
        WHEN process_request is called
        THEN the service returns success with an empty assigned_developer and does NOT
        call search_assignees (no pointless Jira call for a blank query).
        """
        from unittest.mock import MagicMock
        from admin_console_models import BuildWorkflowConfig

        jql_config = BuildWorkflowConfig(
            assignment_mode="jql",
            jql_roster_query="",  # misconfigured
        )
        mock_adapter = MagicMock()
        mock_adapter.search_assignees = MagicMock(return_value=["dave@example.com"])

        service = BuildAssignmentAgentService(
            base_build_config,
            build_workflow_config=jql_config,
            jira_adapter=mock_adapter,
        )

        result = await service.process_request({"jira_issue_id": "PROJ-50"})

        assert result["success"] is True
        assert result["assigned_developer"] == "", (
            f"Expected empty developer for blank JQL query but got {result['assigned_developer']!r}"
        )
        mock_adapter.search_assignees.assert_not_called()


# ── AIPlanningAgentService ────────────────────────────────────────────────────


@pytest.mark.asyncio
class TestAIPlanningAgentService:
    """Tests for AIPlanningAgentService — implementation plan generation."""

    async def test_ai_planning_with_llm_client_parses_structured_response(
        self, base_planning_config
    ):
        """
        GIVEN a structured runnable that returns a validated ImplementationPlan
        WHEN process_request is called with a Jira story
        THEN success=True and implementation_plan contains all required fields.
        """
        # LangChain's with_structured_output returns a validated model directly — inject a fake
        # runnable so the test needs no API key or provider package.
        planned = ImplementationPlan(
            summary="Add OAuth login",
            approach="Use PKCE flow",
            task_breakdown=["Step 1", "Step 2"],
            technical_notes=["Use existing middleware"],
            suggested_test_cases=["Happy path", "Invalid token"],
            estimated_complexity="medium",
            generated_timestamp="",
        )
        fake_runnable = MagicMock()
        fake_runnable.invoke.return_value = planned

        service = AIPlanningAgentService(
            base_planning_config, plan_structured_runnable=fake_runnable
        )

        request_data = {
            "jira_issue_id": "PROJ-1",
            "jira_summary": "Add OAuth",
            "jira_description": "Users need OAuth login",
            "intake_ticket_id": "SNow-1",
            "acceptance_criteria": ["AC1"],
        }
        result = await service.process_request(request_data)

        is_success = result["success"]
        assert is_success is True
        assert "implementation_plan" in result

        plan = result["implementation_plan"]
        assert plan["summary"] == "Add OAuth login"

        # Every field the ImplementationPlan schema defines must be populated.
        assert plan["approach"]
        assert isinstance(plan["task_breakdown"], list) and len(plan["task_breakdown"]) > 0
        assert isinstance(plan["technical_notes"], list) and len(plan["technical_notes"]) > 0
        assert (
            isinstance(plan["suggested_test_cases"], list)
            and len(plan["suggested_test_cases"]) > 0
        )

    async def test_ai_planning_without_llm_client_uses_deterministic_fallback(
        self, base_planning_config
    ):
        """
        GIVEN no LLM client (llm_text_client=None)
        WHEN process_request is called
        THEN success=True and a deterministic fallback plan is returned
        so the workflow is never blocked by a missing AI provider key.
        """
        service = AIPlanningAgentService(base_planning_config, plan_chat_model=None)

        request_data = {
            "jira_issue_id": "PROJ-2",
            "jira_summary": "Improve search",
            "jira_description": "Search results are slow",
            "intake_ticket_id": "SNow-2",
            "acceptance_criteria": ["Search returns results within 500 ms"],
        }
        result = await service.process_request(request_data)

        is_success = result["success"]
        assert is_success is True

        has_plan = "implementation_plan" in result
        assert has_plan

        plan = result["implementation_plan"]
        # Fallback must still produce a meaningful (non-empty) summary and breakdown.
        assert isinstance(plan["summary"], str) and len(plan["summary"]) > 0
        assert isinstance(plan["task_breakdown"], list) and len(plan["task_breakdown"]) > 0

    async def test_ai_planning_llm_error_falls_back_gracefully(
        self, base_planning_config
    ):
        """
        GIVEN a structured runnable whose invoke raises an exception
        WHEN process_request is called
        THEN success=True (NOT False) because the service must fall back
        to a deterministic plan rather than propagating the error upstream.
        The workflow should never stall because an LLM call timed out.
        """
        failing_runnable = MagicMock()
        failing_runnable.invoke.side_effect = Exception("LLM service timeout")

        service = AIPlanningAgentService(
            base_planning_config, plan_structured_runnable=failing_runnable
        )

        request_data = {
            "jira_issue_id": "PROJ-3",
            "jira_summary": "Add audit log",
            "jira_description": "Track user actions for compliance",
            "intake_ticket_id": "SNow-3",
            "acceptance_criteria": ["Audit entries are immutable"],
        }
        result = await service.process_request(request_data)

        # Fallback must succeed — an LLM outage must not break the whole pipeline.
        is_success = result["success"]
        assert is_success is True

        has_plan = "implementation_plan" in result
        assert has_plan

        plan = result["implementation_plan"]
        assert isinstance(plan["summary"], str) and len(plan["summary"]) > 0
        assert isinstance(plan["task_breakdown"], list) and len(plan["task_breakdown"]) > 0


# ── ProductionVerifyAgentService ───────────────────────────────────────────────


@pytest.mark.asyncio
class TestProductionVerifyAgentService:
    """Tests for ProductionVerifyAgentService — post-deployment human verification."""

    async def test_production_verify_decision_verified_succeeds(self, base_verify_config):
        """
        GIVEN a production run with decision='verified'
        WHEN process_request is called
        THEN success=True and the decision and run ID are echoed in the result.
        """
        service = ProductionVerifyAgentService(base_verify_config)

        request_data = {
            "production_run_id": "prod-001",
            "jira_issue_id": "PROJ-1",
            "decision": "verified",
            "verifier_name": "alice",
            "notes": None,
        }
        result = await service.process_request(request_data)

        assert result["success"] is True
        assert result["decision"] == "verified"
        assert result["production_run_id"] == "prod-001"

    async def test_production_verify_decision_issue_found_succeeds(self, base_verify_config):
        """
        GIVEN a production run with decision='issue_found'
        WHEN process_request is called
        THEN success=True and decision is preserved for downstream routing
        (the orchestrator will re-open the intake workflow based on this value).
        """
        service = ProductionVerifyAgentService(base_verify_config)

        request_data = {
            "production_run_id": "prod-002",
            "jira_issue_id": "PROJ-2",
            "decision": "issue_found",
            "verifier_name": "bob",
            "notes": "Login page throws 500 on first load",
        }
        result = await service.process_request(request_data)

        assert result["success"] is True
        assert result["decision"] == "issue_found"

    async def test_production_verify_invalid_decision_returns_failure(self, base_verify_config):
        """
        GIVEN a request containing an unrecognised decision value
        WHEN process_request is called
        THEN success=False and error_message is present
        so callers can surface a meaningful message to the verifier UI.
        """
        service = ProductionVerifyAgentService(base_verify_config)

        request_data = {
            "production_run_id": "prod-003",
            "jira_issue_id": "PROJ-3",
            "decision": "unknown_decision",
            "verifier_name": "carol",
            "notes": None,
        }
        result = await service.process_request(request_data)

        assert result["success"] is False
        # Callers rely on error_message to display a human-readable failure reason.
        assert "error_message" in result


# ── MonitoringScanAgentService ─────────────────────────────────────────────────


@pytest.mark.asyncio
class TestMonitoringScanAgentService:
    """Tests for MonitoringScanAgentService — continuous production health checks."""

    async def test_monitoring_scan_no_defects_when_simulate_env_absent(
        self, base_monitoring_config, monkeypatch
    ):
        """
        GIVEN SIMULATE_DEFECT is NOT set in os.environ
        WHEN process_request is called
        THEN defects_found=False and defect_signals is an empty list
        (normal steady-state: no synthetic defect injected).
        """
        # Guarantee the env var is absent regardless of the shell environment.
        monkeypatch.delenv("SIMULATE_DEFECT", raising=False)

        service = MonitoringScanAgentService(base_monitoring_config)

        request_data = {
            "production_run_id": "prod-001",
            "jira_issue_id": "PROJ-1",
            "environment": "production",
        }
        result = await service.process_request(request_data)

        assert result["success"] is True
        is_defect_found = result["defects_found"]
        assert is_defect_found is False
        assert result["defect_signals"] == []

    async def test_monitoring_scan_returns_synthetic_defect_when_simulate_env_set(
        self, base_monitoring_config, monkeypatch
    ):
        """
        GIVEN SIMULATE_DEFECT='true' in os.environ
        WHEN process_request is called
        THEN defects_found=True and exactly one defect_signal is present
        (the synthetic defect mode exists so the HITL workflow can be
        demonstrated end-to-end without a real production issue).
        """
        monkeypatch.setenv("SIMULATE_DEFECT", "true")

        service = MonitoringScanAgentService(base_monitoring_config)

        request_data = {
            "production_run_id": "prod-002",
            "jira_issue_id": "PROJ-2",
            "environment": "production",
        }
        result = await service.process_request(request_data)

        assert result["success"] is True
        is_defect_found = result["defects_found"]
        assert is_defect_found is True
        # Exactly one synthetic signal must be present so downstream logic
        # knows precisely what was injected (no ambiguity for demo scenarios).
        assert len(result["defect_signals"]) == 1
