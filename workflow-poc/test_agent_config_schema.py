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
    assert fields["novel_threshold"].type == AgentConfigFieldType.NUMBER.value
    assert fields["novel_threshold"].editable is True
    assert fields["uses_llm"].editable is False  # capability flag stays read-only
