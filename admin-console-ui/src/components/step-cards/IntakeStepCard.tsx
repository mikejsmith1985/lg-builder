// IntakeStepCard — locked first pipeline step; configures ServiceNow connection and field selection.
// Users pick fields from a live ServiceNow field list via checkboxes — no manual API name typing.

import React, { useState } from 'react';
import type { ServiceNowConfig, ServiceNowFieldOption } from '../../types';
import { StepCardShell } from './StepCardShell';
import { DarkInput } from '../form/DarkInput';
import { InfoTip } from '../Tooltip';
import { getServiceNowFieldOptions } from '../../api/client';

const DEFAULT_SERVICENOW: ServiceNowConfig = {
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

export function IntakeStepCard({ servicenow, onChange, isExpanded, onToggleExpand, isSaving }: IntakeStepCardProps) {
  const cfg = servicenow ?? DEFAULT_SERVICENOW;
  const [snFields, setSnFields] = useState<ServiceNowFieldOption[]>([]);
  const [isLoadingFields, setIsLoadingFields] = useState(false);
  const [fieldLoadError, setFieldLoadError] = useState('');

  const set = (field: keyof ServiceNowConfig, raw: string) => {
    const numFields: (keyof ServiceNowConfig)[] = ['pollTicketLimit', 'requestTimeoutSeconds'];
    const value = numFields.includes(field) ? Number(raw) : raw;
    onChange({ ...cfg, [field]: value });
  };

  const loadFields = async () => {
    setIsLoadingFields(true);
    setFieldLoadError('');
    try {
      const fields = await getServiceNowFieldOptions();
      setSnFields(fields);
      // Auto-check fields that match existing selectedFields; if none, pre-check defaults.
      if ((cfg.selectedFields ?? []).length === 0 && fields.length > 0) {
        const defaultNames = ['short_description', 'description'];
        const autoSelected = fields
          .filter(f => defaultNames.includes(f.fieldName))
          .map(f => ({ fieldName: f.fieldName, fieldLabel: f.fieldLabel }));
        const autoDisplay = autoSelected.length > 0 ? [autoSelected[0].fieldName] : [];
        onChange({ ...cfg, selectedFields: autoSelected, displayFieldNames: autoDisplay });
      }
    } catch {
      setFieldLoadError('Could not load fields — confirm ServiceNow credentials are saved and connection is tested.');
    } finally {
      setIsLoadingFields(false);
    }
  };

  const toggleSelectedField = (fieldName: string, fieldLabel: string) => {
    const already = (cfg.selectedFields ?? []).some(f => f.fieldName === fieldName);
    if (already) {
      onChange({
        ...cfg,
        selectedFields: (cfg.selectedFields ?? []).filter(f => f.fieldName !== fieldName),
        displayFieldNames: (cfg.displayFieldNames ?? []).filter(n => n !== fieldName),
      });
    } else {
      onChange({
        ...cfg,
        selectedFields: [...(cfg.selectedFields ?? []), { fieldName, fieldLabel }],
      });
    }
  };

  const toggleDisplayField = (fieldName: string) => {
    const inDisplay = (cfg.displayFieldNames ?? []).includes(fieldName);
    onChange({
      ...cfg,
      displayFieldNames: inDisplay
        ? (cfg.displayFieldNames ?? []).filter(n => n !== fieldName)
        : [...(cfg.displayFieldNames ?? []), fieldName],
    });
  };

  return (
    <StepCardShell
      stepId="intake" label="Intake" icon="⬇" isLocked={true}
      isEnabled={true} isExpanded={isExpanded} onToggleExpand={onToggleExpand}
    >
      <div className="space-y-4">
        {/* Connection */}
        <div className="grid grid-cols-1 gap-4">
          <SnField id="sn-url" label="Instance URL"
            tip="The web address of your ServiceNow system — e.g. https://yourcompany.service-now.com."
            value={cfg.instanceUrl} isSaving={isSaving}
            placeholder="https://yourcompany.service-now.com" onChange={(v) => set('instanceUrl', v)} />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <SnField id="sn-username" label="Username"
            tip="The ServiceNow account the AI logs in as to read tickets. Use a dedicated service account if possible."
            value={cfg.username} isSaving={isSaving}
            placeholder="admin" onChange={(v) => set('username', v)} />
          <SnField id="sn-password" label="Password" type="password"
            tip="The password for that ServiceNow account. Stored encrypted — never shown back to you."
            value={cfg.password} isSaving={isSaving}
            placeholder={cfg.password === '***' ? 'Saved — enter new value to change' : ''}
            onChange={(v) => set('password', v)} />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <SnField id="sn-table" label="ServiceNow Table"
            tip="Which list of records the AI watches. 'incident' is standard for IT support tickets."
            value={cfg.tableName} isSaving={isSaving}
            placeholder="incident" onChange={(v) => set('tableName', v)} />
          <SnField id="sn-filter" label="Poll Filter"
            tip="Filters which tickets the AI looks at. 'active=true' means only open tickets."
            value={cfg.pollQueryFilter} isSaving={isSaving}
            placeholder="active=true" onChange={(v) => set('pollQueryFilter', v)} />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <SnField id="sn-limit" label="Tickets per poll" type="number" min={1} max={100}
            tip="How many new tickets the AI picks up at once. Start with 5–10 while testing."
            value={cfg.pollTicketLimit} isSaving={isSaving} onChange={(v) => set('pollTicketLimit', v)} />
          <SnField id="sn-timeout" label="Timeout (seconds)" type="number"
            tip="How long to wait for ServiceNow to respond. 20 seconds is fine for most setups."
            value={cfg.requestTimeoutSeconds} isSaving={isSaving} onChange={(v) => set('requestTimeoutSeconds', v)} />
        </div>

        {/* Field selection */}
        <div className="pt-1 space-y-3">
          <div className="flex items-center justify-between">
            <p className="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center gap-1">
              Field Selection
              <InfoTip tip="Choose which ServiceNow fields the AI reads. Check boxes to include a field; use 'Pipeline' to show its value in pipeline cards." />
            </p>
            <button
              type="button"
              onClick={() => void loadFields()}
              disabled={isLoadingFields || isSaving || !cfg.instanceUrl}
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
              Click &lsquo;Load fields from ServiceNow&rsquo; to see your available fields and select which ones the AI reads.
            </p>
          )}

          {snFields.length > 0 && (
            <>
              <p className="text-xs text-emerald-400">
                {snFields.length} fields loaded — check to include; toggle Pipeline to show in cards.
              </p>
              <div className="max-h-64 overflow-y-auto space-y-1 pr-1 border border-gray-800 rounded-lg p-2">
                {snFields.map((opt) => {
                  const isChecked = (cfg.selectedFields ?? []).some(f => f.fieldName === opt.fieldName);
                  const isInPipeline = (cfg.displayFieldNames ?? []).includes(opt.fieldName);
                  return (
                    <div key={opt.fieldName} className="flex items-center gap-2 px-2 py-1 rounded hover:bg-gray-800 transition-colors">
                      <input
                        type="checkbox"
                        id={`sf-${opt.fieldName}`}
                        checked={isChecked}
                        onChange={() => toggleSelectedField(opt.fieldName, opt.fieldLabel)}
                        disabled={isSaving}
                        className="h-3.5 w-3.5 rounded border-gray-600 bg-gray-900 text-cyan-500 focus:ring-cyan-500 disabled:opacity-50"
                      />
                      <label htmlFor={`sf-${opt.fieldName}`} className="flex-1 text-sm text-gray-200 cursor-pointer select-none">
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

        {/* Writeback */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <SnField id="sn-wb-comment" label="Writeback comment"
            tip="The comment the AI adds to the ticket when it decides the ticket is ready for development."
            value={cfg.writebackReadyComment}
            isSaving={isSaving} onChange={(v) => set('writebackReadyComment', v)} />
          <SnField id="sn-wb-state" label="Ready state code"
            tip="The ServiceNow status number for 'in progress'. Usually 2 for Incident."
            value={cfg.writebackReadyState}
            isSaving={isSaving} placeholder="2" onChange={(v) => set('writebackReadyState', v)} />
        </div>
      </div>
    </StepCardShell>
  );
}
