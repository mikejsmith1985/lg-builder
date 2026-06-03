// IntakeStepCard — locked first pipeline step; configures ServiceNow connection and field mappings.
// Field mapping dropdowns are populated live from ServiceNow when credentials are saved.
// Operators can add unlimited additional fields beyond the three standard ones.

import React, { useState } from 'react';
import type { ServiceNowConfig, ServiceNowFieldOption, ServiceNowAdditionalField } from '../../types';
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
  fieldTitle: 'short_description',
  fieldDescription: 'description',
  fieldRequesterRole: 'u_requester_role',
  writebackReadyComment: 'DOR Met, proceed to dev',
  writebackReadyState: '2',
  webhookSecret: '',
  additionalFields: [],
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

/** A field mapping row: dropdown (when fields loaded) or text fallback */
function FieldSelect({
  id, label, tip, value, fields, onChange, isSaving,
}: {
  id: string; label: string; tip?: string; value: string;
  fields: ServiceNowFieldOption[]; onChange: (v: string) => void; isSaving: boolean;
}) {
  if (fields.length > 0) {
    return (
      <div>
        <label htmlFor={id} className={`${labelCls} flex items-center gap-1`}>
          {label}
          {tip && <InfoTip tip={tip} />}
        </label>
        <select
          id={id}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          disabled={isSaving}
          className={inputCls}
        >
          <option value="">— select a field —</option>
          {fields.map((f) => (
            <option key={f.fieldName} value={f.fieldName}>
              {f.fieldLabel} ({f.fieldName})
            </option>
          ))}
        </select>
      </div>
    );
  }
  return (
    <SnField id={id} label={label} tip={tip} value={value} onChange={onChange} isSaving={isSaving} />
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
    } catch {
      setFieldLoadError('Could not load fields — confirm ServiceNow credentials are saved and connection is tested.');
    } finally {
      setIsLoadingFields(false);
    }
  };

  const addCustomField = () => {
    onChange({
      ...cfg,
      additionalFields: [...(cfg.additionalFields ?? []), { fieldName: '', displayLabel: '' }],
    });
  };

  const updateCustomField = (index: number, patch: Partial<ServiceNowAdditionalField>) => {
    const updated = (cfg.additionalFields ?? []).map((f, i) => i === index ? { ...f, ...patch } : f);
    onChange({ ...cfg, additionalFields: updated });
  };

  const removeCustomField = (index: number) => {
    onChange({ ...cfg, additionalFields: (cfg.additionalFields ?? []).filter((_, i) => i !== index) });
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

        {/* Field mapping */}
        <div className="pt-1 space-y-3">
          <div className="flex items-center justify-between">
            <p className="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center gap-1">
              Field Mapping
              <InfoTip tip="Maps ServiceNow API field names to their roles in the workflow. Click 'Load fields' to get a dropdown of all available fields from your table — or type the field name directly." />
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
          {snFields.length > 0 && (
            <p className="text-xs text-emerald-400">✓ {snFields.length} fields loaded — select from dropdown below</p>
          )}

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <FieldSelect id="sn-field-title" label="Title field"
              tip="The ServiceNow field that holds the ticket title. Almost always 'short_description'."
              value={cfg.fieldTitle} fields={snFields} isSaving={isSaving} onChange={(v) => set('fieldTitle', v)} />
            <FieldSelect id="sn-field-desc" label="Description field"
              tip="The field with the full description. Almost always 'description'."
              value={cfg.fieldDescription} fields={snFields} isSaving={isSaving} onChange={(v) => set('fieldDescription', v)} />
            <FieldSelect id="sn-field-role" label="Requester role field"
              tip="A field that identifies what kind of person raised this ticket (developer, PM, etc.). Usually a custom field."
              value={cfg.fieldRequesterRole} fields={snFields} isSaving={isSaving} onChange={(v) => set('fieldRequesterRole', v)} />
          </div>

          {/* Additional custom fields */}
          <div className="space-y-2">
            <p className="text-xs font-medium text-gray-500 flex items-center gap-1">
              Additional fields
              <InfoTip tip="Add any extra ServiceNow fields you want the AI to see — link fields, priority, impact, custom fields, etc. The display label is what the AI sees in its context." />
            </p>

            {(cfg.additionalFields ?? []).map((field, index) => (
              <div key={index} className="flex items-start gap-2">
                <div className="flex-1 grid grid-cols-2 gap-2">
                  {snFields.length > 0 ? (
                    <select
                      value={field.fieldName}
                      onChange={(e) => updateCustomField(index, { fieldName: e.target.value })}
                      disabled={isSaving}
                      className={inputCls}
                      aria-label="Field name"
                    >
                      <option value="">— field name —</option>
                      {snFields.map((f) => (
                        <option key={f.fieldName} value={f.fieldName}>
                          {f.fieldLabel} ({f.fieldName})
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      type="text"
                      value={field.fieldName}
                      onChange={(e) => updateCustomField(index, { fieldName: e.target.value })}
                      disabled={isSaving}
                      placeholder="api_field_name"
                      className={inputCls}
                      aria-label="Field API name"
                    />
                  )}
                  <input
                    type="text"
                    value={field.displayLabel}
                    onChange={(e) => updateCustomField(index, { displayLabel: e.target.value })}
                    disabled={isSaving}
                    placeholder="Display label (e.g. Link)"
                    className={inputCls}
                    aria-label="Display label"
                  />
                </div>
                <button
                  type="button"
                  onClick={() => removeCustomField(index)}
                  disabled={isSaving}
                  className="text-xs px-2 py-2 text-rose-400 hover:text-rose-300 hover:bg-rose-400/10 rounded-lg transition-colors disabled:opacity-50"
                  aria-label="Remove field"
                >
                  ✕
                </button>
              </div>
            ))}

            <button
              type="button"
              onClick={addCustomField}
              disabled={isSaving}
              className="text-xs px-3 py-1.5 border border-dashed border-gray-700 text-gray-400 rounded-lg hover:border-cyan-500/50 hover:text-cyan-400 transition-colors disabled:opacity-50"
            >
              + Add field
            </button>
          </div>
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
