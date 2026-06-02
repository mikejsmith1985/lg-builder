// IntakeStepCard — locked first pipeline step; configures ServiceNow connection and field mappings.

import React from 'react';
import type { ServiceNowConfig } from '../../types';
import { StepCardShell } from './StepCardShell';
import { DarkInput } from '../form/DarkInput';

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
  id, label, value, onChange, type = 'text', min, max, placeholder, isSaving,
}: {
  id: string; label: string; value: string | number; onChange: (v: string) => void;
  type?: string; min?: number; max?: number; placeholder?: string; isSaving: boolean;
}) {
  return (
    <div>
      <label htmlFor={id} className={labelCls}>{label}</label>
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
          <SnField id="sn-url" label="Instance URL" value={cfg.instanceUrl} isSaving={isSaving}
            placeholder="https://yourcompany.service-now.com" onChange={(v) => set('instanceUrl', v)} />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <SnField id="sn-username" label="Username" value={cfg.username} isSaving={isSaving}
            placeholder="admin" onChange={(v) => set('username', v)} />
          <SnField id="sn-password" label="Password" type="password" value={cfg.password} isSaving={isSaving}
            placeholder={cfg.password === '***' ? 'Saved — enter new value to change' : ''}
            onChange={(v) => set('password', v)} />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <SnField id="sn-table" label="ServiceNow Table" value={cfg.tableName} isSaving={isSaving}
            placeholder="incident" onChange={(v) => set('tableName', v)} />
          <SnField id="sn-filter" label="Poll Query Filter" value={cfg.pollQueryFilter} isSaving={isSaving}
            placeholder="active=true" onChange={(v) => set('pollQueryFilter', v)} />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <SnField id="sn-limit" label="Poll Ticket Limit" type="number" min={1} max={100}
            value={cfg.pollTicketLimit} isSaving={isSaving} onChange={(v) => set('pollTicketLimit', v)} />
          <SnField id="sn-timeout" label="Request Timeout Seconds" type="number"
            value={cfg.requestTimeoutSeconds} isSaving={isSaving} onChange={(v) => set('requestTimeoutSeconds', v)} />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <SnField id="sn-field-title" label="Title field name" value={cfg.fieldTitle} isSaving={isSaving}
            placeholder="short_description" onChange={(v) => set('fieldTitle', v)} />
          <SnField id="sn-field-desc" label="Description field name" value={cfg.fieldDescription} isSaving={isSaving}
            placeholder="description" onChange={(v) => set('fieldDescription', v)} />
          <SnField id="sn-field-role" label="Requester role field name" value={cfg.fieldRequesterRole}
            isSaving={isSaving} placeholder="u_requester_role" onChange={(v) => set('fieldRequesterRole', v)} />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <SnField id="sn-wb-comment" label="Writeback Ready Comment" value={cfg.writebackReadyComment}
            isSaving={isSaving} onChange={(v) => set('writebackReadyComment', v)} />
          <SnField id="sn-wb-state" label="Ready state code" value={cfg.writebackReadyState}
            isSaving={isSaving} placeholder="2" onChange={(v) => set('writebackReadyState', v)} />
        </div>
      </div>
    </StepCardShell>
  );
}
