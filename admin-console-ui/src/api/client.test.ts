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
        put: vi.fn(),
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
    expect(typeof client.saveWorkflowBlueprintConfig).toBe('function');
  });

  it('exports GitHub write-connector config functions', async () => {
    const client = await import('./client');
    expect(typeof client.getGitHubConfig).toBe('function');
    expect(typeof client.saveGitHubConfig).toBe('function');
    expect(typeof client.testGitHubConnection).toBe('function');
  });

  it('exports stop event approval functions', async () => {
    const client = await import('./client');
    expect(typeof client.getStopEvents).toBe('function');
    expect(typeof client.submitStopEventDecision).toBe('function');
    expect(typeof client.reopenStopEventDecision).toBe('function');
  });

  describe('workflow blueprint API error handling', () => {
    it('preserves backend 422 detail text for workflow blueprint save', async () => {
      const client = await import('./client');
      const axiosModule = await import('axios');
      const mockedAxiosCreate = vi.mocked(axiosModule.default.create);
      const httpClientInstance = mockedAxiosCreate.mock.results[0]?.value as {
        put: ReturnType<typeof vi.fn>;
      };
      httpClientInstance.put.mockRejectedValueOnce({
        isAxiosError: true,
        response: {
          status: 422,
          data: { detail: 'pipeline_steps must start with intake then validation in locked order.' },
        },
        message: 'Request failed with status code 422',
        code: 'ERR_BAD_REQUEST',
      });

      await expect(
        client.saveWorkflowBlueprintConfig({
          pipelineSteps: ['validation', 'intake', 'jira_create', 'servicenow_writeback'],
          isNotReadyPathEnabled: false,
          readyPathSteps: ['jira_create', 'servicenow_writeback'],
          notReadyPathSteps: [],
        }),
      ).rejects.toThrow('pipeline_steps must start with intake then validation in locked order.');
    });
  });

  it('exports notification channel functions', async () => {
    const client = await import('./client');
    expect(typeof client.addNotificationChannel).toBe('function');
    expect(typeof client.deleteNotificationChannel).toBe('function');
    expect(typeof client.testNotificationChannel).toBe('function');
    expect(typeof client.saveValidationConfig).toBe('function');
  });
});

describe('connection test response mapping', () => {
  it('maps ServiceNow test response from API contract to UI contract', async () => {
    const client = await import('./client');
    const axiosModule = await import('axios');
    const mockedAxiosCreate = vi.mocked(axiosModule.default.create);
    const httpClientInstance = mockedAxiosCreate.mock.results[0]?.value as {
      post: ReturnType<typeof vi.fn>;
    };
    httpClientInstance.post.mockResolvedValueOnce({
      data: {
        is_reachable: true,
        status_message: 'Connected successfully (HTTP 200).',
        http_status_code: 200,
      },
    });

    const result = await client.testServiceNowConnection();

    expect(result).toEqual({
      success: true,
      message: 'Connected successfully (HTTP 200).',
    });
  });
});
