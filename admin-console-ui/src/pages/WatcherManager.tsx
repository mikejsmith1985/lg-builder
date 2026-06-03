// WatcherManager — System Configuration page for ServiceNow, Jira, and Runner settings.
// Provides tabbed forms for integrations, runner settings, and PO-UAT runtime tests.

import React, { useCallback, useEffect, useState } from 'react';
import {
  getAdminConfig,
  saveServiceNowConfig,
  saveJiraConfig,
  saveRunnerConfig,
  testServiceNowConnection,
  testJiraConnection,
  getServiceNowFieldOptions,
  createLiveScenarioIncident,
  getStopEvents,
} from '../api/client';
import type {
  ServiceNowConfig,
  JiraConfig,
  RunnerConfig,
  AdminConsoleConfig,
  ServiceNowFieldOption,
  LiveScenarioResult,
} from '../types';
import TabBar from '../components/TabBar';
import PasswordInput from '../components/PasswordInput';
import TagListEditor from '../components/TagListEditor';
import { InfoTip } from '../components/Tooltip';
import GitHubConfigSection from '../components/config/GitHubConfigSection';

// ── Constants ───────────────────────────────────────────────────────────────

const CONFIGURATION_TABS = [
  { id: 'servicenow', label: 'ServiceNow' },
  { id: 'jira', label: 'Jira' },
  { id: 'github', label: 'GitHub' },
  { id: 'runner', label: 'Runner Settings' },
  { id: 'test', label: 'Test' },
] as const;

type ConfigTabId = (typeof CONFIGURATION_TABS)[number]['id'];

const DEFAULT_SERVICENOW_CONFIG: ServiceNowConfig = {
  instanceUrl: '',
  username: '',
  password: '',
  tableName: 'incident',
  pollQueryFilter: 'active=true',
  pollTicketLimit: 10,
  requestTimeoutSeconds: 20,
  writebackReadyComment: 'DOR Met, proceed to dev',
  writebackReadyState: '2',
  webhookSecret: '',
  selectedFields: [],
  displayFieldNames: [],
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
  const [serviceNowFieldOptions, setServiceNowFieldOptions] = useState<ServiceNowFieldOption[]>([]);
  const [isLoadingFieldOptions, setIsLoadingFieldOptions] = useState(false);
  const [fieldOptionsErrorMessage, setFieldOptionsErrorMessage] = useState<string | null>(null);
  const [isTesting, setIsTesting] = useState(false);
  const [testResult, setTestResult] = useState<{ success: boolean; message: string } | null>(null);
  const [saveSuccessMessage, setSaveSuccessMessage] = useState<string | null>(null);

  useEffect(() => {
    if (initialConfig) setFormValues(initialConfig);
  }, [initialConfig]);

  const loadServiceNowFieldOptions = useCallback(async () => {
    setIsLoadingFieldOptions(true);
    setFieldOptionsErrorMessage(null);
    try {
      const fetchedFieldOptions = await getServiceNowFieldOptions();
      setServiceNowFieldOptions(fetchedFieldOptions);
    } catch {
      setFieldOptionsErrorMessage('Could not load ServiceNow field labels. Save valid credentials and use manual values if needed.');
      setServiceNowFieldOptions([]);
    } finally {
      setIsLoadingFieldOptions(false);
    }
  }, []);

  useEffect(() => {
    loadServiceNowFieldOptions();
  }, [loadServiceNowFieldOptions]);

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

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    await onSave(formValues);
    setSaveSuccessMessage('ServiceNow settings saved successfully.');
  };

  const toggleSelectedField = (fieldName: string, fieldLabel: string) => {
    const already = (formValues.selectedFields ?? []).some(f => f.fieldName === fieldName);
    if (already) {
      setFormValues(prev => ({
        ...prev,
        selectedFields: (prev.selectedFields ?? []).filter(f => f.fieldName !== fieldName),
        displayFieldNames: (prev.displayFieldNames ?? []).filter(n => n !== fieldName),
      }));
    } else {
      setFormValues(prev => ({
        ...prev,
        selectedFields: [...(prev.selectedFields ?? []), { fieldName, fieldLabel }],
      }));
    }
    setSaveSuccessMessage(null);
  };

  const toggleDisplayField = (fieldName: string) => {
    const inDisplay = (formValues.displayFieldNames ?? []).includes(fieldName);
    setFormValues(prev => ({
      ...prev,
      displayFieldNames: inDisplay
        ? (prev.displayFieldNames ?? []).filter(n => n !== fieldName)
        : [...(prev.displayFieldNames ?? []), fieldName],
    }));
    setSaveSuccessMessage(null);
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
        tip="These settings control how the AI finds new tickets in ServiceNow — what table to look in, which tickets to grab, and how many at a time."
      >
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <label htmlFor="sn-table-name" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              Table Name
              <InfoTip tip="The ServiceNow table (database) where tickets are stored. Most companies use 'incident'." />
            </label>
            <DarkInput
              id="sn-table-name"
              type="text"
              value={formValues.tableName}
              onChange={(e) => handleFieldChange('tableName', e.target.value)}
              disabled={isSaving}
              placeholder="incident"
            />
          </div>
          <div className="md:col-span-2">
            <label htmlFor="sn-query-filter" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              Query Filter
              <InfoTip tip="A rule that limits which tickets the AI looks at. Like a search filter — only tickets that match this rule will be processed." />
            </label>
            <DarkInput
              id="sn-query-filter"
              type="text"
              value={formValues.pollQueryFilter}
              onChange={(e) => handleFieldChange('pollQueryFilter', e.target.value)}
              disabled={isSaving}
              placeholder="active=true"
            />
          </div>
          <div>
            <label htmlFor="sn-ticket-limit" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              Ticket Limit Per Poll
              <InfoTip tip="How many tickets the AI picks up each time it checks ServiceNow. Lower = gentler on the system. Higher = faster processing." />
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
        title="Field Selection"
        tip="Choose which ServiceNow fields the AI reads when processing a ticket. Check fields to include them; use the 'Pipeline' toggle to show a field value in the pipeline card view."
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <button
            type="button"
            onClick={loadServiceNowFieldOptions}
            disabled={isSaving || isLoadingFieldOptions}
            className="bg-gray-800 hover:bg-gray-700 border border-gray-300 dark:border-gray-700 text-gray-300 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors disabled:opacity-50"
          >
            {isLoadingFieldOptions ? 'Loading fields...' : 'Load fields from ServiceNow'}
          </button>
        </div>
        {fieldOptionsErrorMessage && (
          <div className="rounded-lg border border-amber-400/30 bg-amber-400/5 px-3 py-2 text-xs text-amber-300">
            {fieldOptionsErrorMessage}
          </div>
        )}
        {serviceNowFieldOptions.length === 0 && !isLoadingFieldOptions && (
          <p className="text-xs text-gray-500 italic">Click &lsquo;Load fields from ServiceNow&rsquo; to see your available fields.</p>
        )}
        {serviceNowFieldOptions.length > 0 && (
          <div className="max-h-72 overflow-y-auto space-y-1 pr-1">
            {serviceNowFieldOptions.map((opt) => {
              const isChecked = (formValues.selectedFields ?? []).some(f => f.fieldName === opt.fieldName);
              const isInPipeline = (formValues.displayFieldNames ?? []).includes(opt.fieldName);
              return (
                <div key={opt.fieldName} className="flex items-center gap-3 px-2 py-1.5 rounded-lg hover:bg-gray-800 transition-colors">
                  <input
                    type="checkbox"
                    id={`sn-field-${opt.fieldName}`}
                    checked={isChecked}
                    onChange={() => toggleSelectedField(opt.fieldName, opt.fieldLabel)}
                    disabled={isSaving}
                    className="h-4 w-4 rounded border-gray-600 bg-gray-900 text-cyan-500 focus:ring-cyan-500 disabled:opacity-50"
                  />
                  <label htmlFor={`sn-field-${opt.fieldName}`} className="flex-1 text-sm text-gray-200 cursor-pointer select-none">
                    {opt.fieldLabel}
                    <span className="ml-1.5 text-xs text-gray-500">({opt.fieldName})</span>
                  </label>
                  {isChecked && (
                    <button
                      type="button"
                      onClick={() => toggleDisplayField(opt.fieldName)}
                      disabled={isSaving}
                      className={`text-xs px-2 py-0.5 rounded border transition-colors disabled:opacity-50 ${
                        isInPipeline
                          ? 'border-cyan-500 text-cyan-400 bg-cyan-500/10'
                          : 'border-gray-600 text-gray-500 hover:border-gray-400 hover:text-gray-300'
                      }`}
                      title="Toggle display in pipeline cards"
                    >
                      Pipeline
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </SectionCard>

      <SectionCard
        title="Writeback"
        tip="After the AI finishes reviewing a ticket, it can update ServiceNow to say 'this ticket is ready'. These settings control what it writes."
      >
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label htmlFor="sn-ready-state" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              Ready State Value
              <InfoTip tip="A code number that tells ServiceNow the ticket is done and ready. Usually '2' means 'In Progress' — check your ServiceNow admin to confirm." />
            </label>
            <DarkInput
              id="sn-ready-state"
              type="text"
              value={formValues.writebackReadyState}
              onChange={(e) => handleFieldChange('writebackReadyState', e.target.value)}
              disabled={isSaving}
              placeholder="2"
            />
          </div>
          <div>
            <label htmlFor="sn-ready-comment" className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center">
              Ready Comment
              <InfoTip tip="A note the AI adds to the ticket in ServiceNow when it has finished checking and the ticket is ready to go." />
            </label>
            <DarkInput
              id="sn-ready-comment"
              type="text"
              value={formValues.writebackReadyComment}
              onChange={(e) => handleFieldChange('writebackReadyComment', e.target.value)}
              disabled={isSaving}
              placeholder="DOR Met, proceed to dev"
            />
          </div>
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
              Poll Interval (seconds)
              <InfoTip tip="How often the system checks ServiceNow for new tickets. Lower = faster but uses more computer power. 15 seconds is a good starting point." />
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
            <p className="mt-1 text-xs text-gray-500">How often the runner checks ServiceNow for new tickets (minimum 5s)</p>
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
        </p>
        <div className="flex flex-wrap gap-3">
          <button
            type="button"
            onClick={() => startScenario(LIVE_SCENARIO_READY_PATH)}
            disabled={isStartingReadyScenario || isStartingHitlScenario}
            className="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-semibold px-4 py-2 rounded-lg text-sm transition-all duration-150 disabled:opacity-50"
          >
            {isStartingReadyScenario ? 'Creating Ready incident...' : 'Run Ready Path Test'}
          </button>
          <button
            type="button"
            onClick={() => startScenario(LIVE_SCENARIO_HITL_PATH)}
            disabled={isStartingReadyScenario || isStartingHitlScenario}
            className="bg-indigo-500 hover:bg-indigo-400 text-white font-semibold px-4 py-2 rounded-lg text-sm transition-all duration-150 disabled:opacity-50"
          >
            {isStartingHitlScenario ? 'Creating HITL incident...' : 'Run HITL Path Test'}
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
  const [activeTabId, setActiveTabId] = useState<ConfigTabId>('servicenow');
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

      <div className="bg-cyan-400/10 border border-cyan-400/30 text-cyan-300 px-4 py-3 rounded-xl text-sm">
        <strong>Tip:</strong> ServiceNow and Jira connection settings are now also configurable directly from the{' '}
        <a href="/rules" className="underline hover:text-cyan-100">Workflow Builder</a> page — changes made in either place are saved to the same configuration.
      </div>

      {saveErrorMessage && (
        <div className="bg-rose-400/10 border border-rose-400/30 text-rose-400 px-4 py-3 rounded-xl text-sm">
          {saveErrorMessage}
        </div>
      )}

      <TabBar
        tabs={[...CONFIGURATION_TABS]}
        activeTabId={activeTabId}
        onTabChange={(tabId) => setActiveTabId(tabId as ConfigTabId)}
      />

      {activeTabId === 'servicenow' && (
        <ServiceNowTab initialConfig={adminConfig?.servicenow} isSaving={isSaving} onSave={handleSaveServiceNow} />
      )}
      {activeTabId === 'jira' && (
        <JiraTab initialConfig={adminConfig?.jira} isSaving={isSaving} onSave={handleSaveJira} />
      )}
      {activeTabId === 'github' && <GitHubConfigSection />}
      {activeTabId === 'runner' && (
        <RunnerTab initialConfig={adminConfig?.runner ?? DEFAULT_RUNNER_CONFIG} isSaving={isSaving} onSave={handleSaveRunner} />
      )}
      {activeTabId === 'test' && <TestTab />}
    </div>
  );
}
