// JiraCreateStepCard — optional step that creates a Jira issue from the ticket.

import React from 'react';
import type { JiraConfig } from '../../types';
import { StepCardShell } from './StepCardShell';
import { DarkInput } from '../form/DarkInput';
import { DarkSelect } from '../form/DarkSelect';

const DEFAULT_JIRA: JiraConfig = {
  baseUrl: '',
  username: '',
  apiToken: '',
  projectKey: 'SDLC',
  defaultIssueType: 'Story',
  defaultPriority: 'Medium',
  apiVersion: '3',
  autoLabels: ['dbai-poc'],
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
}

const labelCls = 'block text-xs font-medium text-gray-400 mb-1';

export function JiraCreateStepCard({
  jira, onChange, isEnabled, onToggle, canMoveUp, canMoveDown, onMoveUp, onMoveDown, onRemove,
  isExpanded, onToggleExpand, isSaving,
}: JiraCreateStepCardProps) {
  const cfg = jira ?? DEFAULT_JIRA;
  const set = (field: keyof JiraConfig, value: string) => onChange({ ...cfg, [field]: value });

  return (
    <StepCardShell
      stepId="jira_create" label="Jira Create" icon="◈" isLocked={false}
      isEnabled={isEnabled} onToggle={onToggle} isExpanded={isExpanded}
      onToggleExpand={onToggleExpand} canMoveUp={canMoveUp} canMoveDown={canMoveDown}
      onMoveUp={onMoveUp} onMoveDown={onMoveDown} onRemove={onRemove}
    >
      <div className="space-y-4">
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

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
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
            <label htmlFor="jira-priority" className={labelCls}>Priority</label>
            <DarkSelect id="jira-priority" value={cfg.defaultPriority} disabled={isSaving}
              onChange={(e) => set('defaultPriority', e.target.value)}>
              <option>Low</option>
              <option>Medium</option>
              <option>High</option>
              <option>Critical</option>
            </DarkSelect>
          </div>
        </div>
      </div>
    </StepCardShell>
  );
}
