// Smoke tests for the root App component — verifies all 5 routes render without crashing.
import { describe, it, expect, vi } from 'vitest';
import { render } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Dashboard from './pages/Dashboard';
import WorkflowEditor from './pages/WorkflowEditor';
import WatcherManager from './pages/WatcherManager';
import NotificationRoutes from './pages/NotificationRoutes';
import StopEventQueue from './pages/StopEventQueue';

// Prevent real HTTP calls during unit tests
vi.mock('./api/client', () => ({
  getWorkflows: vi.fn().mockResolvedValue([]),
  createWorkflow: vi.fn().mockResolvedValue({}),
  deleteWorkflow: vi.fn().mockResolvedValue(undefined),
  getWatchers: vi.fn().mockResolvedValue([]),
  createWatcher: vi.fn().mockResolvedValue({}),
  deleteWatcher: vi.fn().mockResolvedValue(undefined),
  testWatcherConnection: vi.fn().mockResolvedValue({ success: true, message: 'ok' }),
  getStopEvents: vi.fn().mockResolvedValue([]),
  submitStopEventDecision: vi.fn().mockResolvedValue({}),
  getNotificationRoutes: vi.fn().mockResolvedValue([]),
  createNotificationRoute: vi.fn().mockResolvedValue({}),
  deleteNotificationRoute: vi.fn().mockResolvedValue(undefined),
  testDiscordWebhook: vi.fn().mockResolvedValue({ success: true, message: 'ok' }),
}));

function renderWithRouter(component: React.ReactElement) {
  return render(<MemoryRouter>{component}</MemoryRouter>);
}

describe('App routes smoke test', () => {
  it('Dashboard renders without crashing', () => {
    renderWithRouter(<Dashboard />);
    expect(document.body).toBeTruthy();
  });

  it('WorkflowEditor renders without crashing', () => {
    renderWithRouter(<WorkflowEditor />);
    expect(document.body).toBeTruthy();
  });

  it('WatcherManager renders without crashing', () => {
    renderWithRouter(<WatcherManager />);
    expect(document.body).toBeTruthy();
  });

  it('NotificationRoutes renders without crashing', () => {
    renderWithRouter(<NotificationRoutes />);
    expect(document.body).toBeTruthy();
  });

  it('StopEventQueue renders without crashing', () => {
    renderWithRouter(<StopEventQueue />);
    expect(document.body).toBeTruthy();
  });
});
