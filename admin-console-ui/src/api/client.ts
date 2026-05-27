// API client — centralizes all HTTP communication with the FastAPI backend.
// When the backend is unavailable, mock data is returned so UI development
// can proceed without a running server.
import axios from 'axios';
import type {
  Workflow,
  Watcher,
  StopEvent,
  NotificationRoute,
  ApprovalPayload,
  CreateWorkflowPayload,
  CreateWatcherPayload,
  CreateRoutePayload,
} from '../types';

// ── Constants ──────────────────────────────────────────────────────────────

const API_BASE_URL = '/api';
const REQUEST_TIMEOUT_MS = 10_000;

// ── Mock data (used when backend is unreachable) ───────────────────────────

const MOCK_WORKFLOWS: Workflow[] = [
  {
    id: 'wf-001',
    name: 'Incident Triage Workflow',
    validationRules: ['priority must be set', 'assignee must be defined'],
    gapQuestions: ['What is the business impact?', 'Is this a recurring issue?'],
    createdAt: new Date(Date.now() - 86400000 * 3).toISOString(),
    updatedAt: new Date(Date.now() - 86400000).toISOString(),
  },
  {
    id: 'wf-002',
    name: 'Change Request Review',
    validationRules: ['approver must be set', 'risk assessment required'],
    gapQuestions: ['What systems are affected?'],
    createdAt: new Date(Date.now() - 86400000 * 7).toISOString(),
    updatedAt: new Date(Date.now() - 86400000 * 2).toISOString(),
  },
];

const MOCK_WATCHERS: Watcher[] = [
  {
    id: 'w-001',
    name: 'ServiceNow Production',
    sourceType: 'ServiceNow',
    config: { instance: 'company.service-now.com', table: 'incident' },
    isActive: true,
    lastSyncAt: new Date(Date.now() - 3600000).toISOString(),
  },
  {
    id: 'w-002',
    name: 'Jira Engineering Board',
    sourceType: 'Jira',
    config: { project: 'ENG', server: 'company.atlassian.net' },
    isActive: false,
    lastSyncAt: null,
  },
];

const MOCK_STOP_EVENTS: StopEvent[] = [
  {
    id: 'se-001',
    workflowId: 'wf-001',
    workflowName: 'Incident Triage Workflow',
    reason: 'Missing required field: business impact assessment',
    createdAt: new Date(Date.now() - 7200000).toISOString(),
    status: 'pending',
    resolvedAt: null,
    resolutionNotes: null,
    responderEmail: null,
  },
  {
    id: 'se-002',
    workflowId: 'wf-002',
    workflowName: 'Change Request Review',
    reason: 'Approver not assigned to ticket',
    createdAt: new Date(Date.now() - 86400000).toISOString(),
    status: 'approved',
    resolvedAt: new Date(Date.now() - 82800000).toISOString(),
    resolutionNotes: 'Approver added manually, workflow unblocked.',
    responderEmail: 'manager@company.com',
  },
  {
    id: 'se-003',
    workflowId: 'wf-001',
    workflowName: 'Incident Triage Workflow',
    reason: 'SLA threshold exceeded without escalation',
    createdAt: new Date(Date.now() - 1800000).toISOString(),
    status: 'pending',
    resolvedAt: null,
    resolutionNotes: null,
    responderEmail: null,
  },
];

const MOCK_ROUTES: NotificationRoute[] = [
  {
    id: 'r-001',
    name: 'Engineering Alerts',
    webhookUrl: 'https://discord.com/api/webhooks/xxx/yyy',
    isValid: true,
    lastNotificationAt: new Date(Date.now() - 3600000).toISOString(),
  },
  {
    id: 'r-002',
    name: 'Management Dashboard',
    webhookUrl: 'https://discord.com/api/webhooks/aaa/bbb',
    isValid: false,
    lastNotificationAt: null,
  },
];

// ── Axios instance ────────────────────────────────────────────────────────

const httpClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: REQUEST_TIMEOUT_MS,
  headers: { 'Content-Type': 'application/json' },
});

// ── Error normalizer ──────────────────────────────────────────────────────

/** Converts axios errors into user-friendly messages for display in the UI */
function buildUserFriendlyErrorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    if (error.code === 'ECONNREFUSED' || error.code === 'ERR_NETWORK') {
      return 'Cannot reach the server. Please check your connection.';
    }
    if (error.response?.status === 404) {
      return 'The requested item was not found.';
    }
    if (error.response?.status === 422) {
      return 'Invalid data submitted. Please check your input.';
    }
    if (error.response?.status && error.response.status >= 500) {
      return 'A server error occurred. Please try again later.';
    }
    return error.response?.data?.detail ?? error.message;
  }
  return 'An unexpected error occurred.';
}

/** Wraps an API call to return mock data on network failure, ensuring
 *  the UI remains functional during offline development */
async function callWithMockFallback<T>(
  apiCall: () => Promise<T>,
  mockData: T,
): Promise<T> {
  try {
    return await apiCall();
  } catch (error) {
    if (axios.isAxiosError(error) && (!error.response || error.code === 'ERR_NETWORK')) {
      // Backend unreachable — use mock data so development can continue
      console.warn('[api/client] Backend unreachable, using mock data');
      return mockData;
    }
    throw new Error(buildUserFriendlyErrorMessage(error));
  }
}

// ── Workflow API ──────────────────────────────────────────────────────────

/** Retrieves all configured workflows from the backend */
export async function getWorkflows(): Promise<Workflow[]> {
  return callWithMockFallback(
    async () => {
      const response = await httpClient.get<Workflow[]>('/workflows');
      return response.data;
    },
    MOCK_WORKFLOWS,
  );
}

/** Creates a new workflow with the provided configuration */
export async function createWorkflow(payload: CreateWorkflowPayload): Promise<Workflow> {
  const response = await httpClient.post<Workflow>('/workflows', payload);
  return response.data;
}

/** Permanently deletes a workflow by ID */
export async function deleteWorkflow(workflowId: string): Promise<void> {
  await httpClient.delete(`/workflows/${workflowId}`);
}

// ── Watcher API ───────────────────────────────────────────────────────────

/** Retrieves all configured watchers (ServiceNow/Jira integrations) */
export async function getWatchers(): Promise<Watcher[]> {
  return callWithMockFallback(
    async () => {
      const response = await httpClient.get<Watcher[]>('/watchers');
      return response.data;
    },
    MOCK_WATCHERS,
  );
}

/** Creates a new watcher integration */
export async function createWatcher(payload: CreateWatcherPayload): Promise<Watcher> {
  const response = await httpClient.post<Watcher>('/watchers', payload);
  return response.data;
}

/** Removes a watcher integration by ID */
export async function deleteWatcher(watcherId: string): Promise<void> {
  await httpClient.delete(`/watchers/${watcherId}`);
}

/** Tests connectivity for a watcher by triggering a backend health check */
export async function testWatcherConnection(watcherId: string): Promise<{ success: boolean; message: string }> {
  const response = await httpClient.post<{ success: boolean; message: string }>(
    `/watchers/${watcherId}/test`,
  );
  return response.data;
}

// ── Stop Events API ───────────────────────────────────────────────────────

/** Retrieves all stop events (workflow pauses requiring human review) */
export async function getStopEvents(): Promise<StopEvent[]> {
  return callWithMockFallback(
    async () => {
      const response = await httpClient.get<StopEvent[]>('/stops');
      return response.data;
    },
    MOCK_STOP_EVENTS,
  );
}

/** Submits an approval decision (approve or reject) for a pending stop event */
export async function submitStopEventDecision(
  stopEventId: string,
  payload: ApprovalPayload,
): Promise<StopEvent> {
  const endpoint =
    payload.action === 'approve'
      ? `/stops/${stopEventId}/approve`
      : `/stops/${stopEventId}/reject`;
  const response = await httpClient.post<StopEvent>(endpoint, {
    responderEmail: payload.responderEmail,
    comments: payload.comments,
  });
  return response.data;
}

// ── Notification Routes API ───────────────────────────────────────────────

/** Retrieves all configured Discord notification routes */
export async function getNotificationRoutes(): Promise<NotificationRoute[]> {
  return callWithMockFallback(
    async () => {
      const response = await httpClient.get<NotificationRoute[]>('/routes');
      return response.data;
    },
    MOCK_ROUTES,
  );
}

/** Creates a new Discord notification route */
export async function createNotificationRoute(payload: CreateRoutePayload): Promise<NotificationRoute> {
  const response = await httpClient.post<NotificationRoute>('/routes', payload);
  return response.data;
}

/** Removes a notification route by ID */
export async function deleteNotificationRoute(routeId: string): Promise<void> {
  await httpClient.delete(`/routes/${routeId}`);
}

/** Sends a test message to verify a Discord webhook is functioning */
export async function testDiscordWebhook(routeId: string): Promise<{ success: boolean; message: string }> {
  const response = await httpClient.post<{ success: boolean; message: string }>(
    `/routes/${routeId}/test`,
  );
  return response.data;
}
