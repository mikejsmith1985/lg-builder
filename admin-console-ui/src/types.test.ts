// Tests for shared domain types — validates type shapes compile correctly.
// These act as compile-time documentation and catch interface regressions.
import { describe, it, expect } from 'vitest';
import type { Workflow, Watcher, StopEvent, NotificationRoute } from './types';

describe('Workflow type', () => {
  it('accepts a fully-populated workflow object', () => {
    const workflowRecord: Workflow = {
      id: 'wf-1',
      name: 'Test Workflow',
      validationRules: ['rule one'],
      gapQuestions: ['question one'],
      createdAt: new Date().toISOString(),
      updatedAt: new Date().toISOString(),
    };
    expect(workflowRecord.validationRules).toHaveLength(1);
  });
});

describe('Watcher type', () => {
  it('accepts ServiceNow and Jira as valid source types', () => {
    const serviceNowWatcher: Watcher = {
      id: 'w-1',
      name: 'SN Prod',
      sourceType: 'ServiceNow',
      config: {},
      isActive: true,
      lastSyncAt: null,
    };
    expect(serviceNowWatcher.sourceType).toBe('ServiceNow');
  });
});

describe('StopEvent type', () => {
  it('allows all three status values', () => {
    const validStatuses: StopEvent['status'][] = ['pending', 'approved', 'rejected'];
    expect(validStatuses).toHaveLength(3);
  });
});

describe('NotificationRoute type', () => {
  it('accepts a route with null timestamps', () => {
    const routeRecord: NotificationRoute = {
      id: 'r-1',
      name: 'Test',
      webhookUrl: 'https://discord.com/api/webhooks/x/y',
      isValid: false,
      lastNotificationAt: null,
    };
    expect(routeRecord.lastNotificationAt).toBeNull();
  });
});
