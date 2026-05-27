// E2E tests for the Workflow Admin Console — tests the happy paths that
// business users follow: checking approvals, managing rules, and viewing metrics.
import { test, expect } from '@playwright/test';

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
  await expect(page.getByRole('button', { name: /add watcher/i })).toBeVisible();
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
  // Should show the pending events from mock data
  await expect(page.getByText('Pending')).toBeVisible({ timeout: 5000 });
});

test('opens review panel when Review button is clicked', async ({ page }) => {
  await page.goto('/approvals');
  // Click the first Review button for a pending event
  await page.getByRole('button', { name: /review/i }).first().click();
  // The review panel should appear with approval form
  await expect(page.getByText(/approve/i)).toBeVisible();
  await expect(page.getByPlaceholder(/email/i)).toBeVisible();
});

test('happy path: submit approval for a stop event', async ({ page }) => {
  await page.goto('/approvals');
  
  // Open the review panel for the first pending event
  await page.getByRole('button', { name: /review/i }).first().click();
  
  // Fill in the approval form
  const emailInput = page.getByPlaceholder(/email/i);
  await emailInput.fill('reviewer@company.com');
  
  const commentsInput = page.getByPlaceholder(/comments/i);
  await commentsInput.fill('Reviewed and approved — all required fields now present.');
  
  // Submit the approval (mock will handle the response)
  const submitButton = page.getByRole('button', { name: /approve/i }).last();
  await submitButton.click();
});

// ── Workflow editor tests ─────────────────────────────────────────────────

test('workflow editor loads and shows existing workflows', async ({ page }) => {
  await page.goto('/rules');
  // Mock data should show existing workflows in the table
  await expect(page.getByText('Incident Triage Workflow')).toBeVisible({ timeout: 5000 });
});

test('add workflow form toggles on button click', async ({ page }) => {
  await page.goto('/rules');
  // Form should be hidden initially
  const addButton = page.getByRole('button', { name: /add workflow/i });
  await addButton.click();
  // Form should now be visible
  await expect(page.getByPlaceholder(/workflow name/i)).toBeVisible();
});

// ── Watcher manager tests ─────────────────────────────────────────────────

test('watcher manager displays watcher table', async ({ page }) => {
  await page.goto('/watchers');
  await expect(page.getByText('ServiceNow Production')).toBeVisible({ timeout: 5000 });
});

// ── Notification routes tests ─────────────────────────────────────────────

test('notification routes page loads and shows routes', async ({ page }) => {
  await page.goto('/routes');
  await expect(page.getByText('Engineering Alerts')).toBeVisible({ timeout: 5000 });
});

// ── Responsive layout tests ───────────────────────────────────────────────

test('mobile: hamburger menu button is visible on small screens', async ({ page }) => {
  // Use mobile viewport
  await page.setViewportSize({ width: 375, height: 667 });
  await page.goto('/');
  // Hamburger button should be visible on mobile
  await expect(page.getByLabel(/toggle navigation menu/i)).toBeVisible();
});
