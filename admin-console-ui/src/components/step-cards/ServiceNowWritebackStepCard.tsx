// ServiceNowWritebackStepCard — optional step that writes back to the originating ServiceNow ticket.

import React from 'react';
import { StepCardShell } from './StepCardShell';

interface ServiceNowWritebackStepCardProps {
  isEnabled: boolean;
  onToggle: (enabled: boolean) => void;
  canMoveUp: boolean;
  canMoveDown: boolean;
  onMoveUp: () => void;
  onMoveDown: () => void;
  onRemove: () => void;
  isExpanded: boolean;
  onToggleExpand: () => void;
}

export function ServiceNowWritebackStepCard({
  isEnabled, onToggle, canMoveUp, canMoveDown, onMoveUp, onMoveDown, onRemove,
  isExpanded, onToggleExpand,
}: ServiceNowWritebackStepCardProps) {
  return (
    <StepCardShell
      stepId="servicenow_writeback" label="ServiceNow Writeback" icon="↩" isLocked={false}
      isEnabled={isEnabled} onToggle={onToggle} isExpanded={isExpanded}
      onToggleExpand={onToggleExpand} canMoveUp={canMoveUp} canMoveDown={canMoveDown}
      onMoveUp={onMoveUp} onMoveDown={onMoveDown} onRemove={onRemove}
    >
      <div className="rounded-lg bg-gray-700/40 border border-gray-600 px-4 py-3 text-sm text-gray-400">
        ServiceNow Writeback uses the connection and field mapping configured in the Intake step.
      </div>
    </StepCardShell>
  );
}
