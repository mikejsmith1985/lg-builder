// Real (non-mocked) Playwright validation of "Load fields from Jira" in the Workflow Builder.
// Drives the actual UI against the live admin-api (via the Vite /api proxy). Proves:
//   1. A masked/empty token now shows a CLEAR, actionable error (no more silent nothing).
//   2. A real token (from JIRA_API_TOKEN env) actually renders discovered Jira fields.
//
// Run with the Jira token injected into the environment (Forge vault):
//   JIRA_API_TOKEN=... npx playwright test tests/jira-load-fields.spec.ts --project=chromium

import { test, expect, Page, request as pwRequest } from '@playwright/test';

const JIRA_TOKEN = process.env.JIRA_API_TOKEN;
const JIRA_USER = process.env.JIRA_USERNAME || 'mikejsmith1985@gmail.com';
const JIRA_BASE = 'https://mikejsmith1985.atlassian.net';

// These tests drive the real admin-api (no mocks). Skip cleanly when the backend isn't up
// (e.g. CI without the stack) so the suite never fails for environmental reasons.
test.beforeEach(async () => {
  const ctx = await pwRequest.newContext();
  const reachable = await ctx
    .get('http://localhost:8000/api/status', { timeout: 3000 })
    .then((r) => r.ok())
    .catch(() => false);
  await ctx.dispose();
  test.skip(!reachable, 'admin-api not reachable on :8000 — skipping live Jira field-load test.');
});

/** Dismiss the Flowbot onboarding overlay (user selector -> skip -> close) if present. */
async function dismissFlowbot(page: Page) {
  for (const name of [/mike/i, /skip for now/i, /^close$/i]) {
    const btn = page.getByRole('button', { name }).first();
    if (await btn.isVisible().catch(() => false)) {
      await btn.click().catch(() => {});
      await page.waitForTimeout(200);
    }
  }
}

/** Open the Workflow Builder and expand the Jira Create step card. */
async function openJiraCard(page: Page) {
  await page.goto('/rules');
  await dismissFlowbot(page);
  const builderTab = page.getByRole('tab', { name: /workflow builder/i });
  if (await builderTab.isVisible().catch(() => false)) {
    await builderTab.click();
  }
  // The card label span is inert — the chevron "Expand" button toggles the body. Scope to the
  // Jira Create card (StepCardShell root) and click its Expand control.
  const jiraCard = page.locator('div.rounded-xl.overflow-hidden').filter({ hasText: 'Jira Create' });
  await jiraCard.scrollIntoViewIfNeeded();
  await jiraCard.getByRole('button', { name: 'Expand' }).click();
  // The token input only exists once the card is expanded.
  await expect(page.locator('#jira-token')).toBeVisible({ timeout: 10000 });
}

test('masked/empty token shows a clear, actionable error (not silent)', async ({ page }) => {
  await openJiraCard(page);
  await page.locator('#jira-project').fill('SBRO');
  await page.locator('#jira-token').fill('***'); // masked sentinel
  await page.getByRole('button', { name: /load fields from jira/i }).click();

  // The new backend message must surface verbatim in the card (proves the detail propagates).
  await expect(page.getByText(/Enter your Jira API token/i)).toBeVisible({ timeout: 15000 });
});

test('valid token renders discovered Jira fields', async ({ page }) => {
  test.skip(!JIRA_TOKEN, 'JIRA_API_TOKEN not set — skipping the live happy-path assertion.');
  await openJiraCard(page);
  await page.locator('#jira-url').fill(JIRA_BASE);
  await page.locator('#jira-username').fill(JIRA_USER);
  await page.locator('#jira-token').fill(JIRA_TOKEN!);
  await page.locator('#jira-project').fill('SBRO');
  // Issue Type select defaults to Story, which exists in SBRO.

  await page.getByRole('button', { name: /load fields from jira/i }).click();

  // Fields should render and there should be NO error.
  await expect(page.getByText('Field Configuration')).toBeVisible({ timeout: 20000 });
  await expect(page.getByText('Summary', { exact: false }).first()).toBeVisible();
  await expect(page.getByText(/Failed to load fields/i)).toHaveCount(0);
});
