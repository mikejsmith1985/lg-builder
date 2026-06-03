// Tests for WorkflowDiagramPreview component.
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import WorkflowDiagramPreview from './WorkflowDiagramPreview';
import type { WorkflowBlueprintConfig } from '../types';

const FULL_CONFIG: WorkflowBlueprintConfig = {
  pipelineSteps: ['intake', 'validation', 'gap_analysis', 'hitl_pause', 'jira_create', 'servicenow_writeback'],
  isNotReadyPathEnabled: true,
  readyPathSteps: ['jira_create', 'servicenow_writeback'],
  notReadyPathSteps: ['gap_analysis', 'hitl_pause'],
};

const MINIMAL_CONFIG: WorkflowBlueprintConfig = {
  pipelineSteps: ['intake', 'validation', 'jira_create', 'servicenow_writeback'],
  isNotReadyPathEnabled: false,
  readyPathSteps: ['jira_create', 'servicenow_writeback'],
  notReadyPathSteps: [],
};

describe('WorkflowDiagramPreview', () => {
  it('renders a step node for each pipeline step', () => {
    render(<WorkflowDiagramPreview config={FULL_CONFIG} />);
    expect(screen.getByText('Intake')).toBeInTheDocument();
    expect(screen.getByText('Validation')).toBeInTheDocument();
    expect(screen.getByText('Gap Analysis')).toBeInTheDocument();
    expect(screen.getByText('HITL Pause')).toBeInTheDocument();
    expect(screen.getByText('Jira Create')).toBeInTheDocument();
    expect(screen.getByText('Writeback')).toBeInTheDocument();
  });

  it('applies emerald styling to ready-path steps', () => {
    render(<WorkflowDiagramPreview config={FULL_CONFIG} />);
    const jiraNode = screen.getByTitle('Jira Create');
    expect(jiraNode.className).toContain('emerald');
  });

  it('applies amber styling to not-ready-path steps', () => {
    render(<WorkflowDiagramPreview config={FULL_CONFIG} />);
    const gapNode = screen.getByTitle('Gap Analysis');
    expect(gapNode.className).toContain('amber');
  });

  it('applies neutral styling to shared steps not in any path', () => {
    render(<WorkflowDiagramPreview config={FULL_CONFIG} />);
    const intakeNode = screen.getByTitle('Intake');
    expect(intakeNode.className).toContain('gray');
  });

  it('shows the Ready Path legend entry', () => {
    render(<WorkflowDiagramPreview config={FULL_CONFIG} />);
    expect(screen.getByText('Ready Path')).toBeInTheDocument();
  });

  it('shows the Not Ready Path legend entry when the path is enabled', () => {
    render(<WorkflowDiagramPreview config={FULL_CONFIG} />);
    expect(screen.getByText('Not Ready Path')).toBeInTheDocument();
  });

  it('hides the Not Ready Path legend entry when the path is disabled', () => {
    render(<WorkflowDiagramPreview config={MINIMAL_CONFIG} />);
    expect(screen.queryByText('Not Ready Path')).not.toBeInTheDocument();
  });

  it('renders nothing when pipeline steps is empty', () => {
    const emptyConfig: WorkflowBlueprintConfig = {
      ...FULL_CONFIG,
      pipelineSteps: [],
    };
    const { container } = render(<WorkflowDiagramPreview config={emptyConfig} />);
    expect(container.firstChild).toBeNull();
  });

  it('renders only the steps present in pipelineSteps', () => {
    render(<WorkflowDiagramPreview config={MINIMAL_CONFIG} />);
    expect(screen.queryByText('Gap Analysis')).not.toBeInTheDocument();
    expect(screen.queryByText('HITL Pause')).not.toBeInTheDocument();
  });

  it('renders the composable ready-path actions in order when present', () => {
    const withActions: WorkflowBlueprintConfig = {
      ...MINIMAL_CONFIG,
      actionSteps: [
        { instanceId: 'g1', actionKind: 'create', connector: 'github', config: {} },
        { instanceId: 'c1', actionKind: 'create', connector: 'jira', config: {} },
        { instanceId: 'w1', actionKind: 'writeback', connector: 'servicenow', config: {} },
      ],
    };
    render(<WorkflowDiagramPreview config={withActions} />);
    expect(screen.getByText('Ready-path actions')).toBeInTheDocument();
    expect(screen.getByTitle('Create → GitHub')).toBeInTheDocument();
    expect(screen.getByTitle('Create → Jira')).toBeInTheDocument();
    expect(screen.getByTitle('Writeback → ServiceNow')).toBeInTheDocument();
  });
});
