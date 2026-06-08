# Workflow Spec: Production Defect Response
> Feed this file into the Admin Console Flowbot to build the pipeline.
> Paste the contents into the workflow builder chat and say:
> **"Build this workflow from the spec below."**

---

## Workflow Name
Production Defect Response

## One-Line Description
Automates the full chain from ServiceNow Problem to resolved Jira Defect, including AI triage, developer notification, AI-assisted fix, automated testing, deployment, and SNow auto-close.

---

## Trigger

- **System:** ServiceNow
- **Record type:** Problem (`problem` table)
- **Condition:** Problem state transitions to Active (`state = 1`)
- **Mechanism:** Business Rule fires → webhook → DBAI intake

---

## Flow Diagram

```mermaid
flowchart TD
    A[SNow Problem — Active] --> B[DBAI Webhook Receiver]
    B --> C[AI Triage Analysis]
    C --> D{HITL: Dev Lead\nConfirms Triage}
    D -->|Approved| E[Create Jira Defect]
    D -->|Override & Approve| E
    D -->|Rejected| C
    E --> F[Notify Developer via Discord]
    F --> G[AI-Assisted Fix Generation]
    G --> H{HITL: Developer\nReviews Fix}
    H -->|Approved| I[Submit PR + Run Test Suite]
    H -->|Rejected / Revise| G
    I --> J{Tests Pass?}
    J -->|Yes| K{HITL: Release Owner\nApproves Deploy}
    J -->|No — retry| G
    J -->|No — escalate| L[Escalate to Senior Engineer]
    K -->|Approved| M[Deploy to Target Environment]
    K -->|Rejected| G
    M --> N[SNow Problem Auto-Close]
    N --> O[Post RCA Summary to SNow + Jira]
```

---

## Step Details

### Step 1: AI Triage Analysis
**What it does:** Reads the SNow Problem description and attachment context, then produces a structured triage report.

**AI tasks:**
- Identify affected component(s) and service(s)
- Hypothesize root cause category: regression / config drift / data corruption / infrastructure
- Suggest severity (P1–P4) based on impact language and business service affected
- Suggest assignee based on component ownership map
- Estimate blast radius (how many users / services affected)

**Output fields:**
- `severity` (P1–P4)
- `root_cause_hypothesis` (free text)
- `affected_components` (list)
- `suggested_assignee` (person/team)
- `blast_radius_summary` (free text)
- `confidence_score` (0–100)

---

### Step 2: HITL Gate — Triage Review
**Actor:** Dev Lead (or on-call lead)
**Interface:** Discord notification + Admin Console review queue

**Approver sees:**
- SNow Problem summary
- AI triage report with confidence score
- Suggested severity and assignee
- Option to override any field before approving

**Outcomes:**
- **Approve** → proceed to Jira Defect creation with AI-suggested values
- **Override + Approve** → proceed with corrected values
- **Reject** → AI re-triages with feedback comment

---

### Step 3: Create Jira Defect
**Issue type:** Bug

**Auto-populated fields:**
- `summary` — derived from SNow Problem short description
- `description` — full triage report (root cause, blast radius, affected components)
- `component` — from triage output
- `priority` — mapped from triage severity (P1→Critical, P2→High, P3→Medium, P4→Low)
- `assignee` — from triage suggested assignee
- `labels` — `ai-triaged`, `snow-linked`
- `external_link` — SNow Problem number + URL

**Bi-directional link:** SNow Problem gets the Jira Defect key in its description field.

---

### Step 4: Developer Notification
**Channel:** Discord (assigned developer's DM + team channel)

**Message includes:**
- Jira Defect link + key
- SNow Problem link
- AI triage summary (2–3 sentences)
- Affected components list
- Severity and blast radius
- One-click action to open Jira

**Goal:** Developer has full context before they open Jira. Zero archaeology required.

---

### Step 5: AI-Assisted Fix Generation
**What it does:** Analyzes the defect context, scans relevant source files, and generates a fix candidate.

**AI tasks:**
- Locate relevant source files based on affected components
- Analyze recent commits to the affected area (last 14 days)
- Generate a fix: either a concrete code diff or structured fix guidance
- Explain the rationale and flag any risk areas

**Output:**
- Code diff (if concrete fix is possible)
- Or: structured fix guidance with file pointers
- Risk flags (e.g., "this touches auth middleware — review carefully")
- Confidence score

---

### Step 6: HITL Gate — Developer Reviews Fix
**Actor:** Assigned developer
**Interface:** Discord + Admin Console

**Developer sees:**
- AI-generated diff or fix guidance
- Rationale and risk flags
- Link to relevant source files
- Confidence score

**Outcomes:**
- **Approve** → PR submitted automatically; test suite triggered
- **Revise** → developer edits the fix manually; PR submitted when ready
- **Reject** → AI regenerates with developer's feedback

---

### Step 7: Automated Testing
**Trigger:** PR branch created

**Actions:**
- Run full test suite against the PR branch
- Attach pass/fail results to the Jira Defect comment
- Flag any new test failures introduced by the fix

**On failure:**
- Notify developer
- Loop back to Step 5 (AI re-attempts fix with test failure context)
- After 3 failed attempts → escalate to senior engineer (exit normal flow)

---

### Step 8: HITL Gate — Deploy Approval
**Actor:** Release Owner (or on-call release manager)
**Interface:** Discord + Admin Console

**Approver sees:**
- Test results summary
- Diff of what will be deployed
- Affected services and environment
- Blast radius reminder from triage

**Outcomes:**
- **Approve** → deployment triggered
- **Reject** → back to developer with notes

---

### Step 9: Deploy
- Deploy PR branch to target environment
- Record: deployment timestamp, commit SHA, deployer identity, environment
- Post deployment status to Jira Defect comment

---

### Step 10: SNow Auto-Close + RCA
- Set SNow Problem state → Resolved
- Populate:
  - `close_code`: "Solution provided"
  - `close_notes`: AI-generated resolution summary (what was fixed + root cause confirmed)
  - `work_notes`: Linked Jira Defect key + merged GitHub PR URL + deployment timestamp
- Post summary back to Jira Defect (close the bi-directional loop)

---

## Exit Paths

| Scenario | Exit |
|---|---|
| Normal resolution | Steps 1–10 complete; SNow closed |
| AI confidence < 40% at triage | Escalate immediately to senior engineer; no auto-Jira |
| 3 test failures on fix attempt | Escalate; flag as "needs human root cause analysis" |
| Deploy rejected twice | Escalate to release manager + dev lead |

---

## Notes for Flowbot

- This workflow is structurally similar to the existing **Idea → R&D Intake** pipeline. Reuse the SNow webhook receiver and HITL Discord notification patterns.
- The key differences from the existing workflow: input is a **Problem** record (not Incident), output is a **Bug** issue type in Jira (not Story), and there is an explicit **Test** step before deploy.
- The bi-directional SNow ↔ Jira link pattern from the existing Jira↔SNow sync work applies here directly.
- DoD (Definition of Done) gate: SNow auto-close should only fire after a **merged GitHub PR** is linked — same pattern as the existing `JiraDoneCloseTrigger`.
