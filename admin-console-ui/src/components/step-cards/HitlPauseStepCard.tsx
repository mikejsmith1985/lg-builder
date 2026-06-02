// HitlPauseStepCard — optional pipeline step that waits for a human Product Owner response.

import React from 'react';
import { StepCardShell } from './StepCardShell';

interface HitlPauseStepCardProps {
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

export function HitlPauseStepCard({
  isEnabled, onToggle, canMoveUp, canMoveDown, onMoveUp, onMoveDown, onRemove,
  isExpanded, onToggleExpand,
}: HitlPauseStepCardProps) {
  return (
    <StepCardShell
      stepId="hitl_pause" label="HITL Pause" icon="⏸" isLocked={false}
      isEnabled={isEnabled} onToggle={onToggle} isExpanded={isExpanded}
      onToggleExpand={onToggleExpand} canMoveUp={canMoveUp} canMoveDown={canMoveDown}
      onMoveUp={onMoveUp} onMoveDown={onMoveDown} onRemove={onRemove}
    >
      <div className="rounded-lg bg-gray-700/40 border border-gray-600 px-4 py-3 text-sm text-gray-400">
        HITL Pause waits for a human Product Owner to respond via Discord or the Admin Console
        before continuing. Configure the notification channel under Configure Channels.
      </div>
    </StepCardShell>
  );
}
