// Shared domain types for the Workflow Admin Console
// These mirror the FastAPI backend response schemas

export interface Workflow {
  id: string;
  name: string;
  validationRules: string[];
  gapQuestions: string[];
  createdAt: string;
  updatedAt: string;
}

export interface Watcher {
  id: string;
  name: string;
  sourceType: 'ServiceNow' | 'Jira';
  config: Record<string, string>;
  isActive: boolean;
  lastSyncAt: string | null;
}

export interface StopEvent {
  id: string;
  workflowId: string;
  workflowName: string;
  reason: string;
  createdAt: string;
  status: 'pending' | 'approved' | 'rejected';
  resolvedAt: string | null;
  resolutionNotes: string | null;
  responderEmail: string | null;
}

export interface NotificationRoute {
  id: string;
  name: string;
  webhookUrl: string;
  isValid: boolean;
  lastNotificationAt: string | null;
}

export interface ApprovalPayload {
  action: 'approve' | 'reject';
  responderEmail: string;
  comments: string;
}

export interface CreateWorkflowPayload {
  name: string;
  validationRules: string[];
  gapQuestions: string[];
}

export interface CreateWatcherPayload {
  name: string;
  sourceType: 'ServiceNow' | 'Jira';
  config: Record<string, string>;
}

export interface CreateRoutePayload {
  name: string;
  webhookUrl: string;
}
