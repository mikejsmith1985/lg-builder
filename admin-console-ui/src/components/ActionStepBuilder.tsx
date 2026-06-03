// ActionStepBuilder — the composable "ready path" builder.
//
// Authors compose the ready path from generic actions (Create / Writeback / Close) bound to a
// connector (Jira / GitHub / ServiceNow). Actions are repeatable and reorderable, so a flow can say
// "Create → Jira" AND "Create → GitHub" and a "Writeback → ServiceNow", in any order. The palette
// only offers the (action, connector) pairs the backend can actually execute today.

import React, { useState } from 'react';
import type { ActionStep, ActionKind, ActionConnector } from '../types';
import { DarkInput } from './form/DarkInput';

// ── Vocabulary ────────────────────────────────────────────────────────────────

const ACTION_LABELS: Record<ActionKind, string> = {
  create: 'Create',
  writeback: 'Writeback',
  close: 'Close',
};

const CONNECTOR_LABELS: Record<ActionConnector, string> = {
  jira: 'Jira',
  github: 'GitHub',
  servicenow: 'ServiceNow',
};

// A small colour dot per connector — avoids font/emoji rendering quirks across platforms.
const CONNECTOR_DOT_CLASS: Record<ActionConnector, string> = {
  jira: 'bg-blue-400',
  github: 'bg-purple-400',
  servicenow: 'bg-emerald-400',
};

// The pairs the backend executes today. Jira create + ServiceNow writeback reuse existing code;
// GitHub create/writeback/close run through the GitHub write connector. Other pairs are not offered
// because the orchestrator would reject them — keeping the palette honest.
const SUPPORTED_PAIRS: Record<ActionKind, ActionConnector[]> = {
  create: ['jira', 'github'],
  writeback: ['servicenow', 'github'],
  close: ['github'],
};

const ACTION_ORDER: ActionKind[] = ['create', 'writeback', 'close'];

/** Human title for a card, e.g. "Create → Jira". */
export function actionStepTitle(step: ActionStep): string {
  return `${ACTION_LABELS[step.actionKind]} → ${CONNECTOR_LABELS[step.connector]}`;
}

// Counter makes generated instance ids unique within a session without relying on wall-clock time
// (so two actions added in the same millisecond never collide and React keys stay stable).
let actionInstanceCounter = 0;
function nextInstanceId(actionKind: ActionKind, connector: ActionConnector): string {
  actionInstanceCounter += 1;
  return `${actionKind}-${connector}-${actionInstanceCounter}`;
}

// ── Per-action config editors ─────────────────────────────────────────────────

function parseLabels(value: string): string[] {
  return value.split(',').map((label) => label.trim()).filter(Boolean);
}

function ActionConfigEditor({
  step,
  onConfigChange,
  isSaving,
}: {
  step: ActionStep;
  onConfigChange: (config: Record<string, unknown>) => void;
  isSaving: boolean;
}) {
  const config = step.config ?? {};
  const labels = Array.isArray(config['labels']) ? (config['labels'] as string[]) : [];
  const comment = typeof config['comment'] === 'string' ? (config['comment'] as string) : '';

  // GitHub create — optional labels for the new issue.
  if (step.connector === 'github' && step.actionKind === 'create') {
    return (
      <label className="block">
        <span className="text-xs text-gray-400">Issue labels (comma-separated)</span>
        <DarkInput
          value={labels.join(', ')}
          disabled={isSaving}
          placeholder="intake, automated"
          onChange={(event) => onConfigChange({ ...config, labels: parseLabels(event.target.value) })}
        />
      </label>
    );
  }

  // GitHub writeback — a comment plus optional labels to add.
  if (step.connector === 'github' && step.actionKind === 'writeback') {
    return (
      <div className="space-y-2">
        <label className="block">
          <span className="text-xs text-gray-400">Comment</span>
          <DarkInput
            value={comment}
            disabled={isSaving}
            placeholder="Linked from the originating ticket."
            onChange={(event) => onConfigChange({ ...config, comment: event.target.value })}
          />
        </label>
        <label className="block">
          <span className="text-xs text-gray-400">Labels to add (comma-separated)</span>
          <DarkInput
            value={labels.join(', ')}
            disabled={isSaving}
            placeholder="triaged"
            onChange={(event) => onConfigChange({ ...config, labels: parseLabels(event.target.value) })}
          />
        </label>
      </div>
    );
  }

  // GitHub close — optional closing comment.
  if (step.connector === 'github' && step.actionKind === 'close') {
    return (
      <label className="block">
        <span className="text-xs text-gray-400">Closing comment (optional)</span>
        <DarkInput
          value={comment}
          disabled={isSaving}
          placeholder="Delivered — closing."
          onChange={(event) => onConfigChange({ ...config, comment: event.target.value })}
        />
      </label>
    );
  }

  // Jira create — uses the Jira connection settings (configured on the Jira Create spine card).
  if (step.connector === 'jira' && step.actionKind === 'create') {
    return (
      <p className="text-xs text-gray-500 italic">
        Uses your Jira connection and field mapping (configured on the Jira Create card above).
      </p>
    );
  }

  // ServiceNow writeback — writes the DOR-ready comment + status to the originating ticket.
  if (step.connector === 'servicenow' && step.actionKind === 'writeback') {
    return (
      <p className="text-xs text-gray-500 italic">
        Marks the originating ServiceNow ticket ready for development and links the created issue.
      </p>
    );
  }

  return null;
}

// ── Single action card ────────────────────────────────────────────────────────

function ActionStepCard({
  step,
  index,
  total,
  isSaving,
  onMove,
  onRemove,
  onConfigChange,
}: {
  step: ActionStep;
  index: number;
  total: number;
  isSaving: boolean;
  onMove: (direction: 'up' | 'down') => void;
  onRemove: () => void;
  onConfigChange: (config: Record<string, unknown>) => void;
}) {
  return (
    <div
      className="bg-gray-800/60 border border-gray-700 rounded-xl p-3 space-y-2"
      role="listitem"
      aria-label={actionStepTitle(step)}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-semibold text-gray-100 flex items-center gap-1.5">
          <span aria-hidden className={`w-2 h-2 rounded-full inline-block ${CONNECTOR_DOT_CLASS[step.connector]}`} />
          {actionStepTitle(step)}
        </span>
        <div className="flex items-center gap-1">
          <button
            type="button" aria-label="Move up" title="Move up"
            disabled={isSaving || index === 0}
            onClick={() => onMove('up')}
            className="px-2 py-1 text-xs text-gray-400 hover:text-cyan-400 disabled:opacity-30"
          >▲</button>
          <button
            type="button" aria-label="Move down" title="Move down"
            disabled={isSaving || index === total - 1}
            onClick={() => onMove('down')}
            className="px-2 py-1 text-xs text-gray-400 hover:text-cyan-400 disabled:opacity-30"
          >▼</button>
          <button
            type="button" aria-label="Remove action" title="Remove"
            disabled={isSaving}
            onClick={onRemove}
            className="px-2 py-1 text-xs text-gray-400 hover:text-rose-400 disabled:opacity-30"
          >✕</button>
        </div>
      </div>
      <ActionConfigEditor step={step} onConfigChange={onConfigChange} isSaving={isSaving} />
    </div>
  );
}

// ── Add-action control (pick Action → pick Connector) ──────────────────────────

function AddActionControl({
  isSaving,
  onAdd,
}: {
  isSaving: boolean;
  onAdd: (actionKind: ActionKind, connector: ActionConnector) => void;
}) {
  const [pendingAction, setPendingAction] = useState<ActionKind | null>(null);

  if (pendingAction === null) {
    return (
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs text-gray-500">Add action:</span>
        {ACTION_ORDER.map((actionKind) => (
          <button
            key={actionKind} type="button" disabled={isSaving}
            onClick={() => setPendingAction(actionKind)}
            className="text-xs px-3 py-1.5 bg-gray-800 border border-gray-700 text-gray-300 rounded-lg hover:bg-gray-700 disabled:opacity-50 transition-colors"
          >
            + {ACTION_LABELS[actionKind]}
          </button>
        ))}
      </div>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="text-xs text-gray-500">{ACTION_LABELS[pendingAction]} on:</span>
      {SUPPORTED_PAIRS[pendingAction].map((connector) => (
        <button
          key={connector} type="button" disabled={isSaving}
          onClick={() => { onAdd(pendingAction, connector); setPendingAction(null); }}
          className="text-xs px-3 py-1.5 bg-cyan-500/10 border border-cyan-500/40 text-cyan-300 rounded-lg hover:bg-cyan-500/20 disabled:opacity-50 transition-colors"
        >
          {CONNECTOR_LABELS[connector]}
        </button>
      ))}
      <button
        type="button"
        onClick={() => setPendingAction(null)}
        className="text-xs px-2 py-1.5 text-gray-500 hover:text-gray-300"
      >
        Cancel
      </button>
    </div>
  );
}

// ── Main component ─────────────────────────────────────────────────────────────

export interface ActionStepBuilderProps {
  actionSteps: ActionStep[];
  onChange: (next: ActionStep[]) => void;
  isSaving: boolean;
}

/**
 * The composable ready-path builder: an ordered, repeatable list of connector actions with an
 * "Add action" flow. Emits the full next array on every edit so the parent owns blueprint state.
 */
export default function ActionStepBuilder({ actionSteps, onChange, isSaving }: ActionStepBuilderProps) {
  const moveStep = (index: number, direction: 'up' | 'down') => {
    const target = direction === 'up' ? index - 1 : index + 1;
    if (target < 0 || target >= actionSteps.length) return;
    const next = [...actionSteps];
    [next[index], next[target]] = [next[target], next[index]];
    onChange(next);
  };

  const removeStep = (index: number) => {
    onChange(actionSteps.filter((_, stepIndex) => stepIndex !== index));
  };

  const addStep = (actionKind: ActionKind, connector: ActionConnector) => {
    onChange([
      ...actionSteps,
      { instanceId: nextInstanceId(actionKind, connector), actionKind, connector, config: {} },
    ]);
  };

  const changeConfig = (index: number, config: Record<string, unknown>) => {
    onChange(actionSteps.map((step, stepIndex) => (stepIndex === index ? { ...step, config } : step)));
  };

  return (
    <div className="bg-gray-800/40 border border-gray-700 rounded-xl p-4 space-y-3">
      <div>
        <h3 className="text-sm font-semibold text-gray-100">Ready-path actions</h3>
        <p className="text-xs text-gray-400 mt-0.5">
          What happens after a ticket passes validation. Add Create / Writeback / Close actions bound to
          a connector — in any order, as many as you need.
        </p>
      </div>

      {actionSteps.length === 0 ? (
        <p className="text-xs text-gray-500 italic">No actions yet — add one below.</p>
      ) : (
        <div className="space-y-2" role="list" aria-label="Ready-path actions">
          {actionSteps.map((step, index) => (
            <ActionStepCard
              key={step.instanceId}
              step={step}
              index={index}
              total={actionSteps.length}
              isSaving={isSaving}
              onMove={(direction) => moveStep(index, direction)}
              onRemove={() => removeStep(index)}
              onConfigChange={(config) => changeConfig(index, config)}
            />
          ))}
        </div>
      )}

      <AddActionControl isSaving={isSaving} onAdd={addStep} />
    </div>
  );
}
