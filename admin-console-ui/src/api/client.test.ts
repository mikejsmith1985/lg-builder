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

  it('exports config API functions for ServiceNow, Jira, and Runner', async () => {
    const client = await import('./client');
    expect(typeof client.getAdminConfig).toBe('function');
    expect(typeof client.saveServiceNowConfig).toBe('function');
    expect(typeof client.saveJiraConfig).toBe('function');
    expect(typeof client.saveRunnerConfig).toBe('function');
    expect(typeof client.saveRuntimeConfig).toBe('function');
    expect(typeof client.getRuntimeStatus).toBe('function');
    expect(typeof client.testServiceNowConnection).toBe('function');
    expect(typeof client.testJiraConnection).toBe('function');
  });

  it('exports stop event approval functions', async () => {
    const client = await import('./client');
    expect(typeof client.getStopEvents).toBe('function');
    expect(typeof client.submitStopEventDecision).toBe('function');
    expect(typeof client.reopenStopEventDecision).toBe('function');
  });

  it('exports notification channel functions', async () => {
    const client = await import('./client');
    expect(typeof client.addNotificationChannel).toBe('function');
    expect(typeof client.deleteNotificationChannel).toBe('function');
    expect(typeof client.testNotificationChannel).toBe('function');
    expect(typeof client.saveValidationConfig).toBe('function');
  });
});
