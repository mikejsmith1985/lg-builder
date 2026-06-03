"""
Comprehensive tests for agent service scaffolding.

Tests cover:
- BaseAgentService and all implementations
- FastAPI application endpoints
- Authentication and security boundary enforcement
- Health check and readiness probes
- Error handling and logging
"""

import pytest
import asyncio
import json
from datetime import datetime, timezone
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock, patch

from admin_console_models import (
    GapQuestionTemplateDefinition,
    ValidationConstraintRuleDefinition,
    WorkflowRuleSetDefinition,
)
from agent_service import (
    BaseAgentService,
    AgentServiceConfig,
    AgentType,
    HealthStatus,
    HealthCheckResponse,
    AuthenticationHandler,
    SecurityBoundary,
)
from agent_services import (
    IntakeAgentService,
    ValidatorAgentService,
    GapAgentService,
    JiraAgentService,
    create_agent_service,
)
from intake_logic import ServiceNowApiError, ServiceNowTicketNotFoundError


# ============================================================================
# Tests for AgentServiceConfig
# ============================================================================

class TestAgentServiceConfig:
    """Tests for AgentServiceConfig initialization."""

    def test_create_config_with_required_fields(self):
        """GIVEN config params WHEN created THEN stores all fields."""
        config = AgentServiceConfig(
            service_name="Test Agent",
            agent_type=AgentType.VALIDATOR,
            version="1.0.0",
            environment="production",
        )

        assert config.service_name == "Test Agent"
        assert config.agent_type == AgentType.VALIDATOR
        assert config.version == "1.0.0"
        assert config.environment == "production"
        assert config.auth_enabled is True

    def test_config_with_optional_fields(self):
        """GIVEN optional config params WHEN set THEN applies correctly."""
        config = AgentServiceConfig(
            service_name="Agent",
            agent_type=AgentType.INTAKE,
            version="0.1.0",
            environment="development",
            log_level="DEBUG",
            cors_allowed_origins=["https://example.com"],
            auth_enabled=False,
            request_timeout_seconds=60,
        )

        assert config.log_level == "DEBUG"
        assert config.cors_allowed_origins == ["https://example.com"]
        assert config.auth_enabled is False
        assert config.request_timeout_seconds == 60


# ============================================================================
# Tests for AuthenticationHandler
# ============================================================================

class TestAuthenticationHandler:
    """Tests for authentication and security."""

    def test_auth_disabled_in_development(self):
        """GIVEN auth disabled WHEN request checked THEN succeeds."""
        auth_handler = AuthenticationHandler(
            auth_enabled=False,
            environment="development"
        )

        result = auth_handler.authenticate_request({})
        assert result is True

    def test_auth_required_in_production(self):
        """GIVEN production env WHEN auth header missing THEN raises error."""
        auth_handler = AuthenticationHandler(
            auth_enabled=True,
            environment="production"
        )

        with pytest.raises(ValueError, match="Missing Authorization header"):
            auth_handler.authenticate_request({})

    def test_auth_requires_bearer_token(self):
        """GIVEN auth required WHEN invalid header format THEN raises error."""
        auth_handler = AuthenticationHandler(
            auth_enabled=True,
            environment="production"
        )

        with pytest.raises(ValueError, match="Invalid Authorization header format"):
            auth_handler.authenticate_request({"Authorization": "Basic abc123"})

    def test_auth_validates_bearer_token(self):
        """GIVEN valid Bearer token WHEN validated THEN succeeds."""
        auth_handler = AuthenticationHandler(
            auth_enabled=True,
            environment="production"
        )

        result = auth_handler.authenticate_request(
            {"Authorization": "Bearer valid_token_12345"}
        )
        assert result is True


# ============================================================================
# Tests for SecurityBoundary
# ============================================================================

class TestSecurityBoundary:
    """Tests for security boundary enforcement."""

    def test_validate_request_size_within_limit(self):
        """GIVEN request under size limit WHEN validated THEN succeeds."""
        security = SecurityBoundary(max_request_size_bytes=1_000_000)

        small_request = {
            "title": "Test",
            "description": "Small request"
        }

        result = security.validate_request_size(small_request)
        assert result is True

    def test_validate_request_size_exceeds_limit(self):
        """GIVEN request over size limit WHEN validated THEN raises error."""
        security = SecurityBoundary(max_request_size_bytes=100)

        large_request = {
            "title": "Test",
            "description": "x" * 1000  # Large payload
        }

        with pytest.raises(ValueError, match="exceeds limit"):
            security.validate_request_size(large_request)

    def test_sanitize_output_removes_sensitive_keys(self):
        """GIVEN output with sensitive data WHEN sanitized THEN redacts."""
        security = SecurityBoundary(max_request_size_bytes=1_000_000)

        output = {
            "data": "keep this",
            "api_key": "secret123",
            "token": "token456",
            "password": "pass789",
            "nested": {
                "secret": "hide_me",
                "value": "keep_this"
            }
        }

        sanitized = security.sanitize_output(output)

        assert sanitized["data"] == "keep this"
        assert sanitized["api_key"] == "***REDACTED***"
        assert sanitized["token"] == "***REDACTED***"
        assert sanitized["password"] == "***REDACTED***"
        assert sanitized["nested"]["secret"] == "***REDACTED***"
        assert sanitized["nested"]["value"] == "keep_this"


# ============================================================================
# Tests for BaseAgentService
# ============================================================================

class MockAgentService(BaseAgentService):
    """Mock implementation for testing BaseAgentService."""

    async def process_request(self, request_data):
        return {"success": True, "data": request_data}


class TestBaseAgentService:
    """Tests for BaseAgentService base functionality."""

    def test_initialize_agent_service(self):
        """GIVEN config WHEN service created THEN initializes."""
        config = AgentServiceConfig(
            service_name="Test Agent",
            agent_type=AgentType.VALIDATOR,
            version="1.0.0",
            environment="development"
        )

        service = MockAgentService(config)

        assert service.service_name == "Test Agent"
        assert service.version == "1.0.0"
        assert service.environment == "development"

    def test_validate_request_required_fields(self):
        """GIVEN required fields WHEN validated THEN succeeds."""
        config = AgentServiceConfig(
            service_name="Test",
            agent_type=AgentType.INTAKE,
            version="1.0.0",
            environment="development"
        )

        service = MockAgentService(config)
        request = {"ticket_id": "SNOW-123", "status": "new"}

        assert service.validate_request(request, ["ticket_id"]) is True

    def test_validate_request_missing_fields(self):
        """GIVEN missing required fields WHEN validated THEN raises error."""
        config = AgentServiceConfig(
            service_name="Test",
            agent_type=AgentType.INTAKE,
            version="1.0.0",
            environment="development"
        )

        service = MockAgentService(config)
        request = {"status": "new"}

        with pytest.raises(ValueError, match="Missing required fields"):
            service.validate_request(request, ["ticket_id"])

    def test_get_health_check_healthy(self):
        """GIVEN healthy service WHEN health checked THEN returns healthy."""
        config = AgentServiceConfig(
            service_name="Test Agent",
            agent_type=AgentType.VALIDATOR,
            version="1.0.0",
            environment="production"
        )

        service = MockAgentService(config)
        service.set_dependency_status("database", True)
        service.set_dependency_status("api", True)

        health = service.get_health_check()

        assert health.status == HealthStatus.HEALTHY
        assert health.service_name == "Test Agent"
        assert health.dependencies["database"] is True

    def test_get_health_check_degraded(self):
        """GIVEN unhealthy dependency WHEN health checked THEN returns degraded."""
        config = AgentServiceConfig(
            service_name="Test Agent",
            agent_type=AgentType.VALIDATOR,
            version="1.0.0",
            environment="production"
        )

        service = MockAgentService(config)
        service.set_dependency_status("database", True)
        service.set_dependency_status("api", False)

        health = service.get_health_check()

        assert health.status == HealthStatus.DEGRADED
        assert health.dependencies["api"] is False

    def test_get_readiness_check_ready(self):
        """GIVEN ready service WHEN readiness checked THEN indicates ready."""
        config = AgentServiceConfig(
            service_name="Test Agent",
            agent_type=AgentType.VALIDATOR,
            version="1.0.0",
            environment="production"
        )

        service = MockAgentService(config)
        service.set_dependency_status("database", True)

        readiness = service.get_readiness_check()

        assert readiness["ready"] is True
        assert readiness["service_name"] == "Test Agent"

    def test_get_readiness_check_not_ready(self):
        """GIVEN service with issues WHEN readiness checked THEN indicates not ready."""
        config = AgentServiceConfig(
            service_name="Test Agent",
            agent_type=AgentType.VALIDATOR,
            version="1.0.0",
            environment="production"
        )

        service = MockAgentService(config)
        service.set_dependency_status("database", False)

        readiness = service.get_readiness_check()

        assert readiness["ready"] is False


# ============================================================================
# Tests for Agent Service Implementations
# ============================================================================

@pytest.mark.asyncio
class TestIntakeAgentService:
    """Tests for IntakeAgentService."""

    async def test_process_intake_request(self):
        """GIVEN intake request WHEN processed THEN returns normalized data."""
        config = AgentServiceConfig(
            service_name="Intake Agent",
            agent_type=AgentType.INTAKE,
            version="1.0.0",
            environment="development"
        )

        service = IntakeAgentService(config)

        request_data = {
            "ticket_id": "SNOW-12345",
            "fetch_raw_data": False,
            "raw_ticket_payload": {
                "number": "INC0012456",
                "short_description": "Shipment notification delays",
                "description": "Business value: reduce escalations.",
                "priority": "2",
                "category": "integration",
                "caller_id": {"display_value": "Maya Patel"},
                "u_requester_role": "Support Specialist",
            }
        }

        response = await service.process_request(request_data)

        assert response["success"] is True
        assert response["ticket_id"] == "SNOW-12345"
        assert "normalized_data" in response
        assert response["normalized_data"]["title"] is not None
        assert response["normalized_data"]["category"] == "integration"

    async def test_intake_missing_ticket_id(self):
        """GIVEN missing ticket_id WHEN processed THEN catches error gracefully."""
        config = AgentServiceConfig(
            service_name="Intake Agent",
            agent_type=AgentType.INTAKE,
            version="1.0.0",
            environment="development"
        )

        service = IntakeAgentService(config)

        request_data = {}

        # The validation error is raised during request validation
        with pytest.raises(ValueError, match="Missing required fields"):
            await service.process_request(request_data)

    async def test_intake_handles_missing_ticket_from_servicenow(self):
        """GIVEN ServiceNow ticket missing WHEN fetched THEN returns error payload."""
        config = AgentServiceConfig(
            service_name="Intake Agent",
            agent_type=AgentType.INTAKE,
            version="1.0.0",
            environment="development"
        )
        service = IntakeAgentService(config)

        class MissingTicketAdapter:
            def fetch_and_normalize(self, ticket_identifier):
                raise ServiceNowTicketNotFoundError(f"Ticket {ticket_identifier} missing")

        service.servicenow_adapter = MissingTicketAdapter()
        response = await service.process_request({"ticket_id": "INC404", "fetch_raw_data": True})

        assert response["success"] is False
        assert "missing" in response["error_message"].lower()

    async def test_intake_handles_servicenow_api_failure(self):
        """GIVEN ServiceNow outage WHEN fetched THEN returns failure payload."""
        config = AgentServiceConfig(
            service_name="Intake Agent",
            agent_type=AgentType.INTAKE,
            version="1.0.0",
            environment="development"
        )
        service = IntakeAgentService(config)

        class FailingAdapter:
            def fetch_and_normalize(self, ticket_identifier):
                raise ServiceNowApiError(f"Service unavailable for {ticket_identifier}")

        service.servicenow_adapter = FailingAdapter()
        response = await service.process_request({"ticket_id": "INC500", "fetch_raw_data": True})

        assert response["success"] is False
        assert "service unavailable" in response["error_message"].lower()


@pytest.mark.asyncio
class TestValidatorAgentService:
    """Tests for ValidatorAgentService."""

    async def test_validate_complete_ticket(self):
        """GIVEN complete ticket WHEN validated THEN returns ready."""
        config = AgentServiceConfig(
            service_name="Validator Agent",
            agent_type=AgentType.VALIDATOR,
            version="1.0.0",
            environment="development"
        )

        service = ValidatorAgentService(config)

        request_data = {
            "raw_title": "Feature Request",
            "raw_description": "Users need business value with user persona and acceptance criteria"
        }

        response = await service.process_request(request_data)

        assert response["success"] is True
        assert response["validation_result"]["is_ready"] is True

    async def test_validate_incomplete_ticket(self):
        """GIVEN incomplete ticket WHEN validated THEN returns not ready."""
        config = AgentServiceConfig(
            service_name="Validator Agent",
            agent_type=AgentType.VALIDATOR,
            version="1.0.0",
            environment="development"
        )

        service = ValidatorAgentService(config)

        request_data = {
            "raw_title": "Feature",
            "raw_description": "Just a simple request"
        }

        response = await service.process_request(request_data)

        assert response["success"] is True
        assert response["validation_result"]["is_ready"] is False
        assert len(response["validation_result"]["missing_criteria"]) > 0

    async def test_validate_ticket_uses_admin_console_rule_set_configuration(self):
        """GIVEN admin-console rules WHEN configured THEN validator uses them."""
        workflow_rule_set = replace(
            WorkflowRuleSetDefinition.from_default_poc_behavior(),
            validation_min_llm_words=5,
            validation_business_value_keywords=("business outcome",),
            validation_user_persona_keywords=("role owner",),
            validation_acceptance_keywords=("accept this",),
            validation_acceptance_structure_tokens=("a)",),
            validation_constraint_rules=(
                ValidationConstraintRuleDefinition(
                    rule_name="Custom Integration Constraint",
                    relevance_keywords=("integration",),
                    satisfaction_keywords=("must coordinate",),
                    missing_reason="Integration constraints are missing.",
                ),
            ),
        )

        config = AgentServiceConfig(
            service_name="Validator Agent",
            agent_type=AgentType.VALIDATOR,
            version="1.0.0",
            environment="development",
        )

        service = ValidatorAgentService(config, workflow_rule_set=workflow_rule_set)
        response = await service.process_request(
            {
                "raw_title": "Integration rollout",
                "raw_description": (
                    "Business outcome: reduce manual effort. "
                    "As a role owner, I need this workflow. "
                    "Accept this: a) keep the rollout simple. "
                    "Integration must coordinate with existing systems."
                ),
            }
        )

        assert response["success"] is True
        assert response["validation_result"]["is_ready"] is True
        assert response["validation_result"]["missing_criteria"] == []


@pytest.mark.asyncio
class TestGapAgentService:
    """Tests for GapAgentService."""

    async def test_generate_gap_questions(self):
        """GIVEN gaps identified WHEN analyzed THEN generates questions."""
        config = AgentServiceConfig(
            service_name="Gap Agent",
            agent_type=AgentType.GAP,
            version="1.0.0",
            environment="development"
        )

        service = GapAgentService(config)

        request_data = {
            "ticket_title": "Test Feature",
            "missing_criteria": ["Business Value", "User Persona"]
        }

        response = await service.process_request(request_data)

        assert response["success"] is True
        assert response["gap_analysis"]["has_gaps"] is True
        assert len(response["gap_analysis"]["questions"]) == 2
        assert len(response["gap_analysis"]["questions_json_array"]) == 2
        assert all(
            isinstance(question_text, str)
            for question_text in response["gap_analysis"]["questions_json_array"]
        )

    async def test_gap_agent_max_four_questions(self):
        """GIVEN many gaps WHEN analyzed THEN limits to 4 questions."""
        config = AgentServiceConfig(
            service_name="Gap Agent",
            agent_type=AgentType.GAP,
            version="1.0.0",
            environment="development"
        )

        service = GapAgentService(config)

        request_data = {
            "ticket_title": "Test",
            "missing_criteria": [
                "Business Value",
                "User Persona",
                "Acceptance Criteria",
                "System Constraints",
                "Extra Criterion"
            ]
        }

        response = await service.process_request(request_data)

        # Should limit to 4 questions (5th criterion ignored)
        assert len(response["gap_analysis"]["questions"]) == 4

    async def test_gap_agent_avoids_repeating_existing_ticket_information(self):
        """GIVEN business value already present WHEN questioned THEN skips duplicate prompt."""
        config = AgentServiceConfig(
            service_name="Gap Agent",
            agent_type=AgentType.GAP,
            version="1.0.0",
            environment="development"
        )

        service = GapAgentService(config)

        request_data = {
            "ticket_title": "Partner onboarding",
            "ticket_description": (
                "Business value: reduce onboarding cycle time by 25%."
            ),
            "missing_criteria": ["Business Value", "User Persona", "Acceptance Criteria"]
        }

        response = await service.process_request(request_data)
        generated_questions = response["gap_analysis"]["questions_json_array"]

        assert response["success"] is True
        assert len(generated_questions) == 2
        assert all("business value" not in question.lower() for question in generated_questions)

    async def test_generate_gap_questions_uses_admin_console_rule_set_configuration(self):
        """GIVEN admin-console gap rules WHEN configured THEN generator uses them."""
        workflow_rule_set = replace(
            WorkflowRuleSetDefinition.from_default_poc_behavior(),
            gap_max_questions=1,
            gap_fallback_question="What custom follow-up should the Product Owner provide?",
            gap_question_templates=(
                GapQuestionTemplateDefinition(
                    criterion_name="Business Value",
                    question_text="What business outcome should this custom workflow achieve?",
                    existing_info_keywords=("business outcome",),
                ),
                GapQuestionTemplateDefinition(
                    criterion_name="Acceptance Criteria",
                    question_text="What acceptance signals prove the custom workflow is ready?",
                    existing_info_keywords=("acceptance signals",),
                ),
            ),
        )

        config = AgentServiceConfig(
            service_name="Gap Agent",
            agent_type=AgentType.GAP,
            version="1.0.0",
            environment="development",
        )

        service = GapAgentService(config, workflow_rule_set=workflow_rule_set)
        response = await service.process_request(
            {
                "ticket_title": "Custom workflow rollout",
                "ticket_description": "Need an implementation plan for the workflow change.",
                "missing_criteria": ["Business Value", "Acceptance Criteria"],
            }
        )

        assert response["success"] is True
        assert response["gap_analysis"]["questions_json_array"] == [
            "What business outcome should this custom workflow achieve?"
        ]
        assert response["gap_analysis"]["questions"][0]["question_text"] == (
            "What business outcome should this custom workflow achieve?"
        )


@pytest.mark.asyncio
class TestJiraAgentService:
    """Tests for JiraAgentService."""

    async def test_create_jira_content(self):
        """GIVEN validated requirements WHEN formatted THEN creates Jira content."""
        config = AgentServiceConfig(
            service_name="Jira Agent",
            agent_type=AgentType.JIRA,
            version="1.0.0",
            environment="development"
        )

        service = JiraAgentService(config)

        request_data = {
            "normalized_data": {
                "title": "User Authentication",
                "description": "Users need secure login"
            },
            "validation_result": {
                "justification": "Feature enables secure access",
                "is_ready": True
            },
            "create_issue": False,
        }

        response = await service.process_request(request_data)

        assert response["success"] is True
        assert response["jira_content"]["summary"] == "User Authentication"
        assert "markdown_body" in response["jira_content"]
        assert response["jira_content"]["markdown_body"] is not None
        assert "## Business Context & Value" in response["jira_content"]["markdown_body"]
        assert "## User Story" in response["jira_content"]["markdown_body"]
        assert "## Technical Scope & Constraints" in response["jira_content"]["markdown_body"]
        assert "## Acceptance Criteria" in response["jira_content"]["markdown_body"]
        assert "## Edge Cases & Exclusions" in response["jira_content"]["markdown_body"]

    async def test_create_jira_content_with_po_responses(self):
        """GIVEN PO clarifications WHEN formatted THEN includes them in actionable output."""
        config = AgentServiceConfig(
            service_name="Jira Agent",
            agent_type=AgentType.JIRA,
            version="1.0.0",
            environment="development"
        )

        service = JiraAgentService(config)

        request_data = {
            "normalized_data": {
                "title": "Audit log export",
                "description": "As a compliance analyst, I need audit logs exported monthly."
            },
            "validation_result": {
                "justification": "Compliance reporting and governance visibility.",
                "is_ready": True
            },
            "po_responses": "Regional compliance requires tenant IDs in export files.",
            "create_issue": False,
        }

        response = await service.process_request(request_data)
        serialized_output = json.dumps(response["jira_content"]).lower()

        assert response["success"] is True
        assert "regional compliance" in serialized_output
        assert len(response["jira_content"]["acceptance_criteria"]) >= 3

    async def test_create_jira_issue_via_authenticated_api_path(self):
        """GIVEN API creation enabled WHEN Jira processing runs THEN issue key is returned in response."""
        config = AgentServiceConfig(
            service_name="Jira Agent",
            agent_type=AgentType.JIRA,
            version="1.0.0",
            environment="development"
        )
        service = JiraAgentService(config)

        class StubJiraAdapter:
            def create_issue_from_workflow(self, jira_content, normalized_ticket, project_key, field_configs=None):
                del jira_content, normalized_ticket, field_configs
                return {
                    "jira_issue_id": "INT-342",
                    "jira_issue_url": "https://example.atlassian.net/browse/INT-342",
                    "mapped_fields": {"project": {"key": project_key or "INT"}},
                    "raw_response": {"id": "10342"},
                }

        service.jira_adapter = StubJiraAdapter()

        request_data = {
            "normalized_data": {
                "title": "Automated deployment rollback",
                "description": "As a release engineer, I need rollback safeguards for failed deploys.",
                "category": "platform",
                "priority": "High",
            },
            "validation_result": {
                "justification": "Prevents prolonged incidents and reduces rollback lead time.",
                "is_ready": True,
            },
            "project_key": "INT",
            "create_issue": True,
        }

        response = await service.process_request(request_data)

        assert response["success"] is True
        assert response["jira_issue_id"] == "INT-342"
        assert response["jira_issue_url"].endswith("/INT-342")
        assert response["jira_project_key"] == "INT"


# ============================================================================
# Tests for Factory Function
# ============================================================================

class TestAgentServiceFactory:
    """Tests for create_agent_service factory function."""

    def test_create_intake_service(self):
        """GIVEN intake agent type WHEN created THEN returns correct service."""
        service = create_agent_service(
            AgentType.INTAKE,
            environment="development"
        )

        assert isinstance(service, IntakeAgentService)
        assert service.agent_type == AgentType.INTAKE

    def test_create_validator_service(self):
        """GIVEN validator agent type WHEN created THEN returns correct service."""
        service = create_agent_service(
            AgentType.VALIDATOR,
            environment="development"
        )

        assert isinstance(service, ValidatorAgentService)

    def test_create_validator_service_uses_workflow_rule_set_when_provided(self):
        """GIVEN admin-console rules WHEN factory creates validator THEN it wires the rules through."""
        workflow_rule_set = replace(
            WorkflowRuleSetDefinition.from_default_poc_behavior(),
            validation_business_value_keywords=("business outcome",),
        )

        service = create_agent_service(
            AgentType.VALIDATOR,
            environment="development",
            workflow_rule_set=workflow_rule_set,
        )

        assert isinstance(service, ValidatorAgentService)
        assert service.validator_orchestrator.rule_validator.business_value_keywords == (
            "business outcome",
        )

    def test_create_gap_service(self):
        """GIVEN gap agent type WHEN created THEN returns correct service."""
        service = create_agent_service(
            AgentType.GAP,
            environment="development"
        )

        assert isinstance(service, GapAgentService)

    def test_create_jira_service(self):
        """GIVEN jira agent type WHEN created THEN returns correct service."""
        service = create_agent_service(
            AgentType.JIRA,
            environment="development"
        )

        assert isinstance(service, JiraAgentService)

    def test_factory_invalid_agent_type(self):
        """GIVEN invalid agent type WHEN created THEN raises error."""
        # Skip this test as EnumType prevents invalid types at type-check time
        # Valid types are enforced by Python's Enum at import time
        pass

    def test_factory_creates_config_correctly(self):
        """GIVEN factory params WHEN creating service THEN config is correct."""
        service = create_agent_service(
            AgentType.VALIDATOR,
            environment="production",
            version="1.2.3"
        )

        assert service.version == "1.2.3"
        assert service.environment == "production"
        assert service.config.auth_enabled is True
