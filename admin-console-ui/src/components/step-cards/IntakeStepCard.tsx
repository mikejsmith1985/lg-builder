// IntakeStepCard — locked first pipeline step; configures ServiceNow connection and field mappings.

import React from 'react';
import type { ServiceNowConfig } from '../../types';
import { StepCardShell } from './StepCardShell';
import { DarkInput } from '../form/DarkInput';
import { InfoTip } from '../Tooltip';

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
};

interface IntakeStepCardProps {
  servicenow: ServiceNowConfig | undefined;
  onChange: (config: ServiceNowConfig) => void;
  isExpanded: boolean;
  onToggleExpand: () => void;
  isSaving: boolean;
}

const labelCls = 'block text-xs font-medium text-gray-400 mb-1';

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
  const set = (field: keyof ServiceNowConfig, raw: string) => {
    const numFields: (keyof ServiceNowConfig)[] = ['pollTicketLimit', 'requestTimeoutSeconds'];
    const value = numFields.includes(field) ? Number(raw) : raw;
    onChange({ ...cfg, [field]: value });
  };

  return (
    <StepCardShell
      stepId="intake" label="Intake" icon="⬇" isLocked={true}
      isEnabled={true} isExpanded={isExpanded} onToggleExpand={onToggleExpand}
    >
      <div className="space-y-4">
        <div className="grid grid-cols-1 gap-4">
          <SnField id="sn-url" label="Instance URL"
            tip="The web address of your ServiceNow system — e.g. https://yourcompany.service-now.com. Copy it from your browser when you're logged into ServiceNow."
            value={cfg.instanceUrl} isSaving={isSaving}
            placeholder="https://yourcompany.service-now.com" onChange={(v) => set('instanceUrl', v)} />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <SnField id="sn-username" label="Username"
            tip="The ServiceNow account the AI logs in as to read tickets. Use a dedicated service account if you have one, not your personal login."
            value={cfg.username} isSaving={isSaving}
            placeholder="admin" onChange={(v) => set('username', v)} />
          <SnField id="sn-password" label="Password" type="password"
            tip="The password for that ServiceNow account. It is stored encrypted — never shown back to you."
            value={cfg.password} isSaving={isSaving}
            placeholder={cfg.password === '***' ? 'Saved — enter new value to change' : ''}
            onChange={(v) => set('password', v)} />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <SnField id="sn-table" label="ServiceNow Table"
            tip="Which list of records the AI watches for new work. 'incident' is the standard choice for IT support tickets. Change this only if your team uses a custom table."
            value={cfg.tableName} isSaving={isSaving}
            placeholder="incident" onChange={(v) => set('tableName', v)} />
          <SnField id="sn-filter" label="Poll Filter"
            tip="A filter so the AI only looks at relevant tickets. 'active=true' means only open, unresolved tickets. Add more conditions like 'category=software' to narrow it down."
            value={cfg.pollQueryFilter} isSaving={isSaving}
            placeholder="active=true" onChange={(v) => set('pollQueryFilter', v)} />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <SnField id="sn-limit" label="Tickets per poll" type="number" min={1} max={100}
            tip="How many new tickets the AI picks up in one go. Start with 5–10 while testing; increase once everything is running smoothly."
            value={cfg.pollTicketLimit} isSaving={isSaving} onChange={(v) => set('pollTicketLimit', v)} />
          <SnField id="sn-timeout" label="Timeout (seconds)" type="number"
            tip="How long to wait for ServiceNow to respond before giving up. 20 seconds is fine for most setups. Increase if you're on a slow network."
            value={cfg.requestTimeoutSeconds} isSaving={isSaving} onChange={(v) => set('requestTimeoutSeconds', v)} />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <SnField id="sn-field-title" label="Title field"
            tip="The ServiceNow field that holds the ticket title. Almost always 'short_description' — only change this if your team uses a custom field."
            value={cfg.fieldTitle} isSaving={isSaving}
            placeholder="short_description" onChange={(v) => set('fieldTitle', v)} />
          <SnField id="sn-field-desc" label="Description field"
            tip="The field with the full description of what the ticket is asking for. Almost always 'description'."
            value={cfg.fieldDescription} isSaving={isSaving}
            placeholder="description" onChange={(v) => set('fieldDescription', v)} />
          <SnField id="sn-field-role" label="Requester role field"
            tip="A field that tells the AI what kind of person raised this ticket (developer, product manager, etc.). This is usually a custom field your team added."
            value={cfg.fieldRequesterRole}
            isSaving={isSaving} placeholder="u_requester_role" onChange={(v) => set('fieldRequesterRole', v)} />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <SnField id="sn-wb-comment" label="Writeback comment"
            tip="The comment the AI adds to the ServiceNow ticket when it decides the ticket is ready for development. The requester will see this."
            value={cfg.writebackReadyComment}
            isSaving={isSaving} onChange={(v) => set('writebackReadyComment', v)} />
          <SnField id="sn-wb-state" label="Ready state code"
            tip="The number ServiceNow uses for the 'in progress' status. Usually 2 for Incident. Check your ServiceNow workflow states if you're unsure."
            value={cfg.writebackReadyState}
            isSaving={isSaving} placeholder="2" onChange={(v) => set('writebackReadyState', v)} />
        </div>
      </div>
    </StepCardShell>
  );
}
