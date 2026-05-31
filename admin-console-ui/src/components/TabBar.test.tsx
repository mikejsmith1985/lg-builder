// Tests for TabBar shared component
// Verifies tab rendering, active state, click behavior, and ARIA attributes

import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import TabBar from './TabBar';

const TABS = [
  { id: 'tab-a', label: 'Section A' },
  { id: 'tab-b', label: 'Section B' },
  { id: 'tab-c', label: 'Section C' },
];

describe('TabBar', () => {
  it('renders all tab labels', () => {
    render(<TabBar tabs={TABS} activeTabId="tab-a" onTabChange={vi.fn()} />);
    expect(screen.getByText('Section A')).toBeInTheDocument();
    expect(screen.getByText('Section B')).toBeInTheDocument();
    expect(screen.getByText('Section C')).toBeInTheDocument();
  });

  it('marks the active tab with aria-selected="true"', () => {
    render(<TabBar tabs={TABS} activeTabId="tab-b" onTabChange={vi.fn()} />);
    expect(screen.getByRole('tab', { name: 'Section B' })).toHaveAttribute('aria-selected', 'true');
  });

  it('marks inactive tabs with aria-selected="false"', () => {
    render(<TabBar tabs={TABS} activeTabId="tab-a" onTabChange={vi.fn()} />);
    expect(screen.getByRole('tab', { name: 'Section B' })).toHaveAttribute('aria-selected', 'false');
    expect(screen.getByRole('tab', { name: 'Section C' })).toHaveAttribute('aria-selected', 'false');
  });

  it('calls onTabChange with the clicked tab id', async () => {
    const handleTabChange = vi.fn();
    render(<TabBar tabs={TABS} activeTabId="tab-a" onTabChange={handleTabChange} />);

    await userEvent.click(screen.getByRole('tab', { name: 'Section C' }));
    expect(handleTabChange).toHaveBeenCalledWith('tab-c');
  });

  it('does not call onTabChange when clicking the already-active tab', async () => {
    const handleTabChange = vi.fn();
    render(<TabBar tabs={TABS} activeTabId="tab-a" onTabChange={handleTabChange} />);

    await userEvent.click(screen.getByRole('tab', { name: 'Section A' }));
    expect(handleTabChange).not.toHaveBeenCalled();
  });

  it('renders all tabs with role="tab"', () => {
    render(<TabBar tabs={TABS} activeTabId="tab-a" onTabChange={vi.fn()} />);
    expect(screen.getAllByRole('tab')).toHaveLength(3);
  });
});
