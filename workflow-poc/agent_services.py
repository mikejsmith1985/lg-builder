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

            # TODO: Integrate with LLM for structured validation when available
            # For now, return scaffold structure
            has_business_value = "business" in raw_description.lower() or "value" in raw_description.lower()
            has_user_persona = "user" in raw_description.lower() or "persona" in raw_description.lower()
            has_acceptance_criteria = "criteria" in raw_description.lower() or "acceptance" in raw_description.lower()

            is_ready = has_business_value and has_user_persona and has_acceptance_criteria

            missing_criteria = []
            if not has_business_value:
                missing_criteria.append("Business Value")
            if not has_user_persona:
                missing_criteria.append("User Persona")
            if not has_acceptance_criteria:
                missing_criteria.append("Acceptance Criteria")

            validation_result = {
                "is_ready": is_ready,
                "business_value_found": has_business_value,
                "user_persona_identified": has_user_persona,
                "acceptance_criteria_explicit": has_acceptance_criteria,
                "system_constraints_identified": True,
                "missing_criteria": missing_criteria,
                "justification": (
                    "All DoR criteria met" if is_ready
                    else f"Missing: {', '.join(missing_criteria)}"
                )
            }

            logger.info(f"Validation complete. Ready: {is_ready}")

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
        missing_criteria = request_data.get("missing_criteria", [])

        try:
            logger.info(f"Analyzing gaps for: {ticket_title}")

            # TODO: Integrate with LLM for intelligent question generation
            # For now, generate scaffold questions based on missing criteria
            questions = []
            criterion_questions = {
                "Business Value": "What is the primary business value or ROI for this request?",
                "User Persona": "Who is the primary user or stakeholder for this feature?",
                "Acceptance Criteria": "What are the specific, testable acceptance criteria?",
                "System Constraints": "Are there any system dependencies or constraints?"
            }

            for criterion in missing_criteria[:4]:  # Max 4 questions
                if criterion in criterion_questions:
                    questions.append({
                        "question_text": criterion_questions[criterion],
                        "related_criterion": criterion,
                        "priority": len(questions) + 1,
                    })

            gap_analysis = {
                "has_gaps": len(questions) > 0,
                "questions": questions,
                "summary": (
                    f"Identified {len(missing_criteria)} gap(s) requiring clarification"
                    if missing_criteria else "No gaps identified"
                )
            }

            logger.info(f"Gap analysis complete. Questions: {len(questions)}")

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
