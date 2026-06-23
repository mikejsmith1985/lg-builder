// API client — centralizes all HTTP communication with the FastAPI backend.
// Mock data fallbacks are only used for pages that are not being rebuilt (workflows, stop events).
// All config endpoints call the real API and surface errors rather than hiding them.
import axios from 'axios';
import type {
  RepoTestRun,
  StartRepoTestRunInput,
  ExecutionLogEntry,
  RegisteredApp,
  RegisterAppInput,
  FlowDefinition,
  StopEvent,
  StopEventPayload,
  GapAnalysisResult,
  GapQuestion,
  ApprovalPayload,
  CreateWorkflowPayload,
  ServiceNowConfig,
  ServiceNowIssueTypeConfig,
  JiraConfig,
  JiraFieldConfig,
  JiraFieldOption,
  JiraFieldValueSource,
  RunnerConfig,
  ValidationConfig,
  ActionStep,
  GitHubConfig,
  NotificationChannel,
  AdminConsoleConfig,
  ConversationPolicyConfig,
  AIRuntimeConfig,
  RuntimeExperienceConfig,
  RuntimeStatus,
  LifecycleTimelineEntry,
  ServiceNowFieldOption,
  LiveScenarioResult,
  CustomTicketPayload,
  AiConnectionTestResult,
  LangfuseConfig,
  BuildRun,
  StartBuildRunPayload,
  ResumeBuildRunPayload,
  BuildWorkflowConfig,
  ProductionRun,
  StartProductionRunPayload,
  ResumeProductionRunPayload,
  ProductionWorkflowConfig,
  ServiceNowCloseConfig,
  PipelineWorkItem,
  PipelineEvent,
  Workflow,
  WorkflowNode,
  WorkflowEdge,
  WorkflowDraftInput,
  WorkflowRun,
  WorkflowStepRun,
  AgentRecord,
  AgentRecordInput,
  AgentConfigSchema,
  AgentConfigGroup,
  AgentTestResult,
  CloseLoopLinkItem,
  CloseLoopLinksData,
  TriggerHeartbeatStatus,
  RunCheckpointTimeline,
  CheckpointEntry,
} from '../types';

// ── Constants ──────────────────────────────────────────────────────────────

const API_BASE_URL = '/api';
const REQUEST_TIMEOUT_MS = 10_000;
type ConnectionTestResult = { success: boolean; message: string };

function extractApiDetailMessage(rawDetail: unknown): string | null {
  if (typeof rawDetail === 'string' && rawDetail.trim().length > 0) {
    return rawDetail;
  }
  if (Array.isArray(rawDetail) && rawDetail.length > 0) {
    const firstDetail = rawDetail[0] as Record<string, unknown>;
    if (typeof firstDetail?.msg === 'string' && firstDetail.msg.trim().length > 0) {
      return firstDetail.msg;
    }
  }
  return null;
}

// ── Mock data (used only for pages that are not being rebuilt) ────────────

const MOCK_FLOW_DEFINITIONS: FlowDefinition[] = [
  {
    id: 'wf-001',
    name: 'Incident Triage FlowDefinition',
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

const MOCK_STOP_EVENTS: StopEvent[] = [
  {
    id: 'se-001',
    workflowId: 'wf-001',
    workflowName: 'Incident Triage FlowDefinition',
    reason: 'Missing required field: business impact assessment',
    summary: 'Questions were sent to Discord for the Product Owner to answer.',
    checkpointId: 'checkpoint-se-001',
    createdAt: new Date(Date.now() - 7200000).toISOString(),
    status: 'pending',
    resolvedAt: null,
    resolvedAction: null,
    resolutionNotes: null,
    responderEmail: null,
    payload: {
      workflowStatus: 'WAITING_PO_INPUT',
      gapAnalysis: {
        hasGaps: true,
        summary: 'Business impact and ownership still need clarification.',
        questions: [
          {
            questionText: 'What is the business impact?',
            relatedCriterion: 'Business Value',
            priority: 1,
          },
        ],
      },
      poQuestions: ['What is the business impact?'],
      poResponses: null,
      poResponseTimestamp: null,
      ticketId: 'wf-001',
    },
  },
  {
    id: 'se-002',
    workflowId: 'wf-002',
    workflowName: 'Change Request Review',
    reason: 'Approver not assigned to ticket',
    summary: 'Discord reply captured the missing approver details.',
    checkpointId: 'checkpoint-se-002',
    createdAt: new Date(Date.now() - 86400000).toISOString(),
    status: 'approved',
    resolvedAt: new Date(Date.now() - 82800000).toISOString(),
    resolvedAction: 'approved',
    resolutionNotes: 'Approver added manually, workflow unblocked.',
    responderEmail: 'manager@company.com',
    payload: {
      workflowStatus: 'COMPLETED',
      poQuestions: ['Who is the approver?'],
      poResponses: 'Approver added manually, workflow unblocked.',
      poResponseTimestamp: new Date(Date.now() - 82800000).toISOString(),
      approvalSource: 'discord',
      approvalNotes: 'Approver added manually, workflow unblocked.',
      approvalResponderName: 'manager@company.com',
      approvalMessageId: 'discord-message-se-002',
      ticketId: 'wf-002',
    },
  },
  {
    id: 'se-003',
    workflowId: 'wf-001',
    workflowName: 'Incident Triage FlowDefinition',
    reason: 'SLA threshold exceeded without escalation',
    summary: 'The workflow paused for a Product Owner answer in Discord.',
    checkpointId: 'checkpoint-se-003',
    createdAt: new Date(Date.now() - 1800000).toISOString(),
    status: 'pending',
    resolvedAt: null,
    resolvedAction: null,
    resolutionNotes: null,
    responderEmail: null,
    payload: {
      workflowStatus: 'WAITING_PO_INPUT',
      gapAnalysis: {
        hasGaps: true,
        summary: 'SLA expectations still need a business owner answer.',
        questions: [
          {
            questionText: 'What is the expected SLA threshold?',
            relatedCriterion: 'System Constraints',
            priority: 1,
          },
        ],
      },
      poQuestions: ['What is the expected SLA threshold?'],
      poResponses: null,
      poResponseTimestamp: null,
      ticketId: 'wf-001',
    },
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
      return extractApiDetailMessage(error.response?.data?.detail) ?? 'Invalid data submitted. Please check your input.';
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

// ── FlowDefinition API ──────────────────────────────────────────────────────────

/** Retrieves all configured workflows from the backend */
export async function getFlowDefinitions(): Promise<FlowDefinition[]> {
  return callWithMockFallback(
    async () => {
      const response = await httpClient.get<FlowDefinition[]>('/flows');
      return response.data;
    },
    MOCK_FLOW_DEFINITIONS,
  );
}

/** Creates a new workflow with the provided configuration */
export async function createFlowDefinition(payload: CreateWorkflowPayload): Promise<FlowDefinition> {
  const response = await httpClient.post<FlowDefinition>('/flows', payload);
  return response.data;
}

/** Permanently deletes a flow definition by ID */
export async function deleteFlowDefinition(workflowId: string): Promise<void> {
  await httpClient.delete(`/flows/${workflowId}`);
}

// ── Stop Events API ───────────────────────────────────────────────────────

/** Retrieves all stop events (workflow pauses requiring human review) */
export async function getStopEvents(): Promise<StopEvent[]> {
  return callWithMockFallback(
    async () => {
      const response = await httpClient.get<Record<string, unknown>[]>('/stops');
      return response.data.map(mapStopEventFromApi);
    },
    MOCK_STOP_EVENTS,
  );
}

/** Submits a review decision (approve, modify, or reject) for a pending stop event */
export async function submitStopEventDecision(
  stopEventId: string,
  payload: ApprovalPayload,
): Promise<StopEvent> {
  const endpointByAction: Record<ApprovalPayload['action'], string> = {
    approve: `/stops/${stopEventId}/approve`,
    reject: `/stops/${stopEventId}/reject`,
    modify: `/stops/${stopEventId}/modify`,
  };
  const endpoint = endpointByAction[payload.action];
  const response = await httpClient.post<Record<string, unknown>>(endpoint, {
    responder_id: payload.responderId,
    notes: payload.comments,
  });
  return mapStopEventFromApi(response.data);
}

/** Reopens a resolved stop event so it returns to pending review. */
export async function reopenStopEventDecision(
  stopEventId: string,
  responderId: string,
  notes: string,
): Promise<StopEvent> {
  const response = await httpClient.post<Record<string, unknown>>(`/stops/${stopEventId}/reopen`, {
    responder_id: responderId,
    notes,
  });
  return mapStopEventFromApi(response.data);
}

// ── Config API — snake_case ↔ camelCase mappers ───────────────────────────
// The FastAPI backend uses snake_case field names; the TypeScript frontend uses camelCase.
// Each mapper converts between the two representations.

/** Maps one ServiceNow issue type from the API's snake_case shape to our TypeScript interface */
function mapServiceNowIssueTypeFromApi(raw: Record<string, unknown>): ServiceNowIssueTypeConfig {
  return {
    issueTypeName: String(raw['issue_type_name'] ?? 'Incident'),
    tableName: String(raw['table_name'] ?? 'incident'),
    pollQueryFilter: String(raw['poll_query_filter'] ?? 'active=true'),
    writebackReadyComment: String(raw['writeback_ready_comment'] ?? ''),
    writebackReadyState: String(raw['writeback_ready_state'] ?? '2'),
    selectedFields: (Array.isArray(raw['selected_fields']) ? raw['selected_fields'] as Record<string, unknown>[] : [])
      .map(f => ({ fieldName: String(f['field_name'] ?? ''), fieldLabel: String(f['field_label'] ?? '') })),
    displayFieldNames: Array.isArray(raw['display_field_names']) ? (raw['display_field_names'] as string[]) : [],
  };
}

/** Maps one ServiceNow issue type from our TypeScript interface to the API's snake_case shape */
function mapServiceNowIssueTypeToApi(it: ServiceNowIssueTypeConfig): Record<string, unknown> {
  return {
    issue_type_name: it.issueTypeName,
    table_name: it.tableName,
    poll_query_filter: it.pollQueryFilter,
    writeback_ready_comment: it.writebackReadyComment,
    writeback_ready_state: it.writebackReadyState,
    selected_fields: (it.selectedFields ?? []).map(f => ({ field_name: f.fieldName, field_label: f.fieldLabel })),
    display_field_names: it.displayFieldNames ?? [],
  };
}

/** Maps a ServiceNow config from the API's snake_case shape to our TypeScript interface */
function mapServiceNowFromApi(raw: Record<string, unknown>): ServiceNowConfig {
  return {
    instanceUrl: String(raw['instance_url'] ?? ''),
    username: String(raw['username'] ?? ''),
    password: String(raw['password'] ?? ''),
    pollTicketLimit: Number(raw['poll_ticket_limit'] ?? 10),
    requestTimeoutSeconds: Number(raw['request_timeout_seconds'] ?? 20),
    webhookSecret: String(raw['webhook_secret'] ?? ''),
    issueTypes: (Array.isArray(raw['issue_types']) ? raw['issue_types'] as Record<string, unknown>[] : [])
      .map(mapServiceNowIssueTypeFromApi),
  };
}

/** Maps a ServiceNow config from our TypeScript interface to the API's snake_case shape */
function mapServiceNowToApi(config: ServiceNowConfig): Record<string, unknown> {
  return {
    instance_url: config.instanceUrl,
    username: config.username,
    password: config.password,
    poll_ticket_limit: config.pollTicketLimit,
    request_timeout_seconds: config.requestTimeoutSeconds,
    webhook_secret: config.webhookSecret,
    issue_types: (config.issueTypes ?? []).map(mapServiceNowIssueTypeToApi),
  };
}

/** Maps a Jira config from the API's snake_case shape to our TypeScript interface */
function mapJiraFromApi(raw: Record<string, unknown>): JiraConfig {
  return {
    baseUrl: String(raw['base_url'] ?? ''),
    username: String(raw['username'] ?? ''),
    apiToken: String(raw['api_token'] ?? ''),
    projectKey: String(raw['project_key'] ?? 'SDLC'),
    defaultIssueType: String(raw['default_issue_type'] ?? 'Story'),
    defaultPriority: String(raw['default_priority'] ?? 'Medium'),
    apiVersion: String(raw['api_version'] ?? '2'),
    autoLabels: Array.isArray(raw['auto_labels']) ? (raw['auto_labels'] as string[]) : [],
    fieldConfigs: (Array.isArray(raw['field_configs']) ? raw['field_configs'] as Record<string, unknown>[] : [])
      .map((f): JiraFieldConfig => ({
        fieldKey: String(f['field_key'] ?? ''),
        fieldLabel: String(f['field_label'] ?? ''),
        valueSource: (String(f['value_source'] ?? 'fixed')) as JiraFieldValueSource,
        fixedValue: String(f['fixed_value'] ?? ''),
        snowFieldName: String(f['snow_field_name'] ?? ''),
        isRequired: Boolean(f['is_required'] ?? false),
      })),
  };
}

/** Maps a Jira config from our TypeScript interface to the API's snake_case shape */
function mapJiraToApi(config: JiraConfig): Record<string, unknown> {
  return {
    base_url: config.baseUrl,
    username: config.username,
    api_token: config.apiToken,
    project_key: config.projectKey,
    default_issue_type: config.defaultIssueType,
    default_priority: config.defaultPriority,
    api_version: config.apiVersion,
    auto_labels: config.autoLabels,
    field_configs: (config.fieldConfigs ?? []).map((f) => ({
      field_key: f.fieldKey,
      field_label: f.fieldLabel,
      value_source: f.valueSource,
      fixed_value: f.fixedValue,
      snow_field_name: f.snowFieldName,
      is_required: f.isRequired,
    })),
  };
}

/** Fetches available Jira field options for the given project key and issue type */
export async function getJiraFieldOptions(
  projectKey: string,
  issueType: string,
  credentials?: { baseUrl: string; username: string; apiToken: string },
): Promise<JiraFieldOption[]> {
  try {
    const response = await httpClient.post<Array<Record<string, unknown>>>(
      '/config/jira/fields',
      {
        project: projectKey,
        issuetype: issueType,
        // Pass credentials so discovery works before the config is saved.
        // The backend ignores api_token when it equals the masked sentinel '***'.
        base_url: credentials?.baseUrl ?? '',
        username: credentials?.username ?? '',
        api_token: credentials?.apiToken ?? '',
      },
    );
    return response.data.map((f) => ({
      fieldKey: String(f['field_key'] ?? ''),
      fieldLabel: String(f['field_label'] ?? ''),
      isRequired: Boolean(f['is_required'] ?? false),
      fieldType: String(f['field_type'] ?? 'string'),
    }));
  } catch (error) {
    // Surface the backend's actionable 'detail' message (e.g. "enter your API token")
    // instead of axios's generic "Request failed with status code 400".
    if (axios.isAxiosError(error)) {
      const detail = error.response?.data?.detail;
      if (typeof detail === 'string' && detail) {
        throw new Error(detail);
      }
    }
    throw error;
  }
}

/** Maps a runner config from the API's snake_case shape to our TypeScript interface */
function mapRunnerFromApi(raw: Record<string, unknown>): RunnerConfig {
  const resolvedHumanWaitTimeoutSeconds = Number(raw['human_wait_timeout_seconds'] ?? 0);
  const resolvedMaxAutoResumeAttempts = Number(raw['max_auto_resume_attempts'] ?? 0);
  const isLegacyRunnerDefaultDetected =
    resolvedHumanWaitTimeoutSeconds === 300 && resolvedMaxAutoResumeAttempts === 3;
  return {
    pollIntervalSeconds: Number(raw['poll_interval_seconds'] ?? 15),
    // Legacy deployments saved 300/3 as the default pair; map that to the new forever-wait default.
    humanWaitTimeoutSeconds: isLegacyRunnerDefaultDetected ? 0 : resolvedHumanWaitTimeoutSeconds,
    maxAutoResumeAttempts: isLegacyRunnerDefaultDetected ? 0 : resolvedMaxAutoResumeAttempts,
    checkpointDirectory: String(raw['checkpoint_directory'] ?? '.hitl_checkpoints'),
    environmentLabel: String(raw['environment_label'] ?? 'development'),
  };
}

/** Maps a runner config from our TypeScript interface to the API's snake_case shape */
function mapRunnerToApi(config: RunnerConfig): Record<string, unknown> {
  return {
    poll_interval_seconds: config.pollIntervalSeconds,
    human_wait_timeout_seconds: config.humanWaitTimeoutSeconds,
    max_auto_resume_attempts: config.maxAutoResumeAttempts,
    checkpoint_directory: config.checkpointDirectory,
    environment_label: config.environmentLabel,
  };
}

/** Maps a validation config from the API's snake_case shape to our TypeScript interface */
function mapValidationFromApi(raw: Record<string, unknown>): ValidationConfig {
  return {
    businessValueKeywords: Array.isArray(raw['business_value_keywords'])
      ? (raw['business_value_keywords'] as string[])
      : [],
    userPersonaKeywords: Array.isArray(raw['user_persona_keywords'])
      ? (raw['user_persona_keywords'] as string[])
      : [],
    acceptanceCriteriaKeywords: Array.isArray(raw['acceptance_criteria_keywords'])
      ? (raw['acceptance_criteria_keywords'] as string[])
      : [],
    minWordsForLlm: Number(raw['min_words_for_llm'] ?? 20),
    maxGapQuestions: Number(raw['max_gap_questions'] ?? 4),
    dorLlmPrompt: String(raw['dor_llm_prompt'] ?? ''),
    gapQuestionPrompt: String(raw['gap_question_prompt'] ?? ''),
  };
}

/** Maps a validation config from our TypeScript interface to the API's snake_case shape */
function mapValidationToApi(config: ValidationConfig): Record<string, unknown> {
  return {
    business_value_keywords: config.businessValueKeywords,
    user_persona_keywords: config.userPersonaKeywords,
    acceptance_criteria_keywords: config.acceptanceCriteriaKeywords,
    min_words_for_llm: config.minWordsForLlm,
    max_gap_questions: config.maxGapQuestions,
    dor_llm_prompt: config.dorLlmPrompt,
    gap_question_prompt: config.gapQuestionPrompt,
  };
}

/** Maps one composable action step from the API's snake_case shape to our TypeScript interface */
function mapActionStepFromApi(raw: Record<string, unknown>): ActionStep {
  return {
    instanceId: String(raw['instance_id'] ?? ''),
    actionKind: (raw['action_kind'] as ActionStep['actionKind']) ?? 'create',
    connector: (raw['connector'] as ActionStep['connector']) ?? 'jira',
    config: (raw['config'] as Record<string, unknown>) ?? {},
  };
}

/** Maps a notification channel from the API's snake_case shape to our TypeScript interface */
function mapChannelFromApi(raw: Record<string, unknown>): NotificationChannel {
  return {
    channelName: String(raw['channel_name'] ?? ''),
    platform: String(raw['platform'] ?? 'discord') as NotificationChannel['platform'],
    webhookUrl: String(raw['webhook_url'] ?? ''),
    isEnabled: Boolean(raw['is_enabled'] ?? true),
    notifyOnStop: Boolean(raw['notify_on_stop'] ?? true),
    notifyOnComplete: Boolean(raw['notify_on_complete'] ?? false),
    notifyOnError: Boolean(raw['notify_on_error'] ?? true),
    notifyOnTriggerError: Boolean(raw['notify_on_trigger_error'] ?? false),
  };
}

/** Maps a notification channel from our TypeScript interface to the API's snake_case shape */
function mapChannelToApi(channel: NotificationChannel): Record<string, unknown> {
  return {
    channel_name: channel.channelName,
    platform: channel.platform,
    webhook_url: channel.webhookUrl,
    is_enabled: channel.isEnabled,
    notify_on_stop: channel.notifyOnStop,
    notify_on_complete: channel.notifyOnComplete,
    notify_on_error: channel.notifyOnError,
    notify_on_trigger_error: channel.notifyOnTriggerError,
  };
}

/** Maps a conversation policy from the API's snake_case shape to our TypeScript interface */
function mapConversationPolicyFromApi(raw: Record<string, unknown>): ConversationPolicyConfig {
  return {
    primaryChannelPlatform: String(raw['primary_channel_platform'] ?? 'discord') as ConversationPolicyConfig['primaryChannelPlatform'],
    responseSlaMinutes: Number(raw['response_sla_minutes'] ?? 60),
    escalationSlaMinutes: Number(raw['escalation_sla_minutes'] ?? 240),
    isAutoRejectEnabled: Boolean(raw['is_auto_reject_enabled'] ?? true),
    isReopenAllowed: Boolean(raw['is_reopen_allowed'] ?? true),
    multiResponsePolicy: String(raw['multi_response_policy'] ?? 'first_response_wins') as ConversationPolicyConfig['multiResponsePolicy'],
    plainLanguageGuidance: String(
      raw['plain_language_guidance'] ??
      'Ask one clear question at a time in plain language and wait for the Product Owner response.',
    ),
    simHitlEnabled: Boolean(raw['sim_hitl_enabled'] ?? false),
    simHitlWebhookUrl: String(raw['sim_hitl_webhook_url'] ?? ''),
    simHitlTestbotResponds: Boolean(raw['sim_hitl_testbot_responds'] ?? true),
    simHitlBossbotResponds: Boolean(raw['sim_hitl_bossbot_responds'] ?? false),
    escalationChannelWebhookUrl: String(
      raw['escalation_channel_webhook_url'] ??
      'https://discord.com/api/webhooks/1510780635143213097/_Z3G4cY_PDHiFDdUy2O6cY1RZlfWxojgOxfmoOE-nQxxo1lJVz8x9gXJFgZPOT0V1Db3',
    ),
  };
}

/** Maps a conversation policy from our TypeScript interface to the API's snake_case shape */
function mapConversationPolicyToApi(config: ConversationPolicyConfig): Record<string, unknown> {
  return {
    primary_channel_platform: config.primaryChannelPlatform,
    response_sla_minutes: config.responseSlaMinutes,
    escalation_sla_minutes: config.escalationSlaMinutes,
    is_auto_reject_enabled: config.isAutoRejectEnabled,
    is_reopen_allowed: config.isReopenAllowed,
    multi_response_policy: config.multiResponsePolicy,
    plain_language_guidance: config.plainLanguageGuidance,
    sim_hitl_enabled: config.simHitlEnabled,
    sim_hitl_webhook_url: config.simHitlWebhookUrl,
    sim_hitl_testbot_responds: config.simHitlTestbotResponds,
    sim_hitl_bossbot_responds: config.simHitlBossbotResponds,
    escalation_channel_webhook_url: config.escalationChannelWebhookUrl,
  };
}

/** Maps AI runtime settings from the API's snake_case shape to our TypeScript interface */
function mapAiRuntimeFromApi(raw: Record<string, unknown>): AIRuntimeConfig {
  return {
    integrationMode: String(raw['integration_mode'] ?? 'mcp') as AIRuntimeConfig['integrationMode'],
    aiProvider: String(raw['ai_provider'] ?? 'anthropic'),
    modelName: String(raw['model_name'] ?? 'claude-sonnet-4.5'),
    credentialReference: String(raw['credential_reference'] ?? ''),
    systemPrompt: String(
      raw['system_prompt'] ??
      'Validate readiness, ask clarifying questions, and keep explanations business-friendly.',
    ),
    temperature: Number(raw['temperature'] ?? 0.2),
  };
}

/** Maps AI runtime settings from our TypeScript interface to the API's snake_case shape */
function mapAiRuntimeToApi(config: AIRuntimeConfig): Record<string, unknown> {
  return {
    integration_mode: config.integrationMode,
    ai_provider: config.aiProvider,
    model_name: config.modelName,
    credential_reference: config.credentialReference,
    system_prompt: config.systemPrompt,
    temperature: config.temperature,
  };
}

/** Maps runtime settings from the API's snake_case shape to our TypeScript interface */
function mapRuntimeFromApi(raw: Record<string, unknown>): RuntimeExperienceConfig {
  return {
    isEnabled: Boolean(raw['is_enabled'] ?? true),
    conversationPolicy: mapConversationPolicyFromApi(
      (raw['conversation_policy'] as Record<string, unknown>) ?? {},
    ),
    aiRuntime: mapAiRuntimeFromApi((raw['ai_runtime'] as Record<string, unknown>) ?? {}),
    devModeEnabled: Boolean(raw['dev_mode_enabled'] ?? false),
  };
}

/** Maps connectivity test responses from API shape to the UI-friendly result shape. */
function mapConnectionTestFromApi(raw: Record<string, unknown>): ConnectionTestResult {
  if ('success' in raw || 'message' in raw) {
    return {
      success: Boolean(raw['success'] ?? false),
      message: String(raw['message'] ?? ''),
    };
  }
  return {
    success: Boolean(raw['is_reachable'] ?? false),
    message: String(raw['status_message'] ?? ''),
  };
}

/** Maps runtime settings from our TypeScript interface to the API's snake_case shape */
function mapRuntimeToApi(config: RuntimeExperienceConfig): Record<string, unknown> {
  return {
    is_enabled: config.isEnabled,
    conversation_policy: mapConversationPolicyToApi(config.conversationPolicy),
    ai_runtime: mapAiRuntimeToApi(config.aiRuntime),
    dev_mode_enabled: config.devModeEnabled,
  };
}

/** Maps a gap question from the API's snake_case shape to our TypeScript interface */
function mapGapQuestionFromApi(raw: Record<string, unknown>): GapQuestion {
  return {
    questionText: String(raw['question_text'] ?? ''),
    relatedCriterion: String(raw['related_criterion'] ?? ''),
    priority: Number(raw['priority'] ?? 1),
  };
}

/** Maps a gap analysis result from the API's snake_case shape to our TypeScript interface */
function mapGapAnalysisFromApi(raw: Record<string, unknown>): GapAnalysisResult {
  return {
    hasGaps: Boolean(raw['has_gaps'] ?? false),
    questions: Array.isArray(raw['questions'])
      ? (raw['questions'] as Record<string, unknown>[]).map(mapGapQuestionFromApi)
      : [],
    summary: String(raw['summary'] ?? ''),
  };
}

/** Maps one lifecycle timeline entry from the API payload to a typed UI model. */
function mapLifecycleTimelineEntryFromApi(raw: Record<string, unknown>): LifecycleTimelineEntry {
  return {
    stage: String(raw['stage'] ?? ''),
    timestamp: String(raw['timestamp'] ?? ''),
    source: raw['source'] != null ? String(raw['source']) : undefined,
    actorName: raw['actor_name'] != null ? String(raw['actor_name']) : undefined,
    notes: raw['notes'] != null ? String(raw['notes']) : undefined,
  };
}

/** Maps a stop event payload from the API's snake_case shape to our TypeScript interface */
function mapStopEventPayloadFromApi(raw: Record<string, unknown>): StopEventPayload {
  const rawGapAnalysis = raw['gap_analysis'] as Record<string, unknown> | undefined;
  return {
    workflowStatus: raw['workflow_status'] != null ? String(raw['workflow_status']) : undefined,
    gapAnalysis: rawGapAnalysis ? mapGapAnalysisFromApi(rawGapAnalysis) : undefined,
    poQuestions: Array.isArray(raw['po_questions']) ? (raw['po_questions'] as string[]).map(String) : [],
    poResponses: raw['po_responses'] != null ? String(raw['po_responses']) : null,
    poResponseTimestamp: raw['po_response_timestamp'] != null ? String(raw['po_response_timestamp']) : null,
    poQuestionSentAt: raw['po_question_sent_at'] != null ? String(raw['po_question_sent_at']) : null,
    approvalSource: raw['approval_source'] != null ? String(raw['approval_source']) : undefined,
    approvalNotes: raw['approval_notes'] != null ? String(raw['approval_notes']) : undefined,
    approvalResponderName:
      raw['approval_responder_name'] != null ? String(raw['approval_responder_name']) : undefined,
    approvalMessageId: raw['approval_message_id'] != null ? String(raw['approval_message_id']) : undefined,
    ticketId: raw['ticket_id'] != null ? String(raw['ticket_id']) : undefined,
    conversationStatus: raw['conversation_status'] != null ? String(raw['conversation_status']) : undefined,
    escalationState: raw['escalation_state'] != null ? String(raw['escalation_state']) : undefined,
    lifecycleTimeline: Array.isArray(raw['lifecycle_timeline'])
      ? (raw['lifecycle_timeline'] as Record<string, unknown>[]).map(mapLifecycleTimelineEntryFromApi)
      : [],
    taskName: raw['task_name'] != null ? String(raw['task_name']) : undefined,
    buildRunId: raw['build_run_id'] != null ? String(raw['build_run_id']) : null,
  };
}

/**
 * Normalizes backend WorkflowResponseAction enum values to past-tense UI display values.
 * The Python enum stores 'reject'/'approve'/'modify' but the UI uses 'rejected'/'approved'/'modified'.
 */
function normalizeApprovalStatus(rawStatus: string): string {
  switch (rawStatus) {
    case 'reject': return 'rejected';
    case 'approve': return 'approved';
    case 'modify': return 'modified';
    default: return rawStatus;
  }
}

/** Maps a stop event from the API's snake_case shape to our TypeScript interface */
function mapStopEventFromApi(raw: Record<string, unknown>): StopEvent {
  const rawPayload = (raw['payload'] as Record<string, unknown>) ?? {};
  const mappedPayload = mapStopEventPayloadFromApi(rawPayload);
  const resolvedActionFromApi = raw['resolved_action'] != null ? String(raw['resolved_action']) : null;
  const approvalStatus = normalizeApprovalStatus(
    String(resolvedActionFromApi ?? rawPayload['approval_status'] ?? ''),
  );
  const isResolved = Boolean(raw['requires_response'] === false || raw['status'] === 'resolved');
  const status: StopEvent['status'] = !isResolved
    ? 'pending'
    : approvalStatus === 'rejected'
      ? 'rejected'
      : approvalStatus === 'modified'
        ? 'modified'
        : 'approved';
  const resolvedAction: StopEvent['resolvedAction'] = !isResolved
    ? null
    : status === 'rejected'
      ? 'rejected'
      : status === 'modified'
        ? 'modified'
        : 'approved';

  return {
    id: String(raw['stop_event_id'] ?? ''),
    workflowId: String(rawPayload['ticket_id'] ?? raw['checkpoint_id'] ?? ''),
    workflowName: String(raw['workflow_name'] ?? ''),
    reason: String(raw['stop_reason'] ?? ''),
    summary: String(raw['stop_summary'] ?? ''),
    checkpointId: raw['checkpoint_id'] != null ? String(raw['checkpoint_id']) : null,
    createdAt: String(raw['created_at'] ?? ''),
    status,
    resolvedAt: raw['resolved_at'] != null ? String(raw['resolved_at']) : mappedPayload.poResponseTimestamp,
    resolvedAction,
    resolutionNotes: mappedPayload.approvalNotes ?? mappedPayload.poResponses,
    responderEmail: mappedPayload.approvalResponderName ?? null,
    payload: mappedPayload,
  };
}

// ── Config API ────────────────────────────────────────────────────────────

/** Maps a snake_case FullConfigResponse body into the camelCase AdminConsoleConfig shape.
 *  Shared by GET /config and the template-apply endpoint, which return the same shape. */
function mapFullConfigFromApi(raw: Record<string, unknown>): AdminConsoleConfig {
  return {
    configId: String(raw['config_id'] ?? ''),
    configName: String(raw['config_name'] ?? 'Default Config'),
    isActive: Boolean(raw['is_active'] ?? true),
    servicenow: raw['servicenow']
      ? mapServiceNowFromApi(raw['servicenow'] as Record<string, unknown>)
      : undefined,
    jira: raw['jira']
      ? mapJiraFromApi(raw['jira'] as Record<string, unknown>)
      : undefined,
    runner: mapRunnerFromApi(
      (raw['runner'] as Record<string, unknown>) ?? {}
    ),
    validation: mapValidationFromApi(
      (raw['validation'] as Record<string, unknown>) ?? {}
    ),
    runtime: mapRuntimeFromApi((raw['runtime'] as Record<string, unknown>) ?? {}),
    notificationChannels: Array.isArray(raw['notification_channels'])
      ? (raw['notification_channels'] as Record<string, unknown>[]).map(mapChannelFromApi)
      : [],
    servicenowClose: mapServiceNowCloseFromApi(
      (raw['servicenow_close'] as Record<string, unknown>) ?? {},
    ),
  };
}

/** Maps the snake_case close-on-production settings into the camelCase shape. */
function mapServiceNowCloseFromApi(raw: Record<string, unknown>): ServiceNowCloseConfig {
  return {
    jiraDoneStatuses: Array.isArray(raw['jira_done_statuses'])
      ? (raw['jira_done_statuses'] as unknown[]).map((s) => String(s))
      : ['Done'],
    snowCloseState: String(raw['snow_close_state'] ?? '7'),
    snowCloseCode: String(raw['snow_close_code'] ?? 'Solution provided'),
    closeComment: String(
      raw['close_comment'] ?? 'Work delivered to production — closing per the linked Jira issue.',
    ),
  };
}

/** Retrieves the full admin console configuration, including all sub-sections */
export async function getAdminConfig(): Promise<AdminConsoleConfig> {
  const response = await httpClient.get<Record<string, unknown>>('/config');
  return mapFullConfigFromApi(response.data);
}

/** Saves the ServiceNow connection settings and returns the updated config */
export async function saveServiceNowConfig(config: ServiceNowConfig): Promise<ServiceNowConfig> {
  const response = await httpClient.put<Record<string, unknown>>(
    '/config/servicenow',
    mapServiceNowToApi(config),
  );
  return mapServiceNowFromApi(response.data);
}

/** Retrieves ServiceNow field labels for dropdown-based field mapping in the UI */
export async function getServiceNowFieldOptions(tableName?: string): Promise<ServiceNowFieldOption[]> {
  const url = tableName
    ? `/config/servicenow/fields?table=${encodeURIComponent(tableName)}`
    : '/config/servicenow/fields';
  const response = await httpClient.get<Array<Record<string, unknown>>>(url);
  return response.data.map((rawFieldOption) => ({
    fieldName: String(rawFieldOption['field_name'] ?? ''),
    fieldLabel: String(rawFieldOption['field_label'] ?? ''),
  }));
}

/** Saves the Jira connection settings and returns the updated config */
export async function saveJiraConfig(config: JiraConfig): Promise<JiraConfig> {
  const response = await httpClient.put<Record<string, unknown>>(
    '/config/jira',
    mapJiraToApi(config),
  );
  return mapJiraFromApi(response.data);
}

/** Saves the workflow runner settings and returns the updated config */
export async function saveRunnerConfig(config: RunnerConfig): Promise<RunnerConfig> {
  const response = await httpClient.put<Record<string, unknown>>(
    '/config/runner',
    mapRunnerToApi(config),
  );
  return mapRunnerFromApi(response.data);
}

/** Saves the validation keyword lists and thresholds, returns the updated config */
export async function saveValidationConfig(config: ValidationConfig): Promise<ValidationConfig> {
  const response = await httpClient.put<Record<string, unknown>>(
    '/config/validation',
    mapValidationToApi(config),
  );
  return mapValidationFromApi(response.data);
}

// ── GitHub write-connector config ─────────────────────────────────────────────

/** Maps GitHub write-connector config from the API's snake_case shape to our TypeScript interface */
function mapGitHubConfigFromApi(raw: Record<string, unknown>): GitHubConfig {
  return {
    repo: String(raw['repo'] ?? ''),
    appId: String(raw['app_id'] ?? ''),
    privateKey: String(raw['private_key'] ?? ''),
    installationId: String(raw['installation_id'] ?? ''),
    defaultLabels: Array.isArray(raw['default_labels']) ? (raw['default_labels'] as string[]) : [],
    isConfigured: Boolean(raw['is_configured'] ?? false),
  };
}

/** Loads the saved GitHub write-connector settings (private key returned masked). */
export async function getGitHubConfig(): Promise<GitHubConfig> {
  try {
    const response = await httpClient.get<Record<string, unknown>>('/config/github');
    return mapGitHubConfigFromApi(response.data);
  } catch (error) {
    throw new Error(buildUserFriendlyErrorMessage(error));
  }
}

/** Saves GitHub write-connector settings; a masked ("***") private key preserves the stored one. */
export async function saveGitHubConfig(config: GitHubConfig): Promise<GitHubConfig> {
  try {
    const response = await httpClient.put<Record<string, unknown>>('/config/github', {
      repo: config.repo,
      app_id: config.appId,
      private_key: config.privateKey,
      installation_id: config.installationId,
      default_labels: config.defaultLabels,
    });
    return mapGitHubConfigFromApi(response.data);
  } catch (error) {
    throw new Error(buildUserFriendlyErrorMessage(error));
  }
}

/** Verifies the stored GitHub App can authenticate and reach the configured repo. */
export async function testGitHubConnection(): Promise<ConnectionTestResult> {
  const response = await httpClient.post<Record<string, unknown>>('/config/test-github');
  return mapConnectionTestFromApi(response.data);
}

/** Saves PO-facing runtime settings and returns the updated runtime configuration */
export async function saveRuntimeConfig(config: RuntimeExperienceConfig): Promise<RuntimeExperienceConfig> {
  const response = await httpClient.put<Record<string, unknown>>(
    '/config/runtime',
    mapRuntimeToApi(config),
  );
  return mapRuntimeFromApi(response.data);
}

/** Retrieves Langfuse observability config (secret key masked) */
export async function getLangfuseConfig(): Promise<LangfuseConfig> {
  const response = await httpClient.get<Record<string, unknown>>('/config/langfuse');
  return mapLangfuseFromApi(response.data);
}

/** Saves Langfuse observability credentials */
export async function saveLangfuseConfig(config: LangfuseConfig): Promise<LangfuseConfig> {
  const response = await httpClient.put<Record<string, unknown>>('/config/langfuse', {
    is_enabled: config.isEnabled,
    public_key: config.publicKey,
    secret_key: config.secretKey,
    host: config.host,
  });
  return mapLangfuseFromApi(response.data);
}

/** Tests the stored Langfuse credentials by hitting the Langfuse projects API. */
export async function testLangfuseConnection(): Promise<{ success: boolean; message: string }> {
  const response = await httpClient.post<{ is_reachable?: boolean; status_message?: string }>(
    '/config/test-langfuse',
  );
  return {
    success: response.data.is_reachable !== false,
    message: response.data.status_message ?? '',
  };
}

function mapLangfuseFromApi(raw: Record<string, unknown>): LangfuseConfig {
  return {
    isEnabled: Boolean(raw['is_enabled'] ?? false),
    publicKey: String(raw['public_key'] ?? ''),
    secretKey: String(raw['secret_key'] ?? ''),
    host: String(raw['host'] ?? 'https://cloud.langfuse.com'),
    dashboardUrl: String(raw['dashboard_url'] ?? 'https://cloud.langfuse.com'),
  };
}

/** Retrieves a PO-friendly runtime readiness summary for the Runtime page */
export async function getRuntimeStatus(): Promise<RuntimeStatus> {
  const response = await httpClient.get<Record<string, unknown>>('/runtime/status');
  const raw = response.data;
  return {
    isRuntimeConfigured: Boolean(raw['is_runtime_configured'] ?? false),
    integrationMode: String(raw['integration_mode'] ?? 'mcp'),
    primaryChannelPlatform: String(raw['primary_channel_platform'] ?? 'discord'),
    hasNotificationRouteForPrimaryChannel: Boolean(raw['has_notification_route_for_primary_channel'] ?? false),
    statusMessage: String(raw['status_message'] ?? ''),
  };
}

/** Adds a new notification channel and returns the created channel */
export async function addNotificationChannel(channel: NotificationChannel): Promise<NotificationChannel> {
  const response = await httpClient.post<Record<string, unknown>>(
    '/config/channels',
    mapChannelToApi(channel),
  );
  return mapChannelFromApi(response.data);
}

/** Removes a notification channel by its display name */
export async function deleteNotificationChannel(channelName: string): Promise<void> {
  await httpClient.delete(`/config/channels/${encodeURIComponent(channelName)}`);
}

/** Tests the ServiceNow connection using the currently saved credentials */
export async function testServiceNowConnection(): Promise<ConnectionTestResult> {
  const response = await httpClient.post<Record<string, unknown>>(
    '/config/test-servicenow',
  );
  return mapConnectionTestFromApi(response.data);
}

/** Provisions (creates/updates) the ServiceNow Business Rule that pushes incidents to our webhook.
 * webhookUrl is this app's public /api/webhooks/servicenow URL (from window.location.origin). */
export async function provisionServiceNowPush(webhookUrl: string): Promise<ConnectionTestResult> {
  const response = await httpClient.post<Record<string, unknown>>(
    '/config/servicenow/provision-push',
    { webhook_url: webhookUrl },
  );
  return mapConnectionTestFromApi(response.data);
}

/** Tests the Jira connection using the currently saved credentials */
export async function testJiraConnection(): Promise<ConnectionTestResult> {
  const response = await httpClient.post<Record<string, unknown>>(
    '/config/test-jira',
  );
  return mapConnectionTestFromApi(response.data);
}

/** Tests the GitHub PR-detection credentials (repo + token) with an authenticated repo read */
export async function testGitHubPrConnection(): Promise<ConnectionTestResult> {
  const response = await httpClient.post<Record<string, unknown>>(
    '/config/test-github-pr',
  );
  return mapConnectionTestFromApi(response.data);
}

/** Sends a test message to the named notification channel */
export async function testNotificationChannel(
  channelName: string,
): Promise<ConnectionTestResult> {
  const response = await httpClient.post<Record<string, unknown>>(
    `/config/test-notification/${encodeURIComponent(channelName)}`,
  );
  return mapConnectionTestFromApi(response.data);
}

/** Maps an AI connection test response from the API's snake_case shape to the typed UI result. */
function mapAiConnectionTestFromApi(raw: Record<string, unknown>): AiConnectionTestResult {
  return {
    isReachable: Boolean(raw['is_reachable'] ?? false),
    isModelMatch: Boolean(raw['is_model_match'] ?? false),
    configuredModel: String(raw['configured_model'] ?? ''),
    actualModelUsed: raw['actual_model_used'] != null ? String(raw['actual_model_used']) : null,
    statusMessage: String(raw['status_message'] ?? ''),
  };
}

/**
 * Sends a one-token test prompt to the configured AI provider and verifies the model
 * identity returned in the response matches the configured model name.
 *
 * Accepts current form values so unsaved settings can be validated before saving.
 * A truly successful result requires both isReachable and isModelMatch to be true.
 */
export async function testAiConnection(
  aiProvider: string,
  modelName: string,
  credentialReference: string,
): Promise<AiConnectionTestResult> {
  const response = await httpClient.post<Record<string, unknown>>('/config/test-ai', {
    ai_provider: aiProvider,
    model_name: modelName,
    credential_reference: credentialReference,
  });
  return mapAiConnectionTestFromApi(response.data);
}

/** Creates a real ServiceNow incident for the requested live runtime scenario */
export async function createLiveScenarioIncident(
  scenarioName: LiveScenarioResult['scenarioName'],
): Promise<LiveScenarioResult> {
  const response = await httpClient.post<Record<string, unknown>>(
    `/test/live-scenarios/${encodeURIComponent(scenarioName)}`,
  );
  const raw = response.data;
  return {
    scenarioName: String(raw['scenario_name'] ?? scenarioName) as LiveScenarioResult['scenarioName'],
    incidentNumber: String(raw['incident_number'] ?? ''),
    incidentSysId: String(raw['incident_sys_id'] ?? ''),
    expectedBehavior: String(raw['expected_behavior'] ?? ''),
  };
}

/** Creates an arbitrary ServiceNow incident via the Dev-Mode custom ticket creator */
export async function createCustomTicket(payload: CustomTicketPayload): Promise<LiveScenarioResult> {
  const response = await httpClient.post<Record<string, unknown>>('/test/custom-ticket', {
    title: payload.title,
    description: payload.description,
    is_vague: payload.isVague,
  });
  const raw = response.data;
  return {
    scenarioName: 'custom',
    incidentNumber: String(raw['incident_number'] ?? ''),
    incidentSysId: String(raw['incident_sys_id'] ?? ''),
    expectedBehavior: String(raw['expected_behavior'] ?? ''),
  };
}

// ── AI Model Discovery API ───────────────────────────────────────────────

/** Models the provider exposes, plus any reason the list could not be populated. */
export interface AvailableModelsResult {
  models: string[];
  errorMessage: string | null;
}

/**
 * Fetches the models a given AI provider exposes for the supplied credential.
 *
 * Returns both the model list and an error message so the caller can explain an
 * empty dropdown (bad key, unsupported provider, unreachable backend) rather than
 * silently showing "no models available".
 */
export async function getAvailableModels(
  aiProvider: string,
  credentialReference: string,
): Promise<AvailableModelsResult> {
  try {
    const response = await httpClient.post<{ models?: string[]; error_message?: string | null }>(
      '/config/ai-models',
      {
        ai_provider: aiProvider,
        credential_reference: credentialReference,
      },
    );
    return {
      models: Array.isArray(response.data.models) ? response.data.models : [],
      errorMessage: response.data.error_message ?? null,
    };
  } catch (error) {
    // Surface the failure instead of hiding it so the dropdown can explain itself.
    const message = error instanceof Error ? error.message : 'Failed to load models from the provider.';
    return { models: [], errorMessage: message };
  }
}

// ── First-run setup API (used by Flowbot's inline onboarding) ───────────────

/** Whether an LLM provider key has been configured yet. */
export async function getSetupStatus(): Promise<{ setupRequired: boolean }> {
  const response = await httpClient.get<{ setup_required?: boolean }>('/setup/status');
  return { setupRequired: response.data.setup_required === true };
}

/** Save the operator's provider/model/key (first-run configuration). */
export async function configureLlmSetup(
  provider: string,
  model: string,
  apiKey: string,
): Promise<void> {
  // Backend field is model_name, not model.
  await httpClient.post('/setup/configure-llm', { provider, model_name: model, api_key: apiKey });
}

/** Verify the provider/model/key actually work before finishing onboarding.
 *  configureLlmSetup saves the key first; this reads it back from the DB via GET. */
export async function testLlmConnection(
  _provider: string,
  _model: string,
  _apiKey: string,
): Promise<{ success: boolean; message: string }> {
  const response = await httpClient.get<{ is_reachable?: boolean; status_message?: string }>(
    '/setup/test-llm',
  );
  return {
    success: response.data.is_reachable !== false,
    message: response.data.status_message ?? '',
  };
}

// ── Notification Routes API ───────────────────────────────────────────────

// (Legacy route functions removed — replaced by config channel API above)

// ── Build Pipeline API ────────────────────────────────────────────────────

function mapBuildRunFromApi(raw: Record<string, unknown>): BuildRun {
  return {
    buildRunId: String(raw['build_run_id'] ?? ''),
    intakeTicketId: String(raw['intake_ticket_id'] ?? ''),
    jiraIssueId: String(raw['jira_issue_id'] ?? ''),
    jiraIssueUrl: raw['jira_issue_url'] != null ? String(raw['jira_issue_url']) : null,
    workflowStatus: String(raw['workflow_status'] ?? ''),
    assignedDeveloper: raw['assigned_developer'] != null ? String(raw['assigned_developer']) : null,
    prUrl: raw['pr_url'] != null ? String(raw['pr_url']) : null,
    prReviewDecision: raw['pr_review_decision'] != null ? String(raw['pr_review_decision']) : null,
    mergeTimestamp: raw['merge_timestamp'] != null ? String(raw['merge_timestamp']) : null,
    errorMessage: raw['error_message'] != null ? String(raw['error_message']) : null,
    errorPhase: raw['error_phase'] != null ? String(raw['error_phase']) : null,
    createdTimestamp: String(raw['created_timestamp'] ?? ''),
    updatedTimestamp: String(raw['updated_timestamp'] ?? ''),
    resumePendingContext: raw['resume_pending_context'] != null ? String(raw['resume_pending_context']) : null,
  };
}

/** Fetch all build workflow runs, optionally filtered by workflow_status */
// ── Pipeline unified work-item API ───────────────────────────────────────────

function mapPipelineEventFromApi(raw: Record<string, unknown>): PipelineEvent {
  return {
    eventId: String(raw['event_id'] ?? ''),
    timestamp: String(raw['timestamp'] ?? ''),
    stage: (raw['stage'] as PipelineEvent['stage']) ?? 'intake',
    eventType: String(raw['event_type'] ?? ''),
    message: String(raw['message'] ?? ''),
    status: (raw['status'] as PipelineEvent['status']) ?? 'info',
    linkUrl: raw['link_url'] ? String(raw['link_url']) : null,
    linkLabel: raw['link_label'] ? String(raw['link_label']) : null,
  };
}

function mapPipelineWorkItemFromApi(raw: Record<string, unknown>): PipelineWorkItem {
  const events = Array.isArray(raw['events'])
    ? (raw['events'] as Record<string, unknown>[]).map(mapPipelineEventFromApi)
    : [];
  return {
    ticketId: String(raw['ticket_id'] ?? ''),
    ticketTitle: String(raw['ticket_title'] ?? ''),
    jiraIssueId: raw['jira_issue_id'] ? String(raw['jira_issue_id']) : null,
    jiraIssueUrl: raw['jira_issue_url'] ? String(raw['jira_issue_url']) : null,
    overallStatus: (raw['overall_status'] as PipelineWorkItem['overallStatus']) ?? 'intake',
    hasPendingHitl: Boolean(raw['has_pending_hitl']),
    hasDefect: Boolean(raw['has_defect']),
    prUrl: raw['pr_url'] ? String(raw['pr_url']) : null,
    createdAt: String(raw['created_at'] ?? ''),
    updatedAt: String(raw['updated_at'] ?? ''),
    buildRunId: raw['build_run_id'] ? String(raw['build_run_id']) : null,
    productionRunId: raw['production_run_id'] ? String(raw['production_run_id']) : null,
    langfuseTraceUrl: raw['langfuse_trace_url'] ? String(raw['langfuse_trace_url']) : null,
    events,
  };
}

/** Fetch all pipeline work items, optionally filtered by status */
export async function getPipelineWorkItems(statusFilter?: string): Promise<PipelineWorkItem[]> {
  const params = statusFilter ? { status_filter: statusFilter } : undefined;
  const response = await httpClient.get<Record<string, unknown>[]>('/pipeline/work-items', { params });
  return response.data.map(mapPipelineWorkItemFromApi);
}

function mapCheckpointEntryFromApi(raw: Record<string, unknown>): CheckpointEntry {
  return {
    checkpointId: String(raw.checkpoint_id ?? ''),
    step: typeof raw.step === 'number' ? raw.step : 0,
    nodeName: typeof raw.node_name === 'string' ? raw.node_name : null,
    source: typeof raw.source === 'string' ? raw.source : 'unknown',
    timestamp: typeof raw.timestamp === 'string' ? raw.timestamp : null,
    parentCheckpointId: typeof raw.parent_checkpoint_id === 'string' ? raw.parent_checkpoint_id : null,
  };
}

export async function fetchRunCheckpoints(threadId: string): Promise<RunCheckpointTimeline> {
  const response = await httpClient.get<Record<string, unknown>>(`/runs/${encodeURIComponent(threadId)}/checkpoints`);
  const raw = response.data;
  return {
    threadId: String(raw.thread_id ?? threadId),
    checkpoints: Array.isArray(raw.checkpoints)
      ? (raw.checkpoints as Record<string, unknown>[]).map(mapCheckpointEntryFromApi)
      : [],
    backend: typeof raw.backend === 'string' ? raw.backend : 'unavailable',
  };
}

export async function getBuildRuns(statusFilter?: string): Promise<BuildRun[]> {
  const params = statusFilter ? { status: statusFilter } : undefined;
  const response = await httpClient.get<Record<string, unknown>[]>('/build-runs', { params });
  return response.data.map(mapBuildRunFromApi);
}

/** Start a new build workflow run */
export async function startBuildRun(payload: StartBuildRunPayload): Promise<BuildRun> {
  const response = await httpClient.post<Record<string, unknown>>('/build-runs', {
    intake_ticket_id: payload.intakeTicketId,
    jira_issue_id: payload.jiraIssueId,
    jira_issue_url: payload.jiraIssueUrl ?? null,
  });
  return mapBuildRunFromApi(response.data);
}

/** Submit a HITL response to a paused build run (runner picks it up on next poll) */
export async function resumeBuildRun(
  runId: string,
  payload: ResumeBuildRunPayload,
): Promise<BuildRun> {
  const response = await httpClient.post<Record<string, unknown>>(
    `/build-runs/${encodeURIComponent(runId)}/resume`,
    {
      responder_input: payload.responderInput,
      resume_context: payload.resumeContext,
    },
  );
  return mapBuildRunFromApi(response.data);
}

function mapBuildWorkflowConfigFromApi(raw: Record<string, unknown>): BuildWorkflowConfig {
  return {
    assignmentMode: String(raw['assignment_mode'] ?? 'round_robin'),
    defaultDeveloper: String(raw['default_developer'] ?? ''),
    developerRoster: Array.isArray(raw['developer_roster'])
      ? (raw['developer_roster'] as unknown[]).map(String)
      : [],
    githubRepoUrl: String(raw['github_repo_url'] ?? ''),
    githubApiToken: String(raw['github_api_token'] ?? ''),
    githubBranchPattern: String(raw['github_branch_pattern'] ?? '{jira_id}'),
    aiPlanningEnabled: Boolean(raw['ai_planning_enabled'] ?? true),
    aiPlanningModelOverride: String(raw['ai_planning_model_override'] ?? ''),
    planNotificationChannel: String(raw['plan_notification_channel'] ?? ''),
    prReviewNotificationChannel: String(raw['pr_review_notification_channel'] ?? ''),
    jqlRosterQuery: String(raw['jql_roster_query'] ?? ''),
    jqlRosterCacheMinutes: Number(raw['jql_roster_cache_minutes'] ?? 30),
  };
}

/** Fetch the build workflow operational configuration */
export async function getBuildWorkflowConfig(): Promise<BuildWorkflowConfig> {
  const response = await httpClient.get<Record<string, unknown>>('/config/build-workflow');
  return mapBuildWorkflowConfigFromApi(response.data);
}

/** Save the build workflow operational configuration */
export async function saveBuildWorkflowConfig(config: BuildWorkflowConfig): Promise<BuildWorkflowConfig> {
  const response = await httpClient.put<Record<string, unknown>>('/config/build-workflow', {
    assignment_mode: config.assignmentMode,
    default_developer: config.defaultDeveloper,
    developer_roster: config.developerRoster,
    github_repo_url: config.githubRepoUrl,
    github_api_token: config.githubApiToken,
    github_branch_pattern: config.githubBranchPattern,
    ai_planning_enabled: config.aiPlanningEnabled,
    ai_planning_model_override: config.aiPlanningModelOverride,
    plan_notification_channel: config.planNotificationChannel,
    pr_review_notification_channel: config.prReviewNotificationChannel,
    jql_roster_query: config.jqlRosterQuery,
    jql_roster_cache_minutes: config.jqlRosterCacheMinutes,
  });
  return mapBuildWorkflowConfigFromApi(response.data);
}

// ── Production Pipeline API ───────────────────────────────────────────────

function mapProductionRunFromApi(raw: Record<string, unknown>): ProductionRun {
  return {
    productionRunId: String(raw['production_run_id'] ?? ''),
    buildRunId: String(raw['build_run_id'] ?? ''),
    jiraIssueId: String(raw['jira_issue_id'] ?? ''),
    jiraIssueUrl: raw['jira_issue_url'] != null ? String(raw['jira_issue_url']) : null,
    deployedVersion: raw['deployed_version'] != null ? String(raw['deployed_version']) : null,
    deployedEnvironment: String(raw['deployed_environment'] ?? 'production'),
    workflowStatus: String(raw['workflow_status'] ?? ''),
    verificationDecision: raw['verification_decision'] != null ? String(raw['verification_decision']) : null,
    verificationTimestamp: raw['verification_timestamp'] != null ? String(raw['verification_timestamp']) : null,
    defectsDetected: Array.isArray(raw['defects_detected'])
      ? (raw['defects_detected'] as Record<string, unknown>[])
      : [],
    enhancementSignals: Array.isArray(raw['enhancement_signals'])
      ? (raw['enhancement_signals'] as Record<string, unknown>[])
      : [],
    spawnedIntakeRunIds: Array.isArray(raw['spawned_intake_run_ids'])
      ? (raw['spawned_intake_run_ids'] as unknown[]).map(String)
      : [],
    errorMessage: raw['error_message'] != null ? String(raw['error_message']) : null,
    errorPhase: raw['error_phase'] != null ? String(raw['error_phase']) : null,
    createdTimestamp: String(raw['created_timestamp'] ?? ''),
    updatedTimestamp: String(raw['updated_timestamp'] ?? ''),
    resumePendingContext: raw['resume_pending_context'] != null ? String(raw['resume_pending_context']) : null,
  };
}

/** Fetch all production workflow runs, optionally filtered by workflow_status */
export async function getProductionRuns(statusFilter?: string): Promise<ProductionRun[]> {
  const params = statusFilter ? { status: statusFilter } : undefined;
  const response = await httpClient.get<Record<string, unknown>[]>('/production-runs', { params });
  return response.data.map(mapProductionRunFromApi);
}

/** Start a new production workflow run */
export async function startProductionRun(payload: StartProductionRunPayload): Promise<ProductionRun> {
  const response = await httpClient.post<Record<string, unknown>>('/production-runs', {
    build_run_id: payload.buildRunId,
    jira_issue_id: payload.jiraIssueId,
    jira_issue_url: payload.jiraIssueUrl ?? null,
    deployed_version: payload.deployedVersion ?? null,
    deployed_environment: payload.deployedEnvironment ?? 'production',
  });
  return mapProductionRunFromApi(response.data);
}

/** Submit a HITL response to a paused production run (runner picks it up on next poll) */
export async function resumeProductionRun(
  runId: string,
  payload: ResumeProductionRunPayload,
): Promise<ProductionRun> {
  const response = await httpClient.post<Record<string, unknown>>(
    `/production-runs/${encodeURIComponent(runId)}/resume`,
    {
      responder_input: payload.responderInput,
      resume_context: payload.resumeContext,
    },
  );
  return mapProductionRunFromApi(response.data);
}

function mapProductionWorkflowConfigFromApi(raw: Record<string, unknown>): ProductionWorkflowConfig {
  return {
    defaultVerifier: String(raw['default_verifier'] ?? ''),
    verifyNotificationChannel: String(raw['verify_notification_channel'] ?? ''),
    monitoringEnabled: Boolean(raw['monitoring_enabled'] ?? true),
    monitoringPollIntervalSeconds: Number(raw['monitoring_poll_interval_seconds'] ?? 60),
    analyticsEnabled: Boolean(raw['analytics_enabled'] ?? true),
    defectIntakeAutoSpawn: Boolean(raw['defect_intake_auto_spawn'] ?? true),
    monitoringProviderType: String(raw['monitoring_provider_type'] ?? 'simulated'),
    azureAppInsightsAppId: String(raw['azure_app_insights_app_id'] ?? ''),
    azureAppInsightsQueryWindowMinutes: Number(raw['azure_app_insights_query_window_minutes'] ?? 30),
  };
}

/** Fetch the production workflow operational configuration */
export async function getProductionWorkflowConfig(): Promise<ProductionWorkflowConfig> {
  const response = await httpClient.get<Record<string, unknown>>('/config/production-workflow');
  return mapProductionWorkflowConfigFromApi(response.data);
}

/** Save the production workflow operational configuration */
export async function saveProductionWorkflowConfig(
  config: ProductionWorkflowConfig,
): Promise<ProductionWorkflowConfig> {
  const response = await httpClient.put<Record<string, unknown>>('/config/production-workflow', {
    default_verifier: config.defaultVerifier,
    verify_notification_channel: config.verifyNotificationChannel,
    monitoring_enabled: config.monitoringEnabled,
    monitoring_poll_interval_seconds: config.monitoringPollIntervalSeconds,
    analytics_enabled: config.analyticsEnabled,
    defect_intake_auto_spawn: config.defectIntakeAutoSpawn,
    monitoring_provider_type: config.monitoringProviderType,
    azure_app_insights_app_id: config.azureAppInsightsAppId,
    azure_app_insights_query_window_minutes: config.azureAppInsightsQueryWindowMinutes,
  });
  return mapProductionWorkflowConfigFromApi(response.data);
}

// ── Workflow library (read-only) ──────────────────────────────────────────────

/** Maps one workflow graph node from the API's snake_case shape to our camelCase interface. */
function mapWorkflowNodeFromApi(raw: Record<string, unknown>): WorkflowNode {
  return {
    nodeId: String(raw['node_id'] ?? ''),
    label: String(raw['label'] ?? ''),
    kind: (raw['kind'] as WorkflowNode['kind']) ?? 'agent',
    lane: (raw['lane'] as WorkflowNode['lane']) ?? 'spine',
    agentId: raw['agent_id'] != null ? String(raw['agent_id']) : null,
  };
}

/** Maps one workflow graph edge from the API's snake_case shape to our camelCase interface. */
function mapWorkflowEdgeFromApi(raw: Record<string, unknown>): WorkflowEdge {
  return {
    source: String(raw['source'] ?? ''),
    target: String(raw['target'] ?? ''),
    label: String(raw['label'] ?? ''),
  };
}

/** Maps a workflow (with its nested graph) from the API's snake_case shape to our interface. */
function mapWorkflowFromApi(raw: Record<string, unknown>): Workflow {
  const graph = (raw['graph_spec'] as Record<string, unknown>) ?? {};
  return {
    playbookId: String(raw['playbook_id'] ?? ''),
    name: String(raw['name'] ?? ''),
    description: String(raw['description'] ?? ''),
    trigger: String(raw['trigger'] ?? ''),
    source: (raw['source'] as Workflow['source']) ?? 'builtin',
    graphRef: String(raw['graph_ref'] ?? ''),
    graphSpec: {
      nodes: Array.isArray(graph['nodes'])
        ? (graph['nodes'] as Record<string, unknown>[]).map(mapWorkflowNodeFromApi)
        : [],
      edges: Array.isArray(graph['edges'])
        ? (graph['edges'] as Record<string, unknown>[]).map(mapWorkflowEdgeFromApi)
        : [],
    },
    isBuiltin: Boolean(raw['is_builtin'] ?? true),
    createdAt: String(raw['created_at'] ?? ''),
  };
}

/** Lists the registered workflows (built-in first) for the read-only Workflow viewer. */
export async function getWorkflows(): Promise<Workflow[]> {
  const response = await httpClient.get<Record<string, unknown>[]>('/workflows');
  return response.data.map(mapWorkflowFromApi);
}

// ── Agent registry (Agent Builder) ────────────────────────────────────────────

/** Maps an agent record from the API's snake_case shape to our camelCase interface. */
function mapAgentFromApi(raw: Record<string, unknown>): AgentRecord {
  const io = (raw['io_contract'] as Record<string, unknown>) ?? {};
  return {
    agentId: String(raw['agent_id'] ?? ''),
    name: String(raw['name'] ?? ''),
    kind: (raw['kind'] as AgentRecord['kind']) ?? 'worker',
    description: String(raw['description'] ?? ''),
    systemPrompt: String(raw['system_prompt'] ?? ''),
    model: String(raw['model'] ?? ''),
    connectors: Array.isArray(raw['connectors']) ? (raw['connectors'] as string[]) : [],
    ioContract: {
      inputs: Array.isArray(io['inputs']) ? (io['inputs'] as string[]) : [],
      outputs: Array.isArray(io['outputs']) ? (io['outputs'] as string[]) : [],
    },
    rails: (raw['rails'] as Record<string, unknown>) ?? {},
    isBuiltin: Boolean(raw['is_builtin'] ?? true),
    createdAt: String(raw['created_at'] ?? ''),
  };
}

/** Maps an agent input from our camelCase interface to the API's snake_case request body. */
function mapAgentToApi(input: AgentRecordInput): Record<string, unknown> {
  return {
    ...(input.agentId ? { agent_id: input.agentId } : {}),
    name: input.name,
    kind: input.kind,
    description: input.description,
    system_prompt: input.systemPrompt,
    model: input.model,
    connectors: input.connectors,
    io_contract: { inputs: input.ioContract.inputs, outputs: input.ioContract.outputs },
    rails: input.rails,
  };
}

/** Lists the registered agents (built-in first) for the Agent Builder. */
export async function getAgents(): Promise<AgentRecord[]> {
  const response = await httpClient.get<Record<string, unknown>[]>('/agents');
  return response.data.map(mapAgentFromApi);
}

/** Creates a new custom agent and returns the stored record. */
export async function createAgent(input: AgentRecordInput): Promise<AgentRecord> {
  try {
    const response = await httpClient.post<Record<string, unknown>>('/agents', mapAgentToApi(input));
    return mapAgentFromApi(response.data);
  } catch (error) {
    throw new Error(buildUserFriendlyErrorMessage(error));
  }
}

/** Edits an existing agent and returns the updated record. */
export async function updateAgent(agentId: string, input: AgentRecordInput): Promise<AgentRecord> {
  try {
    const response = await httpClient.put<Record<string, unknown>>(
      `/agents/${encodeURIComponent(agentId)}`,
      mapAgentToApi(input),
    );
    return mapAgentFromApi(response.data);
  } catch (error) {
    throw new Error(buildUserFriendlyErrorMessage(error));
  }
}

/** Deletes a custom agent (built-in agents are protected by the backend). */
export async function deleteAgent(agentId: string): Promise<void> {
  try {
    await httpClient.delete(`/agents/${encodeURIComponent(agentId)}`);
  } catch (error) {
    throw new Error(buildUserFriendlyErrorMessage(error));
  }
}

/**
 * Fetches an agent's full behavior-driving config as a self-describing schema
 * (groups of labeled fields with value + provenance). The structural keys are already
 * the API's shape; only `agent_id` is normalized to `agentId` for the UI.
 */
export async function getAgentConfigSchema(agentId: string): Promise<AgentConfigSchema> {
  const response = await httpClient.get<{ agent_id: string; groups: AgentConfigGroup[] }>(
    `/agents/${encodeURIComponent(agentId)}/config-schema`,
  );
  return { agentId: response.data.agent_id, groups: response.data.groups ?? [] };
}

/**
 * Persists a sparse edit to an agent's behavior-driving config and returns the re-resolved schema.
 * Used identically by the operator UI and (later) the assistant — one write path. Throws a
 * user-friendly message on a 422 validation rejection so the form can surface it inline.
 */
export async function saveAgentConfig(
  agentId: string,
  values: Record<string, unknown>,
): Promise<AgentConfigSchema> {
  try {
    const response = await httpClient.put<{ agent_id: string; groups: AgentConfigGroup[] }>(
      `/agents/${encodeURIComponent(agentId)}/config`,
      { values },
    );
    return { agentId: response.data.agent_id, groups: response.data.groups ?? [] };
  } catch (error) {
    throw new Error(buildUserFriendlyErrorMessage(error));
  }
}

/** Resets specific fields (or the whole agent when fieldKeys is omitted) to default. */
export async function resetAgentConfig(
  agentId: string,
  fieldKeys?: string[],
): Promise<AgentConfigSchema> {
  const response = await httpClient.post<{ agent_id: string; groups: AgentConfigGroup[] }>(
    `/agents/${encodeURIComponent(agentId)}/config/reset`,
    { field_keys: fieldKeys ?? [] },
  );
  return { agentId: response.data.agent_id, groups: response.data.groups ?? [] };
}

/** Runs an agent against a sample input (offline) and returns the result. */
export async function testAgent(
  agentId: string,
  sampleInput: Record<string, unknown>,
): Promise<AgentTestResult> {
  const response = await httpClient.post<Record<string, unknown>>(
    `/agents/${encodeURIComponent(agentId)}/test`,
    { sample_input: sampleInput },
  );
  const data = response.data;
  return {
    ran: Boolean(data['ran']),
    summary: String(data['summary'] ?? ''),
    output: (data['output'] as Record<string, unknown> | null) ?? null,
    reason: data['reason'] != null ? String(data['reason']) : null,
  };
}

/** Maps a workflow draft spec to the API's snake_case request body. */
function mapWorkflowDraftToApi(input: WorkflowDraftInput): Record<string, unknown> {
  const body: Record<string, unknown> = {
    name: input.name,
    trigger: input.trigger,
    description: input.description,
    worker_agent_ids: input.workerAgentIds,
  };
  if (input.steps && input.steps.length > 0) {
    body.steps = input.steps.map((s) => ({
      kind: s.kind,
      label: s.label,
      ...(s.agentId ? { agent_id: s.agentId } : {}),
    }));
  }
  return body;
}

/** Generates + validates a draft workflow from a spec WITHOUT saving it (the preview step). */
export async function draftWorkflow(input: WorkflowDraftInput): Promise<Workflow> {
  try {
    const response = await httpClient.post<Record<string, unknown>>('/workflows/draft', mapWorkflowDraftToApi(input));
    return mapWorkflowFromApi(response.data);
  } catch (error) {
    throw new Error(buildUserFriendlyErrorMessage(error));
  }
}

/** Approves a draft and saves it to the library (the HITL commit step). */
export async function createWorkflow(input: WorkflowDraftInput): Promise<Workflow> {
  try {
    const response = await httpClient.post<Record<string, unknown>>('/workflows', mapWorkflowDraftToApi(input));
    return mapWorkflowFromApi(response.data);
  } catch (error) {
    throw new Error(buildUserFriendlyErrorMessage(error));
  }
}

/** Deletes a generated workflow (built-in workflows are protected by the backend). */
export async function deleteWorkflow(playbookId: string): Promise<void> {
  try {
    await httpClient.delete(`/workflows/${encodeURIComponent(playbookId)}`);
  } catch (error) {
    throw new Error(buildUserFriendlyErrorMessage(error));
  }
}

/** Runs a workflow over the registry against a sample input and returns the run trace. */
export async function runWorkflow(
  playbookId: string,
  sampleInput: Record<string, unknown>,
): Promise<WorkflowRun> {
  const response = await httpClient.post<Record<string, unknown>>(
    `/workflows/${encodeURIComponent(playbookId)}/run`,
    { sample_input: sampleInput },
  );
  const data = response.data;
  return {
    playbookId: String(data['playbook_id'] ?? ''),
    completed: Boolean(data['completed']),
    steps: Array.isArray(data['steps'])
      ? (data['steps'] as Record<string, unknown>[]).map((raw) => ({
          agentId: String(raw['agent_id'] ?? ''),
          name: String(raw['name'] ?? ''),
          status: (raw['status'] as WorkflowStepRun['status']) ?? 'skipped',
          summary: String(raw['summary'] ?? ''),
          output: (raw['output'] as Record<string, unknown> | null) ?? null,
        }))
      : [],
  };
}

/** Runs a workflow against the REAL connectors (side-effecting) and returns the run trace. */
export async function runWorkflowLive(
  playbookId: string,
  sampleInput: Record<string, unknown>,
): Promise<WorkflowRun> {
  try {
    const response = await httpClient.post<Record<string, unknown>>(
      `/workflows/${encodeURIComponent(playbookId)}/run-live`,
      { sample_input: sampleInput },
    );
    const data = response.data;
    return {
      playbookId: String(data['playbook_id'] ?? ''),
      completed: Boolean(data['completed']),
      steps: Array.isArray(data['steps'])
        ? (data['steps'] as Record<string, unknown>[]).map((raw) => ({
            agentId: String(raw['agent_id'] ?? ''),
            name: String(raw['name'] ?? ''),
            status: (raw['status'] as WorkflowStepRun['status']) ?? 'skipped',
            summary: String(raw['summary'] ?? ''),
            output: (raw['output'] as Record<string, unknown> | null) ?? null,
          }))
        : [],
    };
  } catch (error) {
    throw new Error(buildUserFriendlyErrorMessage(error));
  }
}

// ── Pipeline monitoring API ───────────────────────────────────────────────────

function mapCloseLoopLinkFromApi(raw: Record<string, unknown>): CloseLoopLinkItem {
  return {
    jiraIssueKey: String(raw['jira_issue_key'] ?? ''),
    snowTicketIdentifier: String(raw['snow_ticket_identifier'] ?? ''),
    snowTable: String(raw['snow_table'] ?? 'incident'),
    isClosed: Boolean(raw['is_closed']),
    createdAt: (raw['created_at'] as string | null) ?? null,
    closedAt: (raw['closed_at'] as string | null) ?? null,
    lastJiraStatus: (raw['last_jira_status'] as string | null) ?? null,
    dodBlockReason: (raw['dod_block_reason'] as string | null) ?? null,
  };
}

export async function getCloseLoopLinks(): Promise<CloseLoopLinksData> {
  try {
    const response = await httpClient.get<Record<string, unknown>>('/pipeline/close-loop-links');
    const data = response.data;
    const openLinks = Array.isArray(data['open_links'])
      ? (data['open_links'] as Record<string, unknown>[]).map(mapCloseLoopLinkFromApi)
      : [];
    const recentlyClosed = Array.isArray(data['recently_closed'])
      ? (data['recently_closed'] as Record<string, unknown>[]).map(mapCloseLoopLinkFromApi)
      : [];
    return { openLinks, recentlyClosed };
  } catch {
    return { openLinks: [], recentlyClosed: [] };
  }
}

export async function getTriggerStatus(): Promise<TriggerHeartbeatStatus[]> {
  try {
    const response = await httpClient.get<Record<string, unknown>>('/pipeline/trigger-status');
    const data = response.data;
    const triggers = Array.isArray(data['triggers']) ? data['triggers'] as Record<string, unknown>[] : [];
    return triggers.map((raw) => ({
      triggerName: String(raw['trigger_name'] ?? ''),
      displayName: String(raw['display_name'] ?? raw['trigger_name'] ?? ''),
      lastCycleAt: (raw['last_cycle_at'] as string | null) ?? null,
      lastCycleOk: Boolean(raw['last_cycle_ok'] ?? true),
      lastError: (raw['last_error'] as string | null) ?? null,
      isEnabled: Boolean(raw['is_enabled'] ?? true),
      cycleCount: Number(raw['cycle_count'] ?? 0),
      expectedIntervalSeconds: Number(raw['expected_interval_seconds'] ?? 30),
    }));
  } catch {
    return [];
  }
}

// ── Point-to-any-repo: member-targeted test runs ────────────────────────────────

function mapRepoTestRun(raw: Record<string, unknown>): RepoTestRun {
  return {
    buildRunId: String(raw['build_run_id'] ?? ''),
    repoRef: (raw['repo_ref'] as string | null) ?? null,
    ownerKey: (raw['owner_key'] as string | null) ?? null,
    testOutcome: (raw['test_outcome'] as string | null) ?? null,
    testStatus: (raw['test_status'] as string | null) ?? null,
    testSummary: (raw['test_summary'] as string | null) ?? null,
    createdTimestamp: String(raw['created_timestamp'] ?? ''),
  };
}

/**
 * Triggers a test run against any repository the supplied token can access. The token is sent only
 * on this request (never stored client-side); the response carries the owner_key used for "my runs".
 * Throws a user-friendly message on 400 (bad repo) / 403 (not entitled) / 503 (queue full).
 */
export async function startRepoTestRun(input: StartRepoTestRunInput): Promise<RepoTestRun> {
  try {
    const response = await httpClient.post<Record<string, unknown>>('/build-runs', {
      repo_target: {
        repository: input.repository,
        access_token: input.accessToken,
        branch: input.branch ?? '',
        test_command: input.testCommand ?? '',
      },
    });
    return mapRepoTestRun(response.data);
  } catch (error) {
    throw new Error(buildUserFriendlyErrorMessage(error));
  }
}

/** Lists the runs owned by one member (their owner_key) — the "my runs" view. */
export async function listMyRepoTestRuns(ownerKey: string): Promise<RepoTestRun[]> {
  const response = await httpClient.get<Record<string, unknown>[]>(
    `/build-runs?owner_key=${encodeURIComponent(ownerKey)}`,
  );
  return response.data.map(mapRepoTestRun);
}

/** Lists ALL member-targeted repo-test runs (every owner) — for the shared live session feed. */
export async function listAllRepoTestRuns(): Promise<RepoTestRun[]> {
  const response = await httpClient.get<Record<string, unknown>[]>('/build-runs');
  return response.data.map(mapRepoTestRun).filter((run) => run.repoRef !== null);
}

/** Fetches recent workflow execution-log events (newest first) for the live session feed. */
export async function getExecutionLog(limit = 50): Promise<ExecutionLogEntry[]> {
  try {
    const response = await httpClient.get<Record<string, unknown>[]>('/execution-log', { params: { limit } });
    return response.data.map((raw) => ({
      logId: String(raw['log_id'] ?? ''),
      ticketId: String(raw['ticket_id'] ?? ''),
      checkpointId: (raw['checkpoint_id'] as string | null) ?? null,
      level: String(raw['level'] ?? 'info'),
      eventType: String(raw['event_type'] ?? ''),
      message: String(raw['message'] ?? ''),
      actor: (raw['actor'] as string | null) ?? null,
      createdAt: String(raw['created_at'] ?? ''),
    }));
  } catch {
    return []; // execution log is best-effort context in the feed
  }
}

// ── Reusable apps registry ──────────────────────────────────────────────────────

function mapApp(raw: Record<string, unknown>): RegisteredApp {
  return {
    appId: String(raw['app_id'] ?? ''),
    name: String(raw['name'] ?? ''),
    repoUrl: String(raw['repo_url'] ?? ''),
    repoRef: String(raw['repo_ref'] ?? ''),
    branch: String(raw['branch'] ?? ''),
    buildCommand: String(raw['build_command'] ?? ''),
    runCommand: String(raw['run_command'] ?? ''),
    status: String(raw['status'] ?? ''),
    lastBuiltAt: (raw['last_built_at'] as string | null) ?? null,
    lastBuildSummary: (raw['last_build_summary'] as string | null) ?? null,
    lastBuildLogs: (raw['last_build_logs'] as string | null) ?? null,
    lastRunAt: (raw['last_run_at'] as string | null) ?? null,
    lastRunOutcome: (raw['last_run_outcome'] as string | null) ?? null,
    lastRunSummary: (raw['last_run_summary'] as string | null) ?? null,
    lastRunLogs: (raw['last_run_logs'] as string | null) ?? null,
    createdAt: String(raw['created_at'] ?? ''),
    updatedAt: String(raw['updated_at'] ?? ''),
  };
}

/** List all registered apps (newest first). */
export async function listApps(): Promise<RegisteredApp[]> {
  const response = await httpClient.get<Record<string, unknown>[]>('/apps');
  return response.data.map(mapApp);
}

/** Register a new app and kick off its first build. */
export async function registerApp(input: RegisterAppInput): Promise<RegisteredApp> {
  try {
    const response = await httpClient.post<Record<string, unknown>>('/apps', {
      name: input.name,
      repository: input.repository,
      branch: input.branch ?? '',
      build_command: input.buildCommand ?? '',
      run_command: input.runCommand ?? '',
      access_token: input.accessToken ?? '',
    });
    return mapApp(response.data);
  } catch (error) {
    throw new Error(buildUserFriendlyErrorMessage(error));
  }
}

/** Run a built app on demand. */
export async function runApp(appId: string): Promise<RegisteredApp> {
  try {
    const response = await httpClient.post<Record<string, unknown>>(`/apps/${encodeURIComponent(appId)}/run`);
    return mapApp(response.data);
  } catch (error) {
    throw new Error(buildUserFriendlyErrorMessage(error));
  }
}

/** Rebuild an app from its repo. */
export async function rebuildApp(appId: string, accessToken?: string): Promise<RegisteredApp> {
  const response = await httpClient.post<Record<string, unknown>>(
    `/apps/${encodeURIComponent(appId)}/rebuild`,
    { access_token: accessToken ?? '' },
  );
  return mapApp(response.data);
}

/** Remove an app from the registry. */
export async function deleteApp(appId: string): Promise<void> {
  await httpClient.delete(`/apps/${encodeURIComponent(appId)}`);
}
