"""Unit tests for the declarative agent config surface (resolver + schema projection).

Fully mocked, no I/O — Constitution Article V (unit layer, <10ms).
"""

from __future__ import annotations

from admin_console_models import ValidationKeywordConfig
from agent_config_schema import (
    CONFIG_SOURCE_DEFAULT,
    CONFIG_SOURCE_GLOBAL,
    CONFIG_SOURCE_OVERRIDE,
    AgentConfigFieldType,
    build_agent_config_schema,
    resolve_effective_config,
)
from agent_registry import (
    AGENT_ID_VALIDATOR,
    AgentIoContract,
    AgentRecord,
    build_builtin_agents,
)


def _validator_record() -> AgentRecord:
    return next(a for a in build_builtin_agents() if a.agent_id == AGENT_ID_VALIDATOR)


def _fields_by_key(schema) -> dict:
    return {f.key: f for group in schema.groups for f in group.fields}


# ── T010: resolver precedence (default → global → override) ──────────────────────


def test_resolver_default_only_marks_default_source():
    effective = resolve_effective_config(_validator_record(), None, {})
    assert effective.values["min_words_for_llm"] == 20
    assert effective.provenance["min_words_for_llm"] == CONFIG_SOURCE_DEFAULT


def test_resolver_global_override_marks_global_source():
    global_config = ValidationKeywordConfig(min_words_for_llm=99)
    effective = resolve_effective_config(_validator_record(), global_config, {})
    assert effective.values["min_words_for_llm"] == 99
    assert effective.provenance["min_words_for_llm"] == CONFIG_SOURCE_GLOBAL


def test_resolver_per_agent_override_wins_over_global():
    global_config = ValidationKeywordConfig(min_words_for_llm=99)
    effective = resolve_effective_config(_validator_record(), global_config, {"min_words_for_llm": 25})
    assert effective.values["min_words_for_llm"] == 25
    assert effective.provenance["min_words_for_llm"] == CONFIG_SOURCE_OVERRIDE


# ── T012: validator schema completeness + identity read-only ─────────────────────


def test_validator_schema_surfaces_prompt_criteria_and_thresholds():
    schema = build_agent_config_schema(_validator_record(), None, {})
    group_keys = {group.key for group in schema.groups}
    assert {"prompt", "criteria", "thresholds"}.issubset(group_keys)
    fields = _fields_by_key(schema)
    # The previously-hidden criteria are now real, labeled controls.
    assert fields["constraint_rules"].type == AgentConfigFieldType.RULE_LIST.value
    assert fields["constraint_rules"].default, "constraint rules must ship with non-empty defaults"
    assert fields["business_value_keywords"].type == AgentConfigFieldType.STRING_LIST.value
    assert fields["dor_llm_prompt"].required_placeholders == ["{schema}"]


def test_validator_identity_is_visible_but_read_only():
    fields = _fields_by_key(build_agent_config_schema(_validator_record(), None, {}))
    assert fields["name"].editable is False
    assert fields["kind"].editable is False
    assert fields["name"].value  # still fully visible


def test_secret_fields_are_masked_never_raw():
    # No secret fields on the validator today, but the masking contract must hold if one is added.
    for field in _fields_by_key(build_agent_config_schema(_validator_record(), None, {})).values():
        if field.secret:
            assert field.value == "__KEY_STORED__"


# ── T032 (US3 self-maintaining): generic rails projection for any agent ──────────


def test_every_builtin_agent_surfaces_a_schema_with_no_hidden_rails():
    """US3/SC-002: every agent renders a schema; generic-projection agents hide no rails key.

    The validator and gap questioner use richer declared schemas where some raw rails keys are
    intentionally superseded by their effective criteria fields (e.g. gap's ``max_questions`` rail
    is represented by ``max_gap_questions``), so the literal-rails-key check applies to the
    generic-projection agents — the self-maintaining path that must never drop a field.
    """
    declared_schema_agents = {AGENT_ID_VALIDATOR, "worker_gap"}
    for record in build_builtin_agents():
        schema = build_agent_config_schema(record, None, {})
        assert schema.groups, f"{record.agent_id} produced no config groups"
        fields = _fields_by_key(schema)
        assert fields["name"].editable is False  # identity always present + read-only
        if record.agent_id not in declared_schema_agents:
            for rails_key in record.rails:
                assert rails_key in fields, f"{record.agent_id} hid rails key {rails_key!r}"


def test_effective_validation_config_overlays_override():
    from agent_config_schema import effective_validation_config

    effective = effective_validation_config(
        ValidationKeywordConfig(min_words_for_llm=20), {"min_words_for_llm": 25, "business_value_keywords": ["xyz"]}
    )
    assert effective.min_words_for_llm == 25
    assert effective.business_value_keywords == ["xyz"]


def test_override_flows_into_validator_runtime_single_source_of_truth():
    """FR-014: an edited criterion is what the validator runtime actually reads."""
    from agent_config_schema import effective_validation_config, effective_workflow_rule_set
    from validator_logic import RuleBasedRequirementsValidator

    override = {"min_words_for_llm": 999, "business_value_keywords": ["zzz_unique_keyword"]}
    effective = effective_validation_config(ValidationKeywordConfig(), override)
    rule_set = effective_workflow_rule_set(None, effective)
    validator = RuleBasedRequirementsValidator(workflow_rule_set=rule_set)
    assert validator.min_word_count_for_llm_validation == 999
    assert "zzz_unique_keyword" in validator.business_value_keywords


def test_custom_agent_rails_keys_are_projected_as_fields():
    custom = AgentRecord(
        agent_id="worker_custom",
        name="Custom",
        kind="worker",
        description="Use me for a novel task with a brand-new setting.",
        io_contract=AgentIoContract(inputs=["x"], outputs=["y"]),
        rails={"novel_threshold": 7, "uses_llm": False},
        is_builtin=False,
    )
    fields = _fields_by_key(build_agent_config_schema(custom, None, {}))
    # The novel rails key is surfaced (no silent omission) — completeness over editability here;
    # record/rails edits are wired to the runtime in US3, so they're read-only until then.
    assert fields["novel_threshold"].type == AgentConfigFieldType.NUMBER.value
    assert "novel_threshold" in fields
    assert fields["uses_llm"].editable is False  # capability flag stays read-only
