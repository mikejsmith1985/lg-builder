"""
Ticket-to-blueprint routing for the multi-workflow runner.

When named workflow blueprints are configured, each incoming ticket is evaluated
against their routing rules and routed to the first matching blueprint. If no rules
match, the is_default blueprint is used. If no named blueprints are configured at all,
the caller's single legacy blueprint is returned — preserving existing behaviour.

Routing rule operators (all case-insensitive string comparisons):
  equals       — field value exactly matches rule value
  not_equals   — field value does not match rule value
  contains     — rule value appears anywhere in field value
  starts_with  — field value begins with rule value
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from admin_console_models import NamedWorkflowBlueprint, WorkflowBlueprintConfig

logger = logging.getLogger(__name__)


def _evaluate_rule(rule: "NamedWorkflowBlueprint", ticket_payload: dict[str, Any]) -> bool:
    """Return True when a single routing rule matches the ticket payload."""
    from admin_console_models import (
        ROUTING_OPERATOR_CONTAINS,
        ROUTING_OPERATOR_EQUALS,
        ROUTING_OPERATOR_NOT_EQUALS,
        ROUTING_OPERATOR_STARTS_WITH,
    )

    raw_field_value = ticket_payload.get(rule.field)
    if raw_field_value is None:
        # Nested fields like "category.value" — walk the dict
        parts = rule.field.split(".")
        current: Any = ticket_payload
        for part in parts:
            if isinstance(current, dict):
                current = current.get(part)
            else:
                current = None
                break
        raw_field_value = current

    field_value = str(raw_field_value or "").strip().lower()
    compare_value = rule.value.strip().lower()

    if rule.operator == ROUTING_OPERATOR_EQUALS:
        return field_value == compare_value
    if rule.operator == ROUTING_OPERATOR_NOT_EQUALS:
        return field_value != compare_value
    if rule.operator == ROUTING_OPERATOR_CONTAINS:
        return compare_value in field_value
    if rule.operator == ROUTING_OPERATOR_STARTS_WITH:
        return field_value.startswith(compare_value)
    logger.debug("Unknown routing operator '%s' — treating as no-match.", rule.operator)
    return False


def resolve_blueprint_for_ticket(
    ticket_payload: dict[str, Any],
    named_blueprints: "list[NamedWorkflowBlueprint]",
    fallback_blueprint: "WorkflowBlueprintConfig",
) -> "tuple[WorkflowBlueprintConfig, str, str]":
    """Return the (blueprint, display_name, blueprint_id) for the given ticket.

    Evaluation order:
    1. Non-default blueprints are evaluated in list order. The first one whose
       routing_rules ALL match wins (AND logic within a blueprint's rule set).
    2. If no non-default blueprint matches, the is_default blueprint is used.
    3. If no named blueprints are configured, the fallback_blueprint is returned
       with display_name="Default" and blueprint_id="default".

    Returns a 3-tuple so callers can label logs and cache orchestrators by id.
    """
    if not named_blueprints:
        return fallback_blueprint, "Default", "default"

    default_named: "NamedWorkflowBlueprint | None" = None

    for named in named_blueprints:
        if named.is_default:
            default_named = named
            continue
        if not named.routing_rules:
            continue
        if all(_evaluate_rule(rule, ticket_payload) for rule in named.routing_rules):
            logger.debug(
                "Ticket routed to blueprint '%s' (%s).",
                named.display_name,
                named.blueprint_id,
            )
            return named.blueprint, named.display_name, named.blueprint_id

    if default_named is not None:
        logger.debug("No routing rules matched — using default blueprint '%s'.", default_named.display_name)
        return default_named.blueprint, default_named.display_name, default_named.blueprint_id

    # No default named blueprint either — fall back to the caller's legacy blueprint.
    return fallback_blueprint, "Default", "default"
