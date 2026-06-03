// Frontend step catalog — the single place that lists the optional workflow steps and
// how to render each one. Mirrors the backend workflow_step_catalog.py. Replaces the old
// if/else card dispatch + the hardcoded OPTIONAL_STEP_IDS array, so adding an optional step
// is one entry here (its card component must be statically imported, hence the render fn).

import React from 'react';
import type { JiraConfig, ServiceNowCloseConfig, WorkflowFullDefinitionPayload, WorkflowStepId } from '../types';
import { GapAnalysisStepCard } from '../components/step-cards/GapAnalysisStepCard';
import { HitlPauseStepCard } from '../components/step-cards/HitlPauseStepCard';
import { JiraCreateStepCard } from '../components/step-cards/JiraCreateStepCard';
import { ServiceNowWritebackStepCard } from '../components/step-cards/ServiceNowWritebackStepCard';
import { CloseServiceNowStepCard } from '../components/step-cards/CloseServiceNowStepCard';

/** Which external system (or none) a step acts against. Drives the friendly connector grouping. */
export type ConnectorKind = 'servicenow' | 'jira' | 'internal';

export const CONNECTOR_LABELS: Record<ConnectorKind, string> = {
  servicenow: 'ServiceNow',
  jira: 'Jira',
  internal: 'Workflow',
};

/** The shared controls every step card needs (toggle, move, remove, expand). */
export interface StepCardSharedProps {
  isEnabled: boolean;
  onToggle: (enabled: boolean) => void;
  canMoveUp: boolean;
  canMoveDown: boolean;
  onMoveUp: () => void;
  onMoveDown: () => void;
  onRemove: () => void;
  isExpanded: boolean;
  onToggleExpand: () => void;
}

/** Everything a descriptor's render fn needs to wire up its (possibly connector-specific) card. */
export interface StepRenderContext {
  sharedProps: StepCardSharedProps;
  draft: WorkflowFullDefinitionPayload;
  setDraft: React.Dispatch<React.SetStateAction<WorkflowFullDefinitionPayload>>;
  isSaving: boolean;
}

export interface OptionalStepDescriptor {
  stepId: WorkflowStepId;
  label: string;
  connectorKind: ConnectorKind;
  render: (ctx: StepRenderContext) => React.ReactNode;
}

// ── THE CATALOG — add an optional step here and the editor picks it up everywhere ──
export const OPTIONAL_STEP_CATALOG: OptionalStepDescriptor[] = [
  {
    stepId: 'gap_analysis',
    label: 'Gap Analysis',
    connectorKind: 'internal',
    render: ({ sharedProps }) => <GapAnalysisStepCard {...sharedProps} />,
  },
  {
    stepId: 'hitl_pause',
    label: 'HITL Pause',
    connectorKind: 'internal',
    render: ({ sharedProps }) => <HitlPauseStepCard {...sharedProps} />,
  },
  {
    stepId: 'jira_create',
    label: 'Jira Create',
    connectorKind: 'jira',
    render: ({ sharedProps, draft, setDraft, isSaving }) => (
      <JiraCreateStepCard
        {...sharedProps}
        isSaving={isSaving}
        jira={draft.jira ?? undefined}
        onChange={(cfg: JiraConfig) => setDraft((prev) => ({ ...prev, jira: cfg }))}
        snowFields={draft.servicenow?.issueTypes?.[0]?.selectedFields ?? []}
      />
    ),
  },
  {
    stepId: 'servicenow_writeback',
    label: 'ServiceNow Writeback',
    connectorKind: 'servicenow',
    render: ({ sharedProps }) => <ServiceNowWritebackStepCard {...sharedProps} />,
  },
  {
    stepId: 'servicenow_close',
    label: 'Close ServiceNow Ticket',
    connectorKind: 'servicenow',
    render: ({ sharedProps, draft, setDraft, isSaving }) => (
      <CloseServiceNowStepCard
        {...sharedProps}
        isSaving={isSaving}
        config={draft.servicenowClose}
        onChange={(cfg: ServiceNowCloseConfig) => setDraft((prev) => ({ ...prev, servicenowClose: cfg }))}
      />
    ),
  },
];

/** Optional step IDs in catalog order — used for ordering / move logic. */
export const OPTIONAL_STEP_IDS: WorkflowStepId[] = OPTIONAL_STEP_CATALOG.map((d) => d.stepId);

/** Look up an optional step's descriptor (for rendering its card and friendly label). */
export function getOptionalStepDescriptor(stepId: WorkflowStepId): OptionalStepDescriptor | undefined {
  return OPTIONAL_STEP_CATALOG.find((d) => d.stepId === stepId);
}
