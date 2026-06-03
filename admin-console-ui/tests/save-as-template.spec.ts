// Real (non-mocked) Playwright validation that "Save as template" persists AND surfaces the
// template in the gallery without a page reload. Drives the actual UI against the live admin-api.
// Reproduces the reported bug: a saved template never appeared in the template section.

import { test, expect, request as pwRequest } from '@playwright/test';

test.beforeEach(async () => {
  const ctx = await pwRequest.newContext();
  const reachable = await ctx
    .get('http://localhost:8000/api/status', { timeout: 3000 })
    .then((r) => r.ok())
    .catch(() => false);
  await ctx.dispose();
  test.skip(!reachable, 'admin-api not reachable on :8000 — skipping live save-as-template test.');
});

async function dismissFlowbot(page: import('@playwright/test').Page) {
  for (const name of [/mike/i, /skip for now/i, /^close$/i]) {
    const btn = page.getByRole('button', { name }).first();
    if (await btn.isVisible().catch(() => false)) {
      await btn.click().catch(() => {});
      await page.waitForTimeout(200);
    }
  }
}

test('saving a custom template surfaces it in the gallery without reload', async ({ page }) => {
  // Unique name so the assertion can't pass on a leftover template from a prior run.
  const templateName = `PW Verify ${Date.now()}`;

  await page.goto('/rules');
  await dismissFlowbot(page);

  // Open the "+ Save as template" form (lives in the save bar below the step cards).
  await page.getByRole('button', { name: /\+ save as template/i }).click();
  await page.getByPlaceholder('Template name (required)').fill(templateName);
  await page.getByRole('button', { name: /^save template$/i }).click();

  // The gallery (top of the page) must reload and show the new custom template — no page reload.
  await expect(page.getByRole('heading', { name: templateName })).toBeVisible({ timeout: 15000 });
  // A "Custom" category filter pill now exists, confirming the template is recognized as custom.
  await expect(page.getByRole('button', { name: 'Custom', exact: true })).toBeVisible();
});
