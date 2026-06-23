// Gating tests for SectionNav — a view flagged requiresDevMode is hidden from the sub-tab strip
// unless Dev Mode is on, preserving the console's existing gating after regrouping (FR-014).
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import SectionNav from './SectionNav';
import type { NavSection } from './navModel';

// Control Dev Mode per-test by mocking the optional accessor SectionNav reads.
let mockDevModeEnabled = false;
vi.mock('../../contexts/DevModeContext', () => ({
  useOptionalDevMode: () => ({ enabled: mockDevModeEnabled }),
}));

const Stub = () => null;

const fixtureSection: NavSection = {
  id: 'fixture',
  label: 'Fixture',
  icon: '◆',
  basePath: '/fixture',
  defaultViewId: 'open',
  views: [
    { id: 'open', label: 'Open View', path: '/fixture/open', purpose: 'always visible', Component: Stub },
    { id: 'also', label: 'Also Open', path: '/fixture/also', purpose: 'always visible too', Component: Stub },
    { id: 'secret', label: 'Dev Only View', path: '/fixture/secret', purpose: 'gated', Component: Stub, requiresDevMode: true },
  ],
};

function renderNav() {
  return render(
    <MemoryRouter>
      <SectionNav section={fixtureSection} />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  mockDevModeEnabled = false;
});

describe('SectionNav dev-mode gating (FR-014)', () => {
  it('hides a requiresDevMode view when Dev Mode is off', () => {
    mockDevModeEnabled = false;
    renderNav();
    expect(screen.getByRole('link', { name: /open view/i })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /dev only view/i })).not.toBeInTheDocument();
  });

  it('shows the requiresDevMode view when Dev Mode is on', () => {
    mockDevModeEnabled = true;
    renderNav();
    expect(screen.getByRole('link', { name: /dev only view/i })).toBeInTheDocument();
  });
});
