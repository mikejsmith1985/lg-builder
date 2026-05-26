"""
Core composition logic for Jira Creation Agent output.

This module transforms validated SDLC requirements into structured, developer-ready
Jira story content and markdown with standard sections.
"""

from __future__ import annotations

from typing import Any, Sequence

from schemas import JiraContent


DEFAULT_SCOPE_ITEMS: tuple[str, ...] = (
    "Implement required workflow changes in the owning service module.",
    "Add telemetry events for success and failure paths.",
)
DEFAULT_CONSTRAINT_ITEMS: tuple[str, ...] = (
    "Preserve existing authentication and authorization controls.",
    "Maintain backward compatibility for upstream integrations.",
)
DEFAULT_EDGE_CASE_ITEMS: tuple[str, ...] = (
    "Handle empty or partially populated payloads without blocking the workflow.",
    "Ensure retry-safe behavior when external dependencies are temporarily unavailable.",
)


class JiraStoryComposer:
    """Compose structured Jira ticket content from validated requirements."""

    def compose_story(
        self,
        normalized_ticket: dict[str, Any],
        validation_result: dict[str, Any],
        po_responses: str | None,
    ) -> dict[str, Any]:
        """Create JiraContent output with markdown and all required sections."""
        summary_text = self._build_summary(normalized_ticket)
        business_context_text = self._build_business_context(normalized_ticket, validation_result, po_responses)
        user_story_text = self._build_user_story(normalized_ticket, po_responses)
        technical_scope_items = self._build_technical_scope(normalized_ticket, po_responses)
        constraint_items = self._build_constraints(po_responses)
        acceptance_criteria_items = self._build_acceptance_criteria(normalized_ticket, po_responses)
        edge_case_items = self._build_edge_cases(po_responses)
        markdown_body_text = self._build_markdown(
            summary_text,
            business_context_text,
            user_story_text,
            technical_scope_items,
            constraint_items,
            acceptance_criteria_items,
            edge_case_items,
        )

        jira_content_model = JiraContent(
            summary=summary_text,
            business_context=business_context_text,
            user_story=user_story_text,
            technical_scope=technical_scope_items,
            constraints=constraint_items,
            acceptance_criteria=acceptance_criteria_items,
            edge_cases=edge_case_items,
            markdown_body=markdown_body_text,
        )
        return jira_content_model.model_dump()

    def _build_summary(self, normalized_ticket: dict[str, Any]) -> str:
        original_title = str(normalized_ticket.get("title", "")).strip()
        if original_title:
            return original_title
        return "Validated Requirement Implementation Story"

    def _build_business_context(
        self,
        normalized_ticket: dict[str, Any],
        validation_result: dict[str, Any],
        po_responses: str | None,
    ) -> str:
        validation_justification = str(validation_result.get("justification", "")).strip()
        ticket_description = str(normalized_ticket.get("description", "")).strip()
        po_response_text = (po_responses or "").strip()

        business_context_parts = [value for value in [validation_justification, ticket_description] if value]
        if po_response_text:
            business_context_parts.append(f"Product Owner clarification: {po_response_text}")
        return " ".join(business_context_parts).strip()

    def _build_user_story(self, normalized_ticket: dict[str, Any], po_responses: str | None) -> str:
        ticket_description = str(normalized_ticket.get("description", "")).strip()
        if "as a " in ticket_description.lower() and " so that " in ticket_description.lower():
            return ticket_description

        if po_responses and "as a " in po_responses.lower():
            return po_responses

        return (
            "As a delivery stakeholder, I want this requirement implemented as validated, "
            "so that business value is delivered with predictable quality."
        )

    def _build_technical_scope(
        self,
        normalized_ticket: dict[str, Any],
        po_responses: str | None,
    ) -> list[str]:
        technical_scope_items = list(DEFAULT_SCOPE_ITEMS)
        ticket_title = str(normalized_ticket.get("title", "")).strip()
        if ticket_title:
            technical_scope_items.insert(0, f"Implement story: {ticket_title}.")
        if po_responses:
            technical_scope_items.append(f"Apply Product Owner clarifications: {po_responses}")
        return technical_scope_items

    def _build_constraints(self, po_responses: str | None) -> list[str]:
        constraint_items = list(DEFAULT_CONSTRAINT_ITEMS)
        if po_responses and "compliance" in po_responses.lower():
            constraint_items.append("Implement regional compliance requirements from Product Owner clarifications.")
        return constraint_items

    def _build_acceptance_criteria(
        self,
        normalized_ticket: dict[str, Any],
        po_responses: str | None,
    ) -> list[str]:
        story_title = self._build_summary(normalized_ticket)
        acceptance_criteria_items = [
            f"The system delivers '{story_title}' behavior in the target workflow with no regression.",
            "The implementation includes test coverage for success path, failure path, and edge-case handling.",
            "Operational logging and observability signals allow support teams to diagnose incidents quickly.",
        ]
        if po_responses:
            acceptance_criteria_items.append(
                f"The implementation satisfies Product Owner clarifications: {po_responses}"
            )
        return acceptance_criteria_items

    def _build_edge_cases(self, po_responses: str | None) -> list[str]:
        edge_case_items = list(DEFAULT_EDGE_CASE_ITEMS)
        if po_responses:
            edge_case_items.append("Validate behavior for Product Owner-identified exceptions and regional variations.")
        return edge_case_items

    def _build_markdown(
        self,
        summary_text: str,
        business_context_text: str,
        user_story_text: str,
        technical_scope_items: Sequence[str],
        constraint_items: Sequence[str],
        acceptance_criteria_items: Sequence[str],
        edge_case_items: Sequence[str],
    ) -> str:
        technical_scope_markdown = "\n".join(f"- {item}" for item in technical_scope_items)
        constraints_markdown = "\n".join(f"- {item}" for item in constraint_items)
        acceptance_criteria_markdown = "\n".join(
            f"{index}. {criterion_text}" for index, criterion_text in enumerate(acceptance_criteria_items, start=1)
        )
        edge_case_markdown = "\n".join(f"- {item}" for item in edge_case_items)

        return (
            f"# {summary_text}\n\n"
            f"## Business Context & Value\n{business_context_text}\n\n"
            f"## User Story\n{user_story_text}\n\n"
            "## Technical Scope & Constraints\n"
            f"{technical_scope_markdown}\n\n"
            "### Constraints\n"
            f"{constraints_markdown}\n\n"
            "## Acceptance Criteria\n"
            f"{acceptance_criteria_markdown}\n\n"
            "## Edge Cases & Exclusions\n"
            f"{edge_case_markdown}\n"
        )
