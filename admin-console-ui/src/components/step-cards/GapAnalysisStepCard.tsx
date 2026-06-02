// GapAnalysisStepCard — optional pipeline step with info-only expanded body.

import React from 'react';
import { StepCardShell } from './StepCardShell';

interface GapAnalysisStepCardProps {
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

export function GapAnalysisStepCard({
  isEnabled, onToggle, canMoveUp, canMoveDown, onMoveUp, onMoveDown, onRemove,
  isExpanded, onToggleExpand,
}: GapAnalysisStepCardProps) {
  return (
    <StepCardShell
      stepId="gap_analysis" label="Gap Analysis" icon="?" isLocked={false}
      isEnabled={isEnabled} onToggle={onToggle} isExpanded={isExpanded}
      onToggleExpand={onToggleExpand} canMoveUp={canMoveUp} canMoveDown={canMoveDown}
      onMoveUp={onMoveUp} onMoveDown={onMoveDown} onRemove={onRemove}
    >
      <div className="rounded-lg bg-gray-700/40 border border-gray-600 px-4 py-3 text-sm text-gray-400">
        Gap Analysis uses the AI prompt and keyword hints configured in the Validation step.
        No additional configuration required.
      </div>
    </StepCardShell>
  );
}
