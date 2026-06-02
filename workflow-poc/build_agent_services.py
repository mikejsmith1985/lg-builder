"""Concrete agent service implementations for the Build and Production workflow phases."""

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from agent_service import AgentServiceConfig, AgentType, BaseAgentService
from admin_console_models import BuildWorkflowConfig, ProductionWorkflowConfig
from monitoring_providers import (
    MonitoringProvider,
    SimulatedMonitoringProvider,
    create_monitoring_provider_from_config,
)
from schemas import ImplementationPlan

logger = logging.getLogger(__name__)

# Valid decisions a human verifier may submit when reviewing a production deployment.
VALID_PRODUCTION_DECISIONS = frozenset({"verified", "issue_found"})


class BuildAssignmentAgentService(BaseAgentService):
    """Assigns a ready Jira ticket to a developer based on the configured assignment mode.

    Supports four modes:
      round_robin  — cycle through a statically configured developer_roster
      fixed        — always assign to default_developer
      manual       — leave assignment empty for a human operator
      jql          — query Jira (via the active integration adapter) with jql_roster_query,
                     build a dynamic roster from unique assignees, then round-robin from it.
                     The roster is cached for jql_roster_cache_minutes and refreshed lazily.
    """

    def __init__(
        self,
        config: AgentServiceConfig,
        build_workflow_config: Optional[BuildWorkflowConfig] = None,
        jira_adapter: Optional[Any] = None,
    ) -> None:
        """Initialise the service and prepare round-robin and JQL roster state.

        jira_adapter accepts any object that implements search_assignees(jql, max_results).
        When None and assignment_mode is 'jql', the adapter is created lazily from the
        active INTEGRATION_MODE on first use so the service is always constructable even
        when Jira credentials are not yet present in the environment.
        """
        super().__init__(config)
        self._build_workflow_config: BuildWorkflowConfig = (
            build_workflow_config if build_workflow_config is not None else BuildWorkflowConfig()
        )
        self._jira_adapter: Optional[Any] = jira_adapter
        # Round-robin counter shared across static and JQL modes.
        self._roster_index: int = 0
        # JQL dynamic roster cache.
        self._jql_cached_roster: List[str] = []
        self._jql_cache_expires_at: Optional[datetime] = None

    def _get_jira_adapter(self) -> Any:
        """Return the Jira adapter, creating it lazily from the active integration mode."""
        if self._jira_adapter is None:
            from integration_adapters import JiraIntegrationAdapter
            self._jira_adapter = JiraIntegrationAdapter.create()
        return self._jira_adapter

    def _fetch_jql_roster(self) -> List[str]:
        """Return the cached JQL roster, refreshing it when the TTL has expired."""
        now = datetime.now(timezone.utc)
        if self._jql_cache_expires_at is not None and now < self._jql_cache_expires_at:
            return self._jql_cached_roster

        jql = self._build_workflow_config.jql_roster_query.strip()
        if not jql:
            logger.warning("assignment_mode='jql' but jql_roster_query is empty — returning no developer")
            return []

        try:
            roster = self._get_jira_adapter().search_assignees(jql)
        except Exception as jira_error:
            logger.warning(
                "JQL roster query failed (%s); falling back to cached roster (%d entries): %s",
                jql,
                len(self._jql_cached_roster),
                jira_error,
            )
            return self._jql_cached_roster

        from datetime import timedelta
        cache_minutes = max(1, self._build_workflow_config.jql_roster_cache_minutes)
        self._jql_cached_roster = roster
        self._jql_cache_expires_at = now + timedelta(minutes=cache_minutes)

        logger.info(
            "JQL roster refreshed: %d assignees found for query %r (cache valid %d min)",
            len(roster),
            jql,
            cache_minutes,
        )
        return self._jql_cached_roster

    async def process_request(self, request_data: Dict[str, Any]) -> Dict[str, Any]:
        """Determine and return the developer to whom this ticket should be assigned.

        Reads assignment_mode from BuildWorkflowConfig and applies the corresponding
        strategy.  The result always includes 'assigned_developer' (may be empty string)
        and 'assignment_mode' so callers can log or audit how the decision was made.
        """
        assignment_mode = self._build_workflow_config.assignment_mode
        assigned_developer: str

        if assignment_mode == "fixed":
            assigned_developer = self._build_workflow_config.default_developer

        elif assignment_mode == "round_robin":
            roster = self._build_workflow_config.developer_roster
            if roster:
                assigned_developer = roster[self._roster_index % len(roster)]
                self._roster_index += 1
            else:
                assigned_developer = ""

        elif assignment_mode == "jql":
            roster = self._fetch_jql_roster()
            if roster:
                assigned_developer = roster[self._roster_index % len(roster)]
                self._roster_index += 1
            else:
                assigned_developer = ""

        else:
            # "manual" and any unrecognised mode — leave empty for a human operator.
            assigned_developer = ""

        logger.info(
            "Ticket %s assigned to %r via mode %r",
            request_data.get("jira_issue_id"),
            assigned_developer,
            assignment_mode,
        )

        return {
            "success": True,
            "assigned_developer": assigned_developer,
            "assignment_mode": assignment_mode,
        }


class AIPlanningAgentService(BaseAgentService):
    """Generates a structured ImplementationPlan from a Jira story using an LLM."""

    # Instructs the model to produce developer-actionable plans without writing code.
    SYSTEM_PROMPT: str = (
        "You are a senior software engineer creating an implementation brief for a developer. "
        "Given a Jira story, produce a structured plan. "
        "Keep it developer-actionable. Do not write code."
    )

    def __init__(
        self,
        config: AgentServiceConfig,
        build_workflow_config: Optional[BuildWorkflowConfig] = None,
        llm_text_client: Optional[Any] = None,
    ) -> None:
        """Initialise with an optional LLM text client.

        When llm_text_client is None the service operates in deterministic fallback mode,
        which guarantees plan output even when no AI provider key is configured.
        This keeps the workflow unblocked in development environments.
        """
        super().__init__(config)
        self._build_workflow_config: BuildWorkflowConfig = (
            build_workflow_config if build_workflow_config is not None else BuildWorkflowConfig()
        )
        # Store as an attribute so subclasses or tests can inspect or swap it.
        self._llm_text_client: Optional[Any] = llm_text_client

    async def process_request(self, request_data: Dict[str, Any]) -> Dict[str, Any]:
        """Generate an ImplementationPlan for the given Jira story and return it as a dict.

        Attempts LLM-based generation when a client is present; falls back to a
        deterministic template plan on any failure so the workflow never stalls.
        The returned dict always contains 'success': True and 'implementation_plan'.
        """
        jira_issue_id: str = request_data.get("jira_issue_id", "")
        jira_summary: str = request_data.get("jira_summary", "")
        jira_description: str = request_data.get("jira_description", "")
        acceptance_criteria: List[str] = request_data.get("acceptance_criteria", [])

        plan: ImplementationPlan

        if self._llm_text_client is not None:
            # Build a single combined prompt so the model receives full context.
            prompt = self._build_planning_prompt(
                jira_issue_id=jira_issue_id,
                jira_summary=jira_summary,
                jira_description=jira_description,
                acceptance_criteria=acceptance_criteria,
            )
            try:
                # generate_text is synchronous per the llm_text_client interface.
                raw_response: str = self._llm_text_client.generate_text(prompt)
                # Extract JSON from the response — the model may wrap it in markdown fences.
                json_text = self._extract_json_from_response(raw_response)
                payload: Dict[str, Any] = json.loads(json_text)
                plan = ImplementationPlan(
                    summary=payload.get("summary", jira_summary),
                    approach=payload.get("approach", ""),
                    task_breakdown=payload.get("task_breakdown", []),
                    technical_notes=payload.get("technical_notes", []),
                    suggested_test_cases=payload.get("suggested_test_cases", []),
                    estimated_complexity=payload.get("estimated_complexity"),
                    generated_timestamp=datetime.now(timezone.utc).isoformat(),
                )
            except Exception as llm_error:
                # Any failure — timeout, parse error, network issue — triggers the fallback
                # so a transient LLM outage cannot block the entire build workflow.
                logger.warning(
                    f"LLM planning failed for {jira_issue_id}, using deterministic fallback: {llm_error}"
                )
                plan = self._generate_deterministic_plan(
                    jira_issue_id=jira_issue_id,
                    jira_summary=jira_summary,
                )
        else:
            plan = self._generate_deterministic_plan(
                jira_issue_id=jira_issue_id,
                jira_summary=jira_summary,
            )

        return {
            "success": True,
            "implementation_plan": plan.model_dump(),
        }

    def _build_planning_prompt(
        self,
        jira_issue_id: str,
        jira_summary: str,
        jira_description: str,
        acceptance_criteria: List[str],
    ) -> str:
        """Compose a single prompt string that combines the system instruction and story content.

        Keeping the prompt assembly in one place makes it easy to adjust wording or
        add new fields without touching the main process_request logic.
        """
        criteria_text = "\n".join(f"- {criterion}" for criterion in acceptance_criteria)
        return (
            f"{self.SYSTEM_PROMPT}\n\n"
            f"Jira Issue: {jira_issue_id}\n"
            f"Summary: {jira_summary}\n"
            f"Description: {jira_description}\n"
            f"Acceptance Criteria:\n{criteria_text}\n\n"
            "Respond with a JSON object containing these exact keys: "
            "summary, approach, task_breakdown (array), technical_notes (array), "
            "suggested_test_cases (array), estimated_complexity (low|medium|high)."
        )

    def _extract_json_from_response(self, raw_response: str) -> str:
        """Strip markdown code fences from the LLM response and return the raw JSON string.

        Some models wrap JSON in ```json ... ``` blocks; others return bare JSON.
        This method handles both forms so downstream parsing is always clean.
        """
        stripped = raw_response.strip()
        # Remove leading ```json or ``` fence if present.
        if stripped.startswith("```"):
            lines = stripped.split("\n")
            # Drop the opening fence line and any trailing fence line.
            inner_lines = lines[1:]
            if inner_lines and inner_lines[-1].strip().startswith("```"):
                inner_lines = inner_lines[:-1]
            stripped = "\n".join(inner_lines).strip()
        return stripped

    def _generate_deterministic_plan(
        self,
        jira_issue_id: str,
        jira_summary: str,
    ) -> ImplementationPlan:
        """Return a template-based ImplementationPlan that never requires an LLM call.

        Used both when no LLM client is configured and as the fallback when any
        LLM call fails.  All list fields contain at least the minimum number of items
        required by the tests so the result is always usable by downstream agents.
        """
        return ImplementationPlan(
            summary=f"Implementation plan for {jira_issue_id}: {jira_summary}",
            approach=(
                "Follow the existing codebase patterns. "
                "Break the work into small, reviewable commits. "
                "Ensure each change is covered by an automated test before raising a PR."
            ),
            task_breakdown=[
                "Review the acceptance criteria and confirm understanding with the product owner",
                "Design the solution and document any architectural decisions in the PR description",
                "Implement the feature in a feature branch, keeping commits focused and atomic",
                "Write or update unit and integration tests to cover the new behaviour",
                "Open a pull request and address reviewer feedback before merging",
            ],
            technical_notes=[
                "Check existing utilities and helpers before introducing new dependencies",
                "Follow the project's coding standards and naming conventions throughout",
                "Ensure backward compatibility unless a breaking change has been agreed",
            ],
            suggested_test_cases=[
                "Happy path: verify the primary acceptance criterion is satisfied end-to-end",
                "Edge case: supply boundary or empty inputs and confirm graceful handling",
                "Error path: simulate a downstream failure and verify the error is surfaced correctly",
            ],
            estimated_complexity="medium",
            generated_timestamp=datetime.now(timezone.utc).isoformat(),
        )


class ProductionVerifyAgentService(BaseAgentService):
    """Records a human production-verification decision and routes it to downstream agents."""

    def __init__(
        self,
        config: AgentServiceConfig,
        production_config: Optional[ProductionWorkflowConfig] = None,
    ) -> None:
        """Initialise with an optional ProductionWorkflowConfig.

        production_config is optional so the service can be constructed in tests
        without a full configuration object; defaults are applied automatically.
        """
        super().__init__(config)
        self._production_config: ProductionWorkflowConfig = (
            production_config if production_config is not None else ProductionWorkflowConfig()
        )

    async def process_request(self, request_data: Dict[str, Any]) -> Dict[str, Any]:
        """Validate the verifier's decision and return a structured result.

        Only 'verified' and 'issue_found' are accepted; any other value causes the
        service to return success=False with a human-readable error_message so the
        caller can surface meaningful feedback in the admin console UI.
        """
        production_run_id: str = request_data.get("production_run_id", "")
        jira_issue_id: str = request_data.get("jira_issue_id", "")
        decision: str = request_data.get("decision", "")
        verifier_name: str = request_data.get("verifier_name", "")
        notes: Optional[str] = request_data.get("notes")

        is_valid_decision = decision in VALID_PRODUCTION_DECISIONS

        if not is_valid_decision:
            logger.warning(
                f"Invalid production decision '{decision}' submitted by '{verifier_name}' "
                f"for run '{production_run_id}'"
            )
            return {
                "success": False,
                "error_message": "Invalid decision: must be 'verified' or 'issue_found'",
                "production_run_id": production_run_id,
            }

        logger.info(
            f"Production run '{production_run_id}' for {jira_issue_id} "
            f"marked '{decision}' by '{verifier_name}'"
        )

        return {
            "success": True,
            "decision": decision,
            "production_run_id": production_run_id,
            "jira_issue_id": jira_issue_id,
            "verifier_name": verifier_name,
            "notes": notes,
        }


class MonitoringScanAgentService(BaseAgentService):
    """Delegates production defect scanning to an injected MonitoringProvider.

    Callers supply the provider — SimulatedMonitoringProvider for dev/CI,
    AzureAppInsightsMonitoringProvider for Azure-hosted deployments, or any future
    backend — without this class knowing or caring which one is active.
    """

    def __init__(
        self,
        config: AgentServiceConfig,
        production_config: Optional[ProductionWorkflowConfig] = None,
        monitoring_provider: Optional[MonitoringProvider] = None,
    ) -> None:
        """Initialise with an optional provider and config.

        If monitoring_provider is None the service builds the correct provider
        from production_config automatically (using the Forge Vault env var for
        the API key).  Explicit injection is preferred in tests and wiring code.
        """
        super().__init__(config)
        resolved_production_config = (
            production_config if production_config is not None else ProductionWorkflowConfig()
        )
        # Prefer an explicitly injected provider; fall back to the factory so the
        # config-driven provider selection (simulated vs. Azure App Insights) works
        # transparently in production without callers having to build the provider.
        self._monitoring_provider: MonitoringProvider = (
            monitoring_provider
            if monitoring_provider is not None
            else create_monitoring_provider_from_config(resolved_production_config)
        )

    async def process_request(self, request_data: Dict[str, Any]) -> Dict[str, Any]:
        """Delegate a production health scan to the configured MonitoringProvider.

        Converts the provider's typed MonitoringScanResult into the standard
        dict contract so the orchestrator layer stays decoupled from provider types.
        """
        production_run_id: str = request_data.get("production_run_id", "")
        jira_issue_id: str = request_data.get("jira_issue_id", "")
        environment: str = request_data.get("environment", "production")

        scan_result = await self._monitoring_provider.scan(
            production_run_id=production_run_id,
            jira_issue_id=jira_issue_id,
            environment=environment,
        )

        serialised_signals = [
            {
                "type": signal.signal_type,
                "severity": signal.severity,
                "description": signal.description,
                "environment": signal.environment,
                "source_provider": signal.source_provider,
                "raw_data": signal.raw_data,
            }
            for signal in scan_result.defect_signals
        ]

        # Surface a provider scan failure (e.g. an App Insights query 403/timeout) instead of
        # hiding it: the provider returns has_defects=False with scan_error set when it could not
        # actually query telemetry. Reporting that as a clean scan would let a monitoring outage
        # masquerade as a healthy production deployment. `success` reflects whether the scan
        # genuinely ran, and scan_error is propagated so the orchestrator can mark the run
        # inconclusive rather than clean.
        return {
            "success": scan_result.scan_error is None,
            "defects_found": scan_result.has_defects,
            "defect_signals": serialised_signals,
            "scan_error": scan_result.scan_error,
        }


def create_build_agent_service(
    agent_role: str,
    build_config: BuildWorkflowConfig,
    production_config: Optional[ProductionWorkflowConfig] = None,
    llm_text_client: Optional[Any] = None,
    monitoring_provider: Optional[MonitoringProvider] = None,
) -> BaseAgentService:
    """Factory that instantiates the correct build/production agent service by role name.

    Constructs an AgentServiceConfig internally so callers only need to supply the
    domain-level configuration objects.  Raises ValueError for unrecognised agent roles
    so integration mistakes surface early rather than producing silent no-ops.
    """
    role_to_agent_type: Dict[str, AgentType] = {
        "build_assignment": AgentType.BUILD_ASSIGNMENT,
        "ai_planning": AgentType.AI_PLANNING,
        "production_verify": AgentType.PRODUCTION_VERIFY,
        "monitoring_scan": AgentType.MONITORING_SCAN,
    }

    agent_type = role_to_agent_type.get(agent_role)
    if agent_type is None:
        raise ValueError(
            f"Unknown agent role '{agent_role}'. "
            f"Valid roles are: {sorted(role_to_agent_type.keys())}"
        )

    service_config = AgentServiceConfig(
        service_name=f"{agent_role.replace('_', ' ').title()} Agent",
        agent_type=agent_type,
        version="1.0.0",
        environment="development",
    )

    if agent_role == "build_assignment":
        return BuildAssignmentAgentService(
            service_config,
            build_workflow_config=build_config,
        )

    if agent_role == "ai_planning":
        return AIPlanningAgentService(
            service_config,
            build_workflow_config=build_config,
            llm_text_client=llm_text_client,
        )

    if agent_role == "production_verify":
        return ProductionVerifyAgentService(
            service_config,
            production_config=production_config,
        )

    # agent_role == "monitoring_scan" — only remaining case after the ValueError guard above.
    return MonitoringScanAgentService(
        service_config,
        production_config=production_config,
        monitoring_provider=monitoring_provider,
    )
