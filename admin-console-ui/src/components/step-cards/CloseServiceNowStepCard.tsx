// CloseServiceNowStepCard — the deferred "Close ServiceNow Ticket" step.
//
// Unlike the other optional steps this one does not run inside the intake pipeline. When
// added to a workflow it tells the system: once the Jira issue this workflow created reaches
// a "done" status, close the originating ServiceNow ticket. The author configures that in
// plain language here; the trigger machinery behind it is hidden.

import React, { useState } from 'react';
import type { ServiceNowCloseConfig } from '../../types';
import { StepCardShell } from './StepCardShell';
import { DarkInput } from '../form/DarkInput';

interface CloseServiceNowStepCardProps {
  config: ServiceNowCloseConfig;
  onChange: (config: ServiceNowCloseConfig) => void;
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
}

const labelCls = 'block text-xs font-medium text-gray-400 mb-1';

export function CloseServiceNowStepCard({
  config, onChange, isEnabled, onToggle, canMoveUp, canMoveDown, onMoveUp, onMoveDown, onRemove,
  isExpanded, onToggleExpand, isSaving,
}: CloseServiceNowStepCardProps) {
  const [newStatus, setNewStatus] = useState('');

  const addStatus = () => {
    const value = newStatus.trim();
    if (!value || config.jiraDoneStatuses.some((s) => s.toLowerCase() === value.toLowerCase())) {
      setNewStatus('');
      return;
    }
    onChange({ ...config, jiraDoneStatuses: [...config.jiraDoneStatuses, value] });
    setNewStatus('');
  };

  const removeStatus = (status: string) => {
    onChange({ ...config, jiraDoneStatuses: config.jiraDoneStatuses.filter((s) => s !== status) });
  };

  return (
    <StepCardShell
      stepId="servicenow_close" label="Close ServiceNow Ticket" icon="✔" isLocked={false}
      isEnabled={isEnabled} onToggle={onToggle} isExpanded={isExpanded}
      onToggleExpand={onToggleExpand} canMoveUp={canMoveUp} canMoveDown={canMoveDown}
      onMoveUp={onMoveUp} onMoveDown={onMoveDown} onRemove={onRemove}
    >
      <div className="space-y-4">
        <div className="rounded-lg bg-indigo-500/10 border border-indigo-500/30 px-4 py-3 text-xs text-indigo-200">
          This step runs <span className="font-semibold">later</span> than the rest of your workflow:
          once the Jira issue this workflow created reaches a status below, the original ServiceNow
          ticket is closed automatically. It uses the ServiceNow connection from the Intake step.
        </div>

        {/* Jira done statuses */}
        <div>
          <label className={labelCls}>When the Jira issue reaches any of these statuses</label>
          <div className="flex flex-wrap gap-2 mb-2">
            {config.jiraDoneStatuses.map((status) => (
              <span
                key={status}
                className="inline-flex items-center gap-1 text-xs px-2 py-1 rounded-full bg-emerald-500/15 border border-emerald-500/40 text-emerald-300"
              >
                {status}
                <button
                  type="button"
                  onClick={() => removeStatus(status)}
                  disabled={isSaving}
                  className="text-emerald-400/70 hover:text-rose-400 disabled:opacity-40"
                  title={`Remove ${status}`}
                >
                  ✕
                </button>
              </span>
            ))}
            {config.jiraDoneStatuses.length === 0 && (
              <span className="text-xs text-gray-500 italic">No statuses yet — add one (e.g. Done).</span>
            )}
          </div>
          <div className="flex gap-2">
            <DarkInput
              value={newStatus}
              disabled={isSaving}
              placeholder="e.g. Done, Released, Deployed"
              onChange={(e) => setNewStatus(e.target.value)}
              onKeyDown={(e: React.KeyboardEvent) => {
                if (e.key === 'Enter') { e.preventDefault(); addStatus(); }
              }}
            />
            <button
              type="button"
              onClick={addStatus}
              disabled={isSaving || !newStatus.trim()}
              className="whitespace-nowrap px-3 py-2 rounded-lg text-xs font-semibold bg-gray-700 hover:bg-gray-600 text-gray-100 disabled:opacity-50"
            >
              Add status
            </button>
          </div>
        </div>

        {/* ServiceNow close state + resolution code */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label htmlFor="snow-close-state" className={labelCls}>Set the ServiceNow ticket to</label>
            <DarkInput
              id="snow-close-state"
              value={config.snowCloseState}
              disabled={isSaving}
              placeholder="7"
              onChange={(e) => onChange({ ...config, snowCloseState: e.target.value })}
            />
            <p className="text-[11px] text-gray-500 mt-1">ServiceNow state value — e.g. <span className="font-mono">7</span> = Closed, <span className="font-mono">6</span> = Resolved.</p>
          </div>
          <div>
            <label htmlFor="snow-close-code" className={labelCls}>Resolution code</label>
            <DarkInput
              id="snow-close-code"
              value={config.snowCloseCode}
              disabled={isSaving}
              placeholder="Solution provided"
              onChange={(e) => onChange({ ...config, snowCloseCode: e.target.value })}
            />
            <p className="text-[11px] text-gray-500 mt-1">ServiceNow usually requires this to close a ticket. Must match a resolution code in your instance (e.g. <span className="font-mono">Solution provided</span>).</p>
          </div>
        </div>

        <div>
          <label htmlFor="snow-close-comment" className={labelCls}>Closing / resolution notes posted on the ticket</label>
          <textarea
            id="snow-close-comment"
            value={config.closeComment}
            disabled={isSaving}
            rows={2}
            onChange={(e) => onChange({ ...config, closeComment: e.target.value })}
            className="w-full px-3 py-2 rounded-lg text-sm bg-gray-800 border border-gray-700 text-gray-100 placeholder-gray-500 focus:outline-none focus:border-cyan-500 disabled:opacity-60"
            placeholder="Work delivered to production — closing per the linked Jira issue."
          />
        </div>
      </div>
    </StepCardShell>
  );
}
