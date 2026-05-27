// Tests for shared domain types — validates type shapes compile correctly.
// These act as compile-time documentation and catch interface regressions.
import { describe, it, expect } from 'vitest';
import type { Workflow, ServiceNowConfig, StopEvent, NotificationChannel } from './types';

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

describe('ServiceNowConfig type', () => {
  it('accepts a fully-populated ServiceNow config object', () => {
    const snConfig: ServiceNowConfig = {
      instanceUrl: 'https://acme.service-now.com',
      username: 'admin',
      password: '***',
      tableName: 'incident',
      pollQueryFilter: 'active=true',
      pollTicketLimit: 10,
      requestTimeoutSeconds: 20,
      fieldTitle: 'short_description',
      fieldDescription: 'description',
      fieldRequesterRole: 'u_requester_role',
      writebackReadyComment: 'DOR Met',
      writebackReadyState: '2',
      webhookSecret: '',
    };
    expect(snConfig.tableName).toBe('incident');
  });
});

describe('StopEvent type', () => {
  it('allows all three status values', () => {
    const validStatuses: StopEvent['status'][] = ['pending', 'approved', 'rejected'];
    expect(validStatuses).toHaveLength(3);
  });
});

describe('NotificationChannel type', () => {
  it('accepts a Discord channel with all event flags', () => {
    const channel: NotificationChannel = {
      channelName: 'Engineering Alerts',
      platform: 'discord',
      webhookUrl: 'https://discord.com/api/webhooks/x/y',
      isEnabled: true,
      notifyOnStop: true,
      notifyOnComplete: false,
      notifyOnError: true,
    };
    expect(channel.platform).toBe('discord');
  });
});
