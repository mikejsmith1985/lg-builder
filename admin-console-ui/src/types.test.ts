// Tests for shared domain types — validates type shapes compile correctly.
// These act as compile-time documentation and catch interface regressions.
import { describe, it, expect } from 'vitest';
import type {
  FlowDefinition,
  ServiceNowConfig,
  StopEvent,
  NotificationChannel,
  RuntimeExperienceConfig,
  LifecycleTimelineEntry,
} from './types';

describe('FlowDefinition type', () => {
  it('accepts a fully-populated workflow object', () => {
    const workflowRecord: FlowDefinition = {
      id: 'wf-1',
      name: 'Test FlowDefinition',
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
      writebackReadyComment: 'DOR Met',
      writebackReadyState: '2',
      webhookSecret: '',
      selectedFields: [
        { fieldName: 'short_description', fieldLabel: 'Short Description' },
        { fieldName: 'description', fieldLabel: 'Description' },
      ],
      displayFieldNames: ['short_description'],
    };
    expect(snConfig.tableName).toBe('incident');
  });
});

describe('StopEvent type', () => {
  it('allows all three status values', () => {
    const validStatuses: StopEvent['status'][] = ['pending', 'approved', 'modified', 'rejected'];
    expect(validStatuses).toHaveLength(4);
  });

  it('accepts optional lifecycle timeline metadata in payload', () => {
    const timelineEntry: LifecycleTimelineEntry = {
      stage: 'QUESTIONS_SENT',
      timestamp: new Date().toISOString(),
      source: 'discord',
      actorName: 'workflow_runner',
      notes: 'Posted question to Product Owner channel.',
    };
    const eventRecord: StopEvent = {
      id: 'se-1',
      workflowId: 'wf-1',
      workflowName: 'FlowDefinition',
      reason: 'Gap analysis',
      summary: 'Waiting for Product Owner',
      checkpointId: 'checkpoint-1',
      createdAt: new Date().toISOString(),
      status: 'pending',
      resolvedAt: null,
      resolvedAction: null,
      resolutionNotes: null,
      responderEmail: null,
      payload: {
        poQuestions: ['What is the business impact?'],
        poResponses: null,
        poResponseTimestamp: null,
        lifecycleTimeline: [timelineEntry],
      },
    };
    expect(eventRecord.payload.lifecycleTimeline?.[0].stage).toBe('QUESTIONS_SENT');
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

describe('RuntimeExperienceConfig type', () => {
  it('accepts a complete runtime configuration object', () => {
    const runtimeConfig: RuntimeExperienceConfig = {
      isEnabled: true,
      conversationPolicy: {
        primaryChannelPlatform: 'discord',
        responseSlaMinutes: 60,
        escalationSlaMinutes: 240,
        isAutoRejectEnabled: true,
        isReopenAllowed: true,
        multiResponsePolicy: 'first_response_wins',
        plainLanguageGuidance:
          'Ask one clear question at a time in plain language and wait for the Product Owner response.',
      },
      aiRuntime: {
        integrationMode: 'mcp',
        aiProvider: 'anthropic',
        modelName: 'claude-sonnet-4.5',
        credentialReference: 'FORGE_VAULT:ANTHROPIC_API_KEY',
        systemPrompt: 'Keep questions clear and business-friendly.',
        temperature: 0.2,
      },
    };
    expect(runtimeConfig.aiRuntime.integrationMode).toBe('mcp');
  });
});
