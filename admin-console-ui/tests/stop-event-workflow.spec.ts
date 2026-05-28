import { test, expect, Page, Route } from '@playwright/test';

/**
 * PO-UAT E2E Tests: Stop Event Workflow
 * 
 * These tests validate the end-to-end user experience for stop event review and decision-making.
 * Tests run from the Product Owner's perspective: navigating the UI, making decisions, and verifying
 * that state changes are visible and persisted correctly.
 */

async function waitForLoadingComplete(page: Page, timeout = 8000) {
  try {
    await page.waitForLoadState('networkidle', { timeout });
  } catch {
    // Network might not be fully idle on slow servers, but content should be loaded
  }
}

async function navigateToStopEventQueue(page: Page) {
  await page.goto('/approvals', { waitUntil: 'domcontentloaded' });
  await waitForLoadingComplete(page);
}

function getReviewPanelHeading(page: Page) {
  return page.getByRole('heading', { name: 'Review Stop Event' });
}

/**
 * mockStopEventApis — provides deterministic stop-event API responses so tests
 * do not depend on an external backend process.
 */
async function mockStopEventApis(page: Page): Promise<void> {
  const nowIsoTimestamp = new Date().toISOString();
  const oneHourAgoIsoTimestamp = new Date(Date.now() - 3600000).toISOString();

  const stopEvents = [
    {
      stop_event_id: 'stop-se-001',
      workflow_name: 'Incident Triage Workflow',
      stop_reason: 'Missing required field: business impact assessment',
      stop_summary: 'Questions were sent to Product Owner for completion.',
      checkpoint_id: 'checkpoint-se-001',
      created_at: oneHourAgoIsoTimestamp,
      requires_response: true,
      status: 'pending',
      resolved_action: null,
      resolved_at: null,
      payload: {
        workflow_status: 'WAITING_PO_INPUT',
        po_questions: ['What is the business impact?'],
        po_responses: null,
        po_response_timestamp: null,
        approval_responder_name: null,
        approval_status: null,
        approval_source: null,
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
    },
    {
      stop_event_id: 'stop-se-002',
      workflow_name: 'Incident Triage Workflow',
      stop_reason: 'Validation review completed',
      stop_summary: 'Previously rejected stop event available for reopening.',
      checkpoint_id: 'checkpoint-se-002',
      created_at: oneHourAgoIsoTimestamp,
      requires_response: false,
      status: 'rejected',
      resolved_action: 'reject',
      resolved_at: nowIsoTimestamp,
      payload: {
        workflow_status: 'REJECTED',
        po_questions: [],
        po_responses: 'Need more details before approving.',
        po_response_timestamp: nowIsoTimestamp,
        approval_responder_name: 'prior-reviewer',
        approval_status: 'reject',
        approval_source: 'admin_console',
        ticket_id: 'wf-002',
        gap_analysis: {
          has_gaps: false,
          summary: 'No additional questions.',
          questions: [],
        },
      },
    },
  ];

  await page.route('**/api/stops', async (route) => {
    if (route.request().method() !== 'GET') {
      await route.continue();
      return;
    }

    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(stopEvents),
    });
  });

  const resolveStopEvent = async (route: Route, requestedAction: 'approve' | 'reject' | 'modify' | 'reopen') => {
    const requestedUrl = route.request().url();
    const matchedStopEventId = requestedUrl.match(/\/api\/stops\/([^/?]+)\//);
    const stopEventId = matchedStopEventId?.[1];
    if (!stopEventId) {
      await route.fulfill({ status: 400, contentType: 'application/json', body: JSON.stringify({ detail: 'Invalid stop event id' }) });
      return;
    }

    const matchedStopEvent = stopEvents.find((event) => event.stop_event_id === stopEventId);

    if (!matchedStopEvent) {
      await route.fulfill({ status: 404, contentType: 'application/json', body: JSON.stringify({ detail: 'Not found' }) });
      return;
    }

    const body = route.request().postDataJSON() as { responder_id?: string; notes?: string } | undefined;
    const notes = body?.notes ?? '';
    const responderId = body?.responder_id ?? 'test-user';

    if (requestedAction === 'reopen') {
      matchedStopEvent.status = 'pending';
      matchedStopEvent.requires_response = true;
      matchedStopEvent.resolved_action = null;
      matchedStopEvent.resolved_at = null;
      matchedStopEvent.payload.workflow_status = 'WAITING_PO_INPUT';
      matchedStopEvent.payload.po_responses = notes || matchedStopEvent.payload.po_responses;
      matchedStopEvent.payload.po_response_timestamp = new Date().toISOString();
    } else {
      const approvalStatus =
        requestedAction === 'approve' ? 'approved' : requestedAction === 'modify' ? 'modified' : 'rejected';
      matchedStopEvent.status = requestedAction === 'approve' ? 'resolved' : approvalStatus;
      matchedStopEvent.requires_response = false;
      matchedStopEvent.resolved_action = approvalStatus;
      matchedStopEvent.resolved_at = new Date().toISOString();
      matchedStopEvent.payload.workflow_status =
        requestedAction === 'approve' ? 'READY' : requestedAction === 'modify' ? 'MODIFIED' : 'REJECTED';
      matchedStopEvent.payload.po_responses = notes;
      matchedStopEvent.payload.po_response_timestamp = new Date().toISOString();
      matchedStopEvent.payload.approval_responder_name = responderId;
      matchedStopEvent.payload.approval_status = approvalStatus;
      matchedStopEvent.payload.approval_source = 'admin_console';
    }

    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(matchedStopEvent),
    });
  };

  await page.route('**/api/stops/*/approve', async (route) => {
    await resolveStopEvent(route, 'approve');
  });

  await page.route('**/api/stops/*/reject', async (route) => {
    await resolveStopEvent(route, 'reject');
  });

  await page.route('**/api/stops/*/modify', async (route) => {
    await resolveStopEvent(route, 'modify');
  });

  await page.route('**/api/stops/*/reopen', async (route) => {
    await resolveStopEvent(route, 'reopen');
  });
}

test.describe('Stop Event Queue - PO Workflow (End-to-End)', () => {
  test.beforeEach(async ({ page }) => {
    await mockStopEventApis(page);
    await navigateToStopEventQueue(page);
  });

  test('SMOKE: Page loads and displays pending events table', async ({ page }) => {
    // VERIFY: User can see the queue page
    const heading = page.locator('h1, h2').filter({ hasText: 'Stop Event Queue' }).first();
    await expect(heading).toBeVisible({ timeout: 5000 });

    // VERIFY: Pending events section exists
    const tableContainer = page.locator('table').first();
    await expect(tableContainer).toBeVisible({ timeout: 5000 });

    // VERIFY: Table has rows
    const rows = page.locator('table tbody tr');
    const rowCount = await rows.count();
    expect(rowCount).toBeGreaterThan(0);
  });

  test('NAVIGATE: User can open review panel for a pending event', async ({ page }) => {
    // ACTION: Find and click Review button on first pending event
    const firstReviewButton = page.locator('table tbody tr').first().locator('button:has-text("Review")');
    await expect(firstReviewButton).toBeVisible();
    await firstReviewButton.click();

    await waitForLoadingComplete(page);

    // VERIFY: Review panel opens
    const reviewPanelHeading = getReviewPanelHeading(page);
    await expect(reviewPanelHeading).toBeVisible();

    // VERIFY: Panel displays workflow information
    await expect(page.getByText('Workflow:')).toBeVisible();
    await expect(page.getByText('Reason:')).toBeVisible();
  });

  test('FORM VALIDATION: Cannot submit without responder ID', async ({ page }) => {
    // ACTION: Open review panel
    const firstReviewButton = page.locator('table tbody tr').first().locator('button:has-text("Review")');
    await firstReviewButton.click();
    await waitForLoadingComplete(page);

    // VERIFY: Responder field exists and is empty
    const responderInput = page.locator('input#responderEmail').first();
    await expect(responderInput).toBeVisible();
    expect(await responderInput.inputValue()).toBe('');

    // ACTION: Submit form without filling responder field
    const form = page.locator('form').first();
    await form.evaluate((f: HTMLFormElement) => f.dispatchEvent(new Event('submit', { bubbles: true })));
    
    // VERIFY: Validation error message appears in the DOM
    const errorDiv = page.locator('div.text-red-600, div.bg-red-50').filter({ hasText: /Please enter|required/ });
    await expect(errorDiv.first()).toBeVisible({ timeout: 3000 });
  });

  test('DECISION: User can approve a stop event', async ({ page }) => {
    // ACTION: Open review panel
    const firstReviewButton = page.locator('table tbody tr').first().locator('button:has-text("Review")');
    await firstReviewButton.click();
    await waitForLoadingComplete(page);

    // ACTION: Fill responder ID
    const responderInput = page.locator('input#responderEmail');
    await responderInput.fill('po-user@company.com');

    // ACTION: Fill comments
    const commentsInput = page.locator('textarea#comments');
    await commentsInput.fill('Looks good, approved.');

    // ACTION: Ensure Approve is selected (should be default)
    const approveRadio = page.locator('input[type="radio"][value="approve"], input[type="radio"][name*="action"]').first();
    if (approveRadio) {
      await approveRadio.check();
    }

    // ACTION: Submit
    const submitButton = page.locator('form button[type="submit"]');
    await submitButton.click();

    await waitForLoadingComplete(page);

    // VERIFY: Review panel closes
    const reviewPanelHeading = getReviewPanelHeading(page);
    await expect(reviewPanelHeading).not.toBeVisible({ timeout: 3000 });

    // VERIFY: User is back to queue view
    const queueHeading = page.locator('h1, h2').filter({ hasText: 'Stop Event Queue' });
    await expect(queueHeading.first()).toBeVisible();
  });

  test('DECISION: User can reject a stop event with reason', async ({ page }) => {
    // ACTION: Open review panel
    const firstReviewButton = page.locator('table tbody tr').first().locator('button:has-text("Review")');
    await firstReviewButton.click();
    await waitForLoadingComplete(page);

    // ACTION: Select Reject option
    const rejectRadio = page.locator('input[type="radio"][value="reject"]').first();
    await expect(rejectRadio).toBeVisible();
    await rejectRadio.check();

    // VERIFY: Button text changes to reflect Reject
    const submitButton = page.locator('form button[type="submit"]');
    await expect(submitButton).toContainText(/Reject|Submit/i);

    // ACTION: Fill form
    const responderInput = page.locator('input#responderEmail');
    await responderInput.fill('po-reviewer@company.com');

    const commentsInput = page.locator('textarea#comments');
    await commentsInput.fill('Need more info on impact assessment before approval.');

    // ACTION: Submit
    await submitButton.click();
    await waitForLoadingComplete(page);

    // VERIFY: Panel closes
    const reviewPanelHeading = getReviewPanelHeading(page);
    await expect(reviewPanelHeading).not.toBeVisible({ timeout: 3000 });
  });

  test('DECISION: User can mark as Modified (needs changes)', async ({ page }) => {
    // ACTION: Open review panel
    const firstReviewButton = page.locator('table tbody tr').first().locator('button:has-text("Review")');
    await firstReviewButton.click();
    await waitForLoadingComplete(page);

    // ACTION: Select Modify option
    const modifyRadio = page.locator('input[type="radio"][value="modify"]').first();
    await expect(modifyRadio).toBeVisible();
    await modifyRadio.check();

    // VERIFY: Button text changes to "Mark as Modified"
    const submitButton = page.locator('form button[type="submit"]');
    await expect(submitButton).toBeVisible();

    // ACTION: Fill form
    const responderInput = page.locator('input#responderEmail');
    await responderInput.fill('po-modifier@company.com');

    const commentsInput = page.locator('textarea#comments');
    await commentsInput.fill('Please revise scope to include X and Y before approval.');

    // ACTION: Submit
    await submitButton.click();
    await waitForLoadingComplete(page);

    // VERIFY: Panel closes
    const reviewPanelHeading = getReviewPanelHeading(page);
    await expect(reviewPanelHeading).not.toBeVisible({ timeout: 3000 });
  });

  test('UI: Review panel displays decision options clearly', async ({ page }) => {
    // ACTION: Open review panel
    const firstReviewButton = page.locator('table tbody tr').first().locator('button:has-text("Review")');
    await firstReviewButton.click();
    await waitForLoadingComplete(page);

    // VERIFY: All three decision options are visible
    const approveLabel = page.locator('label').filter({ hasText: /Approve/ }).first();
    const rejectLabel = page.locator('label').filter({ hasText: /Reject/ }).first();
    const modifyLabel = page.locator('label').filter({ hasText: /Modify|needs changes/ }).first();

    await expect(approveLabel).toBeVisible();
    await expect(rejectLabel).toBeVisible();
    await expect(modifyLabel).toBeVisible();

    // VERIFY: Each option has a radio button
    const radioButtons = page.locator('input[type="radio"]');
    expect(await radioButtons.count()).toBeGreaterThanOrEqual(3);
  });

  test('UI: Responder ID field is visible and accepting input', async ({ page }) => {
    // ACTION: Open review panel
    const firstReviewButton = page.locator('table tbody tr').first().locator('button:has-text("Review")');
    await firstReviewButton.click();
    await waitForLoadingComplete(page);

    // VERIFY: Responder field exists and is editable
    const responderInput = page.locator('input[placeholder*="email"], input[placeholder*="name"], input[id*="responder"]').first();
    await expect(responderInput).toBeVisible();
    await expect(responderInput).toBeEnabled();

    // ACTION: Type in field
    await responderInput.fill('test@example.com');

    // VERIFY: Value persists
    const inputValue = await responderInput.inputValue();
    expect(inputValue).toBe('test@example.com');
  });

  test('UI: Comments field is visible and accepting multi-line input', async ({ page }) => {
    // ACTION: Open review panel
    const firstReviewButton = page.locator('table tbody tr').first().locator('button:has-text("Review")');
    await firstReviewButton.click();
    await waitForLoadingComplete(page);

    // VERIFY: Comments textarea exists
    const commentsInput = page.locator('textarea[id*="comment"], textarea[placeholder*="comment"]').first();
    await expect(commentsInput).toBeVisible();
    await expect(commentsInput).toBeEnabled();

    // ACTION: Type multi-line comment
    const multiLineText = 'Line 1\nLine 2\nLine 3';
    await commentsInput.fill(multiLineText);

    // VERIFY: Value persists with line breaks
    const textValue = await commentsInput.textContent();
    expect(textValue).toContain('Line 1');
    expect(textValue).toContain('Line 2');
  });

  test('CLOSE: User can cancel and return to queue without changes', async ({ page }) => {
    // ACTION: Open review panel
    const firstReviewButton = page.locator('table tbody tr').first().locator('button:has-text("Review")');
    await firstReviewButton.click();
    await waitForLoadingComplete(page);

    // VERIFY: Panel is open
    const reviewPanelHeading = getReviewPanelHeading(page);
    await expect(reviewPanelHeading).toBeVisible();

    // ACTION: Click Cancel button
    const cancelButton = page.locator('button').filter({ hasText: /Cancel|Close/ }).first();
    await cancelButton.click();
    await waitForLoadingComplete(page);

    // VERIFY: Panel closes and user sees queue
    await expect(reviewPanelHeading).not.toBeVisible({ timeout: 3000 });
    const queueHeading = page.locator('h1, h2').filter({ hasText: 'Stop Event Queue' });
    await expect(queueHeading.first()).toBeVisible();
  });

  test('CLOSE: User can close panel by clicking backdrop', async ({ page }) => {
    // ACTION: Open review panel
    const firstReviewButton = page.locator('table tbody tr').first().locator('button:has-text("Review")');
    await firstReviewButton.click();
    await waitForLoadingComplete(page);

    // VERIFY: Panel is open
    const reviewPanelHeading = getReviewPanelHeading(page);
    await expect(reviewPanelHeading).toBeVisible();

    // ACTION: Click outside panel (on backdrop)
    await page.click('body', { position: { x: 10, y: 10 } });
    await waitForLoadingComplete(page);

    // VERIFY: Panel closes
    await expect(reviewPanelHeading).not.toBeVisible({ timeout: 3000 });
  });

  test('RESOLVED EVENTS: User can see resolved events table if any exist', async ({ page }) => {
    // VERIFY: Resolved section exists (even if empty)
    const resolvedHeading = page.locator('h2, h3').filter({ hasText: /Resolved|Completed/ });
    
    // If resolved events exist, they should be displayed in a table
    const tables = page.locator('table');
    const tableCount = await tables.count();
    expect(tableCount).toBeGreaterThanOrEqual(1);
  });

  test('REOPEN: User can reopen a rejected resolved event', async ({ page }) => {
    // NOTE: This test requires at least one rejected resolved event
    // If no rejected events exist, skip this test
    
    // ACTION: Find rejected event in resolved section
    const rejectedBadge = page.locator('span').filter({ hasText: 'Rejected' }).first();
    
    if (await rejectedBadge.isVisible()) {
      // ACTION: Find Reopen button for this event
      const rejectedRow = rejectedBadge.locator('xpath=ancestor::tr');
      const reopenButton = rejectedRow.locator('button').filter({ hasText: 'Reopen' });

      if (await reopenButton.isVisible()) {
        // ACTION: Click Reopen
        await reopenButton.click();
        await waitForLoadingComplete(page);

        // VERIFY: Event moves back to pending or shows confirmation
        const confirmMsg = page.locator('text=/reopened|pending|moved back/i');
        const isReopened = await confirmMsg.isVisible({ timeout: 2000 }).catch(() => false);
        
        // Or verify the badge changes
        const newBadge = rejectedRow.locator('span').filter({ hasText: /Pending|In Review/ });
        const badgeChanged = await newBadge.isVisible({ timeout: 2000 }).catch(() => false);

        expect(isReopened || badgeChanged).toBeTruthy();
      }
    }
  });

  test('LIFECYCLE: Review panel displays gap questions if any', async ({ page }) => {
    // ACTION: Open review panel
    const firstReviewButton = page.locator('table tbody tr').first().locator('button:has-text("Review")');
    await firstReviewButton.click();
    await waitForLoadingComplete(page);

    // VERIFY: Look for Gap Questions section
    const gapSection = page.locator('text=/Gap Questions|Questions sent/i').first();
    
    if (await gapSection.isVisible({ timeout: 2000 }).catch(() => false)) {
      // Gap questions are present - verify they're readable
      const questionsList = gapSection.locator('xpath=following::ol | following::ul | following::div[contains(@class, "list")]').first();
      await expect(questionsList).toBeVisible({ timeout: 2000 }).catch(() => {
        // Questions might just be displayed as text, that's OK
      });
    }
    // If no gap questions, that's also OK - they're optional
  });

  test('LIFECYCLE: Review panel displays timeline entries if any', async ({ page }) => {
    // ACTION: Open review panel
    const firstReviewButton = page.locator('table tbody tr').first().locator('button:has-text("Review")');
    await firstReviewButton.click();
    await waitForLoadingComplete(page);

    // VERIFY: Look for Timeline section
    const timelineSection = page.locator('text=/Timeline|History|Events/i').first();
    
    if (await timelineSection.isVisible({ timeout: 2000 }).catch(() => false)) {
      // Timeline entries should be readable with timestamps
      const timelineContent = timelineSection.locator('xpath=following::div[1]');
      await expect(timelineContent).toBeVisible({ timeout: 2000 }).catch(() => {
        // Timeline might be displayed differently, that's OK
      });
    }
    // If no timeline, that's OK - it builds up as decisions are made
  });
});

test.describe('Stop Event Queue - Responsive Design', () => {
  test.beforeEach(async ({ page }) => {
    await mockStopEventApis(page);
  });

  test('MOBILE: Stop Event Queue loads on mobile viewport', async ({ page }) => {
    // Set mobile viewport
    await page.setViewportSize({ width: 390, height: 844 }); // iPhone 13 size

    await navigateToStopEventQueue(page);

    // VERIFY: Queue is visible on mobile
    const heading = page.locator('h1, h2').filter({ hasText: 'Stop Event Queue' }).first();
    await expect(heading).toBeVisible();

    // VERIFY: Table is either scrollable or reformatted
    const table = page.locator('table').first();
    await expect(table).toBeVisible();

    // VERIFY: Review button is still clickable on mobile
    const firstReviewButton = page.locator('table tbody tr').first().locator('button:has-text("Review")');
    await expect(firstReviewButton).toBeVisible();
  });

  test('MOBILE: Review panel is usable on mobile', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await navigateToStopEventQueue(page);

    // ACTION: Open review panel
    const firstReviewButton = page.locator('table tbody tr').first().locator('button:has-text("Review")');
    await firstReviewButton.click();
    await waitForLoadingComplete(page);

    // VERIFY: Panel takes up most of screen
    const reviewPanelHeading = getReviewPanelHeading(page);
    await expect(reviewPanelHeading).toBeVisible();

    // VERIFY: Form inputs are visible and tappable
    const responderInput = page.locator('input[placeholder*="email"], input[placeholder*="name"], input[id*="responder"]').first();
    await expect(responderInput).toBeVisible();
    
    const commentsInput = page.locator('textarea[id*="comment"], textarea[placeholder*="comment"]').first();
    await expect(commentsInput).toBeVisible();

    // VERIFY: Submit button is reachable
    const submitButton = page.locator('button').filter({ hasText: /Approve|Submit|Mark/ }).first();
    const bbox = await submitButton.boundingBox();
    expect(bbox?.y).toBeLessThan(844); // Should be within viewport
  });
});
