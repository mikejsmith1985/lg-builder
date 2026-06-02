// StepCardShell — collapsible card wrapper for each workflow pipeline step.
// Locked steps (Intake, Validation) show a lock badge and no Up/Down/Remove controls.
// Optional steps render reorder and remove buttons in the header row.

import React from 'react';

interface StepCardShellProps {
  stepId: string;
  label: string;
  icon: string;
  isLocked: boolean;
  isEnabled: boolean;
  onToggle?: (enabled: boolean) => void;
  isExpanded: boolean;
  onToggleExpand: () => void;
  canMoveUp?: boolean;
  canMoveDown?: boolean;
  onMoveUp?: () => void;
  onMoveDown?: () => void;
  onRemove?: () => void;
  children: React.ReactNode;
}

const btnCls =
  'text-xs px-2.5 py-1 bg-gray-800 border border-gray-700 text-gray-300 rounded-lg hover:bg-gray-700 disabled:opacity-30 transition-colors';

function LockBadge() {
  return (
    <span className="text-xs px-2 py-0.5 rounded-full bg-gray-700 text-gray-400 border border-gray-600 select-none">
      🔒 locked
    </span>
  );
}

function ToggleSwitch({ isEnabled, onToggle }: { isEnabled: boolean; onToggle: (v: boolean) => void }) {
  return (
    <button
      type="button"
      onClick={() => onToggle(!isEnabled)}
      className={`relative inline-flex h-5 w-9 items-center rounded-full transition-colors focus:outline-none ${
        isEnabled ? 'bg-cyan-500' : 'bg-gray-600'
      }`}
      aria-label={isEnabled ? 'Disable step' : 'Enable step'}
    >
      <span
        className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white transition-transform ${
          isEnabled ? 'translate-x-4' : 'translate-x-0.5'
        }`}
      />
    </button>
  );
}

function OptionalControls({
  canMoveUp, canMoveDown, onMoveUp, onMoveDown, onRemove,
}: Pick<StepCardShellProps, 'canMoveUp' | 'canMoveDown' | 'onMoveUp' | 'onMoveDown' | 'onRemove'>) {
  return (
    <div className="flex items-center gap-1.5">
      <button type="button" onClick={onMoveUp} disabled={!canMoveUp} className={btnCls}>Up</button>
      <button type="button" onClick={onMoveDown} disabled={!canMoveDown} className={btnCls}>Down</button>
      <button
        type="button"
        onClick={onRemove}
        className="text-xs px-2.5 py-1 bg-rose-500/10 border border-rose-500/30 text-rose-400 rounded-lg hover:bg-rose-500/20 transition-colors"
      >
        Remove
      </button>
    </div>
  );
}

export function StepCardShell({
  label, icon, isLocked, isEnabled, onToggle, isExpanded, onToggleExpand,
  canMoveUp, canMoveDown, onMoveUp, onMoveDown, onRemove, children,
}: StepCardShellProps) {
  return (
    <div className="bg-gray-800/40 border border-gray-700 rounded-xl overflow-hidden">
      {/* Header */}
      <div className="flex items-center gap-3 px-4 py-3">
        <span className="text-lg text-gray-400 w-6 text-center shrink-0">{icon}</span>
        <span className="text-sm font-semibold text-gray-100 flex-1">{label}</span>

        {isLocked && <LockBadge />}

        {!isLocked && onToggle && (
          <ToggleSwitch isEnabled={isEnabled} onToggle={onToggle} />
        )}

        {!isLocked && (
          <OptionalControls
            canMoveUp={canMoveUp}
            canMoveDown={canMoveDown}
            onMoveUp={onMoveUp}
            onMoveDown={onMoveDown}
            onRemove={onRemove}
          />
        )}

        <button
          type="button"
          onClick={onToggleExpand}
          className="ml-1 text-gray-400 hover:text-gray-200 transition-colors"
          aria-label={isExpanded ? 'Collapse' : 'Expand'}
        >
          <svg
            className={`w-4 h-4 transform transition-transform ${isExpanded ? 'rotate-180' : ''}`}
            fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}
          >
            <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
          </svg>
        </button>
      </div>

      {/* Body */}
      {isExpanded && (
        <div className="border-t border-gray-700 px-4 py-4">
          {children}
        </div>
      )}
    </div>
  );
}
