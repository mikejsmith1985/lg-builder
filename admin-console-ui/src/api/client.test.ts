// Tests for the API client — verifies all exported functions are present
// and that the module loads without errors.
import { describe, it, expect, vi } from 'vitest';

// Mock axios to prevent actual HTTP requests in unit tests
vi.mock('axios', async () => {
  const actual = await vi.importActual<typeof import('axios')>('axios');
  return {
    ...actual,
    default: {
      ...actual.default,
      create: vi.fn(() => ({
        get: vi.fn(),
        post: vi.fn(),
        delete: vi.fn(),
      })),
      isAxiosError: actual.default.isAxiosError,
    },
  };
});

describe('API client exports', () => {
  it('exports all workflow CRUD functions', async () => {
    const client = await import('./client');
    expect(typeof client.getWorkflows).toBe('function');
    expect(typeof client.createWorkflow).toBe('function');
    expect(typeof client.deleteWorkflow).toBe('function');
  });

  it('exports all watcher CRUD and test functions', async () => {
    const client = await import('./client');
    expect(typeof client.getWatchers).toBe('function');
    expect(typeof client.createWatcher).toBe('function');
    expect(typeof client.deleteWatcher).toBe('function');
    expect(typeof client.testWatcherConnection).toBe('function');
  });

  it('exports stop event approval functions', async () => {
    const client = await import('./client');
    expect(typeof client.getStopEvents).toBe('function');
    expect(typeof client.submitStopEventDecision).toBe('function');
  });

  it('exports notification route functions', async () => {
    const client = await import('./client');
    expect(typeof client.getNotificationRoutes).toBe('function');
    expect(typeof client.createNotificationRoute).toBe('function');
    expect(typeof client.deleteNotificationRoute).toBe('function');
    expect(typeof client.testDiscordWebhook).toBe('function');
  });
});
