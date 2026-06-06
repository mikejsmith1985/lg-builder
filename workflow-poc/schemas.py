"""
Pydantic schemas for the SDLC Intake & Validation workflow.

This module defines the shared data contracts used across all agents (Intake, Validator,
Gap, and Jira Creation) to ensure consistent state management and type safety throughout
the workflow orchestration pipeline.
"""

from pydantic import BaseModel, Field, ConfigDict
from typing import List, Optional, Dict, Any
from enum import Enum


class WorkflowStatus(str, Enum):
    """Enumeration of possible workflow states throughout the ticket lifecycle."""
    INTAKE = "INTAKE"
    NORMALIZING = "NORMALIZING"
    VALIDATING = "VALIDATING"
    NOT_READY = "NOT_READY"
    WAITING_PO_INPUT = "WAITING_PO_INPUT"
    READY = "READY"
    CREATING_JIRA = "CREATING_JIRA"
    COMPLETED = "COMPLETED"
    # Terminal state reached when the clarification budget is exhausted without the
    # ticket meeting the Definition of Ready — the request is parked for senior/human
    # review instead of looping the Product Owner forever.
    BLOCKED = "BLOCKED"
    ERROR = "ERROR"
    # ── Build workflow states ──
    ASSIGNED = "ASSIGNED"
    AI_PLANNING = "AI_PLANNING"
    WAITING_DEV = "WAITING_DEV"
    WAITING_PR_REVIEW = "WAITING_PR_REVIEW"
    DEPLOYING = "DEPLOYING"
    # Terminal state for the SDLC ticket: deploy succeeded and the ticket is done. The build graph
    # ends at DEPLOYING (deploy in progress); the runner stamps DEPLOYED once it finalizes the
    # ticket (Jira → Done), so the pipeline can show "complete" rather than a perpetual "deploying".
    DEPLOYED = "DEPLOYED"
    # ── Production workflow states ──
    VERIFYING_PRODUCTION = "VERIFYING_PRODUCTION"
    MONITORING = "MONITORING"
    ENHANCEMENT_FLAGGED = "ENHANCEMENT_FLAGGED"
    PRODUCTION_COMPLETE = "PRODUCTION_COMPLETE"


class DefinitionOfReadyCriteria(BaseModel):
    """
    Evaluation of a single Definition of Ready criterion.

    Tracks whether a specific DoR requirement is satisfied and why.
    """
    criterion_name: str = Field(
        ...,
        description="Name of the DoR criterion (e.g., 'Business Value')"
    )
    is_satisfied: bool = Field(
        ...,
        description="Whether this criterion is met"
    )
    details: str = Field(
        default="",
        description="Explanation of why this criterion is satisfied or not"
    )


class ValidationResult(BaseModel):
    """
    Output schema for the Requirements Validator Agent.

    Captures the readiness decision and justification to guide downstream routing.
    """
    is_ready: bool = Field(
        ...,
        description="Whether the ticket meets Definition of Ready"
    )
    business_value_found: bool = Field(
        ...,
        description="Whether business value is clearly stated"
    )
    user_persona_identified: bool = Field(
        default=False,
        description="Whether a user persona is identified"
    )
    acceptance_criteria_explicit: bool = Field(
        default=False,
        description="Whether acceptance criteria are explicit and testable"
    )
    system_constraints_identified: bool = Field(
        default=False,
        description="Whether downstream system constraints are identified when relevant"
    )
    missing_criteria: List[str] = Field(
        default_factory=list,
        description="List of specific missing or incomplete DoR elements"
    )
    justification: str = Field(
        ...,
        description="Detailed explanation of the readiness decision"
    )
    criteria_details: List[DefinitionOfReadyCriteria] = Field(
        default_factory=list,
        description="Detailed evaluation of each DoR criterion"
    )


class GapQuestion(BaseModel):
    """
    Structured representation of a single gap analysis question.

    Designed for Product Owner interaction to clarify incomplete requirements.
    """
    question_text: str = Field(
        ...,
        description="The clarification question for the Product Owner"
    )
    related_criterion: str = Field(
        default="",
        description="Which DoR criterion this question addresses"
    )
    priority: int = Field(
        default=1,
        ge=1,
        le=4,
        description="Priority ranking (1 = highest)"
    )


class GapAnalysisResult(BaseModel):
    """
    Output schema for the Requirements Gap Agent.

    Produces concise, targeted clarification questions when requirements are incomplete.
    """
    has_gaps: bool = Field(
        ...,
        description="Whether gaps were identified"
    )
    questions: List[GapQuestion] = Field(
        default_factory=list,
        description="Clarification questions (max 4)"
    )
    summary: str = Field(
        default="",
        description="Brief summary of the gaps identified"
    )


class NormalizedTicketData(BaseModel):
    """
    Standardized representation of intake data.

    Produced by the Intake Agent, removing UI boilerplate and normalizing data structure.
    """
    title: str = Field(
        ...,
        description="Normalized ticket title"
    )
    description: str = Field(
        ...,
        description="Normalized ticket description"
    )
    priority: Optional[str] = Field(
        default=None,
        description="Priority level if provided (High, Medium, Low)"
    )
    category: Optional[str] = Field(
        default=None,
        description="Business category or domain"
    )
    requester_name: Optional[str] = Field(
        default=None,
        description="Name of the person who submitted the ticket"
    )
    requester_role: Optional[str] = Field(
        default=None,
        description="Role or department of the requester"
    )
    additional_metadata: Dict[str, Any] = Field(
        default_factory=dict,
        description="Any other relevant normalized metadata"
    )


class JiraContent(BaseModel):
    """
    Structured Jira ticket content.

    Produced by the Jira Creation Agent for direct ingestion into Jira.
    """
    summary: str = Field(
        ...,
        description="Concise, descriptive Jira issue title (max 255 chars)"
    )
    business_context: str = Field(
        ...,
        description="Business impact statement and rationale"
    )
    user_story: str = Field(
        ...,
        description="User story in format: As a <persona> I want to <action> so that <benefit>"
    )
    technical_scope: List[str] = Field(
        default_factory=list,
        description="Specific components, systems, or data structures involved"
    )
    constraints: List[str] = Field(
        default_factory=list,
        description="Known constraints and integrations"
    )
    acceptance_criteria: List[str] = Field(
        default_factory=list,
        description="Clear, testable acceptance criteria"
    )
    edge_cases: List[str] = Field(
        default_factory=list,
        description="Out-of-scope items and special handling requirements"
    )
    markdown_body: Optional[str] = Field(
        default=None,
        description="Pre-formatted Jira markdown ready for creation"
    )


class TicketState(BaseModel):
    """
    Central state container for the SDLC Intake & Validation workflow.

    This model maintains all data and status for a ticket as it progresses through
    intake, validation, gap analysis, and Jira creation. All agents share this contract.
    """

    # ── Intake Phase ──
    ticket_id: str = Field(
        ...,
        description="Original ServiceNow ticket ID or unique identifier"
    )
    raw_title: str = Field(
        ...,
        description="Original ticket title as provided by requester"
    )
    raw_description: str = Field(
        ...,
        description="Original ticket description with all boilerplate"
    )
    source_system: str = Field(
        default="ServiceNow",
        description="Source system (ServiceNow, Jira, etc.)"
    )
    received_timestamp: Optional[str] = Field(
        default=None,
        description="ISO 8601 timestamp when ticket was received"
    )

    # ── Normalization Phase ──
    normalized_data: Optional[NormalizedTicketData] = Field(
        default=None,
        description="Cleaned and structured ticket data from Intake Agent"
    )

    # ── Validation Phase ──
    is_ready: bool = Field(
        default=False,
        description="Whether ticket meets Definition of Ready"
    )
    validation_result: Optional[ValidationResult] = Field(
        default=None,
        description="Detailed validation outcome from Validator Agent"
    )
    validation_timestamp: Optional[str] = Field(
        default=None,
        description="ISO 8601 timestamp of validation check"
    )

    # ── Gap Analysis Phase ──
    missing_requirements: List[str] = Field(
        default_factory=list,
        description="High-level missing requirement elements"
    )
    gap_analysis: Optional[GapAnalysisResult] = Field(
        default=None,
        description="Structured clarification questions from Gap Agent"
    )

    # ── Human-in-the-Loop Phase ──
    po_questions: List[str] = Field(
        default_factory=list,
        description="Clarification questions sent to Product Owner"
    )
    po_responses: Optional[str] = Field(
        default=None,
        description="Product Owner answers to clarification questions"
    )
    po_response_timestamp: Optional[str] = Field(
        default=None,
        description="ISO 8601 timestamp of PO response"
    )
    clarification_round: int = Field(
        default=0,
        description=(
            "How many Product Owner clarification cycles this ticket has completed. "
            "Incremented on each HITL resume; used to bound the clarify→validate loop so "
            "an unsatisfiable ticket is parked for review rather than re-questioned forever."
        )
    )

    # ── Jira Creation Phase ──
    jira_content: Optional[JiraContent] = Field(
        default=None,
        description="Formatted Jira content ready for creation"
    )
    jira_issue_id: Optional[str] = Field(
        default=None,
        description="Created Jira issue ID (e.g., PROJ-1234)"
    )
    jira_issue_url: Optional[str] = Field(
        default=None,
        description="URL to the created Jira issue"
    )
    jira_creation_timestamp: Optional[str] = Field(
        default=None,
        description="ISO 8601 timestamp when Jira issue was created"
    )
    servicenow_writeback_timestamp: Optional[str] = Field(
        default=None,
        description="ISO 8601 timestamp when the ServiceNow source ticket was updated after DOR passed"
    )
    servicenow_writeback_error: Optional[str] = Field(
        default=None,
        description="Write-back failure captured without rolling back Jira creation"
    )

    # ── Composable Action Refs ──
    created_refs: Dict[str, Dict[str, Any]] = Field(
        default_factory=dict,
        description=(
            "Artifacts created by Create action steps, keyed by connector (jira/github/servicenow). "
            "Each entry holds the created key/url (e.g. {'key': 'PROJ-1', 'url': '...'}) so a later "
            "Writeback or Close action for the same connector can find what an earlier Create made — "
            "shared-state data flow with no expression language. Last write wins per connector."
        )
    )

    # ── Workflow Tracking ──
    workflow_status: WorkflowStatus = Field(
        default=WorkflowStatus.INTAKE,
        description="Current stage in the workflow"
    )
    is_escalated: bool = Field(
        default=False,
        description="Whether ticket requires manual escalation"
    )
    escalation_reason: Optional[str] = Field(
        default=None,
        description="Reason for escalation if applicable"
    )

    # ── Error Tracking ──
    error_message: Optional[str] = Field(
        default=None,
        description="Error message if workflow encounters an issue"
    )
    error_phase: Optional[str] = Field(
        default=None,
        description="Phase where error occurred"
    )

    # ── Audit Trail ──
    created_timestamp: str = Field(
        ...,
        description="ISO 8601 timestamp when TicketState was created"
    )
    updated_timestamp: str = Field(
        ...,
        description="ISO 8601 timestamp of last update"
    )
    audit_log: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Chronological log of all state transitions and decisions"
    )

    model_config = ConfigDict(use_enum_values=True)


# ── Build & Production workflow models ────────────────────────────────────────


class ImplementationPlan(BaseModel):
    """
    Structured implementation brief generated by the AI Planning agent.

    Produced from a Jira story and handed to the assigned developer so they have
    a concrete, developer-actionable plan before writing a single line of code.
    """
    summary: str
    approach: str
    task_breakdown: List[str]
    technical_notes: List[str]
    suggested_test_cases: List[str]
    estimated_complexity: Optional[str] = None  # "low" | "medium" | "high"
    generated_timestamp: Optional[str] = None


class BuildState(BaseModel):
    """
    Central state container for the AI-Augmented Build Workflow.

    Tracks a Jira ticket from developer assignment through PR review and
    into the deployment hand-off. Mirrors the TicketState pattern used by the
    intake pipeline so the admin console can render both lifecycles uniformly.
    """
    build_run_id: str
    intake_ticket_id: str
    jira_issue_id: str
    jira_issue_url: Optional[str] = None
    assigned_developer: Optional[str] = None
    assigned_timestamp: Optional[str] = None
    implementation_plan: Optional[ImplementationPlan] = None
    plan_generated_timestamp: Optional[str] = None
    pr_url: Optional[str] = None
    pr_submitted_timestamp: Optional[str] = None
    pr_review_decision: Optional[str] = None  # "approve" | "reject_code" | "reject_requirements"
    pr_reviewer: Optional[str] = None
    pr_review_timestamp: Optional[str] = None
    pr_review_notes: Optional[str] = None
    merge_timestamp: Optional[str] = None
    deploy_event_id: Optional[str] = None
    workflow_status: WorkflowStatus = WorkflowStatus.ASSIGNED
    error_message: Optional[str] = None
    error_phase: Optional[str] = None
    created_timestamp: str
    updated_timestamp: str
    audit_log: List[Dict[str, Any]] = Field(default_factory=list)
    model_config = ConfigDict(use_enum_values=True)


class ProductionState(BaseModel):
    """
    Central state container for the Production Verification & Monitoring Workflow.

    Captures everything that happens after a build run reaches DEPLOYING status:
    human verification, automated defect scanning, and enhancement signal capture.
    """
    production_run_id: str
    build_run_id: str
    jira_issue_id: str
    jira_issue_url: Optional[str] = None
    deployed_version: Optional[str] = None
    deployed_environment: str = "production"
    deployment_timestamp: Optional[str] = None
    verification_decision: Optional[str] = None  # "verified" | "issue_found"
    verifier_name: Optional[str] = None
    verification_timestamp: Optional[str] = None
    verification_notes: Optional[str] = None
    defects_detected: List[Dict[str, Any]] = Field(default_factory=list)
    spawned_intake_run_ids: List[str] = Field(default_factory=list)
    enhancement_signals: List[Dict[str, Any]] = Field(default_factory=list)
    workflow_status: WorkflowStatus = WorkflowStatus.VERIFYING_PRODUCTION
    error_message: Optional[str] = None
    error_phase: Optional[str] = None
    created_timestamp: str
    updated_timestamp: str
    audit_log: List[Dict[str, Any]] = Field(default_factory=list)
    model_config = ConfigDict(use_enum_values=True)


# Agent Input/Output Contracts
class IntakeAgentInput(BaseModel):
    """Input contract for Intake Agent."""
    ticket_id: str = Field(..., description="ServiceNow ticket ID")
    fetch_raw_data: bool = Field(default=True, description="Whether to fetch from source")


class IntakeAgentOutput(BaseModel):
    """Output contract for Intake Agent."""
    normalized_data: NormalizedTicketData
    success: bool
    error_message: Optional[str] = None


class ValidatorAgentInput(BaseModel):
    """Input contract for Validator Agent."""
    raw_title: str
    raw_description: str
    normalized_data: Optional[NormalizedTicketData] = None


class ValidatorAgentOutput(BaseModel):
    """Output contract for Validator Agent."""
    validation_result: ValidationResult
    success: bool


class GapAgentInput(BaseModel):
    """Input contract for Gap Agent."""
    ticket_title: str
    ticket_description: str
    missing_criteria: List[str]
    normalized_data: Optional[NormalizedTicketData] = None


class GapAgentOutput(BaseModel):
    """Output contract for Gap Agent."""
    gap_analysis: GapAnalysisResult
    success: bool


class JiraAgentInput(BaseModel):
    """Input contract for Jira Agent."""
    normalized_data: NormalizedTicketData
    validation_result: ValidationResult
    po_responses: Optional[str] = None


class JiraAgentOutput(BaseModel):
    """Output contract for Jira Agent."""
    jira_content: JiraContent
    success: bool
    error_message: Optional[str] = None
