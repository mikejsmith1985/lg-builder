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
from gap_logic import RequirementsGapQuestionGenerator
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
        fetch_raw_data = request_data.get("fetch_raw_data", True)

        try:
            logger.info(f"Processing intake for ticket {ticket_id}")

            # TODO: Integrate with ServiceNow API when available
            # For now, return scaffold structure
            normalized_data = {
                "title": f"Placeholder title for {ticket_id}",
                "description": f"Placeholder description for {ticket_id}",
                "priority": "Medium",
                "category": "Feature Request",
                "requester_name": "Product Owner",
                "requester_role": "PM",
                "additional_metadata": {
                    "source_ticket_id": ticket_id,
                    "fetch_raw_data": fetch_raw_data,
                }
            }

            logger.info(f"Successfully normalized ticket {ticket_id}")

            return {
                "success": True,
                "normalized_data": normalized_data,
                "ticket_id": ticket_id,
            }

        except Exception as error:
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

    def __init__(self, config: AgentServiceConfig):
        """Initialize validator dependencies and deterministic validation orchestrator."""
        super().__init__(config)
        self.validator_orchestrator = RequirementsValidatorOrchestrator()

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

    def __init__(self, config: AgentServiceConfig):
        """Initialize gap-question generator for deterministic clarification output."""
        super().__init__(config)
        self.gap_question_generator = RequirementsGapQuestionGenerator()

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

        try:
            logger.info(f"Analyzing gaps for: {ticket_title}")

            clarification_questions = self.gap_question_generator.generate_questions(
                ticket_title=ticket_title,
                ticket_description=ticket_description,
                missing_criteria=missing_criteria,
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

        try:
            title = normalized_data.get("title", "Untitled")
            description = normalized_data.get("description", "")

            logger.info(f"Creating Jira content for: {title}")

            # Generate Jira markdown
            markdown_body = f"""# {title}

## Business Context & Value
{validation_result.get('justification', description)}

## User Story
As a [user persona] I want to [action] so that [benefit]

## Acceptance Criteria
1. Criterion 1
2. Criterion 2
3. Criterion 3

## Technical Scope & Constraints
- Component 1
- Integration point

## Edge Cases & Exclusions
- Out of scope item
- Special handling
"""

            jira_content = {
                "summary": title,
                "business_context": validation_result.get("justification", description),
                "user_story": "As a [user persona] I want to [action] so that [benefit]",
                "technical_scope": ["Component architecture to be determined"],
                "constraints": ["Integration with existing systems"],
                "acceptance_criteria": [
                    "Feature functions as specified",
                    "No regression in existing functionality",
                    "Performance meets requirements"
                ],
                "edge_cases": ["Out of scope items to be documented"],
                "markdown_body": markdown_body,
            }

            logger.info(f"Jira content generated for: {title}")

            return {
                "success": True,
                "jira_content": jira_content,
                "title": title,
                # jira_issue_id would be populated after actual Jira creation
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
    version: str = "0.1.0"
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

    return service_class(config)
