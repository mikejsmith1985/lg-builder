"""
Unit tests for the SDLC Intake & Validation workflow schemas.

Tests validate that all Pydantic models properly enforce type contracts,
field constraints, and support the full agent workflow lifecycle.
"""

import pytest
from datetime import datetime, timezone
from schemas import (
    WorkflowStatus,
    DefinitionOfReadyCriteria,
    ValidationResult,
    GapQuestion,
    GapAnalysisResult,
    NormalizedTicketData,
    JiraContent,
    TicketState,
    IntakeAgentInput,
    IntakeAgentOutput,
    ValidatorAgentInput,
    ValidatorAgentOutput,
    GapAgentInput,
    GapAgentOutput,
    JiraAgentInput,
    JiraAgentOutput,
)


class TestWorkflowStatus:
    """Tests for WorkflowStatus enum."""

    def test_has_all_required_states(self):
        """GIVEN workflow status enum WHEN inspecting values THEN all states are present."""
        expected_states = {
            # Intake pipeline states
            "INTAKE", "NORMALIZING", "VALIDATING", "NOT_READY",
            "WAITING_PO_INPUT", "READY", "CREATING_JIRA", "COMPLETED", "BLOCKED", "ERROR",
            # Build workflow states (issue #28 Phase 1)
            "ASSIGNED", "AI_PLANNING", "WAITING_DEV", "WAITING_PR_REVIEW", "DEPLOYING",
            # Production workflow states (issue #28 Phase 1)
            "VERIFYING_PRODUCTION", "MONITORING", "ENHANCEMENT_FLAGGED", "PRODUCTION_COMPLETE",
        }
        actual_states = {state.value for state in WorkflowStatus}
        assert actual_states == expected_states


class TestDefinitionOfReadyCriteria:
    """Tests for DefinitionOfReadyCriteria model."""

    def test_create_satisfied_criterion(self):
        """GIVEN criterion input WHEN satisfied THEN model creates successfully."""
        criterion = DefinitionOfReadyCriteria(
            criterion_name="Business Value",
            is_satisfied=True,
            details="Clear ROI statement provided"
        )
        assert criterion.criterion_name == "Business Value"
        assert criterion.is_satisfied is True
        assert criterion.details == "Clear ROI statement provided"

    def test_create_unsatisfied_criterion(self):
        """GIVEN criterion input WHEN not satisfied THEN model captures details."""
        criterion = DefinitionOfReadyCriteria(
            criterion_name="User Persona",
            is_satisfied=False,
            details="No specific user persona mentioned"
        )
        assert criterion.is_satisfied is False

    def test_criterion_allows_empty_details(self):
        """GIVEN criterion WHEN details not provided THEN defaults to empty string."""
        criterion = DefinitionOfReadyCriteria(
            criterion_name="Acceptance Criteria",
            is_satisfied=True
        )
        assert criterion.details == ""


class TestValidationResult:
    """Tests for ValidationResult model from Validator Agent output."""

    def test_create_ready_validation(self):
        """GIVEN complete ticket WHEN validated THEN produces ready result."""
        validation = ValidationResult(
            is_ready=True,
            business_value_found=True,
            user_persona_identified=True,
            acceptance_criteria_explicit=True,
            system_constraints_identified=True,
            missing_criteria=[],
            justification="All DoR criteria met. Ticket ready for implementation.",
        )
        assert validation.is_ready is True
        assert len(validation.missing_criteria) == 0

    def test_create_not_ready_validation(self):
        """GIVEN incomplete ticket WHEN validated THEN produces not-ready result."""
        validation = ValidationResult(
            is_ready=False,
            business_value_found=False,
            user_persona_identified=False,
            acceptance_criteria_explicit=False,
            missing_criteria=["Business Value", "User Persona", "Acceptance Criteria"],
            justification="Ticket lacks critical DoR elements.",
        )
        assert validation.is_ready is False
        assert len(validation.missing_criteria) == 3

    def test_validation_with_detailed_criteria(self):
        """GIVEN validation WHEN detailed criteria provided THEN model captures all."""
        validation = ValidationResult(
            is_ready=False,
            business_value_found=False,
            missing_criteria=["Business Value"],
            justification="Missing business value",
            criteria_details=[
                DefinitionOfReadyCriteria(
                    criterion_name="Business Value",
                    is_satisfied=False,
                    details="No impact statement provided"
                )
            ]
        )
        assert len(validation.criteria_details) == 1
        assert validation.criteria_details[0].is_satisfied is False


class TestGapQuestion:
    """Tests for GapQuestion model from Gap Agent."""

    def test_create_gap_question(self):
        """GIVEN gap identified WHEN question generated THEN model captures properly."""
        question = GapQuestion(
            question_text="Which business processes will this feature impact?",
            related_criterion="Business Value",
            priority=1
        )
        assert question.question_text is not None
        assert question.priority == 1

    def test_gap_question_priority_constraint(self):
        """GIVEN gap question WHEN priority invalid THEN validation fails."""
        with pytest.raises(ValueError):
            GapQuestion(
                question_text="Test?",
                priority=5  # Invalid: max is 4
            )

    def test_gap_question_priority_bounds(self):
        """GIVEN gap question WHEN priority at boundaries THEN accepts 1 and 4."""
        q1 = GapQuestion(question_text="Q1?", priority=1)
        q4 = GapQuestion(question_text="Q4?", priority=4)
        assert q1.priority == 1
        assert q4.priority == 4


class TestGapAnalysisResult:
    """Tests for GapAnalysisResult model from Gap Agent output."""

    def test_create_with_gaps(self):
        """GIVEN incomplete ticket WHEN gap analysis run THEN produces questions."""
        gaps = GapAnalysisResult(
            has_gaps=True,
            questions=[
                GapQuestion(
                    question_text="Who are the primary users?",
                    related_criterion="User Persona",
                    priority=1
                ),
                GapQuestion(
                    question_text="What is the business ROI?",
                    related_criterion="Business Value",
                    priority=2
                ),
            ],
            summary="Two key clarifications needed"
        )
        assert gaps.has_gaps is True
        assert len(gaps.questions) == 2

    def test_create_without_gaps(self):
        """GIVEN complete ticket WHEN gap analysis run THEN no questions generated."""
        gaps = GapAnalysisResult(
            has_gaps=False,
            questions=[],
            summary="Ticket is complete"
        )
        assert gaps.has_gaps is False
        assert len(gaps.questions) == 0

    def test_gap_analysis_max_four_questions(self):
        """GIVEN gap agent WHEN questions generated THEN limit enforced at 4."""
        questions = [
            GapQuestion(question_text=f"Q{i}?", priority=i)
            for i in range(1, 5)
        ]
        gaps = GapAnalysisResult(has_gaps=True, questions=questions)
        assert len(gaps.questions) == 4


class TestNormalizedTicketData:
    """Tests for NormalizedTicketData from Intake Agent output."""

    def test_create_basic_normalized_data(self):
        """GIVEN raw ticket WHEN normalized THEN produces clean structure."""
        normalized = NormalizedTicketData(
            title="Add multi-factor authentication",
            description="Users need MFA for enhanced security",
            priority="High",
            category="Security",
        )
        assert normalized.title == "Add multi-factor authentication"
        assert normalized.priority == "High"

    def test_normalized_data_with_requester_info(self):
        """GIVEN intake data WHEN requester info provided THEN captures correctly."""
        normalized = NormalizedTicketData(
            title="Feature request",
            description="Description",
            requester_name="John Doe",
            requester_role="Product Manager"
        )
        assert normalized.requester_name == "John Doe"

    def test_normalized_data_with_metadata(self):
        """GIVEN intake data WHEN additional metadata provided THEN stores in dict."""
        normalized = NormalizedTicketData(
            title="Test",
            description="Test",
            additional_metadata={
                "department": "Engineering",
                "budget_allocated": 50000
            }
        )
        assert normalized.additional_metadata["department"] == "Engineering"
        assert normalized.additional_metadata["budget_allocated"] == 50000


class TestJiraContent:
    """Tests for JiraContent from Jira Creation Agent output."""

    def test_create_complete_jira_content(self):
        """GIVEN validated requirements WHEN formatted for Jira THEN all sections present."""
        jira = JiraContent(
            summary="Implement user authentication",
            business_context="Secure user access required for compliance",
            user_story="As a user I want to authenticate so that my data is secure",
            technical_scope=["OAuth2", "JWT", "Database"],
            constraints=["Must support existing LDAP"],
            acceptance_criteria=[
                "Users can login with OAuth",
                "JWT token expires after 1 hour"
            ],
            edge_cases=[
                "Legacy users without OAuth support",
                "Rate limiting on auth endpoint"
            ]
        )
        assert jira.summary is not None
        assert len(jira.acceptance_criteria) == 2

    def test_jira_content_with_markdown_body(self):
        """GIVEN jira content WHEN markdown body provided THEN stored for direct use."""
        jira = JiraContent(
            summary="Test",
            business_context="Context",
            user_story="Story",
            markdown_body="# Jira Issue\n\nFormatted content ready to paste"
        )
        assert "# Jira Issue" in jira.markdown_body


class TestTicketState:
    """Tests for TicketState - central workflow state container."""

    def test_create_ticket_state_initial(self):
        """GIVEN new ticket WHEN TicketState created THEN initializes correctly."""
        current_time = datetime.now(timezone.utc).isoformat()
        ticket = TicketState(
            ticket_id="SNOW-12345",
            raw_title="User Authentication",
            raw_description="We need a way for users to securely log in",
            created_timestamp=current_time,
            updated_timestamp=current_time,
        )
        assert ticket.ticket_id == "SNOW-12345"
        assert ticket.workflow_status == WorkflowStatus.INTAKE
        assert ticket.is_ready is False

    def test_ticket_state_transitions_through_workflow(self):
        """GIVEN ticket state WHEN transitioning phases THEN status updates correctly."""
        current_time = datetime.now(timezone.utc).isoformat()
        ticket = TicketState(
            ticket_id="SNOW-1",
            raw_title="Test",
            raw_description="Test",
            created_timestamp=current_time,
            updated_timestamp=current_time,
        )

        # Transition to validation
        ticket.workflow_status = WorkflowStatus.VALIDATING
        assert ticket.workflow_status == WorkflowStatus.VALIDATING

        # Add validation result and mark ready
        ticket.is_ready = True
        ticket.workflow_status = WorkflowStatus.READY
        assert ticket.is_ready is True
        assert ticket.workflow_status == WorkflowStatus.READY

    def test_ticket_state_with_normalized_data(self):
        """GIVEN ticket after intake WHEN normalized data added THEN accessible."""
        current_time = datetime.now(timezone.utc).isoformat()
        normalized = NormalizedTicketData(
            title="Normalized",
            description="Normalized description"
        )
        ticket = TicketState(
            ticket_id="SNOW-1",
            raw_title="Raw",
            raw_description="Raw",
            normalized_data=normalized,
            created_timestamp=current_time,
            updated_timestamp=current_time,
        )
        assert ticket.normalized_data.title == "Normalized"

    def test_ticket_state_with_validation_result(self):
        """GIVEN ticket after validation WHEN result added THEN state reflects."""
        current_time = datetime.now(timezone.utc).isoformat()
        validation = ValidationResult(
            is_ready=True,
            business_value_found=True,
            missing_criteria=[],
            justification="Ready for development"
        )
        ticket = TicketState(
            ticket_id="SNOW-1",
            raw_title="Test",
            raw_description="Test",
            is_ready=True,
            validation_result=validation,
            validation_timestamp=current_time,
            created_timestamp=current_time,
            updated_timestamp=current_time,
        )
        assert ticket.validation_result.is_ready is True

    def test_ticket_state_with_gap_analysis(self):
        """GIVEN incomplete ticket WHEN gap analysis done THEN questions stored."""
        current_time = datetime.now(timezone.utc).isoformat()
        gaps = GapAnalysisResult(
            has_gaps=True,
            questions=[
                GapQuestion(question_text="Who are the users?", priority=1)
            ]
        )
        ticket = TicketState(
            ticket_id="SNOW-1",
            raw_title="Test",
            raw_description="Test",
            gap_analysis=gaps,
            missing_requirements=["User Persona"],
            created_timestamp=current_time,
            updated_timestamp=current_time,
        )
        assert len(ticket.gap_analysis.questions) == 1
        assert "User Persona" in ticket.missing_requirements

    def test_ticket_state_with_jira_output(self):
        """GIVEN ready ticket WHEN Jira created THEN issue tracked in state."""
        current_time = datetime.now(timezone.utc).isoformat()
        jira_content = JiraContent(
            summary="Authentication",
            business_context="Secure access",
            user_story="As user..."
        )
        ticket = TicketState(
            ticket_id="SNOW-1",
            raw_title="Test",
            raw_description="Test",
            jira_content=jira_content,
            jira_issue_id="PROJ-123",
            jira_issue_url="https://jira.example.com/browse/PROJ-123",
            jira_creation_timestamp=current_time,
            workflow_status=WorkflowStatus.COMPLETED,
            created_timestamp=current_time,
            updated_timestamp=current_time,
        )
        assert ticket.jira_issue_id == "PROJ-123"
        assert ticket.workflow_status == WorkflowStatus.COMPLETED

    def test_ticket_state_error_tracking(self):
        """GIVEN failed workflow WHEN error occurs THEN captured in state."""
        current_time = datetime.now(timezone.utc).isoformat()
        ticket = TicketState(
            ticket_id="SNOW-1",
            raw_title="Test",
            raw_description="Test",
            workflow_status=WorkflowStatus.ERROR,
            error_message="ServiceNow API timeout",
            error_phase="INTAKE",
            created_timestamp=current_time,
            updated_timestamp=current_time,
        )
        assert ticket.workflow_status == WorkflowStatus.ERROR
        assert ticket.error_phase == "INTAKE"

    def test_ticket_state_audit_log(self):
        """GIVEN ticket transitions WHEN audit log tracked THEN all events recorded."""
        current_time = datetime.now(timezone.utc).isoformat()
        ticket = TicketState(
            ticket_id="SNOW-1",
            raw_title="Test",
            raw_description="Test",
            created_timestamp=current_time,
            updated_timestamp=current_time,
        )

        # Simulate audit trail
        ticket.audit_log.append({
            "timestamp": current_time,
            "event": "created",
            "phase": "INTAKE"
        })
        ticket.audit_log.append({
            "timestamp": current_time,
            "event": "normalized",
            "phase": "INTAKE"
        })

        assert len(ticket.audit_log) == 2


class TestAgentInputOutputContracts:
    """Tests for agent input/output contracts."""

    def test_intake_agent_input(self):
        """GIVEN intake request WHEN input contract used THEN validates correctly."""
        intake_input = IntakeAgentInput(ticket_id="SNOW-123")
        assert intake_input.ticket_id == "SNOW-123"
        assert intake_input.fetch_raw_data is True

    def test_intake_agent_output(self):
        """GIVEN intake processing WHEN output contract used THEN captures result."""
        normalized = NormalizedTicketData(title="T", description="D")
        output = IntakeAgentOutput(
            normalized_data=normalized,
            success=True
        )
        assert output.success is True

    def test_validator_agent_input(self):
        """GIVEN validation request WHEN input contract used THEN validates."""
        validator_input = ValidatorAgentInput(
            raw_title="Title",
            raw_description="Description"
        )
        assert validator_input.raw_title == "Title"

    def test_validator_agent_output(self):
        """GIVEN validation WHEN output contract used THEN captures result."""
        validation = ValidationResult(
            is_ready=True,
            business_value_found=True,
            missing_criteria=[],
            justification="Ready"
        )
        output = ValidatorAgentOutput(
            validation_result=validation,
            success=True
        )
        assert output.success is True

    def test_gap_agent_input(self):
        """GIVEN gap analysis request WHEN input contract used THEN validates."""
        gap_input = GapAgentInput(
            ticket_title="Title",
            ticket_description="Description",
            missing_criteria=["Business Value"]
        )
        assert len(gap_input.missing_criteria) == 1

    def test_gap_agent_output(self):
        """GIVEN gap analysis WHEN output contract used THEN captures questions."""
        gaps = GapAnalysisResult(
            has_gaps=True,
            questions=[]
        )
        output = GapAgentOutput(
            gap_analysis=gaps,
            success=True
        )
        assert output.success is True

    def test_jira_agent_input(self):
        """GIVEN Jira creation request WHEN input contract used THEN validates."""
        normalized = NormalizedTicketData(title="T", description="D")
        validation = ValidationResult(
            is_ready=True,
            business_value_found=True,
            missing_criteria=[],
            justification="Ready"
        )
        jira_input = JiraAgentInput(
            normalized_data=normalized,
            validation_result=validation
        )
        assert jira_input.normalized_data.title == "T"

    def test_jira_agent_output(self):
        """GIVEN Jira creation WHEN output contract used THEN captures issue."""
        jira_content = JiraContent(
            summary="Summary",
            business_context="Context",
            user_story="Story"
        )
        output = JiraAgentOutput(
            jira_content=jira_content,
            success=True
        )
        assert output.success is True


class TestSchemaIntegration:
    """Integration tests for schema usage across the workflow."""

    def test_complete_workflow_ready_path(self):
        """GIVEN ticket WHEN flows through complete ready path THEN all data preserved."""
        current_time = datetime.now(timezone.utc).isoformat()

        # Step 1: Create initial ticket
        ticket = TicketState(
            ticket_id="SNOW-999",
            raw_title="Implement user auth",
            raw_description="Users need secure login...",
            source_system="ServiceNow",
            received_timestamp=current_time,
            created_timestamp=current_time,
            updated_timestamp=current_time,
        )

        # Step 2: Intake normalizes
        ticket.normalized_data = NormalizedTicketData(
            title="Implement user authentication",
            description="Users need secure login capability",
            priority="High"
        )
        ticket.workflow_status = WorkflowStatus.VALIDATING

        # Step 3: Validation succeeds
        ticket.validation_result = ValidationResult(
            is_ready=True,
            business_value_found=True,
            user_persona_identified=True,
            acceptance_criteria_explicit=True,
            missing_criteria=[],
            justification="All DoR criteria satisfied"
        )
        ticket.is_ready = True
        ticket.workflow_status = WorkflowStatus.READY

        # Step 4: Create Jira
        ticket.jira_content = JiraContent(
            summary="Implement user authentication",
            business_context="Enhance security",
            user_story="As a user I want to authenticate",
            acceptance_criteria=["Users can login", "Session persists"]
        )
        ticket.jira_issue_id = "AUTH-42"
        ticket.workflow_status = WorkflowStatus.COMPLETED

        # Verify complete state
        assert ticket.ticket_id == "SNOW-999"
        assert ticket.is_ready is True
        assert ticket.jira_issue_id == "AUTH-42"
        assert ticket.workflow_status == WorkflowStatus.COMPLETED

    def test_complete_workflow_not_ready_path(self):
        """GIVEN incomplete ticket WHEN flows through not-ready path THEN gaps identified."""
        current_time = datetime.now(timezone.utc).isoformat()

        # Step 1: Initial ticket
        ticket = TicketState(
            ticket_id="SNOW-888",
            raw_title="Update dashboard",
            raw_description="Need UI changes",
            created_timestamp=current_time,
            updated_timestamp=current_time,
        )

        # Step 2: Validation fails
        ticket.validation_result = ValidationResult(
            is_ready=False,
            business_value_found=False,
            user_persona_identified=False,
            missing_criteria=["Business Value", "User Persona"],
            justification="Critical details missing"
        )
        ticket.is_ready = False
        ticket.workflow_status = WorkflowStatus.NOT_READY

        # Step 3: Gap agent generates questions
        ticket.gap_analysis = GapAnalysisResult(
            has_gaps=True,
            questions=[
                GapQuestion(
                    question_text="What business problem does this solve?",
                    related_criterion="Business Value",
                    priority=1
                ),
                GapQuestion(
                    question_text="Who is the primary user?",
                    related_criterion="User Persona",
                    priority=2
                )
            ],
            summary="Need business context and user identification"
        )
        ticket.po_questions = [q.question_text for q in ticket.gap_analysis.questions]
        ticket.workflow_status = WorkflowStatus.WAITING_PO_INPUT

        # Verify pause point before PO response
        assert ticket.workflow_status == WorkflowStatus.WAITING_PO_INPUT
        assert len(ticket.po_questions) == 2

        # Step 4: PO responds
        ticket.po_responses = "Business problem: improve user onboarding. Users: new employees."
        ticket.workflow_status = WorkflowStatus.VALIDATING

        # Verify transition to re-validation
        assert ticket.po_responses is not None
        assert ticket.workflow_status == WorkflowStatus.VALIDATING
