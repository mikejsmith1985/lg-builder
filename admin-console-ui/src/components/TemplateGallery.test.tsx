// Tests for the TemplateGallery component.
// Verifies template loading, card rendering, category filtering, apply behavior with
// credential-preserving config hand-off, the collapsed summary state, and graceful
// handling of an empty catalog or apply failure.

import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import TemplateGallery from './TemplateGallery';
import type { AdminConsoleConfig, WorkflowTemplate } from '../types';

const { mockTemplates, mockMergedConfig } = vi.hoisted(() => ({
  mockTemplates: [
    {
      templateId: 'sdlc_feature_delivery',
      name: 'Software Feature Delivery',
      category: 'Software Delivery',
      description: 'End-to-end SDLC pipeline.',
      icon: '🚀',
      isBuiltin: true,
    },
    {
      templateId: 'bpa_approval',
      name: 'Business Process Approval',
      category: 'Business Process',
      description: 'Straight-through approval.',
      icon: '✅',
      isBuiltin: true,
    },
  ] as WorkflowTemplate[],
  mockMergedConfig: { configId: 'cfg-1', configName: 'merged' } as AdminConsoleConfig,
}));

vi.mock('../api/client', () => ({
  getWorkflowTemplates: vi.fn().mockResolvedValue(mockTemplates),
  applyWorkflowTemplate: vi.fn().mockResolvedValue(mockMergedConfig),
  deleteCustomTemplate: vi.fn().mockResolvedValue(undefined),
}));

function renderGallery(overrides?: {
  onTemplateApplied?: (config: AdminConsoleConfig, template: WorkflowTemplate) => void;
  onStartFromScratch?: () => void;
}) {
  return render(
    <TemplateGallery
      onTemplateApplied={overrides?.onTemplateApplied ?? vi.fn()}
      onStartFromScratch={overrides?.onStartFromScratch ?? vi.fn()}
    />,
  );
}

describe('TemplateGallery', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders a card for every loaded template', async () => {
    renderGallery();
    expect(await screen.findByText('Software Feature Delivery')).toBeInTheDocument();
    expect(screen.getByText('Business Process Approval')).toBeInTheDocument();
  });

  it('filters templates by category when a pill is clicked', async () => {
    renderGallery();
    await screen.findByText('Software Feature Delivery');

    await userEvent.click(screen.getByRole('button', { name: 'Business Process' }));

    expect(screen.queryByText('Software Feature Delivery')).not.toBeInTheDocument();
    expect(screen.getByText('Business Process Approval')).toBeInTheDocument();
  });

  it('applies a template and hands the merged config back to the parent', async () => {
    const onTemplateApplied = vi.fn();
    const { applyWorkflowTemplate } = await import('../api/client');
    renderGallery({ onTemplateApplied });
    await screen.findByText('Software Feature Delivery');

    const useButtons = screen.getAllByRole('button', { name: /Use this template/i });
    await userEvent.click(useButtons[0]);

    await waitFor(() => {
      expect(applyWorkflowTemplate).toHaveBeenCalledWith('sdlc_feature_delivery');
    });
    expect(onTemplateApplied).toHaveBeenCalledWith(mockMergedConfig, mockTemplates[0]);
  });

  it('shows a collapsed summary with a Change button after applying', async () => {
    renderGallery();
    await screen.findByText('Software Feature Delivery');

    await userEvent.click(screen.getAllByRole('button', { name: /Use this template/i })[0]);

    expect(await screen.findByText(/Template:/i)).toBeInTheDocument();
    expect(screen.getByText('Software Feature Delivery')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Change' })).toBeInTheDocument();
  });

  it('invokes onStartFromScratch when the operator opts out of templates', async () => {
    const onStartFromScratch = vi.fn();
    renderGallery({ onStartFromScratch });
    await screen.findByText('Software Feature Delivery');

    await userEvent.click(screen.getByRole('button', { name: /Start from scratch/i }));

    expect(onStartFromScratch).toHaveBeenCalledOnce();
  });

  it('renders nothing when the catalog is empty', async () => {
    const { getWorkflowTemplates } = await import('../api/client');
    vi.mocked(getWorkflowTemplates).mockResolvedValueOnce([]);

    const { container } = renderGallery();

    await waitFor(() => {
      expect(container.querySelector('.animate-pulse')).not.toBeInTheDocument();
    });
    expect(screen.queryByText(/Start from a template/i)).not.toBeInTheDocument();
  });

  it('surfaces an error message when applying a template fails', async () => {
    const { applyWorkflowTemplate } = await import('../api/client');
    vi.mocked(applyWorkflowTemplate).mockRejectedValueOnce(new Error('Server error'));
    renderGallery();
    await screen.findByText('Software Feature Delivery');

    await userEvent.click(screen.getAllByRole('button', { name: /Use this template/i })[0]);

    expect(await screen.findByText(/Server error/i)).toBeInTheDocument();
  });
});
