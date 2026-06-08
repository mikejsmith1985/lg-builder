// WatcherManager — System Configuration page for ServiceNow, Jira, and Runner settings.
// Provides tabbed forms for integrations, runner settings, and PO-UAT runtime tests.

import React, { useEffect, useState } from 'react';
import {
  getAdminConfig,
  saveServiceNowConfig,
  saveJiraConfig,
  saveRunnerConfig,
  testServiceNowConnection,
  provisionServiceNowPush,
  testJiraConnection,
  createLiveScenarioIncident,
  createCustomTicket,
  getStopEvents,
} from '../api/client';
import type {
  ServiceNowConfig,
  JiraConfig,
  RunnerConfig,
  AdminConsoleConfig,
  LiveScenarioResult,
} from '../types';
import TabBar from '../components/TabBar';
import PasswordInput from '../components/PasswordInput';
import TagListEditor from '../components/TagListEditor';
import { InfoTip } from '../components/Tooltip';
import GitHubConfigSection from '../components/config/GitHubConfigSection';
import AiSettingsPanel from '../components/config/AiSettingsPanel';
import { useSearchParams } from 'react-router-dom';
import { useDevModeEnabled } from '../contexts/DevModeContext';

// ── Constants ───────────────────────────────────────────────────────────────

const CONFIGURATION_TABS = [
  { id: 'servicenow', label: 'ServiceNow' },
  { id: 'jira', label: 'Jira' },
  { id: 'ai', label: 'AI' },
  { id: 'github', label: 'GitHub' },
  { id: 'runner', label: 'Runner Settings' },
  { id: 'test', label: 'Test' },
] as const;

type ConfigTabId = (typeof CONFIGURATION_TABS)[number]['id'];

const DEFAULT_SERVICENOW_CONFIG: ServiceNowConfig = {
  instanceUrl: '',
  username: '',
  password: '',
  pollTicketLimit: 10,
  requestTimeoutSeconds: 20,
  webhookSecret: '',
  issueTypes: [],
};

const DEFAULT_JIRA_CONFIG: JiraConfig = {
  baseUrl: '',
  username: '',
  apiToken: '',
  projectKey: 'SDLC',
  defaultIssueType: 'Story',
  defaultPriority: 'Medium',
  apiVersion: '2',
  autoLabels: ['dbai-poc'],
  fieldConfigs: [],
};

const DEFAULT_RUNNER_CONFIG: RunnerConfig = {
  pollIntervalSeconds: 15,
  humanWaitTimeoutSeconds: 0,
  maxAutoResumeAttempts: 0,
  checkpointDirectory: '.hitl_checkpoints',
  environmentLabel: 'development',
};

const JIRA_ISSUE_TYPES = ['Story', 'Bug', 'Task', 'Epic'] as const;
const JIRA_PRIORITIES = ['Low', 'Medium', 'High', 'Critical'] as const;
const JIRA_API_VERSIONS = ['2', '3'] as const;
const ENVIRONMENT_LABELS = ['development', 'staging', 'production'] as const;
const LIVE_SCENARIO_READY_PATH: LiveScenarioResult['scenarioName'] = 'ready_path';
const LIVE_SCENARIO_HITL_PATH: LiveScenarioResult['scenarioName'] = 'hitl_path';
const LIVE_SCENARIO_ESCALATION_PATH: LiveScenarioResult['scenarioName'] = 'escalation_path';
const LIVE_SCENARIO_PRODUCTION_DEFECT: LiveScenarioResult['scenarioName'] = 'production_defect';
const TEST_EXECUTION_LOG_LIMIT = 50;
const EXECUTION_LOG_STORAGE_KEY = 'dbai_test_execution_log';
const WORKFLOW_TRACE_POLL_INTERVAL_MS = 5000;
const WORKFLOW_TRACE_POLL_ATTEMPTS = 18;

type TestExecutionLogLevel = 'info' | 'success' | 'error';

interface TestExecutionLogEntry {
  timestamp: string;
  level: TestExecutionLogLevel;
  message: string;
}

// ── Shared dark-styled form components ──────────────────────────────────────

interface DarkInputProps extends React.InputHTMLAttributes<HTMLInputElement> {}
function DarkInput({ className, ...props }: DarkInputProps) {
  return (
    <input
      {...props}
      className={`w-full px-3 py-2 rounded-lg text-sm
        bg-white border border-gray-300 text-gray-900 placeholder-gray-400
        dark:bg-gray-800 dark:border-gray-700 dark:text-gray-100 dark:placeholder-gray-500
        focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-cyan-500
        disabled:opacity-50 ${className ?? ''}`}
    />
  );
}

interface DarkSelectProps extends React.SelectHTMLAttributes<HTMLSelectElement> {}
function DarkSelect({ className, children, ...props }: DarkSelectProps) {
  return (
    <select
      {...props}
      className={`w-full px-3 py-2 rounded-lg text-sm appearance-none
        bg-white border border-gray-300 text-gray-900
        dark:bg-gray-800 dark:border-gray-700 dark:text-gray-100
        focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-cyan-500
        disabled:opacity-50 ${className ?? ''}`}
    >
      {children}
    </select>
  );
}

function SectionCard({ title, tip, children }: { title: string; tip?: string; children: React.ReactNode }) {
  return (
    <section className="bg-gray-50 dark:bg-gray-800/30 border border-gray-200 dark:border-gray-800 rounded-xl p-5 space-y-4">
      <h3 className="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center">
        {title}
        {tip && <InfoTip tip={tip} />}
      </h3>
      {children}
    </section>
  );
}

// ── ServiceNow tab ──────────────────────────────────────────────────────────

interface ServiceNowTabProps {
  initialConfig: ServiceNowConfig | undefined;
  isSaving: boolean;
  onSave: (config: ServiceNowConfig) => Promise<void>;
}

function ServiceNowTab({ initialConfig, isSaving, onSave }: ServiceNowTabProps) {
  const [formValues, setFormValues] = useState<ServiceNowConfig>(
    initialConfig ?? DEFAULT_SERVICENOW_CONFIG
  );
  const [isTesting, setIsTesting] = useState(false);
  const [testResult, setTestResult] = useState<{ success: boolean; message: string } | null>(null);
  const [saveSuccessMessage, setSaveSuccessMessage] = useState<string | null>(null);
  const [isProvisioning, setIsProvisioning] = useState(false);
  const [provisionResult, setProvisionResult] = useState<{ success: boolean; message: string } | null>(null);

  useEffect(() => {
    if (initialConfig) setFormValues(initialConfig);
  }, [initialConfig]);

  const handleFieldChange = (field: keyof ServiceNowConfig, value: string | number) => {
    setFormValues((prev) => ({ ...prev, [field]: value }));
    setSaveSuccessMessage(null);
  };

  const handleTestConnection = async () => {
    setIsTesting(true);
    setTestResult(null);
    try {
      const result = await testServiceNowConnection();
      setTestResult(result);
    } catch {
      setTestResult({ success: false, message: 'Connection test failed — check server logs.' });
    } finally {
      setIsTesting(false);
    }
  };

  const handleProvisionPush = async () => {
    setIsProvisioning(true);
    setProvisionResult(null);
    try {
      // Tell ServiceNow to push new incidents to THIS app's receiver. Uses the saved credentials
      // (must be admin) + webhook secret; we pass our own public receiver URL.
      const webhookUrl = `${window.location.origin}/api/webhooks/servicenow`;
      setProvisionResult(await provisionServiceNowPush(webhookUrl));
    } catch {
      setProvisionResult({ success: false, message: 'Setup failed — check server logs.' });
    } finally {
      setIsProvisioning(false);
    }
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    await onSave(formValues);
    setSaveSuccessMessage('ServiceNow settings saved successfully.');
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-5 max-w-3xl">
      <SectionCard
        title="Connection"
        tip="These are the login details for your ServiceNow system so the AI can read and update tickets."
      >
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="md:col-span-2">
            <label htmlFor="sn-instance-url" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              Instance URL <span className="text-rose-400 ml-0.5">*</span>
              <InfoTip tip="The web address of your ServiceNow. It usually looks like: https://yourcompany.service-now.com" />
            </label>
            <DarkInput
              id="sn-instance-url"
              type="url"
              value={formValues.instanceUrl}
              onChange={(e) => handleFieldChange('instanceUrl', e.target.value)}
              required
              disabled={isSaving}
              placeholder="https://yourcompany.service-now.com"
            />
          </div>
          <div>
            <label htmlFor="sn-username" className="block text-xs font-medium text-gray-400 mb-1.5">
              Username <span className="text-rose-400">*</span>
            </label>
            <DarkInput
              id="sn-username"
              type="text"
              value={formValues.username}
              onChange={(e) => handleFieldChange('username', e.target.value)}
              required
              disabled={isSaving}
              placeholder="admin"
            />
          </div>
          <div>
            <label htmlFor="sn-password" className="block text-xs font-medium text-gray-400 mb-1.5">
              Password <span className="text-rose-400">*</span>
            </label>
            <PasswordInput
              id="sn-password"
              value={formValues.password}
              onChange={(e) => handleFieldChange('password', e.target.value)}
              isRequired
              isDisabled={isSaving}
              placeholder={formValues.password === '***' ? 'Saved — enter new value to change' : ''}
            />
          </div>
        </div>
      </SectionCard>

      <SectionCard
        title="Polling"
        tip="Global polling settings shared across all issue types."
      >
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label htmlFor="sn-ticket-limit" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              Ticket Limit Per Push Batch
              <InfoTip tip="Legacy: when push intake is active (recommended), ServiceNow sends one ticket per webhook call and this limit is not used. It only applies if the runner falls back to polling mode." />
            </label>
            <DarkInput
              id="sn-ticket-limit"
              type="number"
              min={1}
              max={100}
              value={formValues.pollTicketLimit}
              onChange={(e) => handleFieldChange('pollTicketLimit', Number(e.target.value))}
              disabled={isSaving}
            />
            <p className="mt-1 text-xs text-gray-500">Legacy polling setting — not used when push intake (webhook) is active.</p>
          </div>
          <div>
            <label htmlFor="sn-timeout" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              Request Timeout (seconds)
              <InfoTip tip="How long to wait for ServiceNow to respond before giving up. 20 seconds is usually fine." />
            </label>
            <DarkInput
              id="sn-timeout"
              type="number"
              min={5}
              max={120}
              value={formValues.requestTimeoutSeconds}
              onChange={(e) => handleFieldChange('requestTimeoutSeconds', Number(e.target.value))}
              disabled={isSaving}
            />
          </div>
        </div>
      </SectionCard>

      <SectionCard
        title="Issue Types"
        tip="Per-issue-type settings (table, poll filter, field selection, writeback) are part of the active Playbook #1 configuration."
      >
        <div className="rounded-lg bg-gray-700/40 border border-gray-600 px-4 py-3 text-sm text-gray-400">
          Issue type configuration (Incident, Problem, Change Request, etc.) is carried by the active{' '}
          <span className="text-cyan-400">Playbook #1</span> intake settings — each issue type has its own table name, poll filter, field selection, and writeback. A dedicated editor returns with the agent &amp; playbook builders.
          {(formValues.issueTypes ?? []).length > 0 && (
            <div className="mt-2 text-xs">
              Currently configured: {(formValues.issueTypes ?? []).map(it => it.issueTypeName).join(', ')}
            </div>
          )}
        </div>
      </SectionCard>

      <SectionCard
        title="Optional"
        tip="Extra settings you only need if you are using ServiceNow webhooks to push tickets to the AI instead of polling."
      >
        <div className="max-w-sm">
          <label htmlFor="sn-webhook-secret" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
            Webhook Secret
            <InfoTip tip="A secret code that proves messages coming in are really from ServiceNow and not from an imposter. Leave blank if you are not using webhooks." />
          </label>
          <PasswordInput
            id="sn-webhook-secret"
            value={formValues.webhookSecret}
            onChange={(e) => handleFieldChange('webhookSecret', e.target.value)}
            isDisabled={isSaving}
            placeholder="Leave blank if not using webhook push"
          />
        </div>
      </SectionCard>

      <div className="flex items-center gap-3 pt-1">
        <button
          type="submit"
          disabled={isSaving}
          className="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-semibold px-5 py-2 rounded-lg text-sm transition-all duration-150 disabled:opacity-50"
        >
          {isSaving ? 'Saving...' : 'Save Settings'}
        </button>
        <button
          type="button"
          onClick={handleTestConnection}
          disabled={isTesting || isSaving}
          className="bg-gray-800 hover:bg-gray-700 border border-gray-300 dark:border-gray-700 text-gray-200 px-5 py-2 rounded-lg text-sm font-medium transition-colors disabled:opacity-50"
        >
          {isTesting ? 'Testing...' : 'Test Connection'}
        </button>
        <button
          type="button"
          onClick={handleProvisionPush}
          disabled={isProvisioning || isSaving}
          title="Creates/updates a Business Rule in ServiceNow so new incidents push to this app automatically — no manual ServiceNow setup. Requires admin ServiceNow credentials."
          className="bg-gray-800 hover:bg-gray-700 border border-gray-300 dark:border-gray-700 text-gray-200 px-5 py-2 rounded-lg text-sm font-medium transition-colors disabled:opacity-50"
        >
          {isProvisioning ? 'Setting up…' : 'Set up push in ServiceNow'}
        </button>
        {testResult && (
          <span className={`text-sm font-medium ${testResult.success ? 'text-emerald-400' : 'text-rose-400'}`}>
            {testResult.success ? '✓' : '✗'} {testResult.message}
          </span>
        )}
        {provisionResult && (
          <span className={`text-sm font-medium ${provisionResult.success ? 'text-emerald-400' : 'text-rose-400'}`}>
            {provisionResult.success ? '✓' : '✗'} {provisionResult.message}
          </span>
        )}
        {saveSuccessMessage && (
          <span className="text-sm font-medium text-emerald-400">✓ {saveSuccessMessage}</span>
        )}
      </div>
    </form>
  );
}

// ── Jira tab ────────────────────────────────────────────────────────────────

interface JiraTabProps {
  initialConfig: JiraConfig | undefined;
  isSaving: boolean;
  onSave: (config: JiraConfig) => Promise<void>;
}

function JiraTab({ initialConfig, isSaving, onSave }: JiraTabProps) {
  const [formValues, setFormValues] = useState<JiraConfig>(initialConfig ?? DEFAULT_JIRA_CONFIG);
  const [isTesting, setIsTesting] = useState(false);
  const [testResult, setTestResult] = useState<{ success: boolean; message: string } | null>(null);
  const [saveSuccessMessage, setSaveSuccessMessage] = useState<string | null>(null);

  useEffect(() => {
    if (initialConfig) setFormValues(initialConfig);
  }, [initialConfig]);

  const handleFieldChange = (field: keyof JiraConfig, value: string | string[]) => {
    setFormValues((prev) => ({ ...prev, [field]: value }));
    setSaveSuccessMessage(null);
  };

  const handleTestConnection = async () => {
    setIsTesting(true);
    setTestResult(null);
    try {
      const result = await testJiraConnection();
      setTestResult(result);
    } catch {
      setTestResult({ success: false, message: 'Connection test failed — check server logs.' });
    } finally {
      setIsTesting(false);
    }
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    await onSave(formValues);
    setSaveSuccessMessage('Jira settings saved successfully.');
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-5 max-w-3xl">
      <SectionCard
        title="Connection"
        tip="Login details for Jira so the AI can create new issues when a ticket is ready."
      >
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="md:col-span-2">
            <label htmlFor="jira-base-url" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              Base URL <span className="text-rose-400 ml-0.5">*</span>
              <InfoTip tip="The web address of your Jira. Usually looks like: https://yourcompany.atlassian.net" />
            </label>
            <DarkInput
              id="jira-base-url"
              type="url"
              value={formValues.baseUrl}
              onChange={(e) => handleFieldChange('baseUrl', e.target.value)}
              required
              disabled={isSaving}
              placeholder="https://yourcompany.atlassian.net"
            />
          </div>
          <div>
            <label htmlFor="jira-username" className="block text-xs font-medium text-gray-400 mb-1.5">
              Username <span className="text-rose-400">*</span>
            </label>
            <DarkInput
              id="jira-username"
              type="text"
              value={formValues.username}
              onChange={(e) => handleFieldChange('username', e.target.value)}
              required
              disabled={isSaving}
              placeholder="admin@company.com"
            />
          </div>
          <div>
            <label htmlFor="jira-api-token" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              API Token <span className="text-rose-400 ml-0.5">*</span>
              <InfoTip tip="A secret key from Jira that lets us in. Create it at: Atlassian Account Settings → Security → API tokens." />
            </label>
            <PasswordInput
              id="jira-api-token"
              value={formValues.apiToken}
              onChange={(e) => handleFieldChange('apiToken', e.target.value)}
              isRequired
              isDisabled={isSaving}
              placeholder={formValues.apiToken === '***' ? 'Saved — enter new value to change' : ''}
            />
          </div>
        </div>
      </SectionCard>

      <SectionCard
        title="Project Settings"
        tip="Controls which Jira project new issues are created in and what type they are by default."
      >
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label htmlFor="jira-project-key" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              Project Key
              <InfoTip tip="The short code for your Jira project. For example, if your project is called 'Software Development', the key might be 'SDLC'." />
            </label>
            <DarkInput
              id="jira-project-key"
              type="text"
              value={formValues.projectKey}
              onChange={(e) => handleFieldChange('projectKey', e.target.value.toUpperCase())}
              disabled={isSaving}
              placeholder="SDLC"
            />
          </div>
          <div>
            <label htmlFor="jira-api-version" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              API Version
              <InfoTip tip="Which version of the Jira API to use. v2 works with most Jira setups. Only change this if instructed by your Jira admin." />
            </label>
            <DarkSelect
              id="jira-api-version"
              value={formValues.apiVersion}
              onChange={(e) => handleFieldChange('apiVersion', e.target.value)}
              disabled={isSaving}
            >
              {JIRA_API_VERSIONS.map((v) => (
                <option key={v} value={v}>v{v}</option>
              ))}
            </DarkSelect>
          </div>
          <div>
            <label htmlFor="jira-issue-type" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              Default Issue Type
              <InfoTip tip="What kind of Jira issue the AI creates by default. 'Story' is the most common for feature requests." />
            </label>
            <DarkSelect
              id="jira-issue-type"
              value={formValues.defaultIssueType}
              onChange={(e) => handleFieldChange('defaultIssueType', e.target.value)}
              disabled={isSaving}
            >
              {JIRA_ISSUE_TYPES.map((t) => (
                <option key={t} value={t}>{t}</option>
              ))}
            </DarkSelect>
          </div>
          <div>
            <label htmlFor="jira-priority" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              Default Priority
              <InfoTip tip="How urgent new issues will be marked by default. You can always change this in Jira afterward." />
            </label>
            <DarkSelect
              id="jira-priority"
              value={formValues.defaultPriority}
              onChange={(e) => handleFieldChange('defaultPriority', e.target.value)}
              disabled={isSaving}
            >
              {JIRA_PRIORITIES.map((p) => (
                <option key={p} value={p}>{p}</option>
              ))}
            </DarkSelect>
          </div>
        </div>
      </SectionCard>

      <SectionCard
        title="Auto Labels"
        tip="Tags the AI automatically puts on every Jira issue it creates. Useful for filtering and reporting — e.g., 'created-by-ai'."
      >
        <p className="text-xs text-gray-500">
          These labels are automatically applied to every Jira issue created by the DBAI system.
        </p>
        <TagListEditor
          tags={formValues.autoLabels}
          onChange={(updatedLabels) => handleFieldChange('autoLabels', updatedLabels)}
          placeholder="Add a label..."
          inputLabel="New Jira label"
          isDisabled={isSaving}
        />
      </SectionCard>

      <div className="flex items-center gap-3 pt-1">
        <button
          type="submit"
          disabled={isSaving}
          className="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-semibold px-5 py-2 rounded-lg text-sm transition-all duration-150 disabled:opacity-50"
        >
          {isSaving ? 'Saving...' : 'Save Settings'}
        </button>
        <button
          type="button"
          onClick={handleTestConnection}
          disabled={isTesting || isSaving}
          className="bg-gray-800 hover:bg-gray-700 border border-gray-300 dark:border-gray-700 text-gray-200 px-5 py-2 rounded-lg text-sm font-medium transition-colors disabled:opacity-50"
        >
          {isTesting ? 'Testing...' : 'Test Connection'}
        </button>
        {testResult && (
          <span className={`text-sm font-medium ${testResult.success ? 'text-emerald-400' : 'text-rose-400'}`}>
            {testResult.success ? '✓' : '✗'} {testResult.message}
          </span>
        )}
        {saveSuccessMessage && (
          <span className="text-sm font-medium text-emerald-400">✓ {saveSuccessMessage}</span>
        )}
      </div>
    </form>
  );
}

// ── Runner Settings tab ─────────────────────────────────────────────────────

interface RunnerTabProps {
  initialConfig: RunnerConfig;
  isSaving: boolean;
  onSave: (config: RunnerConfig) => Promise<void>;
}

function RunnerTab({ initialConfig, isSaving, onSave }: RunnerTabProps) {
  const [formValues, setFormValues] = useState<RunnerConfig>(initialConfig);
  const [saveSuccessMessage, setSaveSuccessMessage] = useState<string | null>(null);

  useEffect(() => {
    setFormValues(initialConfig);
  }, [initialConfig]);

  const handleFieldChange = (field: keyof RunnerConfig, value: string | number) => {
    setFormValues((prev) => ({ ...prev, [field]: value }));
    setSaveSuccessMessage(null);
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    await onSave(formValues);
    setSaveSuccessMessage('Runner settings saved successfully.');
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-5 max-w-2xl">
      <div className="bg-gray-50 dark:bg-gray-800/30 border border-gray-200 dark:border-gray-800 rounded-xl p-5">
        <h3 className="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center mb-4">
          Runner Configuration
          <InfoTip tip="Watchers are rules that watch for specific conditions in your tickets and alert you when they happen. These settings control how often and how long they watch." />
        </h3>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <div>
            <label htmlFor="runner-poll-interval" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              Cycle Interval (seconds)
              <InfoTip tip="How often the runner wakes each cycle to advance work — resume HITL-answered runs and run the background triggers (close-the-loop, Jira↔ServiceNow sync, production monitor). New-ticket intake is event-driven (push webhook), so this does NOT poll ServiceNow for new tickets. 15 seconds is a good default; lower = faster but uses more compute." />
            </label>
            <DarkInput
              id="runner-poll-interval"
              type="number"
              min={5}
              max={3600}
              value={formValues.pollIntervalSeconds}
              onChange={(e) => handleFieldChange('pollIntervalSeconds', Number(e.target.value))}
              disabled={isSaving}
            />
            <p className="mt-1 text-xs text-gray-500">Controls background trigger cadence (close-loop, sync, monitoring). Intake arrives by push webhook — not polling (minimum 5s).</p>
          </div>
          <div>
            <label htmlFor="runner-human-timeout" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              Human Wait Timeout (seconds, 0 = forever)
              <InfoTip tip="How long the AI waits for a human reply before it stops waiting. Setting this to 0 means it will wait as long as needed — forever if necessary." />
            </label>
            <DarkInput
              id="runner-human-timeout"
              type="number"
              min={0}
              value={formValues.humanWaitTimeoutSeconds}
              onChange={(e) => handleFieldChange('humanWaitTimeoutSeconds', Number(e.target.value))}
              disabled={isSaving}
            />
            <p className="mt-1 text-xs text-gray-500">Set to 0 when the runner should wait forever until a human replies.</p>
          </div>
          <div>
            <label htmlFor="runner-max-resume" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              Max Auto-Resume Attempts
              <InfoTip tip="How many times the AI is allowed to try restarting by itself before a human has to step in. 0 means it never auto-restarts." />
            </label>
            <DarkInput
              id="runner-max-resume"
              type="number"
              min={0}
              max={10}
              value={formValues.maxAutoResumeAttempts}
              onChange={(e) => handleFieldChange('maxAutoResumeAttempts', Number(e.target.value))}
              disabled={isSaving}
            />
            <p className="mt-1 text-xs text-gray-500">Used only for exception paths where auto-resume is allowed before handing back to a person.</p>
          </div>
          <div>
            <label htmlFor="runner-environment" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              Environment Label
              <InfoTip tip="Which environment this is running in. Development = testing. Staging = almost ready. Production = live and real." />
            </label>
            <DarkSelect
              id="runner-environment"
              value={formValues.environmentLabel}
              onChange={(e) => handleFieldChange('environmentLabel', e.target.value)}
              disabled={isSaving}
            >
              {ENVIRONMENT_LABELS.map((env) => (
                <option key={env} value={env}>
                  {env.charAt(0).toUpperCase() + env.slice(1)}
                </option>
              ))}
            </DarkSelect>
          </div>
          <div className="md:col-span-2">
            <label htmlFor="runner-checkpoint-dir" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              Checkpoint Directory
              <InfoTip tip="A folder where the AI saves its progress so it can pick up where it left off if it gets interrupted. Like a save point in a video game." />
            </label>
            <DarkInput
              id="runner-checkpoint-dir"
              type="text"
              value={formValues.checkpointDirectory}
              onChange={(e) => handleFieldChange('checkpointDirectory', e.target.value)}
              disabled={isSaving}
              placeholder=".hitl_checkpoints"
            />
          </div>
        </div>
      </div>

      <div className="flex items-center gap-3">
        <button
          type="submit"
          disabled={isSaving}
          className="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-semibold px-5 py-2 rounded-lg text-sm transition-all duration-150 disabled:opacity-50"
        >
          {isSaving ? 'Saving...' : 'Save Settings'}
        </button>
        {saveSuccessMessage && (
          <span className="text-sm font-medium text-emerald-400">✓ {saveSuccessMessage}</span>
        )}
      </div>
    </form>
  );
}

// ── Test tab ────────────────────────────────────────────────────────────────

function TestTab() {
  const [isStartingReadyScenario, setIsStartingReadyScenario] = useState(false);
  const [isStartingHitlScenario, setIsStartingHitlScenario] = useState(false);
  const [isStartingEscalationScenario, setIsStartingEscalationScenario] = useState(false);
  const [isStartingDefectScenario, setIsStartingDefectScenario] = useState(false);
  const [scenarioResult, setScenarioResult] = useState<LiveScenarioResult | null>(null);
  const [scenarioErrorMessage, setScenarioErrorMessage] = useState<string | null>(null);
  const [executionLogEntries, setExecutionLogEntries] = useState<TestExecutionLogEntry[]>(() => {
    try {
      const stored = window.localStorage.getItem(EXECUTION_LOG_STORAGE_KEY);
      if (stored) return JSON.parse(stored) as TestExecutionLogEntry[];
    } catch {
      // ignore
    }
    return [];
  });
  const [isTrackingWorkflowProgress, setIsTrackingWorkflowProgress] = useState(false);

  // Custom ticket creator state — lets us fire arbitrary title/description tickets through the
  // pipeline without adding a new hardcoded scenario for every backlog item.
  const [customTicketTitle, setCustomTicketTitle] = useState('');
  const [customTicketDescription, setCustomTicketDescription] = useState('');
  const [isCustomTicketVague, setIsCustomTicketVague] = useState(false);
  const [isSubmittingCustomTicket, setIsSubmittingCustomTicket] = useState(false);

  const appendExecutionLogEntry = (level: TestExecutionLogLevel, message: string) => {
    setExecutionLogEntries((prev) => {
      const next: TestExecutionLogEntry = { timestamp: new Date().toISOString(), level, message };
      const updated = [next, ...prev].slice(0, TEST_EXECUTION_LOG_LIMIT);
      try {
        window.localStorage.setItem(EXECUTION_LOG_STORAGE_KEY, JSON.stringify(updated));
      } catch {
        // ignore
      }
      return updated;
    });
  };

  const sleep = (delayMs: number) => new Promise((resolve) => {
    window.setTimeout(resolve, delayMs);
  });

  const trackWorkflowProgressForIncident = async (incidentNumber: string) => {
    setIsTrackingWorkflowProgress(true);
    appendExecutionLogEntry('info', `Tracking workflow progression for ${incidentNumber} (polling every ${Math.round(WORKFLOW_TRACE_POLL_INTERVAL_MS / 1000)}s).`);

    let hasObservedStopEvent = false;
    const seenKeys = new Set<string>();
    for (let i = 0; i < WORKFLOW_TRACE_POLL_ATTEMPTS; i++) {
      try {
        const stopEvents = await getStopEvents();
        const matching = stopEvents.filter((e) => {
          const wfMatch = e.workflowName.trim().toLowerCase() === incidentNumber.toLowerCase();
          const payloadMatch = e.payload.ticketId?.trim().toLowerCase() === incidentNumber.toLowerCase();
          return wfMatch || payloadMatch;
        });

        if (matching.length > 0) hasObservedStopEvent = true;

        for (const stopEvent of matching) {
          const key = `${stopEvent.id}:${stopEvent.status}:${stopEvent.resolvedAt ?? ''}`;
          if (seenKeys.has(key)) continue;
          seenKeys.add(key);
          if (stopEvent.status === 'pending') {
            appendExecutionLogEntry('info', `Workflow paused for PO input at checkpoint ${stopEvent.checkpointId ?? stopEvent.id}. Reason: ${stopEvent.summary || stopEvent.reason}.`);
          } else {
            appendExecutionLogEntry('success', `PO response recorded (${stopEvent.status}). Workflow can resume from checkpoint ${stopEvent.checkpointId ?? stopEvent.id}.`);
          }
        }
      } catch {
        appendExecutionLogEntry('error', 'Unable to fetch workflow stop-event status while tracking this incident.');
        break;
      }
      await sleep(WORKFLOW_TRACE_POLL_INTERVAL_MS);
    }

    if (!hasObservedStopEvent) {
      appendExecutionLogEntry('info', `No stop event found for ${incidentNumber}. This usually means the ticket has not been polled yet or continued on the ready path without a checkpoint.`);
    }
    setIsTrackingWorkflowProgress(false);
  };

  const startScenario = async (scenarioName: LiveScenarioResult['scenarioName']) => {
    setScenarioErrorMessage(null);
    setScenarioResult(null);
    appendExecutionLogEntry('info', `Starting ${scenarioName} scenario test run.`);
    appendExecutionLogEntry('info', `Calling /api/test/live-scenarios/${scenarioName}.`);
    if (scenarioName === LIVE_SCENARIO_READY_PATH) {
      setIsStartingReadyScenario(true);
    } else if (scenarioName === LIVE_SCENARIO_ESCALATION_PATH) {
      setIsStartingEscalationScenario(true);
    } else if (scenarioName === LIVE_SCENARIO_PRODUCTION_DEFECT) {
      setIsStartingDefectScenario(true);
    } else {
      setIsStartingHitlScenario(true);
    }
    try {
      const created = await createLiveScenarioIncident(scenarioName);
      setScenarioResult(created);
      appendExecutionLogEntry('success', `Created incident ${created.incidentNumber} (${created.incidentSysId}).`);
      appendExecutionLogEntry('success', created.expectedBehavior);
      void trackWorkflowProgressForIncident(created.incidentNumber);
    } catch (scenarioError) {
      const fallback = 'Unable to create the ServiceNow test incident. Verify ServiceNow settings and retry.';
      const message = scenarioError instanceof Error && scenarioError.message ? scenarioError.message : fallback;
      setScenarioErrorMessage(message);
      appendExecutionLogEntry('error', message);
    } finally {
      setIsStartingReadyScenario(false);
      setIsStartingHitlScenario(false);
      setIsStartingEscalationScenario(false);
      setIsStartingDefectScenario(false);
    }
  };

  const anyScenarioStarting =
    isStartingReadyScenario || isStartingHitlScenario || isStartingEscalationScenario || isStartingDefectScenario;

  const submitCustomTicket = async () => {
    const trimmedTitle = customTicketTitle.trim();
    const trimmedDescription = customTicketDescription.trim();
    if (!trimmedTitle || !trimmedDescription) return;
    setIsSubmittingCustomTicket(true);
    setScenarioErrorMessage(null);
    setScenarioResult(null);
    appendExecutionLogEntry('info', `Submitting custom ticket: "${trimmedTitle}" (${isCustomTicketVague ? 'vague — HITL path' : 'ready path'}).`);
    try {
      const created = await createCustomTicket({ title: trimmedTitle, description: trimmedDescription, isVague: isCustomTicketVague });
      setScenarioResult(created);
      appendExecutionLogEntry('success', `Created incident ${created.incidentNumber} (${created.incidentSysId}).`);
      appendExecutionLogEntry('success', created.expectedBehavior);
      void trackWorkflowProgressForIncident(created.incidentNumber);
    } catch (submitError) {
      const fallback = 'Unable to create the custom ServiceNow ticket. Verify ServiceNow settings and retry.';
      const message = submitError instanceof Error && submitError.message ? submitError.message : fallback;
      setScenarioErrorMessage(message);
      appendExecutionLogEntry('error', message);
    } finally {
      setIsSubmittingCustomTicket(false);
    }
  };

  const logLevelClass: Record<TestExecutionLogLevel, string> = {
    info: 'text-cyan-400',
    success: 'text-emerald-400',
    error: 'text-rose-400',
  };

  return (
    <div className="space-y-5 max-w-3xl">
      <div className="bg-gray-50 dark:bg-gray-800/30 border border-gray-200 dark:border-gray-800 rounded-xl p-5">
        <h3 className="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center mb-2">
          PO-UAT Live Scenarios
          <InfoTip tip="One-click tests that create real ServiceNow tickets so you can watch the AI process them end-to-end. Great for checking everything works before going live." />
        </h3>
        <p className="text-sm text-gray-400 mb-2">
          Use these one-click tests to create real ServiceNow incidents that validate end-to-end workflow behavior.
        </p>
        <p className="text-sm text-gray-500 mb-4">
          Workflow path: Intake → Validation → (Ready path to Jira) or (HITL pause waiting for Product Owner input).
          The Escalation Path test leaves the PO pause unanswered so the response SLA breaches and it escalates to
          "Blocked — senior review" (posts to the escalation channel) — set a short Response SLA and SimHITL "Escalation test" (or off) first.
          The Production Defect test raises an auto-detected defect ticket that runs all the way through to a fix + deploy; when the fix's Jira
          reaches Done the originating incident is auto-closed (the loop closes). Turn SimHITL on so the build's PR-review checkpoint auto-advances.
        </p>
        <div className="flex flex-wrap gap-3">
          <button
            type="button"
            onClick={() => startScenario(LIVE_SCENARIO_READY_PATH)}
            disabled={anyScenarioStarting}
            className="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-semibold px-4 py-2 rounded-lg text-sm transition-all duration-150 disabled:opacity-50"
          >
            {isStartingReadyScenario ? 'Creating Ready incident...' : 'Run Ready Path Test'}
          </button>
          <button
            type="button"
            onClick={() => startScenario(LIVE_SCENARIO_HITL_PATH)}
            disabled={anyScenarioStarting}
            className="bg-indigo-500 hover:bg-indigo-400 text-white font-semibold px-4 py-2 rounded-lg text-sm transition-all duration-150 disabled:opacity-50"
          >
            {isStartingHitlScenario ? 'Creating HITL incident...' : 'Run HITL Path Test'}
          </button>
          <button
            type="button"
            onClick={() => startScenario(LIVE_SCENARIO_ESCALATION_PATH)}
            disabled={anyScenarioStarting}
            className="bg-amber-500 hover:bg-amber-400 text-gray-950 font-semibold px-4 py-2 rounded-lg text-sm transition-all duration-150 disabled:opacity-50"
            title="Creates a Product Owner pause; leave it unanswered (set a short Response SLA and SimHITL 'Escalation test' or off) to watch it escalate to the escalation channel."
          >
            {isStartingEscalationScenario ? 'Creating Escalation incident...' : 'Run Escalation Path Test'}
          </button>
          <button
            type="button"
            onClick={() => startScenario(LIVE_SCENARIO_PRODUCTION_DEFECT)}
            disabled={anyScenarioStarting}
            className="bg-rose-500 hover:bg-rose-400 text-white font-semibold px-4 py-2 rounded-lg text-sm transition-all duration-150 disabled:opacity-50"
            title="Creates an auto-detected production defect ticket. With SimHITL on it runs intake → build → deploy, and the originating incident is auto-closed when the fix's Jira reaches Done — proving the production defect loop closes."
          >
            {isStartingDefectScenario ? 'Creating Defect incident...' : 'Run Production Defect Test'}
          </button>
        </div>
      </div>

      {/* Custom ticket creator — lets backlog items be fired through the pipeline without new hardcoded scenarios */}
      <div className="bg-gray-50 dark:bg-gray-800/30 border border-gray-200 dark:border-gray-800 rounded-xl p-5">
        <h3 className="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center mb-2">
          Custom Test Ticket
          <InfoTip tip="Fire any title + description through the real pipeline. Use the 'Vague' toggle to trigger the HITL clarification checkpoint." />
        </h3>
        <p className="text-sm text-gray-500 mb-4">
          Submit an arbitrary ServiceNow incident without hardcoding a new scenario. Turn on "Vague" to submit a deliberately under-specified
          ticket so the Product Owner clarification checkpoint fires (HITL path).
        </p>
        <div className="space-y-3">
          <div>
            <label className="block text-xs font-medium text-gray-400 mb-1" htmlFor="custom-ticket-title">Title</label>
            <input
              id="custom-ticket-title"
              type="text"
              value={customTicketTitle}
              onChange={(e) => setCustomTicketTitle(e.target.value)}
              placeholder="e.g. Scaffold Tasks REST API with /health and App Insights"
              className="w-full bg-white dark:bg-gray-900 border border-gray-300 dark:border-gray-700 rounded-lg px-3 py-2 text-sm text-gray-900 dark:text-gray-100 placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-cyan-500"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-400 mb-1" htmlFor="custom-ticket-description">Description</label>
            <textarea
              id="custom-ticket-description"
              value={customTicketDescription}
              onChange={(e) => setCustomTicketDescription(e.target.value)}
              placeholder="Acceptance criteria, business value, constraints..."
              rows={5}
              className="w-full bg-white dark:bg-gray-900 border border-gray-300 dark:border-gray-700 rounded-lg px-3 py-2 text-sm text-gray-900 dark:text-gray-100 placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-cyan-500 resize-y"
            />
          </div>
          <div className="flex items-center gap-3">
            <label className="flex items-center gap-2 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={isCustomTicketVague}
                onChange={(e) => setIsCustomTicketVague(e.target.checked)}
                className="w-4 h-4 accent-indigo-500"
              />
              <span className="text-sm text-gray-400">Vague (triggers HITL clarification checkpoint)</span>
            </label>
          </div>
          <button
            type="button"
            onClick={() => void submitCustomTicket()}
            disabled={isSubmittingCustomTicket || !customTicketTitle.trim() || !customTicketDescription.trim()}
            className="bg-violet-600 hover:bg-violet-500 text-white font-semibold px-4 py-2 rounded-lg text-sm transition-all duration-150 disabled:opacity-50"
          >
            {isSubmittingCustomTicket ? 'Creating ticket...' : 'Submit Custom Ticket'}
          </button>
        </div>
      </div>

      {scenarioErrorMessage && (
        <div className="rounded-xl border border-rose-400/30 bg-rose-400/5 px-4 py-3 text-sm text-rose-400">
          {scenarioErrorMessage}
        </div>
      )}

      {scenarioResult && (
        <div className="rounded-xl border border-emerald-400/30 bg-emerald-400/5 px-4 py-3 text-sm text-emerald-300">
          <p className="font-semibold">Incident {scenarioResult.incidentNumber} created.</p>
          <p className="mt-1 text-emerald-400/80">{scenarioResult.expectedBehavior}</p>
        </div>
      )}

      <div className="bg-gray-50 dark:bg-gray-800/30 border border-gray-200 dark:border-gray-800 rounded-xl p-5">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <h4 className="text-xs font-medium text-gray-400 uppercase tracking-wider">Execution Log</h4>
            {isTrackingWorkflowProgress && (
              <span className="text-xs font-medium text-cyan-400 animate-pulse">Tracking...</span>
            )}
          </div>
          <button
            type="button"
            onClick={() => {
              setExecutionLogEntries([]);
              try { window.localStorage.removeItem(EXECUTION_LOG_STORAGE_KEY); } catch { /* ignore */ }
            }}
            className="bg-gray-800 hover:bg-gray-700 border border-gray-300 dark:border-gray-700 text-gray-400 px-2.5 py-1 rounded-lg text-xs font-medium transition-colors"
            disabled={executionLogEntries.length === 0}
          >
            Clear
          </button>
        </div>
        {executionLogEntries.length === 0 ? (
          <p className="text-sm text-gray-500 py-4 text-center">No test runs yet. Start a scenario to capture step-by-step timing.</p>
        ) : (
          <div className="max-h-72 space-y-1.5 overflow-auto rounded-lg border border-gray-900 bg-gray-950 p-3 font-mono">
            {executionLogEntries.map((entry, idx) => (
              <div key={`${entry.timestamp}-${idx}`} className="flex gap-3 text-xs">
                <span className="text-gray-600 shrink-0">
                  {new Date(entry.timestamp).toLocaleString()}
                </span>
                <span className={logLevelClass[entry.level]}>
                  {entry.message}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

// ── Main page component ─────────────────────────────────────────────────────

export default function WatcherManager() {
  // Honor a ?tab= deep-link (e.g. from an agent card's connector link) for the initial tab.
  const [searchParams] = useSearchParams();
  const requestedTab = searchParams.get('tab');
  const initialTabId: ConfigTabId = CONFIGURATION_TABS.some((tab) => tab.id === requestedTab)
    ? (requestedTab as ConfigTabId)
    : 'servicenow';
  const [activeTabId, setActiveTabId] = useState<ConfigTabId>(initialTabId);
  const devModeEnabled = useDevModeEnabled();
  // The Test tab is a Dev-Mode-only surface — hide it (and bounce off it if it was deep-linked).
  const visibleTabs = devModeEnabled
    ? CONFIGURATION_TABS
    : CONFIGURATION_TABS.filter((tab) => tab.id !== 'test');
  useEffect(() => {
    if (!devModeEnabled && activeTabId === 'test') {
      setActiveTabId('servicenow');
    }
  }, [devModeEnabled, activeTabId]);
  const [adminConfig, setAdminConfig] = useState<AdminConsoleConfig | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [loadErrorMessage, setLoadErrorMessage] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [saveErrorMessage, setSaveErrorMessage] = useState<string | null>(null);

  const fetchConfiguration = async () => {
    setIsLoading(true);
    setLoadErrorMessage(null);
    try {
      const fetchedConfig = await getAdminConfig();
      setAdminConfig(fetchedConfig);
    } catch {
      setLoadErrorMessage('Failed to load configuration. Please check the server is running.');
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    fetchConfiguration();
  }, []);

  const handleSaveServiceNow = async (config: ServiceNowConfig) => {
    setIsSaving(true);
    setSaveErrorMessage(null);
    try {
      const savedConfig = await saveServiceNowConfig(config);
      setAdminConfig((prev) => prev ? { ...prev, servicenow: savedConfig } : prev);
    } catch {
      setSaveErrorMessage('Failed to save ServiceNow settings. Please try again.');
      throw new Error('Save failed');
    } finally {
      setIsSaving(false);
    }
  };

  const handleSaveJira = async (config: JiraConfig) => {
    setIsSaving(true);
    setSaveErrorMessage(null);
    try {
      const savedConfig = await saveJiraConfig(config);
      setAdminConfig((prev) => prev ? { ...prev, jira: savedConfig } : prev);
    } catch {
      setSaveErrorMessage('Failed to save Jira settings. Please try again.');
      throw new Error('Save failed');
    } finally {
      setIsSaving(false);
    }
  };

  const handleSaveRunner = async (config: RunnerConfig) => {
    setIsSaving(true);
    setSaveErrorMessage(null);
    try {
      const savedConfig = await saveRunnerConfig(config);
      setAdminConfig((prev) => prev ? { ...prev, runner: savedConfig } : prev);
    } catch {
      setSaveErrorMessage('Failed to save Runner settings. Please try again.');
      throw new Error('Save failed');
    } finally {
      setIsSaving(false);
    }
  };

  if (isLoading) {
    return (
      <div className="space-y-4">
        <p className="sr-only">Loading configuration...</p>
        {[1, 2, 3].map((i) => (
          <div key={i} className="h-20 bg-white dark:bg-gray-200 dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl animate-pulse" />
        ))}
      </div>
    );
  }

  if (loadErrorMessage) {
    return (
      <div className="space-y-4">
        <div className="bg-rose-400/10 border border-rose-400/30 text-rose-400 px-4 py-3 rounded-xl text-sm">
          {loadErrorMessage}
        </div>
        <button
          onClick={fetchConfiguration}
          className="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-semibold px-4 py-2 rounded-lg text-sm transition-colors"
        >
          Retry
        </button>
      </div>
    );
  }

  return (
    <div className="space-y-6 max-w-5xl">
      <div>
        <h1 className="text-2xl font-semibold text-gray-50">System Configuration</h1>
        <p className="text-sm text-gray-400 mt-1">
          Configure integrations, runner settings, and one-click PO-UAT runtime tests
        </p>
      </div>

      {saveErrorMessage && (
        <div className="bg-rose-400/10 border border-rose-400/30 text-rose-400 px-4 py-3 rounded-xl text-sm">
          {saveErrorMessage}
        </div>
      )}

      <TabBar
        tabs={[...visibleTabs]}
        activeTabId={activeTabId}
        onTabChange={(tabId) => setActiveTabId(tabId as ConfigTabId)}
      />

      {activeTabId === 'servicenow' && (
        <ServiceNowTab initialConfig={adminConfig?.servicenow} isSaving={isSaving} onSave={handleSaveServiceNow} />
      )}
      {activeTabId === 'jira' && (
        <JiraTab initialConfig={adminConfig?.jira} isSaving={isSaving} onSave={handleSaveJira} />
      )}
      {activeTabId === 'ai' && (
        <div className="max-w-3xl">
          <AiSettingsPanel />
        </div>
      )}
      {activeTabId === 'github' && <GitHubConfigSection />}
      {activeTabId === 'runner' && (
        <RunnerTab initialConfig={adminConfig?.runner ?? DEFAULT_RUNNER_CONFIG} isSaving={isSaving} onSave={handleSaveRunner} />
      )}
      {activeTabId === 'test' && devModeEnabled && <TestTab />}
    </div>
  );
}
