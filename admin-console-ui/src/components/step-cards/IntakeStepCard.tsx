// IntakeStepCard — locked first pipeline step; configures ServiceNow connection and per-issue-type field selection.
// Global connection settings (URL, credentials, polling limits) are at the top.
// Issue types (Incident, Problem, Change Request, etc.) are configured as collapsible cards below.

import React, { useState } from 'react';
import type { ServiceNowConfig, ServiceNowIssueTypeConfig, ServiceNowFieldOption } from '../../types';
import { StepCardShell } from './StepCardShell';
import { DarkInput } from '../form/DarkInput';
import { InfoTip } from '../Tooltip';
import { getServiceNowFieldOptions } from '../../api/client';

const DEFAULT_ISSUE_TYPE: ServiceNowIssueTypeConfig = {
  issueTypeName: 'Incident',
  tableName: 'incident',
  pollQueryFilter: 'active=true',
  writebackReadyComment: 'DOR Met, proceed to dev',
  writebackReadyState: '2',
  selectedFields: [],
  displayFieldNames: [],
};

const DEFAULT_SERVICENOW: ServiceNowConfig = {
  instanceUrl: '',
  username: '',
  password: '',
  pollTicketLimit: 10,
  requestTimeoutSeconds: 20,
  webhookSecret: '',
  issueTypes: [],
};

const PREDEFINED_ISSUE_TYPES = [
  { name: 'Incident', tableName: 'incident' },
  { name: 'Problem', tableName: 'problem' },
  { name: 'Change Request', tableName: 'change_request' },
  { name: 'Service Request', tableName: 'sc_request' },
  { name: 'Enhancement', tableName: 'enhancement' },
  { name: 'Custom', tableName: '' },
] as const;

interface IntakeStepCardProps {
  servicenow: ServiceNowConfig | undefined;
  onChange: (config: ServiceNowConfig) => void;
  isExpanded: boolean;
  onToggleExpand: () => void;
  isSaving: boolean;
}

const labelCls = 'block text-xs font-medium text-gray-400 mb-1';
const inputCls = 'w-full px-3 py-2 rounded-lg text-sm bg-gray-900 border border-gray-700 text-gray-100 placeholder-gray-500 focus:outline-none focus:border-cyan-500 disabled:opacity-50';

function SnField({
  id, label, tip, value, onChange, type = 'text', min, max, placeholder, isSaving,
}: {
  id: string; label: string; tip?: string; value: string | number; onChange: (v: string) => void;
  type?: string; min?: number; max?: number; placeholder?: string; isSaving: boolean;
}) {
  return (
    <div>
      <label htmlFor={id} className={`${labelCls} flex items-center gap-1`}>
        {label}
        {tip && <InfoTip tip={tip} />}
      </label>
      <DarkInput
        id={id} type={type} value={value} min={min} max={max}
        placeholder={placeholder} disabled={isSaving}
        onChange={(e) => onChange(e.target.value)}
      />
    </div>
  );
}

interface IssueTypeCardProps {
  issueType: ServiceNowIssueTypeConfig;
  index: number;
  instanceUrl: string;
  isSaving: boolean;
  onChange: (updated: ServiceNowIssueTypeConfig) => void;
  onRemove: () => void;
}

function IssueTypeCard({ issueType, index, instanceUrl, isSaving, onChange, onRemove }: IssueTypeCardProps) {
  const [isExpanded, setIsExpanded] = useState(index === 0);
  const [snFields, setSnFields] = useState<ServiceNowFieldOption[]>([]);
  const [isLoadingFields, setIsLoadingFields] = useState(false);
  const [fieldLoadError, setFieldLoadError] = useState('');

  const set = (field: keyof ServiceNowIssueTypeConfig, value: unknown) => {
    onChange({ ...issueType, [field]: value });
  };

  const loadFields = async () => {
    setIsLoadingFields(true);
    setFieldLoadError('');
    try {
      const fields = await getServiceNowFieldOptions(issueType.tableName || undefined);
      setSnFields(fields);
      // Auto-check fields that match existing selectedFields; if none, pre-check defaults.
      if ((issueType.selectedFields ?? []).length === 0 && fields.length > 0) {
        const defaultNames = ['short_description', 'description'];
        const autoSelected = fields
          .filter(f => defaultNames.includes(f.fieldName))
          .map(f => ({ fieldName: f.fieldName, fieldLabel: f.fieldLabel }));
        const autoDisplay = autoSelected.length > 0 ? [autoSelected[0].fieldName] : [];
        onChange({ ...issueType, selectedFields: autoSelected, displayFieldNames: autoDisplay });
      }
    } catch {
      setFieldLoadError('Could not load fields — confirm ServiceNow credentials are saved and table name is correct.');
    } finally {
      setIsLoadingFields(false);
    }
  };

  const toggleSelectedField = (fieldName: string, fieldLabel: string) => {
    const already = (issueType.selectedFields ?? []).some(f => f.fieldName === fieldName);
    if (already) {
      onChange({
        ...issueType,
        selectedFields: (issueType.selectedFields ?? []).filter(f => f.fieldName !== fieldName),
        displayFieldNames: (issueType.displayFieldNames ?? []).filter(n => n !== fieldName),
      });
    } else {
      onChange({
        ...issueType,
        selectedFields: [...(issueType.selectedFields ?? []), { fieldName, fieldLabel }],
      });
    }
  };

  const toggleDisplayField = (fieldName: string) => {
    const inDisplay = (issueType.displayFieldNames ?? []).includes(fieldName);
    onChange({
      ...issueType,
      displayFieldNames: inDisplay
        ? (issueType.displayFieldNames ?? []).filter(n => n !== fieldName)
        : [...(issueType.displayFieldNames ?? []), fieldName],
    });
  };

  return (
    <div className="border border-gray-700 rounded-lg bg-gray-900/50">
      {/* Issue type card header */}
      <div className="flex items-center justify-between px-3 py-2 cursor-pointer select-none" onClick={() => setIsExpanded(e => !e)}>
        <div className="flex items-center gap-2">
          <span className="text-xs font-semibold text-gray-200">{issueType.issueTypeName || 'Unnamed'}</span>
          {issueType.tableName && (
            <span className="text-xs text-gray-500">(table: {issueType.tableName})</span>
          )}
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={(e) => { e.stopPropagation(); onRemove(); }}
            disabled={isSaving}
            className="text-xs px-2 py-0.5 rounded border border-rose-700 text-rose-400 hover:bg-rose-900/30 disabled:opacity-40 transition-colors"
          >
            Remove
          </button>
          <span className="text-gray-500 text-xs">{isExpanded ? '▲' : '▼'}</span>
        </div>
      </div>

      {/* Issue type card body */}
      {isExpanded && (
        <div className="px-3 pb-3 space-y-3 border-t border-gray-800 pt-3">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <SnField
              id={`it-${index}-name`} label="Issue Type Name"
              tip="The user-facing label for this issue type, e.g. Incident or Problem."
              value={issueType.issueTypeName} isSaving={isSaving}
              placeholder="Incident" onChange={(v) => set('issueTypeName', v)}
            />
            <SnField
              id={`it-${index}-table`} label="Table Name"
              tip="The ServiceNow API table name, e.g. incident or problem."
              value={issueType.tableName} isSaving={isSaving}
              placeholder="incident" onChange={(v) => set('tableName', v)}
            />
          </div>

          <SnField
            id={`it-${index}-filter`} label="Poll Filter"
            tip="Filters which tickets the AI looks at. 'active=true' means only open tickets."
            value={issueType.pollQueryFilter} isSaving={isSaving}
            placeholder="active=true" onChange={(v) => set('pollQueryFilter', v)}
          />

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <SnField
              id={`it-${index}-wb-comment`} label="Writeback comment"
              tip="The comment the AI adds to the ticket when it decides the ticket is ready for development."
              value={issueType.writebackReadyComment} isSaving={isSaving}
              onChange={(v) => set('writebackReadyComment', v)}
            />
            <SnField
              id={`it-${index}-wb-state`} label="Ready state code"
              tip="The ServiceNow status number for 'in progress'. Usually 2 for Incident."
              value={issueType.writebackReadyState} isSaving={isSaving}
              placeholder="2" onChange={(v) => set('writebackReadyState', v)}
            />
          </div>

          {/* Field selection */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <p className="text-xs font-medium text-gray-400 flex items-center gap-1">
                Field Selection
                <InfoTip tip="Choose which ServiceNow fields the AI reads. Check boxes to include a field; use 'Pipeline' to show its value in pipeline cards." />
              </p>
              <button
                type="button"
                onClick={() => void loadFields()}
                disabled={isLoadingFields || isSaving || !instanceUrl || !issueType.tableName}
                className="text-xs px-2.5 py-1 bg-gray-800 border border-gray-700 rounded-lg text-gray-300 hover:bg-gray-700 disabled:opacity-40 transition-colors"
              >
                {isLoadingFields ? 'Loading…' : 'Load fields from ServiceNow'}
              </button>
            </div>

            {fieldLoadError && (
              <p className="text-xs text-rose-400 bg-rose-400/10 border border-rose-400/20 px-3 py-2 rounded-lg">{fieldLoadError}</p>
            )}

            {snFields.length === 0 && !isLoadingFields && (
              <p className="text-xs text-gray-500 italic">
                Click &lsquo;Load fields from ServiceNow&rsquo; to see available fields and select which ones the AI reads.
              </p>
            )}

            {snFields.length > 0 && (
              <>
                <p className="text-xs text-emerald-400">
                  {snFields.length} fields loaded — check to include; toggle Pipeline to show in cards.
                </p>
                <div className="max-h-48 overflow-y-auto space-y-1 pr-1 border border-gray-800 rounded-lg p-2">
                  {snFields.map((opt) => {
                    const isChecked = (issueType.selectedFields ?? []).some(f => f.fieldName === opt.fieldName);
                    const isInPipeline = (issueType.displayFieldNames ?? []).includes(opt.fieldName);
                    return (
                      <div key={opt.fieldName} className="flex items-center gap-2 px-2 py-1 rounded hover:bg-gray-800 transition-colors">
                        <input
                          type="checkbox"
                          id={`it-${index}-sf-${opt.fieldName}`}
                          checked={isChecked}
                          onChange={() => toggleSelectedField(opt.fieldName, opt.fieldLabel)}
                          disabled={isSaving}
                          className="h-3.5 w-3.5 rounded border-gray-600 bg-gray-900 text-cyan-500 focus:ring-cyan-500 disabled:opacity-50"
                        />
                        <label htmlFor={`it-${index}-sf-${opt.fieldName}`} className="flex-1 text-sm text-gray-200 cursor-pointer select-none">
                          {opt.fieldLabel}
                          <span className="ml-1 text-xs text-gray-500">({opt.fieldName})</span>
                        </label>
                        {isChecked && (
                          <button
                            type="button"
                            onClick={() => toggleDisplayField(opt.fieldName)}
                            disabled={isSaving}
                            className={`text-xs px-1.5 py-0.5 rounded border transition-colors disabled:opacity-50 ${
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
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

export function IntakeStepCard({ servicenow, onChange, isExpanded, onToggleExpand, isSaving }: IntakeStepCardProps) {
  const cfg = servicenow ?? DEFAULT_SERVICENOW;
  const [showAddDropdown, setShowAddDropdown] = useState(false);
  const [customTableName, setCustomTableName] = useState('');
  const [pendingCustom, setPendingCustom] = useState(false);

  const setGlobal = (field: keyof Omit<ServiceNowConfig, 'issueTypes'>, raw: string) => {
    const numFields: (keyof ServiceNowConfig)[] = ['pollTicketLimit', 'requestTimeoutSeconds'];
    const value = numFields.includes(field) ? Number(raw) : raw;
    onChange({ ...cfg, [field]: value });
  };

  const addIssueType = (name: string, tableName: string) => {
    const newIssueType: ServiceNowIssueTypeConfig = {
      ...DEFAULT_ISSUE_TYPE,
      issueTypeName: name,
      tableName,
    };
    onChange({ ...cfg, issueTypes: [...(cfg.issueTypes ?? []), newIssueType] });
    setShowAddDropdown(false);
    setPendingCustom(false);
    setCustomTableName('');
  };

  const updateIssueType = (index: number, updated: ServiceNowIssueTypeConfig) => {
    const next = [...(cfg.issueTypes ?? [])];
    next[index] = updated;
    onChange({ ...cfg, issueTypes: next });
  };

  const removeIssueType = (index: number) => {
    const next = (cfg.issueTypes ?? []).filter((_, i) => i !== index);
    onChange({ ...cfg, issueTypes: next });
  };

  return (
    <StepCardShell
      stepId="intake" label="Intake" icon="⬇" isLocked={true}
      isEnabled={true} isExpanded={isExpanded} onToggleExpand={onToggleExpand}
    >
      <div className="space-y-4">
        {/* Global connection settings */}
        <div className="grid grid-cols-1 gap-4">
          <SnField id="sn-url" label="Instance URL"
            tip="The web address of your ServiceNow system — e.g. https://yourcompany.service-now.com."
            value={cfg.instanceUrl} isSaving={isSaving}
            placeholder="https://yourcompany.service-now.com" onChange={(v) => setGlobal('instanceUrl', v)} />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <SnField id="sn-username" label="Username"
            tip="The ServiceNow account the AI logs in as to read tickets. Use a dedicated service account if possible."
            value={cfg.username} isSaving={isSaving}
            placeholder="admin" onChange={(v) => setGlobal('username', v)} />
          <SnField id="sn-password" label="Password" type="password"
            tip="The password for that ServiceNow account. Stored encrypted — never shown back to you."
            value={cfg.password} isSaving={isSaving}
            placeholder={cfg.password === '***' ? 'Saved — enter new value to change' : ''}
            onChange={(v) => setGlobal('password', v)} />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <SnField id="sn-limit" label="Tickets per poll" type="number" min={1} max={100}
            tip="How many new tickets the AI picks up at once across all issue types. Start with 5–10 while testing."
            value={cfg.pollTicketLimit} isSaving={isSaving} onChange={(v) => setGlobal('pollTicketLimit', v)} />
          <SnField id="sn-timeout" label="Timeout (seconds)" type="number"
            tip="How long to wait for ServiceNow to respond. 20 seconds is fine for most setups."
            value={cfg.requestTimeoutSeconds} isSaving={isSaving} onChange={(v) => setGlobal('requestTimeoutSeconds', v)} />
        </div>

        <div className="grid grid-cols-1 gap-4">
          <SnField id="sn-webhook-secret" label="Webhook Secret"
            tip="A secret code that proves messages coming in are really from ServiceNow. Leave blank if not using webhooks."
            value={cfg.webhookSecret} isSaving={isSaving}
            placeholder="Leave blank if not using webhook push" onChange={(v) => setGlobal('webhookSecret', v)} />
        </div>

        {/* Issue types section */}
        <div className="pt-1 space-y-3">
          <div className="flex items-center justify-between">
            <p className="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center gap-1">
              Issue Types
              <InfoTip tip="Configure which ServiceNow issue types the AI monitors. Each type can have its own table, poll filter, field selection, and writeback settings." />
            </p>
            <div className="relative">
              <button
                type="button"
                onClick={() => setShowAddDropdown(d => !d)}
                disabled={isSaving}
                className="text-xs px-2.5 py-1 bg-cyan-600 hover:bg-cyan-500 rounded-lg text-white disabled:opacity-40 transition-colors"
              >
                + Add issue type
              </button>
              {showAddDropdown && (
                <div className="absolute right-0 mt-1 z-10 bg-gray-800 border border-gray-700 rounded-lg shadow-xl min-w-40 overflow-hidden">
                  {PREDEFINED_ISSUE_TYPES.map((preset) => (
                    <button
                      key={preset.name}
                      type="button"
                      onClick={() => {
                        if (preset.tableName === '') {
                          setPendingCustom(true);
                          setShowAddDropdown(false);
                        } else {
                          addIssueType(preset.name, preset.tableName);
                        }
                      }}
                      className="w-full text-left px-3 py-2 text-sm text-gray-200 hover:bg-gray-700 transition-colors"
                    >
                      {preset.name}
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* Custom issue type entry */}
          {pendingCustom && (
            <div className="flex items-center gap-2 p-2 bg-gray-800/50 border border-gray-700 rounded-lg">
              <input
                type="text"
                value={customTableName}
                onChange={(e) => setCustomTableName(e.target.value)}
                placeholder="table_name (e.g. u_custom_table)"
                className={inputCls + ' flex-1'}
              />
              <button
                type="button"
                onClick={() => addIssueType('Custom', customTableName.trim())}
                disabled={!customTableName.trim()}
                className="text-xs px-2.5 py-1.5 bg-cyan-600 hover:bg-cyan-500 rounded text-white disabled:opacity-40"
              >
                Add
              </button>
              <button
                type="button"
                onClick={() => { setPendingCustom(false); setCustomTableName(''); }}
                className="text-xs px-2.5 py-1.5 bg-gray-700 hover:bg-gray-600 rounded text-gray-300"
              >
                Cancel
              </button>
            </div>
          )}

          {(cfg.issueTypes ?? []).length === 0 && !pendingCustom && (
            <p className="text-xs text-gray-500 italic">
              No issue types configured. Click &lsquo;+ Add issue type&rsquo; to start monitoring ServiceNow records.
            </p>
          )}

          <div className="space-y-2">
            {(cfg.issueTypes ?? []).map((it, i) => (
              <IssueTypeCard
                key={i}
                issueType={it}
                index={i}
                instanceUrl={cfg.instanceUrl}
                isSaving={isSaving}
                onChange={(updated) => updateIssueType(i, updated)}
                onRemove={() => removeIssueType(i)}
              />
            ))}
          </div>
        </div>
      </div>
    </StepCardShell>
  );
}
