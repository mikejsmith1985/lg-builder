// E2E tests for runtime HITL policy and one-click test scenario workflows.
// These tests validate behavior from a Product Owner point of view using UI interactions.
import { test, expect, Page } from '@playwright/test';

interface RuntimePutCapture {
  latestRuntimePutBody: Record<string, unknown> | null;
}

async function mockRuntimePageApis(page: Page, runtimePutCapture: RuntimePutCapture): Promise<void> {
  await page.route('**/api/config', async (route) => {
    if (route.request().method() !== 'GET') {
      await route.continue();
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        config_id: 'default',
        config_name: 'Default Config',
        is_active: true,
        servicenow: null,
        jira: null,
        runner: {
          poll_interval_seconds: 15,
          human_wait_timeout_seconds: 0,
          max_auto_resume_attempts: 0,
          checkpoint_directory: '.hitl_checkpoints',
          environment_label: 'development',
        },
        validation: {
          business_value_keywords: ['roi'],
          user_persona_keywords: ['as a'],
          acceptance_criteria_keywords: ['given', 'when', 'then'],
          min_words_for_llm: 20,
          max_gap_questions: 4,
        },
        runtime: {
          is_enabled: true,
          conversation_policy: {
            primary_channel_platform: 'discord',
            response_sla_minutes: 60,
            escalation_sla_minutes: 240,
            is_auto_reject_enabled: true,
            is_reopen_allowed: true,
            multi_response_policy: 'first_response_wins',
            plain_language_guidance:
              'Ask one clear question at a time in plain language and wait for the Product Owner response.',
          },
          ai_runtime: {
            integration_mode: 'mcp',
            ai_provider: 'anthropic',
            model_name: 'claude-sonnet-4.5',
            credential_reference: 'FORGE_VAULT:ANTHROPIC_API_KEY',
            system_prompt: 'Keep explanations business-friendly.',
            temperature: 0.2,
          },
        },
        notification_channels: [],
      }),
    });
  });

  await page.route('**/api/runtime/status', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        is_runtime_configured: true,
        integration_mode: 'mcp',
        primary_channel_platform: 'discord',
        has_notification_route_for_primary_channel: true,
        status_message: 'Runtime is ready.',
      }),
    });
  });

  await page.route('**/api/stops', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([]),
    });
  });

  await page.route('**/api/config/runtime', async (route) => {
    if (route.request().method() !== 'PUT') {
      await route.continue();
      return;
    }
    const runtimePutPayload = route.request().postDataJSON() as Record<string, unknown>;
    runtimePutCapture.latestRuntimePutBody = runtimePutPayload;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(runtimePutPayload),
    });
  });

  await page.route('**/api/config/servicenow/fields', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        { field_name: 'short_description', field_label: 'Short description' },
        { field_name: 'description', field_label: 'Description' },
        { field_name: 'u_requester_role', field_label: 'Requester Role' },
      ]),
    });
  });
}

async function mockWatcherTestTabApis(page: Page): Promise<void> {
  await page.route('**/api/config', async (route) => {
    if (route.request().method() !== 'GET') {
      await route.continue();
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        config_id: 'default',
        config_name: 'Default Config',
        is_active: true,
        servicenow: {
          instance_url: 'https://example.service-now.com',
          username: 'svc_workflow',
          password: '***',
          table_name: 'incident',
          poll_query_filter: 'active=true',
          poll_ticket_limit: 10,
          request_timeout_seconds: 20,
          field_title: 'short_description',
          field_description: 'description',
          field_requester_role: 'u_requester_role',
          writeback_ready_comment: 'DOR Met, proceed to dev',
          writeback_ready_state: '2',
          webhook_secret: '',
        },
        jira: null,
        runner: {
          poll_interval_seconds: 15,
          human_wait_timeout_seconds: 0,
          max_auto_resume_attempts: 0,
          checkpoint_directory: '.hitl_checkpoints',
          environment_label: 'development',
        },
        validation: {
          business_value_keywords: ['roi'],
          user_persona_keywords: ['as a'],
          acceptance_criteria_keywords: ['given', 'when', 'then'],
          min_words_for_llm: 20,
          max_gap_questions: 4,
        },
        runtime: {
          is_enabled: true,
          conversation_policy: {
            primary_channel_platform: 'discord',
            response_sla_minutes: 60,
            escalation_sla_minutes: 240,
            is_auto_reject_enabled: true,
            is_reopen_allowed: true,
            multi_response_policy: 'first_response_wins',
            plain_language_guidance: 'Ask one clear question at a time.',
          },
          ai_runtime: {
            integration_mode: 'mcp',
            ai_provider: 'anthropic',
            model_name: 'claude-sonnet-4.5',
            credential_reference: '',
            system_prompt: 'Keep explanations business-friendly.',
            temperature: 0.2,
          },
        },
        notification_channels: [],
      }),
    });
  });

  await page.route('**/api/test/live-scenarios/ready_path', async (route) => {
    await route.fulfill({
      status: 201,
      contentType: 'application/json',
      body: JSON.stringify({
        scenario_name: 'ready_path',
        incident_number: 'INC0012345',
        incident_sys_id: 'sysid-ready-123',
        expected_behavior: 'This ticket should pass validation and continue without Product Owner intervention.',
      }),
    });
  });

  await page.route('**/api/test/live-scenarios/hitl_path', async (route) => {
    await route.fulfill({
      status: 201,
      contentType: 'application/json',
      body: JSON.stringify({
        scenario_name: 'hitl_path',
        incident_number: 'INC0012346',
        incident_sys_id: 'sysid-hitl-456',
        expected_behavior: 'This ticket should trigger a Product Owner clarification question on the configured route.',
      }),
    });
  });
}

test('runtime page saves multi-channel response policy chosen by Product Owner', async ({ page }) => {
  const runtimePutCapture: RuntimePutCapture = { latestRuntimePutBody: null };
  await mockRuntimePageApis(page, runtimePutCapture);

  await page.goto('/runtime');
  await expect(page.getByRole('heading', { name: 'Runtime', exact: true })).toBeVisible();

  await page.locator('#primary-channel-platform').selectOption('teams');
  await page.locator('#multi-response-policy').selectOption('primary_channel_only');
  await page.getByRole('button', { name: /save runtime settings/i }).click();

  await expect(page.getByText('Runtime settings saved successfully.')).toBeVisible();
  expect(runtimePutCapture.latestRuntimePutBody).not.toBeNull();
  expect(runtimePutCapture.latestRuntimePutBody?.conversation_policy).toMatchObject({
    primary_channel_platform: 'teams',
    multi_response_policy: 'primary_channel_only',
  });
});

test('watcher manager test tab can create ready and HITL live scenarios from UI', async ({ page }) => {
  await mockWatcherTestTabApis(page);

  await page.goto('/watchers');
  await page.getByRole('tab', { name: 'Test', exact: true }).click();
  await expect(page.getByText('PO-UAT Live Scenarios')).toBeVisible();

  await page.getByRole('button', { name: /run ready path test/i }).click();
  await expect(page.getByText('Incident INC0012345 created.')).toBeVisible();

  await page.getByRole('button', { name: /run hitl path test/i }).click();
  await expect(page.getByText('Incident INC0012346 created.')).toBeVisible();
});
