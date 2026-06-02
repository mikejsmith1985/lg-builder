"""
Tests for the built-in workflow template catalog.

The catalog defines the pre-built, one-click workflow configurations shown in the
Template Gallery. Every built-in template must produce a configuration bundle that
passes the same strict blueprint validation the Workflow Builder enforces, so a
freshly applied template is always immediately runnable.
"""

from __future__ import annotations

from admin_console_api import _validate_workflow_blueprint_payload
from admin_console_api_models import WorkflowBlueprintConfigRequest
from admin_console_models import (
    ALLOWED_WORKFLOW_STEP_IDS,
    BuildWorkflowConfig,
    ProductionWorkflowConfig,
    ValidationKeywordConfig,
    WorkflowBlueprintConfig,
)
from workflow_template_catalog import (
    BUILTIN_TEMPLATE_IDS,
    build_builtin_templates,
)


def test_catalog_returns_all_four_builtin_templates():
    """GIVEN the catalog WHEN built THEN exactly the four expected built-in templates exist."""
    templates = build_builtin_templates()

    template_ids = {template.template_id for template in templates}
    assert template_ids == set(BUILTIN_TEMPLATE_IDS)
    assert len(templates) == 4


def test_every_builtin_template_is_flagged_builtin_with_presentation_metadata():
    """GIVEN built-in templates THEN each carries gallery presentation metadata and the builtin flag."""
    for template in build_builtin_templates():
        assert template.is_builtin is True
        assert template.name.strip()
        assert template.category.strip()
        assert template.description.strip()
        assert template.icon.strip()


def test_every_builtin_template_blueprint_passes_strict_validation():
    """GIVEN each built-in template's blueprint THEN it satisfies the Workflow Builder validator.

    This guarantees a one-click applied template never lands the operator in an invalid
    state that the Save endpoint would later reject.
    """
    for template in build_builtin_templates():
        blueprint_payload = template.config["workflow_blueprint"]
        blueprint_request = WorkflowBlueprintConfigRequest(**blueprint_payload)

        # Raises ValueError if the blueprint violates any locked-order or path rule.
        _validate_workflow_blueprint_payload(blueprint_request)


def test_every_builtin_template_section_rehydrates_into_domain_models():
    """GIVEN each template's serialized sections THEN they deserialize back into domain models.

    Proves the stored config_json is a faithful, round-trippable representation that
    apply_workflow_template can rebuild without loss.
    """
    for template in build_builtin_templates():
        config_bundle = template.config

        blueprint = WorkflowBlueprintConfig.from_dict(config_bundle["workflow_blueprint"])
        validation = ValidationKeywordConfig.from_dict(config_bundle["validation"])
        build_config = BuildWorkflowConfig.from_dict(config_bundle["build_workflow_config"])
        production_config = ProductionWorkflowConfig.from_dict(
            config_bundle["production_workflow_config"]
        )

        # Every blueprint step must be a known step in the fixed MVP catalog.
        for step_id in blueprint.pipeline_steps:
            assert step_id in ALLOWED_WORKFLOW_STEP_IDS
        assert isinstance(validation.business_value_keywords, list)
        assert isinstance(build_config.ai_planning_enabled, bool)
        assert isinstance(production_config.monitoring_enabled, bool)


def test_sdlc_template_uses_the_full_default_pipeline():
    """GIVEN the SDLC feature-delivery template THEN it mirrors the full intake-to-writeback pipeline."""
    sdlc_template = next(
        template
        for template in build_builtin_templates()
        if template.template_id == "sdlc_feature_delivery"
    )

    blueprint = WorkflowBlueprintConfig.from_dict(sdlc_template.config["workflow_blueprint"])
    assert blueprint.pipeline_steps == WorkflowBlueprintConfig.default().pipeline_steps
    # The SDLC template is the one we run end-to-end, so AI planning and monitoring are on.
    build_config = BuildWorkflowConfig.from_dict(sdlc_template.config["build_workflow_config"])
    production_config = ProductionWorkflowConfig.from_dict(
        sdlc_template.config["production_workflow_config"]
    )
    assert build_config.ai_planning_enabled is True
    assert production_config.monitoring_enabled is True


def test_bpa_template_uses_a_straight_through_path_without_clarification():
    """GIVEN the BPA approval template THEN it disables the not-ready clarification path.

    Business-process approvals are straight-through: intake → validation → create → close,
    with no gap-analysis/HITL clarification loop.
    """
    bpa_template = next(
        template
        for template in build_builtin_templates()
        if template.template_id == "bpa_approval"
    )

    blueprint = WorkflowBlueprintConfig.from_dict(bpa_template.config["workflow_blueprint"])
    assert blueprint.is_not_ready_path_enabled is False
    assert blueprint.not_ready_path_steps == []
    assert "gap_analysis" not in blueprint.pipeline_steps
    assert "hitl_pause" not in blueprint.pipeline_steps
