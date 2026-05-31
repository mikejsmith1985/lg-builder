// Shared domain types for the Workflow Admin Console
// These mirror the FastAPI backend response schemas

// ── Workflow types (used by WorkflowEditor and StopEventQueue) ─────────────

export interface Workflow {
  id: string;
  name: string;
  validationRules: string[];
  gapQuestions: string[];
  createdAt: string;
  updatedAt: string;
}

export interface StopEvent {
  id: string;
  workflowId: string;
  workflowName: string;
  reason: string;
  summary: string;
  checkpointId: string | null;
  createdAt: string;
  status: 'pending' | 'approved' | 'modified' | 'rejected';
  resolvedAt: string | null;
  resolvedAction: 'approved' | 'modified' | 'rejected' | null;
  resolutionNotes: string | null;
  responderEmail: string | null;
  payload: StopEventPayload;
}

export interface GapQuestion {
  questionText: string;
  relatedCriterion: string;
  priority: number;
}

export interface GapAnalysisResult {
  hasGaps: boolean;
  questions: GapQuestion[];
  summary: string;
}

export interface StopEventPayload {
  workflowStatus?: string;
  gapAnalysis?: GapAnalysisResult;
  poQuestions: string[];
  poResponses: string | null;
  poResponseTimestamp: string | null;
  poQuestionSentAt?: string | null;
  approvalSource?: string;
  approvalNotes?: string;
  approvalResponderName?: string;
  approvalMessageId?: string;
  ticketId?: string;
  conversationStatus?: string;
  escalationState?: string;
  lifecycleTimeline?: LifecycleTimelineEntry[];
}

export interface LifecycleTimelineEntry {
  stage: string;
  timestamp: string;
  source?: string;
  actorName?: string;
  notes?: string;
}

export interface ApprovalPayload {
  action: 'approve' | 'reject' | 'modify';
  responderId: string;
  comments: string;
}

export interface CreateWorkflowPayload {
  name: string;
  validationRules: string[];
  gapQuestions: string[];
}

// ── System integration configuration types ────────────────────────────────

/** Connection and polling settings for the ServiceNow ticket source */
export interface ServiceNowConfig {
  instanceUrl: string;
  username: string;
  /** Stored as "***" when retrieved from server — submit new value to change */
  password: string;
  tableName: string;
  pollQueryFilter: string;
  pollTicketLimit: number;
  requestTimeoutSeconds: number;
  fieldTitle: string;
  fieldDescription: string;
  fieldRequesterRole: string;
  writebackReadyComment: string;
  writebackReadyState: string;
  webhookSecret: string;
}

/** ServiceNow table field metadata used to render PO-friendly mapping dropdowns */
export interface ServiceNowFieldOption {
  fieldName: string;
  fieldLabel: string;
}

/** Response payload for one-click live ServiceNow test scenarios */
export interface LiveScenarioResult {
  scenarioName: 'ready_path' | 'hitl_path';
  incidentNumber: string;
  incidentSysId: string;
  expectedBehavior: string;
}

/** Connection settings for the Jira issue tracker integration */
export interface JiraConfig {
  baseUrl: string;
  username: string;
  /** Stored as "***" when retrieved from server — submit new value to change */
  apiToken: string;
  projectKey: string;
  defaultIssueType: string;
  defaultPriority: string;
  apiVersion: string;
  autoLabels: string[];
}

/** Settings that control how the workflow runner polls and processes tickets */
export interface RunnerConfig {
  pollIntervalSeconds: number;
  humanWaitTimeoutSeconds: number;
  maxAutoResumeAttempts: number;
  checkpointDirectory: string;
  environmentLabel: string;
}

/** Keyword lists and thresholds used by the AI validation engine */
export interface ValidationConfig {
  businessValueKeywords: string[];
  userPersonaKeywords: string[];
  acceptanceCriteriaKeywords: string[];
  minWordsForLlm: number;
  maxGapQuestions: number;
  dorLlmPrompt: string;
  gapQuestionPrompt: string;
}

/** Fixed step catalog IDs supported by the Workflow Builder MVP */
export type WorkflowStepId =
  | 'intake'
  | 'validation'
  | 'gap_analysis'
  | 'hitl_pause'
  | 'jira_create'
  | 'servicenow_writeback';

/** Saved workflow blueprint structure managed by the no-freeform Workflow Builder UI */
export interface WorkflowBlueprintConfig {
  pipelineSteps: WorkflowStepId[];
  isNotReadyPathEnabled: boolean;
  readyPathSteps: WorkflowStepId[];
  notReadyPathSteps: WorkflowStepId[];
}

/** Platform values supported for webhook notification channels */
export type NotificationPlatform = 'discord' | 'teams' | 'slack' | 'webex';

/** A notification channel that receives webhook messages for workflow events */
export interface NotificationChannel {
  channelName: string;
  platform: NotificationPlatform;
  webhookUrl: string;
  isEnabled: boolean;
  notifyOnStop: boolean;
  notifyOnComplete: boolean;
  notifyOnError: boolean;
}

/** PO-facing runtime conversation policy for clarification loops and escalation */
export interface ConversationPolicyConfig {
  primaryChannelPlatform: NotificationPlatform;
  responseSlaMinutes: number;
  escalationSlaMinutes: number;
  isAutoRejectEnabled: boolean;
  isReopenAllowed: boolean;
  multiResponsePolicy: 'first_response_wins' | 'latest_response_wins' | 'primary_channel_only';
  plainLanguageGuidance: string;
}

/** Runtime controls that define how AI is invoked by the workflow */
export interface AIRuntimeConfig {
  integrationMode: 'mcp' | 'rest';
  aiProvider: string;
  modelName: string;
  credentialReference: string;
  systemPrompt: string;
  temperature: number;
}

/** Result of an AI provider connection test that checks both reachability and model identity */
export interface AiConnectionTestResult {
  /** True if the provider API responded successfully to the test prompt */
  isReachable: boolean;
  /** True if the provider confirmed it used the configured model, not a different tier */
  isModelMatch: boolean;
  /** The model name as submitted in the request */
  configuredModel: string;
  /** The model name the provider returned in its response, or null on failure */
  actualModelUsed: string | null;
  /** Human-readable summary of the test outcome */
  statusMessage: string;
}

/** Combined runtime configuration presented to Product Owners */
export interface RuntimeExperienceConfig {
  isEnabled: boolean;
  conversationPolicy: ConversationPolicyConfig;
  aiRuntime: AIRuntimeConfig;
}

/** Runtime status summary for PO-friendly readiness checks */
export interface RuntimeStatus {
  isRuntimeConfigured: boolean;
  integrationMode: string;
  primaryChannelPlatform: string;
  hasNotificationRouteForPrimaryChannel: boolean;
  statusMessage: string;
}

/** Langfuse LLM observability configuration */
export interface LangfuseConfig {
  isEnabled: boolean;
  publicKey: string;
  secretKey: string;   // masked in API responses
  host: string;
  dashboardUrl: string;
}

/** Full admin console configuration returned by GET /api/config */
export interface AdminConsoleConfig {
  configId: string;
  configName: string;
  isActive: boolean;
  servicenow?: ServiceNowConfig;
  jira?: JiraConfig;
  runner: RunnerConfig;
  validation: ValidationConfig;
  runtime: RuntimeExperienceConfig;
  workflowBlueprint: WorkflowBlueprintConfig;
  notificationChannels: NotificationChannel[];
}
