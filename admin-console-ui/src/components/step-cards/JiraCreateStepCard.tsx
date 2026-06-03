// JiraCreateStepCard — optional step that creates a Jira issue from the ticket.

import React, { useState } from 'react';
import type { JiraConfig, JiraFieldConfig, JiraFieldOption, JiraFieldValueSource } from '../../types';
import { getJiraFieldOptions } from '../../api/client';
import { StepCardShell } from './StepCardShell';
import { DarkInput } from '../form/DarkInput';
import { DarkSelect } from '../form/DarkSelect';

export const DEFAULT_JIRA: JiraConfig = {
  baseUrl: '',
  username: '',
  apiToken: '',
  projectKey: 'SDLC',
  defaultIssueType: 'Story',
  defaultPriority: 'Medium',
  apiVersion: '3',
  autoLabels: ['dbai-poc'],
  fieldConfigs: [],
};

interface JiraCreateStepCardProps {
  jira: JiraConfig | undefined;
  onChange: (config: JiraConfig) => void;
  isEnabled: boolean;
  onToggle: (enabled: boolean) => void;
  canMoveUp: boolean;
  canMoveDown: boolean;
  onMoveUp: () => void;
  onMoveDown: () => void;
  onRemove: () => void;
  isExpanded: boolean;
  onToggleExpand: () => void;
  isSaving: boolean;
  snowFields?: { fieldName: string; fieldLabel: string }[];
}

const labelCls = 'block text-xs font-medium text-gray-400 mb-1';

/** Build the default JiraFieldConfig for a discovered field. */
function buildDefaultFieldConfig(fieldKey: string, defaultPriority: string): JiraFieldConfig | null {
  if (fieldKey === 'summary') {
    return { fieldKey, fieldLabel: 'Summary', valueSource: 'ai_generated', fixedValue: '', snowFieldName: '', isRequired: true };
  }
  if (fieldKey === 'description') {
    return { fieldKey, fieldLabel: 'Description', valueSource: 'ai_generated', fixedValue: '', snowFieldName: '', isRequired: false };
  }
  if (fieldKey === 'priority') {
    return { fieldKey, fieldLabel: 'Priority', valueSource: 'fixed', fixedValue: defaultPriority || 'Medium', snowFieldName: '', isRequired: false };
  }
  if (fieldKey === 'issuetype' || fieldKey === 'project') {
    // Handled at the issue level — skip
    return null;
  }
  return null; // Not pre-configured
}

/** Merge newly loaded fields with any existing fieldConfigs from cfg. */
function mergeFieldConfigs(
  loadedFields: JiraFieldOption[],
  existingConfigs: JiraFieldConfig[],
  defaultPriority: string,
): JiraFieldConfig[] {
  const existingByKey = new Map(existingConfigs.map((fc) => [fc.fieldKey, fc]));
  const result: JiraFieldConfig[] = [];
  for (const field of loadedFields) {
    if (existingByKey.has(field.fieldKey)) {
      result.push(existingByKey.get(field.fieldKey)!);
    } else {
      const def = buildDefaultFieldConfig(field.fieldKey, defaultPriority);
      if (def) {
        result.push({ ...def, fieldLabel: field.fieldLabel, isRequired: field.isRequired });
      }
    }
  }
  return result;
}

export function JiraCreateStepCard({
  jira, onChange, isEnabled, onToggle, canMoveUp, canMoveDown, onMoveUp, onMoveDown, onRemove,
  isExpanded, onToggleExpand, isSaving, snowFields = [],
}: JiraCreateStepCardProps) {
  const cfg = jira ?? DEFAULT_JIRA;
  const set = (f: keyof JiraConfig, value: string) => onChange({ ...cfg, [f]: value });

  const [jiraFields, setJiraFields] = useState<JiraFieldOption[]>([]);
  const [isLoadingFields, setIsLoadingFields] = useState(false);
  const [fieldLoadError, setFieldLoadError] = useState('');

  const handleLoadFields = async () => {
    if (!cfg.projectKey || !cfg.defaultIssueType) return;
    setIsLoadingFields(true);
    setFieldLoadError('');
    try {
      const loaded = await getJiraFieldOptions(cfg.projectKey, cfg.defaultIssueType, {
        baseUrl: cfg.baseUrl,
        username: cfg.username,
        apiToken: cfg.apiToken,
      });
      setJiraFields(loaded);
      // Auto-populate fieldConfigs with defaults for any field not already configured.
      const merged = mergeFieldConfigs(loaded, cfg.fieldConfigs ?? [], cfg.defaultPriority);
      onChange({ ...cfg, fieldConfigs: merged });
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err);
      setFieldLoadError(`Failed to load fields: ${msg}`);
    } finally {
      setIsLoadingFields(false);
    }
  };

  const updateFieldConfig = (fieldKey: string, patch: Partial<JiraFieldConfig>) => {
    const existing = cfg.fieldConfigs ?? [];
    const idx = existing.findIndex((fc) => fc.fieldKey === fieldKey);
    if (idx >= 0) {
      const updated = [...existing];
      updated[idx] = { ...updated[idx], ...patch };
      onChange({ ...cfg, fieldConfigs: updated });
    } else {
      // Add a new entry for this field.
      const field = jiraFields.find((f) => f.fieldKey === fieldKey);
      onChange({
        ...cfg,
        fieldConfigs: [
          ...existing,
          {
            fieldKey,
            fieldLabel: field?.fieldLabel ?? fieldKey,
            valueSource: 'fixed' as JiraFieldValueSource,
            fixedValue: '',
            snowFieldName: '',
            isRequired: field?.isRequired ?? false,
            ...patch,
          },
        ],
      });
    }
  };

  const getFieldConfig = (fieldKey: string): JiraFieldConfig | undefined =>
    (cfg.fieldConfigs ?? []).find((fc) => fc.fieldKey === fieldKey);

  // Visible fields list: union of loaded fields and already-configured fields.
  const configuredKeys = new Set((cfg.fieldConfigs ?? []).map((fc) => fc.fieldKey));
  const visibleFields: JiraFieldOption[] = jiraFields.length > 0
    ? jiraFields
    : Array.from(configuredKeys).map((k) => {
        const fc = getFieldConfig(k)!;
        return { fieldKey: k, fieldLabel: fc.fieldLabel, isRequired: fc.isRequired, fieldType: 'string' };
      });

  return (
    <StepCardShell
      stepId="jira_create" label="Jira Create" icon="◈" isLocked={false}
      isEnabled={isEnabled} onToggle={onToggle} isExpanded={isExpanded}
      onToggleExpand={onToggleExpand} canMoveUp={canMoveUp} canMoveDown={canMoveDown}
      onMoveUp={onMoveUp} onMoveDown={onMoveDown} onRemove={onRemove}
    >
      <div className="space-y-4">
        {/* Connection inputs */}
        <div>
          <label htmlFor="jira-url" className={labelCls}>Jira Base URL</label>
          <DarkInput id="jira-url" type="url" value={cfg.baseUrl} disabled={isSaving}
            placeholder="https://yourorg.atlassian.net" onChange={(e) => set('baseUrl', e.target.value)} />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label htmlFor="jira-username" className={labelCls}>Username</label>
            <DarkInput id="jira-username" value={cfg.username} disabled={isSaving}
              placeholder="your@email.com" onChange={(e) => set('username', e.target.value)} />
          </div>
          <div>
            <label htmlFor="jira-token" className={labelCls}>API Token</label>
            <DarkInput id="jira-token" type="password" value={cfg.apiToken} disabled={isSaving}
              placeholder={cfg.apiToken === '***' ? 'Saved — enter new value to change' : ''}
              onChange={(e) => set('apiToken', e.target.value)} />
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label htmlFor="jira-project" className={labelCls}>Project Key</label>
            <DarkInput id="jira-project" value={cfg.projectKey} disabled={isSaving}
              placeholder="SDLC" onChange={(e) => set('projectKey', e.target.value)} />
          </div>
          <div>
            <label htmlFor="jira-api-version" className={labelCls}>API Version</label>
            <DarkSelect id="jira-api-version" value={cfg.apiVersion} disabled={isSaving}
              onChange={(e) => set('apiVersion', e.target.value)}>
              <option value="2">2</option>
              <option value="3">3</option>
            </DarkSelect>
          </div>
        </div>

        {/* Issue Type + Load Fields button */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-end">
          <div>
            <label htmlFor="jira-issue-type" className={labelCls}>Issue Type</label>
            <DarkSelect id="jira-issue-type" value={cfg.defaultIssueType} disabled={isSaving}
              onChange={(e) => set('defaultIssueType', e.target.value)}>
              <option>Story</option>
              <option>Bug</option>
              <option>Task</option>
              <option>Epic</option>
            </DarkSelect>
          </div>
          <div>
            <button
              type="button"
              disabled={isSaving || isLoadingFields || !cfg.projectKey || !cfg.defaultIssueType}
              onClick={() => void handleLoadFields()}
              className="w-full px-3 py-2 text-xs font-medium rounded-lg border border-indigo-500 text-indigo-400 hover:bg-indigo-500/10 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
            >
              {isLoadingFields ? 'Loading…' : 'Load fields from Jira'}
            </button>
          </div>
        </div>

        {/* Field load error */}
        {fieldLoadError && (
          <p className="text-xs text-red-400 bg-red-900/20 border border-red-700/30 rounded-lg px-3 py-2">
            {fieldLoadError}
          </p>
        )}

        {/* Per-field configuration */}
        {visibleFields.length > 0 && (
          <div className="space-y-3">
            <p className="text-xs font-semibold text-gray-400 uppercase tracking-wide">Field Configuration</p>
            {visibleFields.map((field) => {
              const fc = getFieldConfig(field.fieldKey);
              const source: JiraFieldValueSource = fc?.valueSource ?? 'fixed';
              return (
                <div key={field.fieldKey} className="bg-gray-800/40 border border-gray-700 rounded-lg p-3 space-y-2">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-medium text-gray-200">{field.fieldLabel}</span>
                    {field.isRequired && (
                      <span className="text-xs font-bold text-red-400 bg-red-900/20 border border-red-700/30 rounded px-1">required</span>
                    )}
                    <span className="text-xs text-gray-500 font-mono">{field.fieldKey}</span>
                  </div>

                  {/* Source selector */}
                  <div className="flex gap-1">
                    {(['fixed', 'snow_field', 'ai_generated'] as JiraFieldValueSource[]).map((src) => (
                      <button
                        key={src}
                        type="button"
                        disabled={isSaving}
                        onClick={() => updateFieldConfig(field.fieldKey, { valueSource: src })}
                        className={`px-2 py-1 text-xs rounded font-medium transition-colors ${
                          source === src
                            ? 'bg-indigo-600 text-white'
                            : 'bg-gray-700 text-gray-400 hover:bg-gray-600'
                        }`}
                      >
                        {src === 'fixed' ? 'Fixed' : src === 'snow_field' ? 'From SNow' : 'AI decides'}
                      </button>
                    ))}
                  </div>

                  {/* Source-specific input */}
                  {source === 'fixed' && (
                    <DarkInput
                      value={fc?.fixedValue ?? ''}
                      placeholder={`Fixed value for ${field.fieldLabel}`}
                      disabled={isSaving}
                      onChange={(e) => updateFieldConfig(field.fieldKey, { fixedValue: e.target.value })}
                    />
                  )}
                  {source === 'snow_field' && (
                    <DarkSelect
                      value={fc?.snowFieldName ?? ''}
                      disabled={isSaving}
                      onChange={(e) => updateFieldConfig(field.fieldKey, { snowFieldName: e.target.value })}
                    >
                      <option value="">— pick a ServiceNow field —</option>
                      {snowFields.map((sf) => (
                        <option key={sf.fieldName} value={sf.fieldName}>{sf.fieldLabel}</option>
                      ))}
                    </DarkSelect>
                  )}
                  {source === 'ai_generated' && (
                    <div className="text-xs text-gray-500 bg-gray-700/30 rounded px-2 py-1 italic">
                      AI will generate this from ticket context
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </StepCardShell>
  );
}
