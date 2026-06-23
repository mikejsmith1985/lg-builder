// Shared domain types for the FlowDefinition Admin Console
// These mirror the FastAPI backend response schemas

// ── FlowDefinition types (used by the monitoring pages and StopEventQueue) ─────────────

export interface FlowDefinition {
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
  /** Internal checkpoint task name (e.g. 'build_waiting_pr_review') — identifies build checkpoints. */
  taskName?: string;
  /** Build run id for build/production checkpoints; lets the Review Queue resolve a PR review
   *  through the build runner rather than the generic intake approve/reject flow. */
  buildRunId?: string | null;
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
export interface ServiceNowSelectedField {
  fieldName: string;   // SNow API name — hidden from users
  fieldLabel: string;  // SNow human label — displayed to users
}

/** Per-issue-type configuration (Incident, Problem, Change Request, etc.) */
export interface ServiceNowIssueTypeConfig {
  issueTypeName: string;
  tableName: string;
  pollQueryFilter: string;
  writebackReadyComment: string;
  writebackReadyState: string;
  selectedFields: ServiceNowSelectedField[];
  displayFieldNames: string[];
}

export interface ServiceNowConfig {
  instanceUrl: string;
  username: string;
  /** Stored as "***" when retrieved from server — submit new value to change */
  password: string;
  pollTicketLimit: number;
  requestTimeoutSeconds: number;
  webhookSecret: string;
  /** Per-issue-type configurations — each defines its own table, filter, and field mapping */
  issueTypes: ServiceNowIssueTypeConfig[];
}

/** ServiceNow table field metadata used to render PO-friendly mapping dropdowns */
export interface ServiceNowFieldOption {
  fieldName: string;
  fieldLabel: string;
}

/** Response payload for one-click live ServiceNow test scenarios or a custom ticket */
export interface LiveScenarioResult {
  scenarioName: 'ready_path' | 'hitl_path' | 'escalation_path' | 'production_defect' | 'custom';
  incidentNumber: string;
  incidentSysId: string;
  expectedBehavior: string;
}

/** Body sent to POST /api/test/custom-ticket — the Dev-Mode arbitrary ticket creator */
export interface CustomTicketPayload {
  title: string;
  description: string;
  isVague: boolean;
}

export type JiraFieldValueSource = 'fixed' | 'snow_field' | 'ai_generated';

export interface JiraFieldConfig {
  fieldKey: string;
  fieldLabel: string;
  valueSource: JiraFieldValueSource;
  fixedValue: string;
  snowFieldName: string;
  isRequired: boolean;
}

export interface JiraFieldOption {
  fieldKey: string;
  fieldLabel: string;
  isRequired: boolean;
  fieldType: string;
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
  fieldConfigs: JiraFieldConfig[];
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

/** Settings for the deferred "Close ServiceNow Ticket" step (close-on-production). */
export interface ServiceNowCloseConfig {
  jiraDoneStatuses: string[];
  snowCloseState: string;
  snowCloseCode: string;
  closeComment: string;
}

/** A generic action a step performs against a connector. */
export type ActionKind = 'create' | 'writeback' | 'close';

/** The external system a composable action binds to. */
export type ActionConnector = 'jira' | 'github' | 'servicenow';

/**
 * One composable action instance in a workflow's ready path. Unlike the fixed spine steps,
 * action steps are generic, repeatable, and reorderable: each binds an action kind to a connector
 * plus its own configuration. They run in order on the shared ticket state after validation passes.
 */
export interface ActionStep {
  instanceId: string;
  actionKind: ActionKind;
  connector: ActionConnector;
  config: Record<string, unknown>;
}

/** GitHub App write-connector settings (create/comment/label/close issues). */
export interface GitHubConfig {
  repo: string;
  appId: string;
  /** Returned as the masked sentinel "***" when a key is stored; send "***" to keep it unchanged. */
  privateKey: string;
  installationId: string;
  defaultLabels: string[];
  isConfigured?: boolean;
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
  notifyOnTriggerError: boolean;
}

// ── Pipeline monitoring types ─────────────────────────────────────────────────

/** One Jira↔ServiceNow link record for the close-loop monitoring panel */
export interface CloseLoopLinkItem {
  jiraIssueKey: string;
  snowTicketIdentifier: string;
  snowTable: string;
  isClosed: boolean;
  createdAt: string | null;
  closedAt: string | null;
  lastJiraStatus: string | null;
  dodBlockReason: string | null;
}

/** Response for GET /api/pipeline/close-loop-links */
export interface CloseLoopLinksData {
  openLinks: CloseLoopLinkItem[];
  recentlyClosed: CloseLoopLinkItem[];
}

/** Health snapshot for one background trigger */
export interface TriggerHeartbeatStatus {
  triggerName: string;
  displayName: string;
  lastCycleAt: string | null;
  lastCycleOk: boolean;
  lastError: string | null;
  isEnabled: boolean;
  cycleCount: number;
  expectedIntervalSeconds: number;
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
  /** When true, runners auto-respond to HITL checkpoints each poll cycle (no human needed) */
  simHitlEnabled: boolean;
  /** Discord incoming webhook URL for poc-escalation-chat — SimHITL posts here per auto-response */
  simHitlWebhookUrl: string;
  /** Per-persona toggle: DBAI-TestBot (Product Owner) auto-answers primary checkpoints. Off → escalation test. */
  simHitlTestbotResponds: boolean;
  /** Per-persona toggle: DBAI-BossBot (senior reviewer) auto-answers escalated checkpoints */
  simHitlBossbotResponds: boolean;
  /** Discord incoming webhook URL for poc-escalation-chat — escalation alerts post here when SLA breaches */
  escalationChannelWebhookUrl: string;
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
  /** Master Dev Mode flag (server-persisted). When on, gated/builder features are revealed. */
  devModeEnabled: boolean;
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
  notificationChannels: NotificationChannel[];
  servicenowClose: ServiceNowCloseConfig;
}

// ── Build Pipeline types ──────────────────────────────────────────────────────

/** A build workflow run state snapshot returned by the API */
export interface BuildRun {
  buildRunId: string;
  intakeTicketId: string;
  jiraIssueId: string;
  jiraIssueUrl: string | null;
  workflowStatus: string;
  assignedDeveloper: string | null;
  prUrl: string | null;
  prReviewDecision: string | null;
  mergeTimestamp: string | null;
  errorMessage: string | null;
  errorPhase: string | null;
  createdTimestamp: string;
  updatedTimestamp: string;
  /** Non-null when a HITL resume has been submitted and is awaiting runner pickup */
  resumePendingContext: string | null;
}

/** Payload for POST /api/build-runs */
export interface StartBuildRunPayload {
  intakeTicketId: string;
  jiraIssueId: string;
  jiraIssueUrl?: string;
}

/** Payload for POST /api/build-runs/{id}/resume */
export interface ResumeBuildRunPayload {
  responderInput: string;
  /** 'dev_submitted_pr' or 'pr_review_decision' */
  resumeContext: string;
}

/** Build workflow operational configuration */
export interface BuildWorkflowConfig {
  assignmentMode: string;
  defaultDeveloper: string;
  developerRoster: string[];
  /** GitHub repo in owner/repo format — used to display PR links and poll for open PRs */
  githubRepoUrl: string;
  /** GitHub personal access token for PR auto-detection polling. Returned as "***" when set. */
  githubApiToken: string;
  /** Branch naming pattern for matching PRs to Jira issues. {jira_id} is replaced with the issue key. */
  githubBranchPattern: string;
  aiPlanningEnabled: boolean;
  aiPlanningModelOverride: string;
  planNotificationChannel: string;
  prReviewNotificationChannel: string;
  /** JQL query used to build a dynamic roster when assignmentMode is 'jql' */
  jqlRosterQuery: string;
  /** Minutes the JQL-derived roster is cached before Jira is re-queried */
  jqlRosterCacheMinutes: number;
}

// ── Production Pipeline types ─────────────────────────────────────────────────

/** A production workflow run state snapshot returned by the API */
export interface ProductionRun {
  productionRunId: string;
  buildRunId: string;
  jiraIssueId: string;
  jiraIssueUrl: string | null;
  deployedVersion: string | null;
  deployedEnvironment: string;
  workflowStatus: string;
  verificationDecision: string | null;
  verificationTimestamp: string | null;
  defectsDetected: Record<string, unknown>[];
  enhancementSignals: Record<string, unknown>[];
  spawnedIntakeRunIds: string[];
  errorMessage: string | null;
  errorPhase: string | null;
  createdTimestamp: string;
  updatedTimestamp: string;
  /** Non-null when a HITL resume has been submitted and is awaiting runner pickup */
  resumePendingContext: string | null;
}

/** Payload for POST /api/production-runs */
export interface StartProductionRunPayload {
  buildRunId: string;
  jiraIssueId: string;
  jiraIssueUrl?: string;
  deployedVersion?: string;
  deployedEnvironment?: string;
}

/** Payload for POST /api/production-runs/{id}/resume */
export interface ResumeProductionRunPayload {
  responderInput: string;
  /** 'production_verified' */
  resumeContext: string;
}

/** Production workflow operational configuration */
export interface ProductionWorkflowConfig {
  defaultVerifier: string;
  verifyNotificationChannel: string;
  monitoringEnabled: boolean;
  monitoringPollIntervalSeconds: number;
  analyticsEnabled: boolean;
  defectIntakeAutoSpawn: boolean;
  monitoringProviderType: string;
  azureAppInsightsAppId: string;
  azureAppInsightsQueryWindowMinutes: number;
}

/** Complete workflow configuration payload for the unified atomic save endpoint.
 *  Sent to PUT /api/config/workflow-definition to save all sections in one request. */
// ── Pipeline unified work-item types ─────────────────────────────────────────

/** A single timestamped event in a work item's lifecycle */
export interface PipelineEvent {
  eventId: string;
  timestamp: string;
  stage: 'intake' | 'hitl' | 'jira' | 'build' | 'production';
  eventType: string;
  message: string;
  status: 'success' | 'pending' | 'warning' | 'error' | 'info';
  linkUrl: string | null;
  linkLabel: string | null;
}

/** Overall status values for a pipeline work item */
export type PipelineWorkItemStatus =
  | 'intake'
  | 'pending_hitl'
  | 'escalated'
  | 'building'
  | 'deploying'
  | 'in_production'
  | 'complete'
  | 'error';

/** A SNow-ticket-scoped work item aggregating all pipeline phases */
export interface PipelineWorkItem {
  ticketId: string;
  ticketTitle: string;
  jiraIssueId: string | null;
  jiraIssueUrl: string | null;
  overallStatus: PipelineWorkItemStatus;
  hasPendingHitl: boolean;
  hasDefect: boolean;
  prUrl: string | null;
  createdAt: string;
  updatedAt: string;
  buildRunId: string | null;
  productionRunId: string | null;
  /** Direct link to this run's trace in Langfuse. Null when Langfuse is not configured. */
  langfuseTraceUrl: string | null;
  events: PipelineEvent[];
}


// ── Workflow library (read-only viewer) ──────────────────────────────────────

/** One node in a workflow's renderable graph. */
export interface WorkflowNode {
  nodeId: string;
  label: string;
  kind: 'agent' | 'gate' | 'terminal' | 'connector' | 'hitl_gate' | 'function' | 'watcher';
  lane: 'spine' | 'ready' | 'not_ready';
  agentId: string | null;
}

/** A directed, optionally labeled edge between two workflow nodes. */
export interface WorkflowEdge {
  source: string;
  target: string;
  label: string;
}

/** The read-only node/edge graph the viewer renders for a workflow. */
export interface WorkflowGraph {
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
}

/** A registered workflow — routing metadata plus its renderable graph. */
export interface Workflow {
  playbookId: string;
  name: string;
  description: string;
  /** The plain-English "run me when…" the supervisor routes on. */
  trigger: string;
  source: 'builtin' | 'generated';
  graphRef: string;
  graphSpec: WorkflowGraph;
  isBuiltin: boolean;
  createdAt: string;
}

// ── Agent registry (Agent Builder) ───────────────────────────────────────────

/** An agent's inputs and outputs as field-name lists. */
export interface AgentIoContract {
  inputs: string[];
  outputs: string[];
}

/** A single-purpose agent the Supervisor routes work to (watcher = always-on, worker = summoned). */
export interface AgentRecord {
  agentId: string;
  name: string;
  kind: 'watcher' | 'worker';
  /** The "use me when…" text the supervisor routes on. */
  description: string;
  systemPrompt: string;
  /** Model id; empty means inherit the configured runtime model. */
  model: string;
  connectors: string[];
  ioContract: AgentIoContract;
  rails: Record<string, unknown>;
  isBuiltin: boolean;
  createdAt: string;
}

/** Inbound shape for creating/editing an agent (agentId optional on create). */
export interface AgentRecordInput {
  agentId?: string;
  name: string;
  kind: 'watcher' | 'worker';
  description: string;
  systemPrompt: string;
  model: string;
  connectors: string[];
  ioContract: AgentIoContract;
  rails: Record<string, unknown>;
}

/** The control types the generic agent config surface knows how to render. */
export type AgentConfigFieldType =
  | 'text'
  | 'textarea'
  | 'prompt'
  | 'number'
  | 'boolean'
  | 'string_list'
  | 'enum'
  | 'rule_list'
  | 'template_list'
  | 'secret';

/** Provenance of a field's editable effective value. */
export type AgentConfigSource = 'default' | 'global' | 'override';

/** One behavior-driving field on an agent's config surface (value + provenance + metadata). */
export interface AgentConfigField {
  key: string;
  label: string;
  type: AgentConfigFieldType;
  value: unknown;
  default: unknown;
  source: AgentConfigSource;
  editable: boolean;
  secret: boolean;
  help?: string;
  options?: string[];
  /** For prompts: tokens an edit must preserve (e.g. "{schema}"). */
  required_placeholders?: string[];
  /** Read-only "in effect for a workflow" shadow value, when a per-workflow rule set applies. */
  workflow_in_effect?: { workflow_id?: string; value: unknown };
}

/** A labeled section of fields on the agent config surface. */
export interface AgentConfigGroup {
  key: string;
  label: string;
  fields: AgentConfigField[];
}

/** The full, self-describing config surface for one agent (rendered generically). */
export interface AgentConfigSchema {
  agentId: string;
  groups: AgentConfigGroup[];
}

/** Result of an offline agent test run. */
export interface AgentTestResult {
  ran: boolean;
  summary: string;
  output: Record<string, unknown> | null;
  reason: string | null;
}

/** One step in a workflow draft spec — agent, connector, function, hitl gate, or watcher. */
export interface WorkflowStepInput {
  kind: 'agent' | 'connector' | 'hitl_gate' | 'function' | 'watcher';
  label: string;
  agentId?: string;
}

/** A spec to draft/create a workflow: ordered steps + metadata (the generation surface). */
export interface WorkflowDraftInput {
  name: string;
  trigger: string;
  description: string;
  workerAgentIds: string[];
  /** Mixed-kind steps (agent / connector / hitl_gate). Takes precedence over workerAgentIds when set. */
  steps?: WorkflowStepInput[];
}

/** The outcome of one workflow step in a run trace. */
export interface WorkflowStepRun {
  agentId: string;
  name: string;
  status: 'ran' | 'skipped' | 'error';
  summary: string;
  output: Record<string, unknown> | null;
}

/** The trace of running a workflow — the monitoring view of a run. */
export interface WorkflowRun {
  playbookId: string;
  completed: boolean;
  steps: WorkflowStepRun[];
}

// ── Checkpoint timeline (LangGraph time-travel) ───────────────────────────────

/** One LangGraph checkpoint — a snapshot saved after a node completed. */
export interface CheckpointEntry {
  checkpointId: string;
  step: number;
  nodeName: string | null;
  source: 'input' | 'loop' | 'fork' | 'update' | string;
  timestamp: string | null;
  parentCheckpointId: string | null;
}

/** The full checkpoint history for one LangGraph thread (run). */
export interface RunCheckpointTimeline {
  threadId: string;
  checkpoints: CheckpointEntry[];
  backend: 'postgres' | 'unavailable' | string;
}

/** A member-targeted test run (point-to-any-repo) as surfaced to the UI. Never carries the token. */
export interface RepoTestRun {
  buildRunId: string;
  repoRef: string | null;
  ownerKey: string | null;
  /** passed | failed | no_tests | aborted, or null while queued/running. */
  testOutcome: string | null;
  /** Live status: queued | running | passed | failed | no_tests | aborted, or null for non-repo runs. */
  testStatus: string | null;
  testSummary: string | null;
  createdTimestamp: string;
}

/** Inbound fields for triggering a member-targeted test run. */
export interface StartRepoTestRunInput {
  repository: string;
  accessToken: string;
  branch?: string;
  testCommand?: string;
}

/** One workflow execution-log event (intake → validation → HITL → build → …) for the live feed. */
export interface ExecutionLogEntry {
  logId: string;
  ticketId: string;
  checkpointId: string | null;
  level: string;
  eventType: string;
  message: string;
  actor: string | null;
  createdAt: string;
}

/** A reusable app in the registry: a repo built once, runnable on demand. */
export interface RegisteredApp {
  appId: string;
  name: string;
  repoUrl: string;
  repoRef: string;
  branch: string;
  buildCommand: string;
  runCommand: string;
  status: string; // registered | building | ready | build_failed | running
  lastBuiltAt: string | null;
  lastBuildSummary: string | null;
  lastBuildLogs: string | null;
  lastRunAt: string | null;
  lastRunOutcome: string | null;
  lastRunSummary: string | null;
  lastRunLogs: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface RegisterAppInput {
  name: string;
  repository: string;
  branch?: string;
  buildCommand?: string;
  runCommand?: string;
  accessToken?: string;
}
