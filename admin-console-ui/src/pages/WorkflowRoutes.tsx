// WorkflowRoutes — configure named workflow blueprints with per-ticket routing rules.
// Each blueprint defines its own pipeline step sequence and the routing rules that
// select it for incoming ServiceNow tickets (field/operator/value, AND logic).
// Tickets that match no non-default blueprint are sent to the default blueprint.

import React, { useEffect, useState, useCallback } from 'react';
import {
  listWorkflowBlueprints,
  createWorkflowBlueprint,
  updateWorkflowBlueprint,
  deleteWorkflowBlueprint,
} from '../api/client';
import { InfoTip } from '../components/Tooltip';
import type {
  NamedWorkflowBlueprint,
  RoutingRule,
  RoutingOperator,
  WorkflowStepId,
  UpsertNamedWorkflowBlueprintRequest,
} from '../types';

// ── Constants ────────────────────────────────────────────────────────────────

const ROUTING_OPERATORS: { value: RoutingOperator; label: string }[] = [
  { value: 'equals', label: 'equals' },
  { value: 'not_equals', label: 'not equals' },
  { value: 'contains', label: 'contains' },
  { value: 'starts_with', label: 'starts with' },
];

const PIPELINE_STEP_OPTIONS: { value: WorkflowStepId; label: string }[] = [
  { value: 'intake', label: 'Intake' },
  { value: 'validation', label: 'DoR Validation' },
  { value: 'gap_analysis', label: 'Gap Analysis' },
  { value: 'hitl_pause', label: 'HITL Pause' },
  { value: 'jira_create', label: 'Create Jira Issue' },
  { value: 'servicenow_writeback', label: 'SNow Writeback' },
  { value: 'servicenow_close', label: 'SNow Close (deferred)' },
];

const EMPTY_BLUEPRINT: UpsertNamedWorkflowBlueprintRequest = {
  displayName: '',
  routingRules: [],
  isDefault: false,
  pipelineSteps: ['intake', 'validation', 'gap_analysis', 'hitl_pause', 'jira_create', 'servicenow_writeback'],
  isNotReadyPathEnabled: true,
  readyPathSteps: [],
  notReadyPathSteps: [],
};

const EMPTY_RULE: RoutingRule = { field: 'category', operator: 'equals', value: '' };

// ── Helpers ───────────────────────────────────────────────────────────────────

function operatorLabel(op: RoutingOperator): string {
  return ROUTING_OPERATORS.find((o) => o.value === op)?.label ?? op;
}

// ── RuleChip ─────────────────────────────────────────────────────────────────

function RuleChip({ rule }: { rule: RoutingRule }) {
  return (
    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-cyan-500/10 border border-cyan-500/20 text-xs text-cyan-300 font-mono">
      <span className="text-cyan-400">{rule.field}</span>
      <span className="text-gray-500">{operatorLabel(rule.operator)}</span>
      <span className="text-cyan-300">"{rule.value}"</span>
    </span>
  );
}

// ── RuleEditor ───────────────────────────────────────────────────────────────

interface RuleEditorProps {
  rules: RoutingRule[];
  onChange: (rules: RoutingRule[]) => void;
}

function RuleEditor({ rules, onChange }: RuleEditorProps) {
  function updateRule(index: number, patch: Partial<RoutingRule>) {
    const next = rules.map((r, i) => (i === index ? { ...r, ...patch } : r));
    onChange(next);
  }

  function addRule() {
    onChange([...rules, { ...EMPTY_RULE }]);
  }

  function removeRule(index: number) {
    onChange(rules.filter((_, i) => i !== index));
  }

  return (
    <div className="space-y-2">
      {rules.map((rule, idx) => (
        <div key={idx} className="flex items-center gap-2 flex-wrap">
          <div className="flex items-center gap-1 flex-1 min-w-[120px]">
            <input
              type="text"
              placeholder="field (e.g. category)"
              value={rule.field}
              onChange={(e) => updateRule(idx, { field: e.target.value })}
              className="flex-1 px-2 py-1.5 text-xs bg-gray-800 border border-gray-700 rounded text-gray-100 placeholder-gray-500 focus:outline-none focus:border-cyan-500"
            />
            {idx === 0 && <InfoTip tip="The ServiceNow field name to match against (e.g. category, priority, assignment_group). Use dot notation for nested fields: category.value. Comparison is case-insensitive." />}
          </div>
          <div className="flex items-center gap-1">
            <select
              value={rule.operator}
              onChange={(e) => updateRule(idx, { operator: e.target.value as RoutingOperator })}
              className="px-2 py-1.5 text-xs bg-gray-800 border border-gray-700 rounded text-gray-100 focus:outline-none focus:border-cyan-500"
            >
              {ROUTING_OPERATORS.map((op) => (
                <option key={op.value} value={op.value}>{op.label}</option>
              ))}
            </select>
            {idx === 0 && <InfoTip tip="equals: exact match. not_equals: does not match. contains: rule value appears anywhere in the field. starts_with: field begins with rule value. All comparisons are case-insensitive." />}
          </div>
          <div className="flex items-center gap-1 flex-1 min-w-[120px]">
            <input
              type="text"
              placeholder="value"
              value={rule.value}
              onChange={(e) => updateRule(idx, { value: e.target.value })}
              className="flex-1 px-2 py-1.5 text-xs bg-gray-800 border border-gray-700 rounded text-gray-100 placeholder-gray-500 focus:outline-none focus:border-cyan-500"
            />
            {idx === 0 && <InfoTip tip="The value to match. Case-insensitive. For 'contains' this is a substring; for 'starts_with' it is a prefix. Empty string matches any field value for those operators." />}
          </div>
          <button
            type="button"
            onClick={() => removeRule(idx)}
            className="p-1 text-gray-500 hover:text-red-400 transition-colors"
            title="Remove rule"
          >
            ✕
          </button>
        </div>
      ))}
      <button
        type="button"
        onClick={addRule}
        className="text-xs text-cyan-400 hover:text-cyan-300 transition-colors"
      >
        + Add rule
      </button>
      {rules.length === 0 && (
        <p className="text-xs text-gray-500">No rules — enable "Default" to use this as the fallback blueprint.</p>
      )}
    </div>
  );
}

// ── StepSelector ─────────────────────────────────────────────────────────────

interface StepSelectorProps {
  selected: WorkflowStepId[];
  onChange: (steps: WorkflowStepId[]) => void;
}

function StepSelector({ selected, onChange }: StepSelectorProps) {
  function toggle(value: WorkflowStepId) {
    if (selected.includes(value)) {
      onChange(selected.filter((s) => s !== value));
    } else {
      onChange([...selected, value]);
    }
  }

  return (
    <div className="flex flex-wrap gap-1.5">
      {PIPELINE_STEP_OPTIONS.map((opt) => {
        const active = selected.includes(opt.value);
        return (
          <button
            key={opt.value}
            type="button"
            onClick={() => toggle(opt.value)}
            className={[
              'px-2 py-1 text-xs rounded border transition-colors',
              active
                ? 'bg-cyan-500/15 border-cyan-500/40 text-cyan-300'
                : 'bg-gray-800 border-gray-700 text-gray-400 hover:border-gray-600',
            ].join(' ')}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}

// ── BlueprintForm ─────────────────────────────────────────────────────────────

interface BlueprintFormProps {
  initial: UpsertNamedWorkflowBlueprintRequest;
  onSave: (req: UpsertNamedWorkflowBlueprintRequest) => Promise<void>;
  onCancel: () => void;
  isSaving: boolean;
}

function BlueprintForm({ initial, onSave, onCancel, isSaving }: BlueprintFormProps) {
  const [form, setForm] = useState<UpsertNamedWorkflowBlueprintRequest>(initial);

  function patch(changes: Partial<UpsertNamedWorkflowBlueprintRequest>) {
    setForm((prev) => ({ ...prev, ...changes }));
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    await onSave(form);
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-5">
      {/* Display name */}
      <div>
        <label className="block text-xs font-medium text-gray-400 mb-1">
          Blueprint name
          <InfoTip tip="A human-readable label for this pipeline variant (e.g. 'Security Incidents'). A URL-safe ID is auto-generated from this name and used to cache the compiled pipeline graph." />
        </label>
        <input
          type="text"
          required
          placeholder="e.g. Security Incidents"
          value={form.displayName}
          onChange={(e) => patch({ displayName: e.target.value })}
          className="w-full px-3 py-2 text-sm bg-gray-800 border border-gray-700 rounded-lg text-gray-100 placeholder-gray-500 focus:outline-none focus:border-cyan-500"
        />
      </div>

      {/* Default flag */}
      <label className="flex items-center gap-2 cursor-pointer">
        <input
          type="checkbox"
          checked={form.isDefault}
          onChange={(e) => patch({ isDefault: e.target.checked })}
          className="w-4 h-4 rounded border-gray-600 bg-gray-800 accent-cyan-500"
        />
        <span className="text-sm text-gray-300">Use as default fallback blueprint</span>
        <InfoTip tip="When enabled, this blueprint catches all tickets that don't match any non-default blueprint's routing rules. Only one blueprint can be the default — it replaces the built-in Playbook #1 as the fallback." />
      </label>

      {/* Routing rules */}
      <div>
        <label className="block text-xs font-medium text-gray-400 mb-2">
          Routing rules
          <InfoTip tip="All rules in a blueprint must match (AND logic). Blueprints are evaluated top-to-bottom in the list — the first blueprint whose rules all match wins. Leave rules empty only if this is the default blueprint." />
        </label>
        <RuleEditor rules={form.routingRules} onChange={(rules) => patch({ routingRules: rules })} />
      </div>

      {/* Pipeline steps */}
      <div>
        <label className="block text-xs font-medium text-gray-400 mb-2">
          Pipeline steps
          <InfoTip tip="The ordered set of steps this blueprint runs for matched tickets. Remove a step to bypass it entirely — e.g. remove hitl_pause for ticket types that need no human review before Jira creation." />
        </label>
        <StepSelector
          selected={form.pipelineSteps}
          onChange={(steps) => patch({ pipelineSteps: steps })}
        />
      </div>

      <div className="flex gap-3 pt-1">
        <button
          type="submit"
          disabled={isSaving || !form.displayName.trim()}
          className="px-4 py-2 text-sm font-medium bg-cyan-600 hover:bg-cyan-500 disabled:opacity-50 text-white rounded-lg transition-colors"
        >
          {isSaving ? 'Saving…' : 'Save blueprint'}
        </button>
        <button
          type="button"
          onClick={onCancel}
          className="px-4 py-2 text-sm text-gray-400 hover:text-gray-200 transition-colors"
        >
          Cancel
        </button>
      </div>
    </form>
  );
}

// ── BlueprintCard ─────────────────────────────────────────────────────────────

interface BlueprintCardProps {
  blueprint: NamedWorkflowBlueprint;
  onEdit: () => void;
  onDelete: () => void;
}

function BlueprintCard({ blueprint, onEdit, onDelete }: BlueprintCardProps) {
  const [confirmDelete, setConfirmDelete] = useState(false);

  return (
    <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl p-4 space-y-3">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-2 min-w-0">
          <span className="font-medium text-gray-900 dark:text-gray-100 text-sm truncate">
            {blueprint.displayName}
          </span>
          {blueprint.isDefault && (
            <span className="shrink-0 px-1.5 py-0.5 rounded text-xs bg-indigo-500/10 border border-indigo-500/30 text-indigo-400">
              default
            </span>
          )}
          <span className="shrink-0 text-xs text-gray-500 font-mono">{blueprint.blueprintId}</span>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <button
            onClick={onEdit}
            className="px-2 py-1 text-xs text-gray-400 hover:text-gray-200 border border-gray-700 hover:border-gray-500 rounded transition-colors"
          >
            Edit
          </button>
          {confirmDelete ? (
            <span className="flex items-center gap-1">
              <button
                onClick={onDelete}
                className="px-2 py-1 text-xs text-red-400 border border-red-500/30 rounded hover:bg-red-500/10 transition-colors"
              >
                Confirm
              </button>
              <button
                onClick={() => setConfirmDelete(false)}
                className="px-2 py-1 text-xs text-gray-500 hover:text-gray-300 transition-colors"
              >
                Cancel
              </button>
            </span>
          ) : (
            <button
              onClick={() => setConfirmDelete(true)}
              className="px-2 py-1 text-xs text-gray-500 hover:text-red-400 border border-gray-700 hover:border-red-500/40 rounded transition-colors"
            >
              Delete
            </button>
          )}
        </div>
      </div>

      {/* Routing rules */}
      {blueprint.routingRules.length > 0 ? (
        <div className="flex flex-wrap gap-1.5">
          {blueprint.routingRules.map((rule, i) => (
            <RuleChip key={i} rule={rule} />
          ))}
        </div>
      ) : (
        <p className="text-xs text-gray-500">No routing rules — {blueprint.isDefault ? 'catches all unmatched tickets' : 'unreachable (add rules or mark as default)'}</p>
      )}

      {/* Pipeline steps */}
      {blueprint.pipelineSteps.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {blueprint.pipelineSteps.map((step) => (
            <span
              key={step}
              className="px-1.5 py-0.5 text-xs rounded bg-gray-800 border border-gray-700 text-gray-400 font-mono"
            >
              {step}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────────

type FormMode = { kind: 'none' } | { kind: 'create' } | { kind: 'edit'; blueprint: NamedWorkflowBlueprint };

export default function WorkflowRoutes() {
  const [blueprints, setBlueprints] = useState<NamedWorkflowBlueprint[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [formMode, setFormMode] = useState<FormMode>({ kind: 'none' });
  const [isSaving, setIsSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setIsLoading(true);
    setLoadError(null);
    try {
      const items = await listWorkflowBlueprints();
      setBlueprints(items);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : 'Failed to load blueprints');
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  async function handleSave(req: UpsertNamedWorkflowBlueprintRequest) {
    setIsSaving(true);
    setSaveError(null);
    try {
      if (formMode.kind === 'create') {
        await createWorkflowBlueprint(req);
      } else if (formMode.kind === 'edit') {
        await updateWorkflowBlueprint(formMode.blueprint.blueprintId, req);
      }
      setFormMode({ kind: 'none' });
      await load();
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : 'Save failed');
    } finally {
      setIsSaving(false);
    }
  }

  async function handleDelete(blueprintId: string) {
    try {
      await deleteWorkflowBlueprint(blueprintId);
      await load();
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : 'Delete failed');
    }
  }

  function formInitial(): UpsertNamedWorkflowBlueprintRequest {
    if (formMode.kind === 'edit') {
      const b = formMode.blueprint;
      return {
        displayName: b.displayName,
        routingRules: b.routingRules,
        isDefault: b.isDefault,
        pipelineSteps: b.pipelineSteps,
        isNotReadyPathEnabled: b.isNotReadyPathEnabled,
        readyPathSteps: b.readyPathSteps,
        notReadyPathSteps: b.notReadyPathSteps,
      };
    }
    return EMPTY_BLUEPRINT;
  }

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-lg font-semibold text-gray-900 dark:text-gray-100">Workflow Routes</h2>
          <p className="text-sm text-gray-500 mt-0.5">
            Route incoming ServiceNow tickets to different pipeline blueprints based on their fields.
            Blueprints are evaluated in order — the first whose rules all match wins.
          </p>
        </div>
        {formMode.kind === 'none' && (
          <button
            onClick={() => { setSaveError(null); setFormMode({ kind: 'create' }); }}
            className="px-3 py-2 text-sm font-medium bg-cyan-600 hover:bg-cyan-500 text-white rounded-lg transition-colors shrink-0"
          >
            + New blueprint
          </button>
        )}
      </div>

      {/* Inline form */}
      {formMode.kind !== 'none' && (
        <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl p-5">
          <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100 mb-4">
            {formMode.kind === 'create' ? 'New blueprint' : `Edit — ${formMode.blueprint.displayName}`}
          </h3>
          {saveError && (
            <div className="mb-4 px-3 py-2 rounded-lg bg-red-500/10 border border-red-500/20 text-sm text-red-400">
              {saveError}
            </div>
          )}
          <BlueprintForm
            initial={formInitial()}
            onSave={handleSave}
            onCancel={() => { setFormMode({ kind: 'none' }); setSaveError(null); }}
            isSaving={isSaving}
          />
        </div>
      )}

      {/* Blueprint list */}
      {isLoading ? (
        <div className="text-sm text-gray-500 py-8 text-center">Loading blueprints…</div>
      ) : loadError ? (
        <div className="px-4 py-3 rounded-lg bg-red-500/10 border border-red-500/20 text-sm text-red-400">
          {loadError}
        </div>
      ) : blueprints.length === 0 ? (
        <div className="text-center py-12 text-gray-500">
          <div className="text-4xl mb-3 opacity-40">⬠</div>
          <p className="text-sm font-medium">No named blueprints</p>
          <p className="text-xs mt-1 text-gray-600">
            All tickets use the default Playbook #1 pipeline. Add a blueprint to route specific
            ticket types to custom pipelines.
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {blueprints.map((bp) => (
            <BlueprintCard
              key={bp.blueprintId}
              blueprint={bp}
              onEdit={() => { setSaveError(null); setFormMode({ kind: 'edit', blueprint: bp }); }}
              onDelete={() => handleDelete(bp.blueprintId)}
            />
          ))}
          <p className="text-xs text-gray-600 pt-1">
            Routing order: blueprints are matched top-to-bottom. The first match wins. The default
            blueprint (if set) catches everything else.
          </p>
        </div>
      )}
    </div>
  );
}
