// TriggerHealthBar — shows green/amber/red/grey health chips for background triggers.
// Polls GET /api/pipeline/trigger-status every 10 seconds.

import React, { useEffect, useState } from 'react';
import { getTriggerStatus } from '../api/client';
import type { TriggerHeartbeatStatus } from '../types';

const POLL_INTERVAL_MS = 10_000;

type ChipState = 'ok' | 'stale' | 'error' | 'disabled';

function getChipState(trigger: TriggerHeartbeatStatus): ChipState {
  if (!trigger.isEnabled) return 'disabled';
  if (!trigger.lastCycleOk) return 'error';
  if (!trigger.lastCycleAt) return 'stale';
  const ageMs = Date.now() - new Date(trigger.lastCycleAt).getTime();
  const staleCutoffMs = trigger.expectedIntervalSeconds * 3 * 1000;
  if (ageMs > staleCutoffMs) return 'stale';
  return 'ok';
}

const CHIP_STYLES: Record<ChipState, string> = {
  ok: 'bg-emerald-400/10 text-emerald-400 border-emerald-400/30',
  stale: 'bg-amber-400/10 text-amber-400 border-amber-400/30',
  error: 'bg-rose-500/10 text-rose-400 border-rose-500/30',
  disabled: 'bg-gray-800 text-gray-600 border-gray-700',
};

const CHIP_DOTS: Record<ChipState, string> = {
  ok: 'bg-emerald-400 animate-pulse',
  stale: 'bg-amber-400',
  error: 'bg-rose-400',
  disabled: 'bg-gray-600',
};

function buildTooltip(trigger: TriggerHeartbeatStatus, state: ChipState): string {
  const lines: string[] = [`${trigger.displayName} (${trigger.triggerName})`];
  if (state === 'disabled') {
    lines.push('Trigger is disabled — no matching step in the active blueprint.');
  } else if (state === 'error') {
    lines.push(`Last cycle FAILED: ${trigger.lastError ?? 'unknown error'}`);
    if (trigger.lastCycleAt) lines.push(`Failed at: ${trigger.lastCycleAt}`);
  } else if (state === 'stale') {
    lines.push(
      trigger.lastCycleAt
        ? `Last cycle: ${trigger.lastCycleAt} (expected every ${trigger.expectedIntervalSeconds}s)`
        : 'Never cycled — runner may not be running.',
    );
  } else {
    lines.push(`Healthy — last cycle: ${trigger.lastCycleAt ?? 'unknown'}`);
    lines.push(`Cycle count: ${trigger.cycleCount}`);
  }
  return lines.join('\n');
}

export function TriggerHealthBar() {
  const [triggers, setTriggers] = useState<TriggerHeartbeatStatus[]>([]);

  useEffect(() => {
    let mounted = true;
    const refresh = async () => {
      const result = await getTriggerStatus();
      if (mounted) setTriggers(result);
    };
    refresh();
    const interval = setInterval(refresh, POLL_INTERVAL_MS);
    return () => {
      mounted = false;
      clearInterval(interval);
    };
  }, []);

  if (triggers.length === 0) return null;

  return (
    <div className="flex items-center gap-2 flex-wrap">
      <span className="text-xs text-gray-600 font-medium uppercase tracking-wider">Triggers</span>
      {triggers.map((trigger) => {
        const state = getChipState(trigger);
        const tooltip = buildTooltip(trigger, state);
        return (
          <span
            key={trigger.triggerName}
            title={tooltip}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium border cursor-default ${CHIP_STYLES[state]}`}
          >
            <span className={`w-1.5 h-1.5 rounded-full ${CHIP_DOTS[state]}`} />
            {trigger.displayName}
          </span>
        );
      })}
    </div>
  );
}
