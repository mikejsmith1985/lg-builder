"""
Built-in workflow template catalog for the Template Gallery.

This module defines the four pre-built, one-click workflow configurations operators
can select from the Template Gallery instead of building a workflow field by field.
Each template bundles only *structural* settings (the workflow blueprint, validation
rules, runner timing, runtime policy, build pipeline, and production monitoring) —
never credentials. Connection secrets stay with the operator and are preserved when a
template is applied, so a freshly selected template combines with existing credentials
to yield an immediately runnable workflow.

The catalog is the single source of truth for built-in templates; the store seeds these
into SQLite on every cold start so a redeploy always refreshes them to the latest shape.
"""

from __future__ import annotations

from admin_console_models import (
    WORKFLOW_STEP_INTAKE,
    WORKFLOW_STEP_JIRA_CREATE,
    WORKFLOW_STEP_SERVICENOW_WRITEBACK,
    WORKFLOW_STEP_VALIDATION,
    BuildWorkflowConfig,
    ProductionWorkflowConfig,
    RunnerConfig,
    RuntimeExperienceConfig,
    ValidationKeywordConfig,
    WorkflowBlueprintConfig,
    WorkflowTemplate,
)

# ── Built-in template identifiers ─────────────────────────────────────────────
# Stable IDs referenced by the API and the frontend. Changing one is a breaking
# change for any saved reference, so they are defined as named constants.
TEMPLATE_ID_SDLC = "sdlc_feature_delivery"
TEMPLATE_ID_ITSM = "itsm_incident_response"
TEMPLATE_ID_BPA = "bpa_approval"
TEMPLATE_ID_CUSTOMER = "customer_request"

BUILTIN_TEMPLATE_IDS: tuple[str, ...] = (
    TEMPLATE_ID_SDLC,
    TEMPLATE_ID_ITSM,
    TEMPLATE_ID_BPA,
    TEMPLATE_ID_CUSTOMER,
)

# ── Template category labels ──────────────────────────────────────────────────
# Used by the gallery's category filter pills.
CATEGORY_SDLC = "Software Delivery"
CATEGORY_ITSM = "IT Service Management"
CATEGORY_BPA = "Business Process"
CATEGORY_CUSTOMER = "Customer Service"


def _config_bundle(
    *,
    blueprint: WorkflowBlueprintConfig,
    validation: ValidationKeywordConfig,
    runner: RunnerConfig,
    runtime: RuntimeExperienceConfig,
    build_config: BuildWorkflowConfig,
    production_config: ProductionWorkflowConfig,
) -> dict:
    """Assemble a JSON-friendly template config bundle from typed sub-config sections.

    Centralising the section-name keys here keeps the bundle schema consistent across
    every template and aligned with what ``apply_workflow_template`` expects to read.
    """
    return {
        "workflow_blueprint": blueprint.to_dict(),
        "validation": validation.to_dict(),
        "runner": runner.to_dict(),
        "runtime": runtime.to_dict(),
        "build_workflow_config": build_config.to_dict(),
        "production_workflow_config": production_config.to_dict(),
    }


def _straight_through_blueprint() -> WorkflowBlueprintConfig:
    """Return a blueprint with no clarification loop: intake → validation → create → close.

    Used by straight-through approval flows where work either passes validation and is
    recorded, or is rejected outright — there is no gap-analysis/HITL clarification path.
    """
    return WorkflowBlueprintConfig(
        pipeline_steps=[
            WORKFLOW_STEP_INTAKE,
            WORKFLOW_STEP_VALIDATION,
            WORKFLOW_STEP_JIRA_CREATE,
            WORKFLOW_STEP_SERVICENOW_WRITEBACK,
        ],
        is_not_ready_path_enabled=False,
        ready_path_steps=[WORKFLOW_STEP_JIRA_CREATE, WORKFLOW_STEP_SERVICENOW_WRITEBACK],
        not_ready_path_steps=[],
    )


def _build_sdlc_template() -> WorkflowTemplate:
    """The end-to-end software feature delivery workflow we run live.

    Full intake-to-writeback pipeline with AI planning and production monitoring on —
    SNow intake → DoR validation → gap analysis → PO HITL → Jira → deploy → monitor.
    """
    return WorkflowTemplate(
        template_id=TEMPLATE_ID_SDLC,
        name="Software Feature Delivery",
        category=CATEGORY_SDLC,
        description=(
            "End-to-end SDLC: ServiceNow intake, AI Definition-of-Ready validation, gap "
            "analysis, Product Owner approval, Jira creation, deployment, and production "
            "monitoring."
        ),
        icon="🚀",
        config=_config_bundle(
            blueprint=WorkflowBlueprintConfig.default(),
            validation=ValidationKeywordConfig(),
            runner=RunnerConfig(environment_label="development"),
            runtime=RuntimeExperienceConfig(),
            build_config=BuildWorkflowConfig(
                assignment_mode="round_robin",
                ai_planning_enabled=True,
                github_branch_pattern="{jira_id}",
            ),
            production_config=ProductionWorkflowConfig(
                monitoring_enabled=True,
                analytics_enabled=True,
                defect_intake_auto_spawn=True,
                monitoring_provider_type="simulated",
            ),
        ),
    )


def _build_itsm_template() -> WorkflowTemplate:
    """IT incident response: triage an incident through validation and clarification.

    Keeps the full clarification path (gap analysis + HITL) so an on-call engineer can
    confirm scope before work is recorded, but leaves AI planning off because incidents
    are triaged by humans rather than auto-planned.
    """
    incident_validation = ValidationKeywordConfig(
        business_value_keywords=[
            "impact",
            "outage",
            "severity",
            "affected users",
            "downtime",
            "sla",
        ],
        acceptance_criteria_keywords=[
            "steps to reproduce",
            "expected",
            "actual",
            "workaround",
            "root cause",
        ],
    )
    return WorkflowTemplate(
        template_id=TEMPLATE_ID_ITSM,
        name="IT Incident Response",
        category=CATEGORY_ITSM,
        description=(
            "Triage and resolve IT incidents: intake, severity/impact validation, "
            "clarification with the reporter, ticket creation, and post-resolution "
            "monitoring."
        ),
        icon="🛟",
        config=_config_bundle(
            blueprint=WorkflowBlueprintConfig.default(),
            validation=incident_validation,
            runner=RunnerConfig(environment_label="operations"),
            runtime=RuntimeExperienceConfig(),
            build_config=BuildWorkflowConfig(
                assignment_mode="manual",
                ai_planning_enabled=False,
                github_branch_pattern="{jira_id}",
            ),
            production_config=ProductionWorkflowConfig(
                monitoring_enabled=True,
                analytics_enabled=True,
                defect_intake_auto_spawn=False,
                monitoring_provider_type="simulated",
            ),
        ),
    )


def _build_bpa_template() -> WorkflowTemplate:
    """Business process approval: straight-through request → validate → record → close.

    Uses the straight-through blueprint (no clarification loop) for simple approve/reject
    business requests, with build automation and production monitoring switched off.
    """
    approval_validation = ValidationKeywordConfig(
        business_value_keywords=[
            "approval",
            "policy",
            "budget",
            "justification",
            "requestor",
            "cost",
        ],
        acceptance_criteria_keywords=["approved", "rejected", "conditions", "deadline"],
    )
    return WorkflowTemplate(
        template_id=TEMPLATE_ID_BPA,
        name="Business Process Approval",
        category=CATEGORY_BPA,
        description=(
            "Straight-through approval: capture a business request, validate it against "
            "policy, record the decision, and close — no clarification loop."
        ),
        icon="✅",
        config=_config_bundle(
            blueprint=_straight_through_blueprint(),
            validation=approval_validation,
            runner=RunnerConfig(environment_label="business"),
            runtime=RuntimeExperienceConfig(),
            build_config=BuildWorkflowConfig(
                assignment_mode="manual",
                ai_planning_enabled=False,
            ),
            production_config=ProductionWorkflowConfig(
                monitoring_enabled=False,
                analytics_enabled=False,
                defect_intake_auto_spawn=False,
                monitoring_provider_type="simulated",
            ),
        ),
    )


def _build_customer_template() -> WorkflowTemplate:
    """Customer request handling: classify, clarify, and route a support request.

    Keeps the clarification path so a support agent can gather missing details from the
    customer before the request is recorded; build automation and monitoring stay off.
    """
    support_validation = ValidationKeywordConfig(
        business_value_keywords=[
            "customer",
            "satisfaction",
            "retention",
            "request",
            "account",
            "plan",
        ],
        user_persona_keywords=["as a customer", "as a user", "subscriber", "account holder"],
        acceptance_criteria_keywords=["resolved", "follow up", "expected outcome", "deadline"],
    )
    return WorkflowTemplate(
        template_id=TEMPLATE_ID_CUSTOMER,
        name="Customer Request Handling",
        category=CATEGORY_CUSTOMER,
        description=(
            "Handle inbound customer requests: intake, classify the request, clarify "
            "missing details with the customer, route it, and record the outcome."
        ),
        icon="💬",
        config=_config_bundle(
            blueprint=WorkflowBlueprintConfig.default(),
            validation=support_validation,
            runner=RunnerConfig(environment_label="support"),
            runtime=RuntimeExperienceConfig(),
            build_config=BuildWorkflowConfig(
                assignment_mode="manual",
                ai_planning_enabled=False,
            ),
            production_config=ProductionWorkflowConfig(
                monitoring_enabled=False,
                analytics_enabled=False,
                defect_intake_auto_spawn=False,
                monitoring_provider_type="simulated",
            ),
        ),
    )


def build_builtin_templates() -> list[WorkflowTemplate]:
    """Return the full set of built-in workflow templates for the gallery.

    The order here is the order templates are seeded and (by default) displayed, with the
    flagship SDLC delivery template first.
    """
    return [
        _build_sdlc_template(),
        _build_itsm_template(),
        _build_bpa_template(),
        _build_customer_template(),
    ]
