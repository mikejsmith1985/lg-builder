// WorkflowDiagramPreview — renders a colour-coded pipeline diagram from a saved
// WorkflowBlueprintConfig. Pure React + Tailwind; no graph library required.
// Steps are coloured by which path they belong to so operators can verify their
// configuration at a glance immediately after saving.

import React from 'react';
import type { WorkflowBlueprintConfig, WorkflowStepId, ActionStep, ActionConnector } from '../types';

// ── Composable action display ──────────────────────────────────────────────

const ACTION_KIND_LABELS: Record<string, string> = { create: 'Create', writeback: 'Writeback', close: 'Close' };
const ACTION_CONNECTOR_LABELS: Record<ActionConnector, string> = {
  jira: 'Jira', github: 'GitHub', servicenow: 'ServiceNow',
};
const ACTION_CONNECTOR_DOT: Record<ActionConnector, string> = {
  jira: 'bg-blue-400', github: 'bg-purple-400', servicenow: 'bg-emerald-400',
};

function ActionNode({ step }: { step: ActionStep }) {
  return (
    <div
      className="flex items-center gap-1.5 px-3 py-2 rounded-lg border border-emerald-400/40 bg-emerald-400/10 min-w-[72px]"
      title={`${ACTION_KIND_LABELS[step.actionKind] ?? step.actionKind} → ${ACTION_CONNECTOR_LABELS[step.connector]}`}
    >
      <span aria-hidden className={`w-2 h-2 rounded-full inline-block ${ACTION_CONNECTOR_DOT[step.connector]}`} />
      <span className="text-xs font-medium text-emerald-200 leading-tight">
        {ACTION_KIND_LABELS[step.actionKind] ?? step.actionKind} → {ACTION_CONNECTOR_LABELS[step.connector]}
      </span>
    </div>
  );
}

// ── Step display metadata ──────────────────────────────────────────────────

interface StepDisplayInfo {
  label: string;
  icon: string;
}

const STEP_DISPLAY_INFO: Record<WorkflowStepId, StepDisplayInfo> = {
  intake:                 { label: 'Intake',       icon: '⬇' },
  validation:             { label: 'Validation',   icon: '✓' },
  gap_analysis:           { label: 'Gap Analysis', icon: '?' },
  hitl_pause:             { label: 'HITL Pause',   icon: '⏸' },
  jira_create:            { label: 'Jira Create',  icon: '◈' },
  servicenow_writeback:   { label: 'Writeback',    icon: '↩' },
  servicenow_close:       { label: 'Close (on Done)', icon: '✔' },
};

// ── Path membership classification ─────────────────────────────────────────

type PathMembership = 'ready' | 'not-ready' | 'both' | 'shared';

function classifyStepMembership(
  stepId: WorkflowStepId,
  readyStepSet: Set<WorkflowStepId>,
  notReadyStepSet: Set<WorkflowStepId>,
): PathMembership {
  const isInReady    = readyStepSet.has(stepId);
  const isInNotReady = notReadyStepSet.has(stepId);
  if (isInReady && isInNotReady) return 'both';
  if (isInReady)    return 'ready';
  if (isInNotReady) return 'not-ready';
  return 'shared';
}

// ── Sub-components ─────────────────────────────────────────────────────────

const MEMBERSHIP_STYLES: Record<PathMembership, { border: string; bg: string; text: string }> = {
  'ready':     { border: 'border-emerald-400/60', bg: 'bg-emerald-400/10', text: 'text-emerald-300' },
  'not-ready': { border: 'border-amber-400/60',   bg: 'bg-amber-400/10',   text: 'text-amber-300'   },
  'both':      { border: 'border-cyan-400/60',    bg: 'bg-cyan-400/10',    text: 'text-cyan-300'    },
  'shared':    { border: 'border-gray-600',        bg: 'bg-gray-800/50',    text: 'text-gray-400'    },
};

interface StepNodeProps {
  stepId: WorkflowStepId;
  membership: PathMembership;
}

function StepNode({ stepId, membership }: StepNodeProps) {
  const info   = STEP_DISPLAY_INFO[stepId];
  const styles = MEMBERSHIP_STYLES[membership];

  return (
    <div
      className={`flex flex-col items-center gap-1 px-3 py-2.5 rounded-lg border min-w-[72px] ${styles.border} ${styles.bg}`}
      title={info.label}
    >
      <span className={`text-base leading-none ${styles.text}`}>{info.icon}</span>
      <span className={`text-xs font-medium text-center leading-tight ${styles.text}`}>
        {info.label}
      </span>
    </div>
  );
}

function PipelineArrow() {
  return (
    <div className="flex items-center px-0.5 text-gray-600 shrink-0" aria-hidden>
      <svg width="18" height="12" viewBox="0 0 18 12" fill="none">
        <path
          d="M1 6 H13 M9 2 L15 6 L9 10"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    </div>
  );
}

interface LegendDotProps {
  borderClass: string;
  bgClass: string;
  label: string;
}

function LegendDot({ borderClass, bgClass, label }: LegendDotProps) {
  return (
    <span className="flex items-center gap-1.5">
      <span className={`w-2.5 h-2.5 rounded-sm border inline-block ${bgClass} ${borderClass}`} />
      <span>{label}</span>
    </span>
  );
}

// ── Main component ─────────────────────────────────────────────────────────

interface WorkflowDiagramPreviewProps {
  /** The most recently saved blueprint config to visualise. */
  config: WorkflowBlueprintConfig;
}

/**
 * Renders the saved WorkflowBlueprintConfig as a colour-coded pipeline diagram.
 * Green nodes belong to the Ready Path, amber to the Not Ready Path, and neutral
 * nodes run on every ticket regardless of readiness.
 */
export default function WorkflowDiagramPreview({ config }: WorkflowDiagramPreviewProps) {
  const readyStepSet = new Set(config.readyPathSteps as WorkflowStepId[]);
  const notReadyStepSet = config.isNotReadyPathEnabled
    ? new Set(config.notReadyPathSteps as WorkflowStepId[])
    : new Set<WorkflowStepId>();

  if (config.pipelineSteps.length === 0) {
    return null;
  }

  return (
    <div
      className="bg-gray-900 border border-gray-800 rounded-xl p-5 space-y-4"
      aria-label="Saved workflow diagram"
    >
      {/* Header row */}
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h3 className="text-xs font-medium text-gray-400 uppercase tracking-wider">
          Saved Workflow
        </h3>
        <div className="flex items-center gap-4 text-xs text-gray-500">
          <LegendDot
            borderClass="border-emerald-400/60"
            bgClass="bg-emerald-400/10"
            label="Ready Path"
          />
          {config.isNotReadyPathEnabled && (
            <LegendDot
              borderClass="border-amber-400/60"
              bgClass="bg-amber-400/10"
              label="Not Ready Path"
            />
          )}
          <LegendDot
            borderClass="border-gray-600"
            bgClass="bg-gray-800/50"
            label="Always runs"
          />
        </div>
      </div>

      {/* Pipeline steps */}
      <div className="flex items-center flex-wrap gap-y-3" role="list" aria-label="Pipeline steps">
        {(config.pipelineSteps as WorkflowStepId[]).map((stepId, index) => {
          const membership = classifyStepMembership(stepId, readyStepSet, notReadyStepSet);
          return (
            <React.Fragment key={stepId}>
              {index > 0 && <PipelineArrow />}
              <div role="listitem">
                <StepNode stepId={stepId} membership={membership} />
              </div>
            </React.Fragment>
          );
        })}
      </div>

      {/* Composable ready-path actions, in execution order — the connector actions that run for a
          Ready ticket after validation passes. */}
      {config.actionSteps && config.actionSteps.length > 0 && (
        <div className="pt-1 space-y-1.5">
          <p className="text-xs font-medium text-gray-400 uppercase tracking-wider">Ready-path actions</p>
          <div className="flex items-center flex-wrap gap-y-2" role="list" aria-label="Ready-path actions">
            {config.actionSteps.map((step, index) => (
              <React.Fragment key={step.instanceId}>
                {index > 0 && <PipelineArrow />}
                <div role="listitem">
                  <ActionNode step={step} />
                </div>
              </React.Fragment>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
