// Configures the DBAI admin console for a full live e2e HITL demo run, then
// fires both test-scenario buttons to confirm the ServiceNow → Discord → Jira chain works.
//
// Prerequisites before running:
//   1. Source the Forge Vault inject script so SMITHBROS_CLAUDE_API_KEY and DBAI_BOSSBOT are set.
//   2. Source team.env so DISCORD_WEBHOOK_URL and JIRA_API_TOKEN are set.
//   3. Admin API running: uvicorn admin_console_api:app --reload  (port 8000)
//   4. React dev server running: npm run dev  (port 5173)
//
// Run command (from admin-console-ui/):
//   npx playwright test tests/live-e2e-setup.spec.ts --headed
//
// NO page.route() mocking — every request hits the live backend at http://localhost:8000.
import { test, expect, type Page } from '@playwright/test'

// ── Constants — all config values in one place ──────────────────────────────

const ADMIN_API_BASE_URL = 'http://localhost:8000'
const JIRA_INSTANCE_URL = 'https://mikejsmith1985.atlassian.net'
const JIRA_ACCOUNT_EMAIL = 'mikejsmith1985@gmail.com'
const JIRA_PROJECT_KEY_SBRO = 'SBRO'
const ASSIGNED_DEVELOPER_EMAIL = 'mikejsmith1985@gmail.com'
const PRIMARY_CHANNEL_PLATFORM_DISCORD = 'discord'
const RESPONSE_SLA_MINUTES = '1'
const ESCALATION_SLA_MINUTES = '2'
const AI_PROVIDER_ANTHROPIC = 'anthropic'

// ── Helpers ──────────────────────────────────────────────────────────────────

/**
 * Ensures a custom sr-only toggle checkbox reaches the desired checked state.
 * Clicks the associated label (not the hidden input directly) to avoid
 * Playwright visibility-check failures on sr-only elements.
 */
async function ensureToggleState(
  page: Page,
  inputId: string,
  shouldBeChecked: boolean
): Promise<void> {
  const checkboxLocator = page.locator(`#${inputId}`)
  const isCurrentlyChecked = await checkboxLocator.isChecked()
  if (isCurrentlyChecked !== shouldBeChecked) {
    await page.locator(`label[for="${inputId}"]`).click()
  }
}

// ── Test suite ───────────────────────────────────────────────────────────────

test.describe('Live E2E Setup — configure admin console for full HITL demo', () => {
  // Serial: each step depends on the previous save completing successfully.
  test.describe.configure({ mode: 'serial' })

  test('step 1 — Runtime: save conversation policy, SimHITL, and AI key via API', async ({
    page,
  }) => {
    // The UI form resets model_name to "" when ai_provider changes, causing a 422.
    // Use the REST API directly (same pattern as steps 3/4) — this still goes through
    // the full API validation stack and does NOT write to the DB directly.
    // Escalation channel webhook: DISCORD_ESCALATION_WEBHOOK_URL env var if set;
    // DBAI_BOSSBOT is a bot token (not a webhook URL) so it is NOT used here.
    const escalationWebhookUrl = process.env.DISCORD_ESCALATION_WEBHOOK_URL ?? ''
    const response = await page.request.put(`${ADMIN_API_BASE_URL}/api/config/runtime`, {
      data: {
        is_enabled: true,
        conversation_policy: {
          primary_channel_platform: PRIMARY_CHANNEL_PLATFORM_DISCORD,
          response_sla_minutes: parseInt(RESPONSE_SLA_MINUTES, 10),
          escalation_sla_minutes: parseInt(ESCALATION_SLA_MINUTES, 10),
          is_auto_reject_enabled: true,
          is_reopen_allowed: true,
          multi_response_policy: 'first_response_wins',
          sim_hitl_enabled: true,
          sim_hitl_webhook_url: process.env.DISCORD_WEBHOOK_URL ?? '',
          escalation_channel_webhook_url: escalationWebhookUrl,
        },
        ai_runtime: {
          integration_mode: 'mcp',
          ai_provider: AI_PROVIDER_ANTHROPIC,
          model_name: 'claude-sonnet-4-6',
          credential_reference: process.env.SMITHBROS_CLAUDE_API_KEY ?? '',
          system_prompt: 'Validate readiness, ask clarifying questions, and keep explanations business-friendly.',
          temperature: 0.2,
        },
      },
    })
    expect(response.status(), `PUT /api/config/runtime returned ${response.status()}`).toBe(200)
    const body = await response.json()
    expect(body.conversation_policy?.primary_channel_platform).toBe(PRIMARY_CHANNEL_PLATFORM_DISCORD)
    expect(body.conversation_policy?.sim_hitl_enabled).toBe(true)
  })

  test('step 2 — Jira: point integration at SBRO project', async ({ page }) => {
    await page.goto('/watchers')
    await page.getByRole('tab', { name: 'Jira' }).click()

    // The API already seeds base_url and username from team.env on startup, but
    // project_key defaults to SDLC — we must change it to SBRO here.
    await page.locator('#jira-base-url').fill(JIRA_INSTANCE_URL)
    await page.locator('#jira-username').fill(JIRA_ACCOUNT_EMAIL)
    await page.locator('#jira-api-token').fill(process.env.JIRA_API_TOKEN ?? '')
    await page.locator('#jira-project-key').fill(JIRA_PROJECT_KEY_SBRO)

    await page.getByRole('button', { name: 'Save Settings' }).click()
    await expect(page.getByText('Jira settings saved successfully.')).toBeVisible({ timeout: 8000 })
  })

  test('step 3 — Build workflow config: fixed assignment to mikejsmith1985', async ({ page }) => {
    // No UI form exists yet for build-workflow config — use the REST API directly.
    // This does NOT bypass the DB; it goes through the full API validation stack.
    const response = await page.request.put(`${ADMIN_API_BASE_URL}/api/config/build-workflow`, {
      data: {
        assignment_mode: 'fixed',
        default_developer: ASSIGNED_DEVELOPER_EMAIL,
      },
    })
    expect(response.ok()).toBeTruthy()
    const body = await response.json()
    expect(body.assignment_mode).toBe('fixed')
    expect(body.default_developer).toBe(ASSIGNED_DEVELOPER_EMAIL)
  })

  test('step 4 — Production workflow config: monitoring backend + defect auto-spawn on', async ({
    page,
  }) => {
    // No UI form exists yet for production-workflow config — use the REST API directly.
    //
    // Monitoring backend selection: when AZURE_APP_INSIGHTS_APP_ID is present in the
    // environment we configure the REAL Azure App Insights backend (the hello-world ACA
    // app's INTRODUCE_BUG toggle produces a genuine failed_request the KQL scan detects).
    // Otherwise we fall back to the deterministic 'simulated' provider so the setup still
    // works in CI / on a box without Azure. The App Insights API key is never sent here —
    // it is injected into the runner at runtime via AZURE_APP_INSIGHTS_API_KEY.
    const azureAppInsightsAppId = process.env.AZURE_APP_INSIGHTS_APP_ID ?? ''
    const isAzureMonitoringConfigured = azureAppInsightsAppId.trim() !== ''
    const monitoringProviderType = isAzureMonitoringConfigured ? 'azure_app_insights' : 'simulated'

    const response = await page.request.put(
      `${ADMIN_API_BASE_URL}/api/config/production-workflow`,
      {
        data: {
          monitoring_provider_type: monitoringProviderType,
          azure_app_insights_app_id: azureAppInsightsAppId,
          // A short window keeps the live drive responsive — recent failed requests only.
          azure_app_insights_query_window_minutes: 15,
          defect_intake_auto_spawn: true,
        },
      }
    )
    expect(response.ok()).toBeTruthy()
    const body = await response.json()
    expect(body.monitoring_provider_type).toBe(monitoringProviderType)
    expect(body.defect_intake_auto_spawn).toBe(true)
  })

  test('step 5 — Run Ready Path test: ServiceNow incident created, success logged', async ({
    page,
  }) => {
    await page.goto('/watchers')
    await page.getByRole('tab', { name: 'Test' }).click()

    // Clear any stale log entries from a previous run so assertions are unambiguous.
    const clearButton = page.getByRole('button', { name: 'Clear' })
    if (await clearButton.isEnabled()) await clearButton.click()

    await page.getByRole('button', { name: 'Run Ready Path Test' }).click()

    // "Created incident XXXXX" success entry appears as soon as the ServiceNow
    // API confirms the ticket was created — no runner needed for this assertion.
    await expect(page.locator('.bg-gray-950').getByText(/Created incident/i)).toBeVisible({
      timeout: 30000,
    })
  })

  test('step 6 — Run HITL Path test: vague incident created, workflow tracking starts', async ({
    page,
  }) => {
    await page.goto('/watchers')
    await page.getByRole('tab', { name: 'Test' }).click()

    await page.getByRole('button', { name: 'Run HITL Path Test' }).click()

    // Confirm the vague-description incident was created. The HITL checkpoint
    // itself fires after the intake runner polls ServiceNow (start runners next).
    await expect(page.locator('.bg-gray-950').getByText(/Created incident/i)).toBeVisible({
      timeout: 30000,
    })

    // "Tracking..." badge confirms the UI is polling for the checkpoint stop-event.
    await expect(page.getByText('Tracking...')).toBeVisible({ timeout: 10000 })
  })

  test('step 7 — Verify saved config persisted correctly via GET /api/config', async ({ page }) => {
    const response = await page.request.get(`${ADMIN_API_BASE_URL}/api/config`)
    expect(response.ok()).toBeTruthy()

    const savedConfig = await response.json()

    // Conversation policy is nested under runtime.conversation_policy in GET /api/config
    expect(savedConfig.runtime?.conversation_policy?.primary_channel_platform).toBe(
      PRIMARY_CHANNEL_PLATFORM_DISCORD
    )
    expect(savedConfig.runtime?.conversation_policy?.sim_hitl_enabled).toBe(true)

    // Jira checks — most critical: project key must be SBRO, not the seeded SDLC
    expect(savedConfig.jira?.base_url).toBe(JIRA_INSTANCE_URL)
    expect(savedConfig.jira?.project_key).toBe(JIRA_PROJECT_KEY_SBRO)
  })
})
