---
name: evaluate-jira-readiness
description: >
  Evaluates a Jira issue against the team's Definition of Ready (DoR) criteria
  and posts a structured assessment comment directly to the ticket. Use this
  skill before a sprint planning session to surface issues that are not yet
  ready for development.
---

# Evaluate Jira Readiness (Definition of Ready)

## Keywords

`definition of ready`, `DoR`, `backlog refinement`, `sprint planning`, `story readiness`,
`acceptance criteria`, `story points`, `ticket quality`, `jira readiness check`

---

## Overview

This skill evaluates a Jira issue against a structured Definition of Ready (DoR) checklist
and posts the result as a formatted comment on the ticket. It is designed to run before
sprint planning or backlog refinement sessions to proactively surface issues that will
block a development team from starting work confidently.

The evaluation distinguishes between **Required** criteria (must pass before a ticket is
sprint-ready) and **Recommended** criteria (best-practice signals that improve flow but
are not hard blockers). The agent uses `sooperset/mcp-atlassian` tools exclusively — no
external APIs or manual lookups are needed.

### When to use this skill

- Before sprint planning, to pre-screen tickets in the "Ready for Sprint" column
- During backlog refinement, to give PMs and leads structured feedback on ticket quality
- As part of a CI/CD-adjacent quality gate triggered when a ticket moves to a "Ready" status
- When a developer picks up a ticket and wants a fast sanity check on completeness

### When NOT to use this skill

- Do **not** run this skill on sub-tasks — evaluate the parent story instead
- Do **not** run this skill on tickets with status "In Progress" or later — use the
  `evaluate-jira-done` skill for those
- Do **not** use this skill as a substitute for human product review; it checks structural
  completeness, not business correctness
- Do **not** apply it to Epic-level issues — Epics have different completeness requirements

---

## DoR Criteria Reference

The following criteria are evaluated in order. Each criterion maps directly to a check
performed in Step 3 of the workflow.

### Required Criteria (❌ = fails DoR gate)

| # | Criterion | Pass Condition |
|---|-----------|----------------|
| R1 | **Summary is descriptive** | Summary is present, ≥ 10 characters, and does not match placeholder patterns such as `bug fix`, `update`, `todo`, `fix`, `task`, `story`, `ticket`, or other single-word generics |
| R2 | **Description has meaningful content** | Description field is present and contains ≥ 50 characters of non-whitespace text |
| R3 | **Acceptance criteria are defined** | Description or a custom field contains at least one of: `Acceptance Criteria`, `Given`, `When`, `Then`, `AC:`, `Scenario:`, or a clearly labelled acceptance section |
| R4 | **Effort estimate is set** | Story Points field (or equivalent estimate field) is set to a non-zero numeric value |

### Recommended Criteria (⚠️ = advisory warning only)

| # | Criterion | Pass Condition |
|---|-----------|----------------|
| REC1 | **Priority is set** | Priority field is not null and not "Unprioritized" |
| REC2 | **Assignee is set** | Assignee field is populated |
| REC3 | **Issue type is appropriate** | Issue type is one of: Story, Bug, Task, Spike — not "Epic" or empty |

---

## Workflow

### Step 1 — Identify the target issue

Determine the Jira issue key to evaluate. The issue key is typically provided directly
by the user (e.g., `PROJ-123`). If the user provides a URL, extract the issue key from
the path segment.

**Validation:** Confirm the key matches the pattern `[A-Z]+-[0-9]+` before proceeding.
If the key is ambiguous or missing, ask the user to confirm before calling any tools.

---

### Step 2 — Fetch full issue details

Call `jira_get_issue` to retrieve the complete issue object, including all fields needed
for evaluation.

```
Tool: jira_get_issue
Input:
  issue_key: "<ISSUE_KEY>"
```

**Fields to capture from the response:**

| Field | JSON path (approximate) |
|-------|------------------------|
| Summary | `fields.summary` |
| Description | `fields.description` (may be Atlassian Document Format — extract plain text) |
| Story Points | `fields.story_points` or `fields.customfield_10016` or `fields.customfield_10028` |
| Priority | `fields.priority.name` |
| Assignee | `fields.assignee.displayName` |
| Issue Type | `fields.issuetype.name` |
| Status | `fields.status.name` |
| Status Category | `fields.status.statusCategory.key` |
| Parent / Epic Link | `fields.parent` or `fields.customfield_10014` |

> **Note on Story Points:** The custom field key for story points varies by Jira instance.
> Check both `customfield_10016` and `customfield_10028`. If neither is set, look for a
> field whose name contains "story" or "points" in the field metadata.

> **Note on Description format:** Jira Cloud returns descriptions as Atlassian Document
> Format (ADF) JSON. Extract all `text` node content for analysis. Jira Data Center may
> return plain text or wiki markup — treat the raw string directly.

---

### Step 3 — Evaluate each DoR criterion

Evaluate the issue data against each criterion in the table above. For each criterion,
produce a result object:

```
{
  "id": "R1",
  "label": "Summary is descriptive",
  "status": "pass" | "fail" | "warn",
  "required": true | false,
  "detail": "<one-line explanation of why this passed or failed>"
}
```

**Evaluation logic per criterion:**

**R1 — Summary is descriptive**
- Fail if `summary` is null or empty
- Fail if `len(summary.strip()) < 10`
- Fail if `summary.strip().lower()` is an exact or substring match for any of:
  `["bug", "bug fix", "bugfix", "fix", "update", "todo", "to do", "task", "story",
  "ticket", "issue", "wip", "tbd", "placeholder", "untitled"]`

**R2 — Description has meaningful content**
- Fail if description is null, empty, or contains only whitespace
- Fail if extracted plain-text length < 50 characters

**R3 — Acceptance criteria are defined**
- Pass if the description text (case-insensitive) contains any of:
  `acceptance criteria`, `given `, `when `, `then `, `ac:`, `scenario:`,
  `definition of done`, `dod:`
- Fail otherwise

**R4 — Effort estimate is set**
- Pass if story points field is a positive number (> 0)
- Fail if null, zero, or not set

**REC1 — Priority is set**
- Warn if `priority` is null or equals `"Unprioritized"` (case-insensitive)
- Pass otherwise

**REC2 — Assignee is set**
- Warn if `assignee` is null
- Pass otherwise

**REC3 — Issue type is appropriate**
- Warn if `issuetype.name` is `"Epic"`, `"Initiative"`, or empty
- Pass for Story, Bug, Task, Spike, Sub-task, and all other standard types

---

### Step 4 — Compose the evaluation comment

Construct a structured Markdown comment using the evaluation results from Step 3.
Use the emoji indicators below consistently:

| Symbol | Meaning |
|--------|---------|
| ✅ | Criterion passed |
| ❌ | Required criterion failed — ticket is NOT ready |
| ⚠️ | Recommended criterion not met — advisory only |

**Comment template:**

```markdown
## 🤖 Definition of Ready — Automated Evaluation

> Evaluated by AI agent on {ISO_DATE} using the team's DoR checklist.
> This is an automated assessment. Human review is still required before sprint commitment.

### Required Criteria

| Status | Criterion | Detail |
|--------|-----------|--------|
| {R1_ICON} | Summary is descriptive | {R1_DETAIL} |
| {R2_ICON} | Description has meaningful content | {R2_DETAIL} |
| {R3_ICON} | Acceptance criteria are defined | {R3_DETAIL} |
| {R4_ICON} | Effort estimate is set | {R4_DETAIL} |

### Recommended Criteria

| Status | Criterion | Detail |
|--------|-----------|--------|
| {REC1_ICON} | Priority is set | {REC1_DETAIL} |
| {REC2_ICON} | Assignee is set | {REC2_DETAIL} |
| {REC3_ICON} | Issue type is appropriate | {REC3_DETAIL} |

---

### Verdict

{VERDICT_BLOCK}
```

**Verdict block rules:**

- If ALL required criteria pass → `✅ **This ticket meets the Definition of Ready.** It may be considered for sprint planning.`
- If ANY required criterion fails → `❌ **This ticket does NOT meet the Definition of Ready.** Resolve the ❌ items above before bringing this into a sprint.`
- Always append: `_{COUNT} of 4 required criteria passed. {WARN_COUNT} advisory warning(s)._`

---

### Step 5 — Post the comment to the issue

Call `jira_add_comment` to post the composed comment.

```
Tool: jira_add_comment
Input:
  issue_key: "<ISSUE_KEY>"
  comment: "<FULL_MARKDOWN_COMMENT_FROM_STEP_4>"
```

After posting, confirm to the user:
- The issue key the comment was posted to
- The overall verdict (ready / not ready)
- Which required criteria failed (if any), as a brief bulleted list
- Which recommended criteria triggered warnings (if any)

Do **not** post a comment if the user explicitly requested a dry-run (`--dry-run` flag or
equivalent instruction). In that case, display the comment text in the conversation instead.

---

## Output Example

```
Evaluation posted to PROJ-123.

Verdict: ❌ NOT READY — 2 of 4 required criteria failed.

Failed required criteria:
  • R3: No acceptance criteria found in description
  • R4: Story points not set

Advisory warnings:
  • REC2: No assignee set
```

---

## Error Handling

| Condition | Action |
|-----------|--------|
| Issue key not found (404) | Inform the user the issue does not exist and stop |
| Permission denied | Inform the user the agent lacks read access to this project |
| `jira_add_comment` fails | Display the comment in-chat and ask the user to post manually |
| Description is ADF but unparseable | Treat description as empty and flag R2/R3 as failed with a note |
| Story points field not found | Fail R4 with detail: "Story points field not found — check your Jira field configuration" |

---

## Related Skills

- `evaluate-jira-done` — Evaluate a ticket against the Definition of Done
- `triage-issue` — Assign priority and labels to a newly created issue
