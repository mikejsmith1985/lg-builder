// WatcherManager — System Configuration page for ServiceNow, Jira, and Runner settings.
// Replaces the old key-value config form with real structured forms that match
// the workflow engine parameters defined in the FastAPI backend.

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

// ── Constants ───────────────────────────────────────────────────────────────

const CONFIGURATION_TABS = [
  { id: 'servicenow', label: 'ServiceNow' },
  { id: 'jira', label: 'Jira' },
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
  fieldTitle: 'short_description',
  fieldDescription: 'description',
  fieldRequesterRole: 'u_requester_role',
  writebackReadyComment: 'DOR Met, proceed to dev',
  writebackReadyState: '2',
  webhookSecret: '',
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
// localStorage key for persisting the execution log across page navigations.
const EXECUTION_LOG_STORAGE_KEY = 'dbai_test_execution_log';
const WORKFLOW_TRACE_POLL_INTERVAL_MS = 5000;
const WORKFLOW_TRACE_POLL_ATTEMPTS = 18;

type TestExecutionLogLevel = 'info' | 'success' | 'error';

interface TestExecutionLogEntry {
  timestamp: string;
  level: TestExecutionLogLevel;
  message: string;
}

// ── ServiceNow tab ──────────────────────────────────────────────────────────

interface ServiceNowTabProps {
  initialConfig: ServiceNowConfig | undefined;
  isSaving: boolean;
  onSave: (config: ServiceNowConfig) => Promise<void>;
}

/**
 * ServiceNowTab — form for all ServiceNow connection, polling, field mapping,
 * and writeback settings. Includes an inline connection test button.
 */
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

  // Sync form if parent fetches new data
  useEffect(() => {
    if (initialConfig) {
      setFormValues(initialConfig);
    }
  }, [initialConfig]);

  const loadServiceNowFieldOptions = useCallback(async () => {
    setIsLoadingFieldOptions(true);
    setFieldOptionsErrorMessage(null);
    try {
      const fetchedFieldOptions = await getServiceNowFieldOptions();
      setServiceNowFieldOptions(fetchedFieldOptions);
    } catch {
      setFieldOptionsErrorMessage(
        'Could not load ServiceNow field labels. Save valid credentials and use manual values if needed.'
      );
      setServiceNowFieldOptions([]);
    } finally {
      setIsLoadingFieldOptions(false);
    }
  }, []);

  useEffect(() => {
    loadServiceNowFieldOptions();
  }, [loadServiceNowFieldOptions]);

  const handleFieldChange = (field: keyof ServiceNowConfig, value: string | number) => {
    setFormValues((previous) => ({ ...previous, [field]: value }));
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

  const buildMappingFieldOptions = (currentFieldName: string): ServiceNowFieldOption[] => {
    const hasCurrentFieldOption = serviceNowFieldOptions.some(
      (fieldOption) => fieldOption.fieldName === currentFieldName
    );
    if (!currentFieldName || hasCurrentFieldOption) {
      return serviceNowFieldOptions;
    }
    return [
      { fieldName: currentFieldName, fieldLabel: `Current value (${currentFieldName})` },
      ...serviceNowFieldOptions,
    ];
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-8 max-w-3xl">
      <section>
        <h3 className="text-sm font-semibold text-gray-700 uppercase tracking-wide mb-4">Connection</h3>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="md:col-span-2">
            <label htmlFor="sn-instance-url" className="block text-sm font-medium text-gray-700 mb-1">
              Instance URL <span className="text-red-500">*</span>
            </label>
            <input
              id="sn-instance-url"
              type="url"
              value={formValues.instanceUrl}
              onChange={(e) => handleFieldChange('instanceUrl', e.target.value)}
              required
              disabled={isSaving}
              placeholder="https://yourcompany.service-now.com"
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
            <p className="mt-1 text-xs text-gray-500">The base URL of your ServiceNow instance</p>
          </div>
          <div>
            <label htmlFor="sn-username" className="block text-sm font-medium text-gray-700 mb-1">
              Username <span className="text-red-500">*</span>
            </label>
            <input
              id="sn-username"
              type="text"
              value={formValues.username}
              onChange={(e) => handleFieldChange('username', e.target.value)}
              required
              disabled={isSaving}
              placeholder="admin"
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label htmlFor="sn-password" className="block text-sm font-medium text-gray-700 mb-1">
              Password <span className="text-red-500">*</span>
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
      </section>

      <section>
        <h3 className="text-sm font-semibold text-gray-700 uppercase tracking-wide mb-4">Polling</h3>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <label htmlFor="sn-table-name" className="block text-sm font-medium text-gray-700 mb-1">
              Table Name
            </label>
            <input
              id="sn-table-name"
              type="text"
              value={formValues.tableName}
              onChange={(e) => handleFieldChange('tableName', e.target.value)}
              disabled={isSaving}
              placeholder="incident"
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
            <p className="mt-1 text-xs text-gray-500">The ServiceNow table to poll for new tickets</p>
          </div>
          <div className="md:col-span-2">
            <label htmlFor="sn-query-filter" className="block text-sm font-medium text-gray-700 mb-1">
              Query Filter
            </label>
            <input
              id="sn-query-filter"
              type="text"
              value={formValues.pollQueryFilter}
              onChange={(e) => handleFieldChange('pollQueryFilter', e.target.value)}
              disabled={isSaving}
              placeholder="active=true"
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
            <p className="mt-1 text-xs text-gray-500">ServiceNow query filter to restrict which tickets are ingested</p>
          </div>
          <div>
            <label htmlFor="sn-ticket-limit" className="block text-sm font-medium text-gray-700 mb-1">
              Ticket Limit Per Poll
            </label>
            <input
              id="sn-ticket-limit"
              type="number"
              min={1}
              max={100}
              value={formValues.pollTicketLimit}
              onChange={(e) => handleFieldChange('pollTicketLimit', Number(e.target.value))}
              disabled={isSaving}
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label htmlFor="sn-timeout" className="block text-sm font-medium text-gray-700 mb-1">
              Request Timeout (seconds)
            </label>
            <input
              id="sn-timeout"
              type="number"
              min={5}
              max={120}
              value={formValues.requestTimeoutSeconds}
              onChange={(e) => handleFieldChange('requestTimeoutSeconds', Number(e.target.value))}
              disabled={isSaving}
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
        </div>
      </section>

      <section>
        <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
          <h3 className="text-sm font-semibold text-gray-700 uppercase tracking-wide">Field Mappings</h3>
          <button
            type="button"
            onClick={loadServiceNowFieldOptions}
            disabled={isSaving || isLoadingFieldOptions}
            className="bg-gray-100 text-gray-700 px-3 py-2 rounded-md text-xs font-medium hover:bg-gray-200 disabled:opacity-50"
          >
            {isLoadingFieldOptions ? 'Loading labels...' : 'Reload field labels'}
          </button>
        </div>
        {fieldOptionsErrorMessage && (
          <div className="mb-4 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
            {fieldOptionsErrorMessage}
          </div>
        )}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <label htmlFor="sn-field-title" className="block text-sm font-medium text-gray-700 mb-1">
              Title Field
            </label>
            <select
              id="sn-field-title"
              value={formValues.fieldTitle}
              onChange={(e) => handleFieldChange('fieldTitle', e.target.value)}
              disabled={isSaving}
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              {buildMappingFieldOptions(formValues.fieldTitle).map((fieldOption) => (
                <option key={`title-${fieldOption.fieldName}`} value={fieldOption.fieldName}>
                  {fieldOption.fieldLabel} ({fieldOption.fieldName})
                </option>
              ))}
            </select>
            <p className="mt-1 text-xs text-gray-500">Select the field label business users recognize for ticket title text</p>
          </div>
          <div>
            <label htmlFor="sn-field-description" className="block text-sm font-medium text-gray-700 mb-1">
              Description Field
            </label>
            <select
              id="sn-field-description"
              value={formValues.fieldDescription}
              onChange={(e) => handleFieldChange('fieldDescription', e.target.value)}
              disabled={isSaving}
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              {buildMappingFieldOptions(formValues.fieldDescription).map((fieldOption) => (
                <option key={`description-${fieldOption.fieldName}`} value={fieldOption.fieldName}>
                  {fieldOption.fieldLabel} ({fieldOption.fieldName})
                </option>
              ))}
            </select>
            <p className="mt-1 text-xs text-gray-500">If your instance has no Description field, select any long-text field label instead</p>
          </div>
          <div>
            <label htmlFor="sn-field-role" className="block text-sm font-medium text-gray-700 mb-1">
              Requester Role Field
            </label>
            <select
              id="sn-field-role"
              value={formValues.fieldRequesterRole}
              onChange={(e) => handleFieldChange('fieldRequesterRole', e.target.value)}
              disabled={isSaving}
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              {buildMappingFieldOptions(formValues.fieldRequesterRole).map((fieldOption) => (
                <option key={`role-${fieldOption.fieldName}`} value={fieldOption.fieldName}>
                  {fieldOption.fieldLabel} ({fieldOption.fieldName})
                </option>
              ))}
            </select>
            <p className="mt-1 text-xs text-gray-500">Custom field identifying the business role of the ticket requester</p>
          </div>
        </div>
      </section>

      <section>
        <h3 className="text-sm font-semibold text-gray-700 uppercase tracking-wide mb-4">Writeback</h3>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label htmlFor="sn-ready-state" className="block text-sm font-medium text-gray-700 mb-1">
              Ready State Value
            </label>
            <input
              id="sn-ready-state"
              type="text"
              value={formValues.writebackReadyState}
              onChange={(e) => handleFieldChange('writebackReadyState', e.target.value)}
              disabled={isSaving}
              placeholder="2"
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
            <p className="mt-1 text-xs text-gray-500">ServiceNow state code written back when a ticket passes the Definition of Ready</p>
          </div>
          <div>
            <label htmlFor="sn-ready-comment" className="block text-sm font-medium text-gray-700 mb-1">
              Ready Comment
            </label>
            <input
              id="sn-ready-comment"
              type="text"
              value={formValues.writebackReadyComment}
              onChange={(e) => handleFieldChange('writebackReadyComment', e.target.value)}
              disabled={isSaving}
              placeholder="DOR Met, proceed to dev"
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
            <p className="mt-1 text-xs text-gray-500">Comment posted on the ServiceNow ticket when the DOR is satisfied</p>
          </div>
        </div>
      </section>

      <section>
        <h3 className="text-sm font-semibold text-gray-700 uppercase tracking-wide mb-4">Optional</h3>
        <div className="max-w-sm">
          <label htmlFor="sn-webhook-secret" className="block text-sm font-medium text-gray-700 mb-1">
            Webhook Secret
          </label>
          <PasswordInput
            id="sn-webhook-secret"
            value={formValues.webhookSecret}
            onChange={(e) => handleFieldChange('webhookSecret', e.target.value)}
            isDisabled={isSaving}
            placeholder="Leave blank if not using webhook push"
          />
          <p className="mt-1 text-xs text-gray-500">HMAC secret for verifying incoming ServiceNow webhook payloads</p>
        </div>
      </section>

      <div className="flex items-center gap-4 pt-2">
        <button
          type="submit"
          disabled={isSaving}
          className="bg-blue-600 text-white px-5 py-2 rounded-md text-sm font-medium hover:bg-blue-700 disabled:opacity-50"
        >
          {isSaving ? 'Saving...' : 'Save Settings'}
        </button>
        <button
          type="button"
          onClick={handleTestConnection}
          disabled={isTesting || isSaving}
          className="bg-gray-100 text-gray-700 px-5 py-2 rounded-md text-sm font-medium hover:bg-gray-200 disabled:opacity-50"
        >
          {isTesting ? 'Testing...' : 'Test Connection'}
        </button>
        {testResult && (
          <span className={`text-sm font-medium ${testResult.success ? 'text-green-700' : 'text-red-700'}`}>
            {testResult.success ? '✓' : '✗'} {testResult.message}
          </span>
        )}
        {saveSuccessMessage && (
          <span className="text-sm font-medium text-green-700">✓ {saveSuccessMessage}</span>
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

/**
 * JiraTab — form for all Jira connection, project, and label settings.
 * Includes an inline connection test button and a tag editor for auto-labels.
 */
function JiraTab({ initialConfig, isSaving, onSave }: JiraTabProps) {
  const [formValues, setFormValues] = useState<JiraConfig>(
    initialConfig ?? DEFAULT_JIRA_CONFIG
  );
  const [isTesting, setIsTesting] = useState(false);
  const [testResult, setTestResult] = useState<{ success: boolean; message: string } | null>(null);
  const [saveSuccessMessage, setSaveSuccessMessage] = useState<string | null>(null);

  useEffect(() => {
    if (initialConfig) {
      setFormValues(initialConfig);
    }
  }, [initialConfig]);

  const handleFieldChange = (field: keyof JiraConfig, value: string | string[]) => {
    setFormValues((previous) => ({ ...previous, [field]: value }));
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
    <form onSubmit={handleSubmit} className="space-y-8 max-w-3xl">
      <section>
        <h3 className="text-sm font-semibold text-gray-700 uppercase tracking-wide mb-4">Connection</h3>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="md:col-span-2">
            <label htmlFor="jira-base-url" className="block text-sm font-medium text-gray-700 mb-1">
              Base URL <span className="text-red-500">*</span>
            </label>
            <input
              id="jira-base-url"
              type="url"
              value={formValues.baseUrl}
              onChange={(e) => handleFieldChange('baseUrl', e.target.value)}
              required
              disabled={isSaving}
              placeholder="https://yourcompany.atlassian.net"
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label htmlFor="jira-username" className="block text-sm font-medium text-gray-700 mb-1">
              Username <span className="text-red-500">*</span>
            </label>
            <input
              id="jira-username"
              type="text"
              value={formValues.username}
              onChange={(e) => handleFieldChange('username', e.target.value)}
              required
              disabled={isSaving}
              placeholder="admin@company.com"
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label htmlFor="jira-api-token" className="block text-sm font-medium text-gray-700 mb-1">
              API Token <span className="text-red-500">*</span>
            </label>
            <PasswordInput
              id="jira-api-token"
              value={formValues.apiToken}
              onChange={(e) => handleFieldChange('apiToken', e.target.value)}
              isRequired
              isDisabled={isSaving}
              placeholder={formValues.apiToken === '***' ? 'Saved — enter new value to change' : ''}
            />
            <p className="mt-1 text-xs text-gray-500">Create at: Atlassian Account Settings → Security → API tokens</p>
          </div>
        </div>
      </section>

      <section>
        <h3 className="text-sm font-semibold text-gray-700 uppercase tracking-wide mb-4">Project Settings</h3>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label htmlFor="jira-project-key" className="block text-sm font-medium text-gray-700 mb-1">
              Project Key
            </label>
            <input
              id="jira-project-key"
              type="text"
              value={formValues.projectKey}
              onChange={(e) => handleFieldChange('projectKey', e.target.value.toUpperCase())}
              disabled={isSaving}
              placeholder="SDLC"
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
            <p className="mt-1 text-xs text-gray-500">The Jira project where new issues will be created</p>
          </div>
          <div>
            <label htmlFor="jira-api-version" className="block text-sm font-medium text-gray-700 mb-1">
              API Version
            </label>
            <select
              id="jira-api-version"
              value={formValues.apiVersion}
              onChange={(e) => handleFieldChange('apiVersion', e.target.value)}
              disabled={isSaving}
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              {JIRA_API_VERSIONS.map((version) => (
                <option key={version} value={version}>v{version}</option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="jira-issue-type" className="block text-sm font-medium text-gray-700 mb-1">
              Default Issue Type
            </label>
            <select
              id="jira-issue-type"
              value={formValues.defaultIssueType}
              onChange={(e) => handleFieldChange('defaultIssueType', e.target.value)}
              disabled={isSaving}
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              {JIRA_ISSUE_TYPES.map((issueType) => (
                <option key={issueType} value={issueType}>{issueType}</option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="jira-priority" className="block text-sm font-medium text-gray-700 mb-1">
              Default Priority
            </label>
            <select
              id="jira-priority"
              value={formValues.defaultPriority}
              onChange={(e) => handleFieldChange('defaultPriority', e.target.value)}
              disabled={isSaving}
              className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              {JIRA_PRIORITIES.map((priority) => (
                <option key={priority} value={priority}>{priority}</option>
              ))}
            </select>
          </div>
        </div>
      </section>

      <section>
        <h3 className="text-sm font-semibold text-gray-700 uppercase tracking-wide mb-4">Auto Labels</h3>
        <p className="text-sm text-gray-500 mb-3">
          These labels are automatically applied to every Jira issue created by the DBAI system.
        </p>
        <TagListEditor
          tags={formValues.autoLabels}
          onChange={(updatedLabels) => handleFieldChange('autoLabels', updatedLabels)}
          placeholder="Add a label..."
          inputLabel="New Jira label"
          isDisabled={isSaving}
        />
      </section>

      <div className="flex items-center gap-4 pt-2">
        <button
          type="submit"
          disabled={isSaving}
          className="bg-blue-600 text-white px-5 py-2 rounded-md text-sm font-medium hover:bg-blue-700 disabled:opacity-50"
        >
          {isSaving ? 'Saving...' : 'Save Settings'}
        </button>
        <button
          type="button"
          onClick={handleTestConnection}
          disabled={isTesting || isSaving}
          className="bg-gray-100 text-gray-700 px-5 py-2 rounded-md text-sm font-medium hover:bg-gray-200 disabled:opacity-50"
        >
          {isTesting ? 'Testing...' : 'Test Connection'}
        </button>
        {testResult && (
          <span className={`text-sm font-medium ${testResult.success ? 'text-green-700' : 'text-red-700'}`}>
            {testResult.success ? '✓' : '✗'} {testResult.message}
          </span>
        )}
        {saveSuccessMessage && (
          <span className="text-sm font-medium text-green-700">✓ {saveSuccessMessage}</span>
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

/**
 * RunnerTab — form for workflow runner polling intervals, timeout settings,
 * retry limits, checkpoint directory, and environment label.
 */
function RunnerTab({ initialConfig, isSaving, onSave }: RunnerTabProps) {
  const [formValues, setFormValues] = useState<RunnerConfig>(initialConfig);
  const [saveSuccessMessage, setSaveSuccessMessage] = useState<string | null>(null);

  useEffect(() => {
    setFormValues(initialConfig);
  }, [initialConfig]);

  const handleFieldChange = (field: keyof RunnerConfig, value: string | number) => {
    setFormValues((previous) => ({ ...previous, [field]: value }));
    setSaveSuccessMessage(null);
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    await onSave(formValues);
    setSaveSuccessMessage('Runner settings saved successfully.');
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-6 max-w-2xl">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <div>
          <label htmlFor="runner-poll-interval" className="block text-sm font-medium text-gray-700 mb-1">
            Poll Interval (seconds)
          </label>
          <input
            id="runner-poll-interval"
            type="number"
            min={5}
            max={3600}
            value={formValues.pollIntervalSeconds}
            onChange={(e) => handleFieldChange('pollIntervalSeconds', Number(e.target.value))}
            disabled={isSaving}
            className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
          <p className="mt-1 text-xs text-gray-500">How often the runner checks ServiceNow for new tickets (minimum 5s)</p>
        </div>
        <div>
          <label htmlFor="runner-human-timeout" className="block text-sm font-medium text-gray-700 mb-1">
            Human Wait Timeout (seconds, 0 = forever)
          </label>
          <input
            id="runner-human-timeout"
            type="number"
            min={0}
            value={formValues.humanWaitTimeoutSeconds}
            onChange={(e) => handleFieldChange('humanWaitTimeoutSeconds', Number(e.target.value))}
            disabled={isSaving}
            className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
          <p className="mt-1 text-xs text-gray-500">
            Set this to 0 when the runner should wait forever and only move forward when a human reply arrives.
          </p>
        </div>
        <div>
          <label htmlFor="runner-max-resume" className="block text-sm font-medium text-gray-700 mb-1">
            Max Auto-Resume Attempts
          </label>
          <input
            id="runner-max-resume"
            type="number"
            min={0}
            max={10}
            value={formValues.maxAutoResumeAttempts}
            onChange={(e) => handleFieldChange('maxAutoResumeAttempts', Number(e.target.value))}
            disabled={isSaving}
            className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
          <p className="mt-1 text-xs text-gray-500">
            Used only for exception paths where the runner is allowed to auto-resume before handing control back to a person.
          </p>
        </div>
        <div>
          <label htmlFor="runner-environment" className="block text-sm font-medium text-gray-700 mb-1">
            Environment Label
          </label>
          <select
            id="runner-environment"
            value={formValues.environmentLabel}
            onChange={(e) => handleFieldChange('environmentLabel', e.target.value)}
            disabled={isSaving}
            className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
          >
            {ENVIRONMENT_LABELS.map((envLabel) => (
              <option key={envLabel} value={envLabel}>
                {envLabel.charAt(0).toUpperCase() + envLabel.slice(1)}
              </option>
            ))}
          </select>
          <p className="mt-1 text-xs text-gray-500">Identifies which environment this runner instance belongs to</p>
        </div>
        <div className="md:col-span-2">
          <label htmlFor="runner-checkpoint-dir" className="block text-sm font-medium text-gray-700 mb-1">
            Checkpoint Directory
          </label>
          <input
            id="runner-checkpoint-dir"
            type="text"
            value={formValues.checkpointDirectory}
            onChange={(e) => handleFieldChange('checkpointDirectory', e.target.value)}
            disabled={isSaving}
            placeholder=".hitl_checkpoints"
            className="w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
          <p className="mt-1 text-xs text-gray-500">Directory where the runner stores workflow state checkpoints for resume-on-restart</p>
        </div>
      </div>
      <div className="flex items-center gap-4 pt-2">
        <button
          type="submit"
          disabled={isSaving}
          className="bg-blue-600 text-white px-5 py-2 rounded-md text-sm font-medium hover:bg-blue-700 disabled:opacity-50"
        >
          {isSaving ? 'Saving...' : 'Save Settings'}
        </button>
        {saveSuccessMessage && (
          <span className="text-sm font-medium text-green-700">✓ {saveSuccessMessage}</span>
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
    // Restore logs from localStorage so they persist across page navigations.
    try {
      const stored = window.localStorage.getItem(EXECUTION_LOG_STORAGE_KEY);
      if (stored) {
        return JSON.parse(stored) as TestExecutionLogEntry[];
      }
    } catch {
      // Ignore parse errors — start with an empty log if storage is corrupted.
    }
    return [];
  });
  const [isTrackingWorkflowProgress, setIsTrackingWorkflowProgress] = useState(false);

  const appendExecutionLogEntry = (level: TestExecutionLogLevel, message: string) => {
    setExecutionLogEntries((previousEntries) => {
      const nextEntry: TestExecutionLogEntry = {
        timestamp: new Date().toISOString(),
        level,
        message,
      };
      const updatedEntries = [nextEntry, ...previousEntries].slice(0, TEST_EXECUTION_LOG_LIMIT);
      // Persist to localStorage so logs survive navigation away and back.
      try {
        window.localStorage.setItem(EXECUTION_LOG_STORAGE_KEY, JSON.stringify(updatedEntries));
      } catch {
        // localStorage write failure (e.g. storage quota) should not break the UI.
      }
      return updatedEntries;
    });
  };

  const sleep = (delayMs: number) => new Promise((resolve) => {
    window.setTimeout(resolve, delayMs);
  });

  const trackWorkflowProgressForIncident = async (incidentNumber: string) => {
    setIsTrackingWorkflowProgress(true);
    appendExecutionLogEntry(
      'info',
      `Tracking workflow progression for ${incidentNumber} (polling stop events every ${Math.round(WORKFLOW_TRACE_POLL_INTERVAL_MS / 1000)}s).`,
    );

    let hasObservedStopEventForIncident = false;
    const seenStopEventKeys = new Set<string>();
    for (let attemptIndex = 0; attemptIndex < WORKFLOW_TRACE_POLL_ATTEMPTS; attemptIndex += 1) {
      try {
        const stopEvents = await getStopEvents();
        const matchingStopEvents = stopEvents.filter((stopEvent) => {
          const workflowNameMatchesIncident = stopEvent.workflowName.trim().toLowerCase() === incidentNumber.toLowerCase();
          const payloadTicketMatchesIncident = stopEvent.payload.ticketId?.trim().toLowerCase() === incidentNumber.toLowerCase();
          return workflowNameMatchesIncident || payloadTicketMatchesIncident;
        });

        if (matchingStopEvents.length > 0) {
          hasObservedStopEventForIncident = true;
        }

        for (const stopEvent of matchingStopEvents) {
          const stopEventStageKey = `${stopEvent.id}:${stopEvent.status}:${stopEvent.resolvedAt ?? ''}`;
          if (seenStopEventKeys.has(stopEventStageKey)) {
            continue;
          }
          seenStopEventKeys.add(stopEventStageKey);
          if (stopEvent.status === 'pending') {
            appendExecutionLogEntry(
              'info',
              `Workflow paused for PO input at checkpoint ${stopEvent.checkpointId ?? stopEvent.id}. Reason: ${stopEvent.summary || stopEvent.reason}.`,
            );
          } else {
            appendExecutionLogEntry(
              'success',
              `PO response recorded (${stopEvent.status}). Workflow can resume from checkpoint ${stopEvent.checkpointId ?? stopEvent.id}.`,
            );
          }
        }
      } catch {
        appendExecutionLogEntry('error', 'Unable to fetch workflow stop-event status while tracking this incident.');
        break;
      }

      await sleep(WORKFLOW_TRACE_POLL_INTERVAL_MS);
    }

    if (!hasObservedStopEventForIncident) {
      appendExecutionLogEntry(
        'info',
        `No stop event found for ${incidentNumber}. This usually means the ticket either has not been polled yet or continued on the ready path without human checkpoint.`,
      );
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
      const createdScenarioResult = await createLiveScenarioIncident(scenarioName);
      setScenarioResult(createdScenarioResult);
      appendExecutionLogEntry(
        'success',
        `Created incident ${createdScenarioResult.incidentNumber} (${createdScenarioResult.incidentSysId}).`
      );
      appendExecutionLogEntry('success', createdScenarioResult.expectedBehavior);
      void trackWorkflowProgressForIncident(createdScenarioResult.incidentNumber);
    } catch (scenarioError) {
      const fallbackErrorMessage = 'Unable to create the ServiceNow test incident. Verify ServiceNow settings and retry.';
      const errorMessage = scenarioError instanceof Error && scenarioError.message
        ? scenarioError.message
        : fallbackErrorMessage;
      setScenarioErrorMessage(errorMessage);
      appendExecutionLogEntry('error', errorMessage);
    } finally {
      setIsStartingReadyScenario(false);
      setIsStartingHitlScenario(false);
    }
  };

  return (
    <div className="space-y-6 max-w-3xl">
      <div className="rounded-lg border border-gray-200 bg-white p-5">
        <h3 className="text-sm font-semibold text-gray-700 uppercase tracking-wide mb-3">PO-UAT Live Scenarios</h3>
        <p className="text-sm text-gray-600 mb-4">
          Use these one-click tests to create real ServiceNow incidents that validate the end-to-end workflow behavior.
        </p>
        <p className="text-sm text-gray-600 mb-4">
          Workflow path: Intake ➜ Validation ➜ (Ready path to Jira) or (HITL pause waiting for Product Owner input). The execution log below will track which path your incident takes.
        </p>
        <div className="flex flex-wrap gap-3">
          <button
            type="button"
            onClick={() => startScenario(LIVE_SCENARIO_READY_PATH)}
            disabled={isStartingReadyScenario || isStartingHitlScenario}
            className="bg-blue-600 text-white px-4 py-2 rounded-md text-sm font-medium hover:bg-blue-700 disabled:opacity-50"
          >
            {isStartingReadyScenario ? 'Creating Ready incident...' : 'Run Ready Path Test'}
          </button>
          <button
            type="button"
            onClick={() => startScenario(LIVE_SCENARIO_HITL_PATH)}
            disabled={isStartingReadyScenario || isStartingHitlScenario}
            className="bg-indigo-600 text-white px-4 py-2 rounded-md text-sm font-medium hover:bg-indigo-700 disabled:opacity-50"
          >
            {isStartingHitlScenario ? 'Creating HITL incident...' : 'Run HITL Path Test'}
          </button>
        </div>
      </div>

      {scenarioErrorMessage && (
        <div className="rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {scenarioErrorMessage}
        </div>
      )}

      {scenarioResult && (
        <div className="rounded-md border border-green-200 bg-green-50 px-4 py-3 text-sm text-green-900">
          <p className="font-semibold">Incident {scenarioResult.incidentNumber} created.</p>
          <p className="mt-1">{scenarioResult.expectedBehavior}</p>
        </div>
      )}

      <div className="rounded-lg border border-gray-200 bg-white p-5">
        <div className="mb-3 flex items-center justify-between">
          <h4 className="text-sm font-semibold text-gray-700 uppercase tracking-wide">Execution Log</h4>
          {isTrackingWorkflowProgress && (
            <span className="mr-2 text-xs font-medium text-blue-700">Tracking workflow progress…</span>
          )}
          <button
            type="button"
            onClick={() => {
              setExecutionLogEntries([]);
              try { window.localStorage.removeItem(EXECUTION_LOG_STORAGE_KEY); } catch { /* ignore */ }
            }}
            className="rounded-md border border-gray-300 bg-white px-2.5 py-1 text-xs font-medium text-gray-700 hover:bg-gray-50"
            disabled={executionLogEntries.length === 0}
          >
            Clear
          </button>
        </div>
        {executionLogEntries.length === 0 ? (
          <p className="text-sm text-gray-500">No test runs yet. Start a scenario to capture step-by-step timing.</p>
        ) : (
          <div className="max-h-72 space-y-2 overflow-auto rounded-md border border-gray-100 bg-gray-50 p-3">
            {executionLogEntries.map((executionLogEntry, executionLogIndex) => (
              <div key={`${executionLogEntry.timestamp}-${executionLogIndex}`} className="text-xs">
                <span className="mr-2 font-mono text-gray-500">
                  {new Date(executionLogEntry.timestamp).toLocaleString()}
                </span>
                <span
                  className={
                    executionLogEntry.level === 'error'
                      ? 'font-medium text-red-700'
                      : executionLogEntry.level === 'success'
                        ? 'font-medium text-green-700'
                        : 'text-blue-700'
                  }
                >
                  {executionLogEntry.message}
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

/**
 * WatcherManager — System Configuration page.
 * Provides tabbed forms for ServiceNow connection, Jira integration, and
 * Runner settings. All data is loaded from and saved to the real config API.
 */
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
      setAdminConfig((previous) => previous ? { ...previous, servicenow: savedConfig } : previous);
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
      setAdminConfig((previous) => previous ? { ...previous, jira: savedConfig } : previous);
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
      setAdminConfig((previous) => previous ? { ...previous, runner: savedConfig } : previous);
    } catch {
      setSaveErrorMessage('Failed to save Runner settings. Please try again.');
      throw new Error('Save failed');
    } finally {
      setIsSaving(false);
    }
  };

  if (isLoading) {
    return <div className="p-6 text-center py-16 text-gray-600">Loading configuration...</div>;
  }

  if (loadErrorMessage) {
    return (
      <div className="p-6">
        <div className="bg-red-50 border border-red-200 text-red-800 px-4 py-3 rounded-md text-sm mb-4">
          {loadErrorMessage}
        </div>
        <button
          onClick={fetchConfiguration}
          className="bg-blue-600 text-white px-4 py-2 rounded-md text-sm font-medium hover:bg-blue-700"
        >
          Retry
        </button>
      </div>
    );
  }

  return (
    <div className="p-6 max-w-5xl">
      <div className="mb-6">
        <h1 className="text-2xl font-bold text-gray-900">System Configuration</h1>
        <p className="text-sm text-gray-600 mt-1">
          Configure integrations, runner settings, and one-click PO-UAT runtime tests
        </p>
      </div>

      {saveErrorMessage && (
        <div className="mb-4 bg-red-50 border border-red-200 text-red-800 px-4 py-3 rounded-md text-sm">
          {saveErrorMessage}
        </div>
      )}

      <TabBar
        tabs={[...CONFIGURATION_TABS]}
        activeTabId={activeTabId}
        onTabChange={(tabId) => setActiveTabId(tabId as ConfigTabId)}
      />

      {activeTabId === 'servicenow' && (
        <ServiceNowTab
          initialConfig={adminConfig?.servicenow}
          isSaving={isSaving}
          onSave={handleSaveServiceNow}
        />
      )}
      {activeTabId === 'jira' && (
        <JiraTab
          initialConfig={adminConfig?.jira}
          isSaving={isSaving}
          onSave={handleSaveJira}
        />
      )}
      {activeTabId === 'runner' && (
        <RunnerTab
          initialConfig={adminConfig?.runner ?? DEFAULT_RUNNER_CONFIG}
          isSaving={isSaving}
          onSave={handleSaveRunner}
        />
      )}
      {activeTabId === 'test' && <TestTab />}
    </div>
  );
}
