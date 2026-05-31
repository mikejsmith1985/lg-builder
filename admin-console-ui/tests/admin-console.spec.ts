// E2E tests for the Workflow Admin Console — tests the happy paths that
// business users follow: checking approvals, managing rules, and viewing metrics.
import { test, expect, Page } from '@playwright/test';

async function mockAdminConsoleApis(page: Page): Promise<void> {
  const stopEventApiRecord = {
    stop_event_id: 'stop-se-001',
    workflow_name: 'Incident Triage Workflow',
    stop_reason: 'Missing required field: business impact assessment',
    stop_summary: 'Questions were sent to Discord for the Product Owner to answer.',
    checkpoint_id: 'checkpoint-se-001',
    created_at: new Date(Date.now() - 7200000).toISOString(),
    requires_response: true,
    status: 'pending',
    resolved_action: null,
    resolved_at: null,
    payload: {
      workflow_status: 'WAITING_PO_INPUT',
      po_questions: ['What is the business impact?'],
      po_responses: null,
      po_response_timestamp: null,
      ticket_id: 'wf-001',
      gap_analysis: {
        has_gaps: true,
        summary: 'Business impact and ownership still need clarification.',
        questions: [
          {
            question_text: 'What is the business impact?',
            related_criterion: 'Business Value',
            priority: 1,
          },
        ],
      },
    },
  };

  await page.route('**/api/workflows', async (route) => {
    if (route.request().method() !== 'GET') {
      await route.continue();
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        {
          id: 'wf-001',
          name: 'Incident Triage Workflow',
          validationRules: ['priority must be set', 'assignee must be defined'],
          gapQuestions: ['What is the business impact?'],
          createdAt: new Date(Date.now() - 86400000 * 3).toISOString(),
          updatedAt: new Date(Date.now() - 86400000).toISOString(),
        },
      ]),
    });
  });

  await page.route('**/api/stops', async (route) => {
    if (route.request().method() !== 'GET') {
      await route.continue();
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([stopEventApiRecord]),
    });
  });

  await page.route('**/api/stops/*/approve', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        ...stopEventApiRecord,
        requires_response: false,
        status: 'resolved',
        resolved_action: 'approve',
        resolved_at: new Date().toISOString(),
        payload: {
          ...stopEventApiRecord.payload,
          approval_status: 'approve',
          approval_source: 'admin_console',
        },
      }),
    });
  });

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
            plain_language_guidance:
              'Ask one clear question at a time in plain language and wait for the Product Owner response.',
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
        workflow_blueprint: {
          pipeline_steps: ['intake', 'validation', 'gap_analysis', 'hitl_pause', 'jira_create', 'servicenow_writeback'],
          is_not_ready_path_enabled: true,
          ready_path_steps: ['jira_create', 'servicenow_writeback'],
          not_ready_path_steps: ['gap_analysis', 'hitl_pause'],
        },
        notification_channels: [
          {
            channel_name: 'Engineering Alerts',
            platform: 'discord',
            webhook_url: 'https://discord.com/api/webhooks/test/test',
            is_enabled: true,
            notify_on_stop: true,
            notify_on_complete: false,
            notify_on_error: true,
          },
        ],
      }),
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

test.beforeEach(async ({ page }) => {
  await mockAdminConsoleApis(page);
});

// ── Dashboard tests ───────────────────────────────────────────────────────

test('loads dashboard and displays metric cards', async ({ page }) => {
  await page.goto('/');
  // Verify all three metric cards are visible
  await expect(page.getByText('Pending Approvals')).toBeVisible();
  await expect(page.getByText('Active Watchers')).toBeVisible();
  await expect(page.getByText('Configured Rules')).toBeVisible();
});

test('dashboard shows quick action buttons', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('button', { name: /review approvals/i })).toBeVisible();
  await expect(page.getByRole('button', { name: /configure rules/i })).toBeVisible();
  await expect(page.getByRole('button', { name: /configure sources/i })).toBeVisible();
});

test('navigates to approvals page from dashboard quick action', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: /review approvals/i }).click();
  await expect(page).toHaveURL('/approvals');
});

// ── Navigation tests ──────────────────────────────────────────────────────

test('sidebar navigation links work correctly', async ({ page }) => {
  await page.goto('/');
  // Navigate to each section via sidebar
  await page.getByRole('link', { name: /rules/i }).click();
  await expect(page).toHaveURL('/rules');

  await page.getByRole('link', { name: /watchers/i }).click();
  await expect(page).toHaveURL('/watchers');

  await page.getByRole('link', { name: /routes/i }).click();
  await expect(page).toHaveURL('/routes');

  await page.getByRole('link', { name: /approvals/i }).click();
  await expect(page).toHaveURL('/approvals');
});

test('current nav link is visually highlighted', async ({ page }) => {
  await page.goto('/approvals');
  // The active link should have the highlighted background color (bg-brand-600)
  const activeLink = page.getByRole('link', { name: /approvals/i });
  await expect(activeLink).toHaveClass(/bg-brand-600/);
});

// ── Approvals page tests ──────────────────────────────────────────────────

test('loads stop event queue and shows pending events', async ({ page }) => {
  await page.goto('/approvals');
  await expect(page.getByText('Incident Triage Workflow')).toBeVisible({ timeout: 5000 });
});

test('opens review panel when Review button is clicked', async ({ page }) => {
  await page.goto('/approvals');
  // Click the first Review button for a pending event
  await page.getByRole('button', { name: /review/i }).first().click();
  // The review panel should appear with approval form
  await expect(page.getByText('Review Stop Event')).toBeVisible();
  await expect(page.getByLabel(/your id/i)).toBeVisible();
});

test('happy path: submit approval for a stop event', async ({ page }) => {
  await page.goto('/approvals');
  
  // Open the review panel for the first pending event
  await page.getByRole('button', { name: /review/i }).first().click();
  
  // Fill in the approval form
  const emailInput = page.getByLabel(/your id/i);
  await emailInput.fill('reviewer@company.com');
  
  const commentsInput = page.getByLabel(/comments/i);
  await commentsInput.fill('Reviewed and approved — all required fields now present.');
  
  // Submit the approval (mock will handle the response)
  const submitButton = page.getByRole('button', { name: /approve/i }).last();
  await submitButton.click();
});

// ── Workflow editor tests ─────────────────────────────────────────────────

test('workflow editor loads and shows existing workflows', async ({ page }) => {
  await page.goto('/rules');
  await page.getByRole('tab', { name: /gap analysis templates/i }).click();
  // Mock data should show existing legacy workflows in the table
  await expect(page.getByText('Incident Triage Workflow')).toBeVisible({ timeout: 5000 });
});

test('workflow builder tab displays save action', async ({ page }) => {
  await page.goto('/rules');
  await page.getByRole('tab', { name: /workflow builder/i }).click();
  await expect(page.getByRole('button', { name: /save workflow blueprint/i })).toBeVisible();
});

// ── Watcher manager tests ─────────────────────────────────────────────────

test('watcher manager displays watcher table', async ({ page }) => {
  await page.goto('/watchers');
  await expect(page.getByRole('heading', { name: 'System Configuration' })).toBeVisible({ timeout: 5000 });
  await expect(page.getByRole('tab', { name: 'ServiceNow', exact: true })).toBeVisible();
});

// ── Notification routes tests ─────────────────────────────────────────────

test('notification routes page loads and shows routes', async ({ page }) => {
  await page.goto('/routes');
  await expect(page.getByRole('heading', { name: 'Notification Channels' })).toBeVisible({ timeout: 5000 });
  await expect(page.getByText('Engineering Alerts')).toBeVisible();
});

// ── Responsive layout tests ───────────────────────────────────────────────

test('mobile: hamburger menu button is visible on small screens', async ({ page }) => {
  // Use mobile viewport
  await page.setViewportSize({ width: 375, height: 667 });
  await page.goto('/');
  // Hamburger button should be visible on mobile
  await expect(page.getByLabel(/toggle navigation menu/i)).toBeVisible();
});
