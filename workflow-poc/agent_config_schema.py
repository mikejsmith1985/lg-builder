"""Declarative, self-describing agent configuration surface.

Framework-First justification (Constitution Article VII): no existing layer maps an
agent's heterogeneous, multi-located behavior-driving config — the agent record's
``rails``/prompt/model plus the *separately stored* ``ValidationKeywordConfig`` criteria
(keyword lists, constraint rules, gap templates, thresholds) — into one labeled, editable,
self-describing surface. This module is that missing projection. It does NOT replace the
agent registry or the config store; it reads from them and renders a schema the UI and the
assistant edit through one path.

Effective-config precedence for the EDITABLE value (highest wins):
    per-agent override  →  global ``ValidationKeywordConfig``  →  shipped default.
The per-workflow ``WorkflowRuleSetDefinition`` is a *separate, read-only "in effect" layer*
surfaced via ``workflow_in_effect`` (edited in the Workflow editor) — never folded into the
editable value, so an agent-level edit can never silently "not take" (FR-011).

In-progress run semantics (FR-012): a run reads config when each node executes, so a change
applies to the next run, not one already in flight.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

from admin_console_models import ValidationKeywordConfig, WorkflowRuleSetDefinition
from agent_registry import (
    AGENT_ID_GAP,
    AGENT_ID_VALIDATOR,
    AgentRecord,
)


class AgentConfigFieldType(str, Enum):
    """The control types the UI knows how to render generically."""

    TEXT = "text"
    TEXTAREA = "textarea"
    PROMPT = "prompt"
    NUMBER = "number"
    BOOLEAN = "boolean"
    STRING_LIST = "string_list"
    ENUM = "enum"
    RULE_LIST = "rule_list"
    TEMPLATE_LIST = "template_list"
    SECRET = "secret"


# Provenance of the editable effective value (SC-007).
CONFIG_SOURCE_DEFAULT = "default"
CONFIG_SOURCE_GLOBAL = "global"
CONFIG_SOURCE_OVERRIDE = "override"

# The masked-secret sentinel reused from the admin API (Article IX). A `secret` field never
# returns its real value; an empty/sentinel submit preserves the stored value.
STORED_SECRET_SENTINEL = "__KEY_STORED__"


# ── Surface dataclasses (what the API serializes) ───────────────────────────────


@dataclass
class AgentConfigField:
    """One configurable (or read-only) parameter with its current value and provenance."""

    key: str
    label: str
    type: str
    value: Any = None
    default: Any = None
    source: str = CONFIG_SOURCE_DEFAULT
    editable: bool = True
    secret: bool = False
    help: str | None = None
    options: list[str] | None = None
    required_placeholders: list[str] | None = None
    workflow_in_effect: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize, dropping unset optional metadata to keep the payload lean."""
        payload: dict[str, Any] = {
            "key": self.key,
            "label": self.label,
            "type": self.type,
            "value": self.value,
            "default": self.default,
            "source": self.source,
            "editable": self.editable,
            "secret": self.secret,
        }
        if self.help is not None:
            payload["help"] = self.help
        if self.options is not None:
            payload["options"] = self.options
        if self.required_placeholders is not None:
            payload["required_placeholders"] = self.required_placeholders
        if self.workflow_in_effect is not None:
            payload["workflow_in_effect"] = self.workflow_in_effect
        return payload


@dataclass
class AgentConfigGroup:
    """A labeled section of fields (e.g. Identity, Prompt, DoR Criteria, Thresholds)."""

    key: str
    label: str
    fields: list[AgentConfigField] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the group and its fields."""
        return {"key": self.key, "label": self.label, "fields": [f.to_dict() for f in self.fields]}


@dataclass
class AgentConfigSchema:
    """The full, self-describing config surface for one agent."""

    agent_id: str
    groups: list[AgentConfigGroup] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the whole schema for the API response."""
        return {"agent_id": self.agent_id, "groups": [g.to_dict() for g in self.groups]}


@dataclass
class EffectiveAgentConfig:
    """The resolved values + provenance the runtime reads and the UI edits (one source of truth)."""

    agent_id: str
    values: dict[str, Any] = field(default_factory=dict)
    provenance: dict[str, str] = field(default_factory=dict)


# ── Field descriptors ───────────────────────────────────────────────────────────
#
# A descriptor declares one field once. The resolver pulls its current value + default
# from the right place (`origin`) so adding a field is a pure data change (FR-010).

_ORIGIN_VALIDATION = "validation"  # attribute on ValidationKeywordConfig (global criteria)
_ORIGIN_RECORD = "record"  # attribute on AgentRecord (identity, model)
_ORIGIN_RAILS = "rails"  # key inside AgentRecord.rails


@dataclass(frozen=True)
class _Descriptor:
    """Internal: a single field's declaration (not serialized directly)."""

    key: str
    label: str
    group_key: str
    group_label: str
    type: AgentConfigFieldType
    origin: str
    editable: bool = True
    secret: bool = False
    help: str | None = None
    options: tuple[str, ...] | None = None
    required_placeholders: tuple[str, ...] | None = None


# Validation-config field key → the WorkflowRuleSetDefinition attribute that shadows it when a
# per-workflow rule set is in effect (FR-011). Used only to populate the read-only indicator.
_WORKFLOW_FIELD_MAP: dict[str, str] = {
    "business_value_keywords": "validation_business_value_keywords",
    "user_persona_keywords": "validation_user_persona_keywords",
    "acceptance_criteria_keywords": "validation_acceptance_keywords",
    "acceptance_structure_tokens": "validation_acceptance_structure_tokens",
    "min_words_for_llm": "validation_min_llm_words",
    "constraint_rules": "validation_constraint_rules",
    "max_gap_questions": "gap_max_questions",
    "gap_question_templates": "gap_question_templates",
}


def _identity_descriptors() -> list[_Descriptor]:
    """Identity fields, common to every agent — fully visible, read-only (clarification Q1)."""
    return [
        _Descriptor("name", "Name", "identity", "Identity", AgentConfigFieldType.TEXT, _ORIGIN_RECORD,
                    editable=False, help="Identity is authored via the assistant's agent-authoring flow, not the config editor."),
        _Descriptor("kind", "Kind", "identity", "Identity", AgentConfigFieldType.TEXT, _ORIGIN_RECORD,
                    editable=False),
        _Descriptor("description", "Routing description", "identity", "Identity", AgentConfigFieldType.TEXTAREA,
                    _ORIGIN_RECORD, editable=False),
    ]


def _validator_descriptors() -> list[_Descriptor]:
    """The DoR validator's behavior-driving config — including the previously-hidden criteria."""
    return [
        _Descriptor("dor_llm_prompt", "DoR system prompt", "prompt", "Prompt", AgentConfigFieldType.PROMPT,
                    _ORIGIN_VALIDATION, help="The system instruction given to the validator LLM.",
                    required_placeholders=("{schema}",)),
        _Descriptor("model", "Model", "model", "Model", AgentConfigFieldType.TEXT, _ORIGIN_RECORD,
                    help="Empty inherits the runtime model; a named model must be a real provider model."),
        _Descriptor("business_value_keywords", "Business-value keywords", "criteria", "DoR Criteria",
                    AgentConfigFieldType.STRING_LIST, _ORIGIN_VALIDATION),
        _Descriptor("user_persona_keywords", "User-persona keywords", "criteria", "DoR Criteria",
                    AgentConfigFieldType.STRING_LIST, _ORIGIN_VALIDATION),
        _Descriptor("acceptance_criteria_keywords", "Acceptance-criteria keywords", "criteria", "DoR Criteria",
                    AgentConfigFieldType.STRING_LIST, _ORIGIN_VALIDATION),
        _Descriptor("acceptance_structure_tokens", "Acceptance structure tokens", "criteria", "DoR Criteria",
                    AgentConfigFieldType.STRING_LIST, _ORIGIN_VALIDATION),
        _Descriptor("constraint_rules", "Constraint rules", "criteria", "DoR Criteria",
                    AgentConfigFieldType.RULE_LIST, _ORIGIN_VALIDATION,
                    help="System-constraint rules that decide pass/fail — previously code-only."),
        _Descriptor("min_words_for_llm", "Min words before LLM check", "thresholds", "Thresholds",
                    AgentConfigFieldType.NUMBER, _ORIGIN_VALIDATION),
        _Descriptor("fallback", "Fallback strategy", "rails", "Operational rails", AgentConfigFieldType.ENUM,
                    _ORIGIN_RAILS, options=("rule_based", "none")),
        _Descriptor("uses_llm", "Uses LLM", "rails", "Operational rails", AgentConfigFieldType.BOOLEAN,
                    _ORIGIN_RAILS, editable=False),
    ]


def _gap_descriptors() -> list[_Descriptor]:
    """The gap-analysis questioner's behavior-driving config — including hidden templates."""
    return [
        _Descriptor("gap_question_prompt", "Gap-question system prompt", "prompt", "Prompt",
                    AgentConfigFieldType.PROMPT, _ORIGIN_VALIDATION,
                    required_placeholders=("{title}", "{description}", "{criteria_list}", "{count}")),
        _Descriptor("model", "Model", "model", "Model", AgentConfigFieldType.TEXT, _ORIGIN_RECORD),
        _Descriptor("gap_question_templates", "Gap-question templates", "criteria", "Gap Criteria",
                    AgentConfigFieldType.TEMPLATE_LIST, _ORIGIN_VALIDATION,
                    help="Per-criterion clarification questions — previously code-only."),
        _Descriptor("max_gap_questions", "Max questions", "thresholds", "Thresholds",
                    AgentConfigFieldType.NUMBER, _ORIGIN_VALIDATION),
        _Descriptor("fallback", "Fallback strategy", "rails", "Operational rails", AgentConfigFieldType.ENUM,
                    _ORIGIN_RAILS, options=("rule_based", "none")),
        _Descriptor("uses_llm", "Uses LLM", "rails", "Operational rails", AgentConfigFieldType.BOOLEAN,
                    _ORIGIN_RAILS, editable=False),
    ]


def _generic_rails_type(value: Any) -> AgentConfigFieldType:
    """Pick a sensible control type for a free-form rails value (self-maintaining coverage)."""
    if isinstance(value, bool):
        return AgentConfigFieldType.BOOLEAN
    if isinstance(value, (int, float)):
        return AgentConfigFieldType.NUMBER
    if isinstance(value, list):
        return AgentConfigFieldType.STRING_LIST
    return AgentConfigFieldType.TEXT


def _descriptors_for_agent(record: AgentRecord) -> list[_Descriptor]:
    """Return the declared descriptors for an agent, or a generic projection for the rest.

    Identity is always included. The validator and gap questioner have rich declared schemas
    (their criteria live in the global ValidationKeywordConfig); every other agent — including
    custom agents — gets its ``rails`` keys projected as typed fields so no field is ever hidden
    (FR-009/FR-010).
    """
    descriptors = _identity_descriptors()
    if record.agent_id == AGENT_ID_VALIDATOR:
        return descriptors + _validator_descriptors()
    if record.agent_id == AGENT_ID_GAP:
        return descriptors + _gap_descriptors()
    # Generic projection: model + every rails key as a typed field.
    descriptors.append(
        _Descriptor("model", "Model", "model", "Model", AgentConfigFieldType.TEXT, _ORIGIN_RECORD)
    )
    for rails_key, rails_value in sorted(record.rails.items()):
        editable = rails_key not in ("uses_llm", "llm_use")  # capability flags stay read-only
        descriptors.append(
            _Descriptor(
                key=rails_key,
                label=rails_key.replace("_", " ").capitalize(),
                group_key="rails",
                group_label="Operational rails",
                type=_generic_rails_type(rails_value),
                origin=_ORIGIN_RAILS,
                editable=editable,
            )
        )
    return descriptors


# ── Resolution ──────────────────────────────────────────────────────────────────


def _default_value(descriptor: _Descriptor, record: AgentRecord, shipped_validation: ValidationKeywordConfig) -> Any:
    """The shipped default for a field (the reset target)."""
    if descriptor.origin == _ORIGIN_VALIDATION:
        return getattr(shipped_validation, descriptor.key)
    if descriptor.origin == _ORIGIN_RAILS:
        return record.rails.get(descriptor.key)
    # Record-origin: model defaults to inherit (""); identity has no separate default.
    return getattr(record, descriptor.key, "")


def _global_value(descriptor: _Descriptor, record: AgentRecord, validation: ValidationKeywordConfig) -> Any:
    """The value from the global/stored layer (active ValidationKeywordConfig or the agent record)."""
    if descriptor.origin == _ORIGIN_VALIDATION:
        return getattr(validation, descriptor.key)
    if descriptor.origin == _ORIGIN_RAILS:
        return record.rails.get(descriptor.key)
    return getattr(record, descriptor.key, "")


def resolve_effective_config(
    record: AgentRecord,
    validation: ValidationKeywordConfig | None,
    override: dict[str, Any] | None,
) -> EffectiveAgentConfig:
    """Resolve each field's effective value + provenance (override → global → default).

    Pure function over its inputs (no I/O) so it is unit-testable with mocks. ``validation`` is
    the active stored ``ValidationKeywordConfig`` (None → shipped defaults); ``override`` is the
    sparse per-agent override map.
    """
    shipped_validation = ValidationKeywordConfig()
    active_validation = validation or shipped_validation
    override = override or {}
    values: dict[str, Any] = {}
    provenance: dict[str, str] = {}
    for descriptor in _descriptors_for_agent(record):
        default_value = _default_value(descriptor, record, shipped_validation)
        global_value = _global_value(descriptor, record, active_validation)
        if descriptor.key in override:
            values[descriptor.key] = override[descriptor.key]
            provenance[descriptor.key] = CONFIG_SOURCE_OVERRIDE
        elif global_value != default_value:
            values[descriptor.key] = global_value
            provenance[descriptor.key] = CONFIG_SOURCE_GLOBAL
        else:
            values[descriptor.key] = default_value
            provenance[descriptor.key] = CONFIG_SOURCE_DEFAULT
    return EffectiveAgentConfig(agent_id=record.agent_id, values=values, provenance=provenance)


def build_agent_config_schema(
    record: AgentRecord,
    validation: ValidationKeywordConfig | None,
    override: dict[str, Any] | None,
    workflow_rule_set: WorkflowRuleSetDefinition | None = None,
) -> AgentConfigSchema:
    """Project an agent's effective config into the labeled, grouped schema the UI renders.

    Secret fields are masked with the sentinel (Article IX). When a per-workflow rule set is
    supplied, fields it shadows carry a read-only ``workflow_in_effect`` indicator (FR-011).
    """
    shipped_validation = ValidationKeywordConfig()
    effective = resolve_effective_config(record, validation, override)
    descriptors = _descriptors_for_agent(record)
    groups: dict[str, AgentConfigGroup] = {}
    ordered_group_keys: list[str] = []
    for descriptor in descriptors:
        if descriptor.group_key not in groups:
            groups[descriptor.group_key] = AgentConfigGroup(key=descriptor.group_key, label=descriptor.group_label)
            ordered_group_keys.append(descriptor.group_key)
        value = effective.values[descriptor.key]
        source = effective.provenance[descriptor.key]
        if descriptor.secret:
            value = STORED_SECRET_SENTINEL
        groups[descriptor.group_key].fields.append(
            AgentConfigField(
                key=descriptor.key,
                label=descriptor.label,
                type=descriptor.type.value,
                value=value,
                default=_default_value(descriptor, record, shipped_validation),
                source=source,
                editable=descriptor.editable,
                secret=descriptor.secret,
                help=descriptor.help,
                options=list(descriptor.options) if descriptor.options else None,
                required_placeholders=(
                    list(descriptor.required_placeholders) if descriptor.required_placeholders else None
                ),
                workflow_in_effect=_workflow_in_effect(descriptor, workflow_rule_set),
            )
        )
    return AgentConfigSchema(agent_id=record.agent_id, groups=[groups[k] for k in ordered_group_keys])


def _workflow_in_effect(
    descriptor: _Descriptor, workflow_rule_set: WorkflowRuleSetDefinition | None
) -> dict[str, Any] | None:
    """Read-only "in effect for a workflow" indicator for a shadowed field (FR-011), else None."""
    if workflow_rule_set is None:
        return None
    rule_set_attr = _WORKFLOW_FIELD_MAP.get(descriptor.key)
    if rule_set_attr is None:
        return None
    shadow_value = getattr(workflow_rule_set, rule_set_attr, None)
    if shadow_value is None:
        return None
    return {"value": _jsonable(shadow_value)}


def _jsonable(value: Any) -> Any:
    """Coerce rule-set tuples/dataclasses to JSON-friendly lists/dicts for the read-only shadow."""
    if isinstance(value, tuple):
        return [_jsonable(item) for item in value]
    if hasattr(value, "__dataclass_fields__"):
        return {key: _jsonable(getattr(value, key)) for key in value.__dataclass_fields__}
    return value
