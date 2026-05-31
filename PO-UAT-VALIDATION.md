# PO-UAT Validation Strategy

## Purpose

This document outlines **User Experience Validation** (UX Testing) for the Admin Console POC. Unlike unit tests that validate "code exists," these tests validate "the user can actually complete their workflow end-to-end."

---

## The Problem We're Solving

Previous validation focused on:
- ✅ Code compiles
- ✅ Endpoints exist
- ✅ Unit tests pass (mocked dependencies)
- ❌ **MISSING: User can actually use the UI to make decisions and see results**

This created a false sense of completeness. A button might exist in code but:
- Not be clickable
- Submit to wrong endpoint
- Not display state changes
- Not persist decisions
- Not update UI after action

---

## PO-UAT Validation Approach

**Test from the Product Owner's perspective:**
1. Can I navigate to the UI?
2. Can I see pending events that need my decision?
3. Can I open a review panel?
4. Can I select a decision (Approve/Reject/Modify)?
5. Can I provide context (responder ID, comments)?
6. Does the form require all necessary fields?
7. Can I submit the decision?
8. Does the UI update to reflect my decision?
9. Can I reopen rejected events?
10. Is everything on mobile usable?

---

## E2E Test Scenarios

### Scenario 1: Approval Flow
```
1. Navigate to Stop Event Queue
2. See list of pending events
3. Click Review on first event
4. Review panel opens showing:
   - Workflow name
   - Stop reason
   - Gap questions (if any)
   - Timeline history (if any)
5. Select "Approve" option
6. Fill responder ID (required)
7. Fill comments (required)
8. Click "Approve" button
9. Panel closes
10. Queue refreshes
✓ USER CAN APPROVE AN EVENT
```

### Scenario 2: Rejection with Reason
```
1. From queue, click Review
2. Panel opens
3. Select "Reject" option
4. Notice button text changes to "Reject"
5. Fill responder ID
6. Fill comments explaining rejection
7. Click "Reject" button
8. Panel closes
9. Event should move to "Resolved" section with "Rejected" badge
✓ USER CAN REJECT AN EVENT WITH REASON
```

### Scenario 3: Mark as Modified
```
1. From queue, click Review
2. Select "Modify (needs changes)" option
3. Notice button text changes
4. Fill responder ID
5. Fill comments with revision guidance
6. Click button
7. Event should show "Modified" status
8. Workflow should re-run with new constraints
✓ USER CAN REQUEST MODIFICATIONS
```

### Scenario 4: Reopen Rejected Event
```
1. Find a rejected event in Resolved section
2. Click "Reopen" button
3. Event moves back to Pending
4. Timeline records the reopen
5. User can review and make new decision
✓ USER CAN REOPEN REJECTED EVENTS
```

### Scenario 5: Form Validation
```
1. Open review panel
2. Try to submit without responder ID
   → Error message appears or field highlights
3. Try to submit without comments
   → Error message appears or field highlights
4. Fill all required fields
5. Submit succeeds
✓ FORM ENFORCES REQUIRED FIELDS
```

### Scenario 6: Mobile Usability
```
1. Set viewport to iPhone 13 (390x844)
2. Navigate to queue
3. Table is readable (might be scrollable)
4. Click Review button
5. Panel displays full screen or modal
6. Form inputs are visible and tappable
7. All buttons are within viewport
8. Can complete full approval workflow
✓ MOBILE LAYOUT IS USABLE
```

### Scenario 7: Close Without Changes
```
1. Open review panel
2. Fill some fields (responder ID)
3. Click Cancel button
4. Panel closes
5. Queue still shows same events (no changes saved)
✓ USER CAN SAFELY CANCEL WITHOUT SAVING
```

---

## Running the Tests

### Prerequisites
```bash
cd admin-console-ui
npm install  # Ensure all dependencies installed
```

### Start the Backend API
```bash
cd workflow-poc
python admin_console_api.py  # Should run on http://localhost:8000
```

### Run E2E Tests (with UI dev server auto-start)
```bash
cd admin-console-ui
npm run test:e2e
```

### Run Specific Test Suite
```bash
npx playwright test tests/stop-event-workflow.spec.ts
```

### Run with UI (Visual Debugging)
```bash
npx playwright test tests/stop-event-workflow.spec.ts --headed
```

### Run on Mobile Emulation
```bash
npx playwright test tests/stop-event-workflow.spec.ts --project="Mobile Safari"
```

### Generate HTML Report
```bash
npm run test:e2e
npx playwright show-report
```

---

## Test Categories

### SMOKE Tests (Quick Validation)
- Page loads and displays table
- First pending event is visible
- Review button is clickable

**Run:** `npx playwright test -g "SMOKE"`

### NAVIGATE Tests (UI Navigation)
- User can open review panel
- Panel displays all sections
- Panel closes when cancelled

**Run:** `npx playwright test -g "NAVIGATE"`

### FORM VALIDATION Tests
- Required fields enforce input
- Field types accept valid values
- Validation errors display clearly

**Run:** `npx playwright test -g "FORM VALIDATION"`

### DECISION Tests (Core Workflows)
- User can approve event
- User can reject event
- User can mark as modified
- User can reopen event

**Run:** `npx playwright test -g "DECISION"`

### UI Tests (Visual/UX)
- Form fields are visible
- Labels are readable
- Button text matches action
- Timeline is readable

**Run:** `npx playwright test -g "UI"`

### CLOSE Tests (Exit Paths)
- User can cancel panel
- Unsaved changes are not persisted
- Cancelled action leaves queue unchanged

**Run:** `npx playwright test -g "CLOSE"`

### MOBILE Tests (Responsive Design)
- Queue loads on mobile
- Buttons are tappable on mobile
- Form fills work on touch
- No horizontal scroll needed

**Run:** `npx playwright test -g "MOBILE"`

---

## Validation Checklist

Before declaring a feature "production-ready," verify:

- [ ] **All E2E tests pass** — No "skipped" tests, no manual workarounds
- [ ] **Approval workflow works** — User can approve and it persists
- [ ] **Rejection workflow works** — User can reject with reason and it persists
- [ ] **Modify workflow works** — User can mark as modified and workflow responds
- [ ] **Reopen works** — User can reopen rejected events
- [ ] **Form validation works** — Can't submit incomplete forms
- [ ] **Mobile works** — All flows complete on mobile viewport
- [ ] **No console errors** — Browser DevTools shows clean logs
- [ ] **No UI glitches** — No flickering, broken layouts, or hidden buttons
- [ ] **Timeline displays** — Users can see decision history
- [ ] **Gap questions display** — If any were sent to Discord, they appear in UI
- [ ] **Auto-refresh works** — UI updates reflect backend changes within 5 seconds
- [ ] **Permissions enforced** — Only logged-in users see sensitive data
- [ ] **Error cases handled** — Network errors don't crash the UI

---

## What This Validates

✅ **User Can Complete the Workflow**
- Full approval/rejection/modification cycle works end-to-end
- Decisions persist across browser refresh
- Workflow orchestrator receives decision and proceeds

✅ **UI is Intuitive**
- Non-technical user understands options (Approve/Reject/Modify)
- Form labels are clear
- Required fields are marked
- Buttons do what their labels say

✅ **Error Handling is User-Friendly**
- Validation errors explain what's wrong
- Network failures don't silently fail
- Users get feedback on submission status

✅ **Responsive Design Works**
- Not just "looks OK" but "fully functional" on mobile
- Buttons are tappable (48px minimum)
- Text is readable without zoom
- No horizontal scroll needed

---

## What This DOES NOT Validate

❌ Performance/Load Testing — Use `npm run test:perf` for this
❌ Security/Auth — Use `npm run test:security` for this
❌ Accessibility (WCAG) — Use automated a11y tools for this
❌ API Rate Limiting — Use load testing for this
❌ Database Consistency — Use integration tests for this

---

## Next Steps

1. **Run baseline:** `npm run test:e2e` to get current pass/fail counts
2. **Fix failures:** Each failure is a real UX problem that needs fixing
3. **Add more scenarios:** Based on user feedback, add more workflows
4. **Automate in CI:** Add E2E tests to GitHub Actions so every PR is validated
5. **Manual walkthrough:** Have actual business users test the flows

---

## References

- **Playwright Docs:** https://playwright.dev/docs/intro
- **E2E Testing Best Practices:** https://playwright.dev/docs/best-practices
- **Mobile Testing:** https://playwright.dev/docs/mobile
- **Visual Comparison:** https://playwright.dev/docs/test-snapshots

---

## Owner

This validation strategy is owned by the PO and reviewed before each release.

Last Updated: [Current Date]
