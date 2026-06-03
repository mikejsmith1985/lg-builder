"""
Concrete implementations of agent services for each workflow phase.

These scaffold services implement the BaseAgentService interface for:
- IntakeAgentService
- ValidatorAgentService
- GapAgentService
- JiraAgentService

Each can be independently deployed as an Azure Function, App Service, or container.
"""

from typing import Dict, Any
import logging

from agent_service import (
    BaseAgentService,
    AgentServiceConfig,
    AgentType,
)
from admin_console_models import WorkflowRuleSetDefinition
from gap_logic import LlmGapQuestionGenerator, MAX_CLARIFICATION_QUESTIONS, RequirementsGapQuestionGenerator
from intake_logic import ServiceNowApiError, TicketContentNormalizer, ServiceNowTicketNotFoundError
from integration_adapters import (
    IntegrationModeError,
    JiraIntegrationAdapter,
    ServiceNowIntegrationAdapter,
)
from jira_integration import JiraApiError
from jira_logic import JiraStoryComposer
from llm_text_client import build_text_llm_client_from_environment
from llm_validation_client import build_validation_llm_client_from_environment
from validator_logic import RequirementsValidatorOrchestrator

logger = logging.getLogger(__name__)


class IntakeAgentService(BaseAgentService):
    """
    Service implementation for the Intake Agent.

    Responsible for:
    - Fetching raw tickets from ServiceNow
    - Normalizing payload structure
    - Removing UI boilerplate
    - Returning structured NormalizedTicketData
    """

    def __init__(self, config: AgentServiceConfig):
        """Initialize ServiceNow integration adapter for API fetch and normalization."""
        super().__init__(config)
        self.servicenow_adapter = ServiceNowIntegrationAdapter.create()
        self.normalizer = TicketContentNormalizer()

    async def process_request(self, request_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Process intake request to normalize ticket data.

        Expected input:
        {
            "ticket_id": "SNOW-12345",
            "fetch_raw_data": true
        }

        Returns:
        {
            "success": true,
            "normalized_data": {
                "title": "...",
                "description": "...",
                "priority": "...",
                ...
            }
        }

        Args:
            request_data: Intake request with ticket_id

        Returns:
            Normalized ticket data

        Raises:
            ValueError: If ticket_id is missing or invalid
        """
        # Validate required fields
        self.validate_request(request_data, ["ticket_id"])

        ticket_id = request_data.get("ticket_id")
        shouldFetchRawData = request_data.get("fetch_raw_data", True)
        raw_ticket_payload = request_data.get("raw_ticket_payload")

        try:
            logger.info(f"Processing intake for ticket {ticket_id}")

            # Load selected_fields / display_field_names:
            # 1. Caller may inject them via request_data (e.g. the runner passes per-issue-type config).
            # 2. Otherwise fall back to the first configured issue type in the admin store.
            _selected = request_data.get("selected_fields")
            _display = request_data.get("display_field_names")
            if _selected is None and _display is None:
                try:
                    from admin_console_store import AdminConsoleStore
                    _store = AdminConsoleStore()
                    _active_cfg = _store.get_active_config()
                    _sn_cfg = _active_cfg.servicenow if _active_cfg else None
                    if _sn_cfg and _sn_cfg.issue_types:
                        _first_it = _sn_cfg.issue_types[0]
                        _selected = list(_first_it.selected_fields) if _first_it.selected_fields else None
                        _display = list(_first_it.display_field_names) if _first_it.display_field_names else None
                except Exception:
                    _selected = None
                    _display = None

            if shouldFetchRawData:
                # Fetch raw payload then re-normalize with config-aware field selection.
                try:
                    from integration_adapters import create_service_now_record_client
                    _api_client = create_service_now_record_client()
                    _raw = _api_client.fetch_ticket(ticket_id)
                    normalized_data = self.normalizer.normalize_ticket(
                        _raw, selected_fields=_selected, display_field_names=_display
                    )
                except Exception:
                    # Fallback: use adapter's built-in fetch_and_normalize (no config awareness).
                    normalized_data = self.servicenow_adapter.fetch_and_normalize(ticket_id)
            else:
                if not raw_ticket_payload:
                    raise ValueError("raw_ticket_payload is required when fetch_raw_data is False")
                normalized_data = self.normalizer.normalize_ticket(
                    raw_ticket_payload, selected_fields=_selected, display_field_names=_display
                )

            logger.info(f"Successfully normalized ticket {ticket_id}")

            return {
                "success": True,
                "normalized_data": normalized_data,
                "ticket_id": ticket_id,
            }

        except (ServiceNowTicketNotFoundError, ServiceNowApiError, IntegrationModeError, ValueError) as error:
            logger.error(f"Intake processing failed for {ticket_id}: {error}")
            return {
                "success": False,
                "error_message": str(error),
                "ticket_id": ticket_id,
            }


class ValidatorAgentService(BaseAgentService):
    """
    Service implementation for the Validator Agent.

    Responsible for:
    - Enforcing Definition of Ready (DoR) criteria
    - Evaluating business value, user persona, acceptance criteria, system constraints
    - Returning validation decision and missing elements
    """

    def __init__(
        self,
        config: AgentServiceConfig,
        workflow_rule_set: WorkflowRuleSetDefinition | None = None,
        dor_llm_prompt: str | None = None,
        langfuse_client=None,
    ):
        """Initialize the validation orchestrator with semantic LLM judgment when configured.

        The LLM client is built from runtime config (the admin-selected provider/model), so
        Definition of Ready is judged by meaning using the operator's chosen low-tier model.
        When no model/key is configured the client is None and validation stays purely
        deterministic — no LLM call and no token cost.

        dor_llm_prompt overrides the default DoR evaluation system prompt so operators can
        customise the AI's criteria without touching code.
        langfuse_client enables per-call generation spans in Langfuse when provided.
        """
        super().__init__(config)
        self.validator_orchestrator = RequirementsValidatorOrchestrator(
            llm_client=build_validation_llm_client_from_environment(
                system_prompt_template=dor_llm_prompt or None,
                langfuse_client=langfuse_client,
            ),
            workflow_rule_set=workflow_rule_set,
        )

    async def process_request(self, request_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Process validation request against Definition of Ready.

        Expected input:
        {
            "raw_title": "...",
            "raw_description": "...",
            "normalized_data": {...}
        }

        Returns:
        {
            "success": true,
            "validation_result": {
                "is_ready": true/false,
                "business_value_found": true/false,
                "missing_criteria": [...],
                "justification": "..."
            }
        }

        Args:
            request_data: Validation request with ticket content

        Returns:
            Validation result with readiness decision

        Raises:
            ValueError: If required fields are missing
        """
        # Validate required fields
        self.validate_request(request_data, ["raw_title", "raw_description"])

        raw_title = request_data.get("raw_title")
        raw_description = request_data.get("raw_description")

        try:
            logger.info(f"Validating ticket: {raw_title}")

            normalized_data = request_data.get("normalized_data")
            validation_result_model = self.validator_orchestrator.validate_ticket(
                raw_title=raw_title,
                raw_description=raw_description,
                normalized_data=normalized_data,
            )

            validation_result = validation_result_model.model_dump()
            logger.info(f"Validation complete. Ready: {validation_result_model.is_ready}")

            return {
                "success": True,
                "validation_result": validation_result,
                "title": raw_title,
            }

        except Exception as error:
            logger.error(f"Validation failed: {error}")
            return {
                "success": False,
                "error_message": str(error),
            }


class GapAgentService(BaseAgentService):
    """
    Service implementation for the Gap Agent.

    Responsible for:
    - Analyzing missing requirements from validator
    - Generating clarification questions for Product Owner
    - Keeping questions concise and focused (max 4)
    """

    def __init__(
        self,
        config: AgentServiceConfig,
        workflow_rule_set: WorkflowRuleSetDefinition | None = None,
        gap_question_prompt: str | None = None,
        langfuse_client=None,
    ):
        """Initialize the gap-question generator.

        Uses LLM-based generation when a provider is configured so questions reflect
        the actual ticket content. Falls back to deterministic templates when no model
        is available so the service always produces output.

        gap_question_prompt overrides the default question-generation prompt so operators
        can tailor the style and focus of questions from the admin console.
        langfuse_client enables per-call generation spans in Langfuse when provided.
        """
        super().__init__(config)
        max_questions = workflow_rule_set.gap_max_questions if workflow_rule_set else MAX_CLARIFICATION_QUESTIONS
        llm_text_client = build_text_llm_client_from_environment(langfuse_client=langfuse_client)
        if llm_text_client is not None:
            self.gap_question_generator = LlmGapQuestionGenerator(
                llm_text_client=llm_text_client,
                max_questions=max_questions,
                template_fallback=RequirementsGapQuestionGenerator(workflow_rule_set=workflow_rule_set),
                question_prompt_template=gap_question_prompt or None,
            )
        else:
            self.gap_question_generator = RequirementsGapQuestionGenerator(
                workflow_rule_set=workflow_rule_set,
            )

    async def process_request(self, request_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Process gap analysis to generate clarification questions.

        Expected input:
        {
            "ticket_title": "...",
            "ticket_description": "...",
            "missing_criteria": ["Business Value", ...]
        }

        Returns:
        {
            "success": true,
            "gap_analysis": {
                "has_gaps": true,
                "questions": [
                    {
                        "question_text": "...",
                        "related_criterion": "...",
                        "priority": 1
                    }
                ],
                "summary": "..."
            }
        }

        Args:
            request_data: Gap analysis request with missing criteria

        Returns:
            Gap analysis with clarification questions

        Raises:
            ValueError: If required fields are missing
        """
        # Validate required fields
        self.validate_request(request_data, ["ticket_title", "missing_criteria"])

        ticket_title = request_data.get("ticket_title")
        ticket_description = request_data.get("ticket_description", "")
        missing_criteria = request_data.get("missing_criteria", [])
        # Conversation context for follow-up rounds: what was already asked and how the PO
        # responded, so the generator refines instead of repeating questions.
        prior_questions = request_data.get("prior_questions", [])
        prior_answers = request_data.get("prior_answers", "") or ""

        try:
            logger.info(f"Analyzing gaps for: {ticket_title}")

            clarification_questions = self.gap_question_generator.generate_questions(
                ticket_title=ticket_title,
                ticket_description=ticket_description,
                missing_criteria=missing_criteria,
                prior_questions=prior_questions,
                prior_answers=prior_answers,
            )
            structured_questions = []
            for question_index, question_text in enumerate(clarification_questions, start=1):
                related_criterion = (
                    missing_criteria[question_index - 1]
                    if question_index - 1 < len(missing_criteria)
                    else "General Clarification"
                )
                structured_questions.append(
                    {
                        "question_text": question_text,
                        "related_criterion": related_criterion,
                        "priority": question_index,
                    }
                )

            gap_analysis = {
                "has_gaps": len(clarification_questions) > 0,
                "questions": structured_questions,
                "questions_json_array": clarification_questions,
                "summary": (
                    f"Identified {len(missing_criteria)} gap(s) requiring clarification"
                    if missing_criteria else "No gaps identified"
                )
            }

            logger.info(f"Gap analysis complete. Questions: {len(clarification_questions)}")

            return {
                "success": True,
                "gap_analysis": gap_analysis,
                "title": ticket_title,
            }

        except Exception as error:
            logger.error(f"Gap analysis failed: {error}")
            return {
                "success": False,
                "error_message": str(error),
            }


class JiraAgentService(BaseAgentService):
    """
    Service implementation for the Jira Agent.

    Responsible for:
    - Converting validated requirements to Jira format
    - Formatting with standard Jira markdown
    - Creating issues with business context, user story, acceptance criteria
    """

    def __init__(self, config: AgentServiceConfig):
        """Initialize Jira integration adapter and story composer for structured output."""
        super().__init__(config)
        self.jira_story_composer = JiraStoryComposer()
        self.jira_adapter = JiraIntegrationAdapter.create()
        self.jira_issue_creator = None

    async def process_request(self, request_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Process Jira creation from validated requirements.

        Expected input:
        {
            "normalized_data": {...},
            "validation_result": {...},
            "po_responses": "..."  (optional)
        }

        Returns:
        {
            "success": true,
            "jira_content": {
                "summary": "...",
                "business_context": "...",
                "user_story": "...",
                "acceptance_criteria": [...],
                "markdown_body": "..."
            },
            "jira_issue_id": "PROJ-123"  (when created)
        }

        Args:
            request_data: Jira creation request with validated requirements

        Returns:
            Jira content and issue information

        Raises:
            ValueError: If required fields are missing
        """
        # Validate required fields
        self.validate_request(request_data, ["normalized_data", "validation_result"])

        normalized_data = request_data.get("normalized_data", {})
        validation_result = request_data.get("validation_result", {})
        po_responses = request_data.get("po_responses")
        should_create_issue = request_data.get("create_issue", True)
        project_key = request_data.get("project_key")

        try:
            jira_content = self.jira_story_composer.compose_story(
                normalized_ticket=normalized_data,
                validation_result=validation_result,
                po_responses=po_responses,
            )
            story_title = jira_content.get("summary", "Untitled")
            logger.info(f"Jira content generated for: {story_title}")

            # Read field_configs from the active admin console configuration.
            try:
                from admin_console_store import AdminConsoleStore
                _cfg = AdminConsoleStore().get_active_config()
                _field_configs = list(_cfg.jira.field_configs) if _cfg and _cfg.jira else []
            except Exception:
                _field_configs = []

            jira_issue_creation_result = None
            if should_create_issue:
                active_jira_issue_creator = self.jira_issue_creator or self.jira_adapter
                jira_issue_creation_result = active_jira_issue_creator.create_issue_from_workflow(
                    jira_content=jira_content,
                    normalized_ticket=normalized_data,
                    project_key=project_key,
                    field_configs=_field_configs or None,
                )
                logger.info(
                    "Jira issue created for workflow ticket.",
                    extra={
                        "jira_issue_id": jira_issue_creation_result["jira_issue_id"],
                        "project_key": jira_issue_creation_result["mapped_fields"]["project"]["key"],
                    },
                )

            return {
                "success": True,
                "jira_content": jira_content,
                "title": story_title,
                "jira_issue_id": (
                    jira_issue_creation_result["jira_issue_id"]
                    if jira_issue_creation_result else None
                ),
                "jira_issue_url": (
                    jira_issue_creation_result["jira_issue_url"]
                    if jira_issue_creation_result else None
                ),
                "jira_project_key": (
                    jira_issue_creation_result["mapped_fields"]["project"]["key"]
                    if jira_issue_creation_result else None
                ),
            }

        except (JiraApiError, IntegrationModeError, ValueError) as error:
            logger.error(f"Jira API integration failed: {error}")
            return {
                "success": False,
                "error_message": str(error),
            }
        except Exception as error:
            logger.error(f"Jira creation failed: {error}")
            return {
                "success": False,
                "error_message": str(error),
            }


def create_agent_service(
    agent_type: AgentType,
    environment: str = "development",
    version: str = "0.1.0",
    workflow_rule_set: WorkflowRuleSetDefinition | None = None,
) -> BaseAgentService:
    """
    Factory function to create appropriately-typed agent service.

    Args:
        agent_type: Type of agent to create
        environment: Deployment environment
        version: Service version

    Returns:
        Initialized agent service instance

    Raises:
        ValueError: If agent_type is unsupported
    """
    config = AgentServiceConfig(
        service_name=f"{agent_type.value.capitalize()} Agent",
        agent_type=agent_type,
        version=version,
        environment=environment,
        auth_enabled=(environment == "production"),
        cors_allowed_origins=["*"] if environment == "development" else [],
    )

    service_map = {
        AgentType.INTAKE: IntakeAgentService,
        AgentType.VALIDATOR: ValidatorAgentService,
        AgentType.GAP: GapAgentService,
        AgentType.JIRA: JiraAgentService,
    }

    service_class = service_map.get(agent_type)
    if not service_class:
        raise ValueError(f"Unknown agent type: {agent_type}")

    if agent_type == AgentType.VALIDATOR:
        return service_class(config, workflow_rule_set=workflow_rule_set)
    if agent_type == AgentType.GAP:
        return service_class(config, workflow_rule_set=workflow_rule_set)
    return service_class(config)
