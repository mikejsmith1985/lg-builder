---
name: evaluate-jira-done
description: >
  Evaluates a Jira issue against the team's Definition of Done (DoD) criteria
  and posts a structured assessment comment directly to the ticket. Use this
  skill after a developer marks work complete, or as part of a sprint review
  gate, to verify the issue is genuinely finished before closing the sprint.
---

# Evaluate Jira Done (Definition of Done)

## Keywords

`definition of done`, `DoD`, `sprint review`, `issue closure`, `done criteria`,
`pull request linked`, `subtask complete`, `resolution set`, `jira done check`

---

## Overview

This skill evaluates a Jira issue against a structured Definition of Done (DoD) checklist
and posts the result as a formatted comment on the ticket. It is intended to run when a
developer or team lead believes work is complete — for example, when a ticket is moved to
"Done", "Closed", or a custom equivalent status — and surfaces any gaps that mean the work
is not yet genuinely finished.

The evaluation distinguishes between **Required** criteria (hard signals that work is
complete and the issue is properly closed) and **Recommended** criteria (best-practice
signals that improve traceability and knowledge sharing). The agent uses
`sooperset/mcp-atlassian` tools exclusively — no external APIs or manual lookups are needed.

### When to use this skill

- After a developer moves a ticket to "Done" or "In Review" to verify readiness for sprint closure
- During sprint review, to confirm each completed ticket meets the team's quality bar
- As an automated gate triggered when a ticket transitions to a terminal status
- When a QA lead or tech lead wants a quick closure audit on a batch of tickets

### When NOT to use this skill

- Do **not** run this skill on tickets that are still in active development — use
  `evaluate-jira-readiness` instead to check if the work was ready to start
- Do **not** apply this skill to Epics — Epic completion is a separate roll-up concern
- Do **not** interpret a passing DoD evaluation as a substitute for human sprint review;
  it checks structural completeness and traceability, not business acceptance
- Do **not** run on sub-tasks — evaluate the parent story to capture the full picture

---

## DoD Criteria Reference

### Required Criteria (❌ = fails DoD gate)

| # | Criterion | Pass Condition |
|---|-----------|----------------|
| R1 | **Status is a closed/done state** | `status.statusCategory.key` equals `"done"` — OR — `status.name` (case-insensitive) matches: `done`, `closed`, `resolved`, `complete`, `completed`, `released`, `cancelled` |
| R2 | **Resolution is set** | `resolution` field is non-null and its name matches (case-insensitive): `fixed`, `done`, `resolved`, `won't fix`, `wont fix`, `duplicate`, `cannot reproduce`, `complete` |
| R3 | **No open subtasks or child issues** | All linked sub-tasks and child issues have a `statusCategory.key` of `"done"`. If there are no sub-tasks, this criterion passes automatically |

### Recommended Criteria (⚠️ = advisory warning only)

| # | Criterion | Pass Condition |
|---|-----------|----------------|
| REC1 | **PR or remote link exists** | At least one remote link is present in `remotelinks`, OR the description/comments contain a reference matching patterns like `#\d+`, `PR-\d+`, a GitHub/GitLab/Bitbucket URL, or a merge commit hash pattern |
| REC2 | **Description contains implementation notes** | Description text (case-insensitive) contains any of: `implemented`, `solution`, `approach`, `notes`, `changes`, `how to test`, `testing notes`, `deployment`, `merged`, or has been updated since the ticket was created (updated_at > created_at by more than 1 hour) |

---

## Workflow

### Step 1 — Identify the target issue

Determine the Jira issue key to evaluate. The issue key is typically provided directly
by the user (e.g., `PROJ-123`). If the user provides a URL, extract the issue key from
the path segment.

**Validation:** Confirm the key matches the pattern `[A-Z]+-[0-9]+` before proceeding.
If the key is ambiguous or missing, ask the user to confirm before calling any tools.

---

### Step 2 — Fetch full issue details and child issues

#### 2a — Fetch the primary issue

Call `jira_get_issue` to retrieve the complete issue object.

```
Tool: jira_get_issue
Input:
  issue_key: "<ISSUE_KEY>"
```

**Fields to capture from the response:**

| Field | JSON path (approximate) |
|-------|------------------------|
| Summary | `fields.summary` |
| Description | `fields.description` (extract plain text from ADF if needed) |
| Status Name | `fields.status.name` |
| Status Category | `fields.status.statusCategory.key` |
| Resolution | `fields.resolution.name` |
| Issue Type | `fields.issuetype.name` |
| Subtasks | `fields.subtasks[]` — array of `{ key, fields.status.statusCategory.key }` |
| Remote Links | `fields.remotelinks[]` (may require a separate call on some instances) |
| Created | `fields.created` |
| Updated | `fields.updated` |

#### 2b — Check for open child issues via JQL (if subtasks array is insufficient)

If the issue has sub-tasks but their status categories are not fully returned in the
`jira_get_issue` response, use `jira_search` to find open children.

```
Tool: jira_search
Input:
  jql: "parent = <ISSUE_KEY> AND statusCategory != Done"
  max_results: 10
  fields: ["key", "summary", "status"]
```

If this query returns any results, R3 fails. Capture the open child keys for the comment.

---

### Step 3 — Evaluate each DoD criterion

Evaluate the issue data against each criterion in the table above. For each criterion,
produce a result object:

```
{
  "id": "R1",
  "label": "Status is a closed/done state",
  "status": "pass" | "fail" | "warn",
  "required": true | false,
  "detail": "<one-line explanation of why this passed or failed>"
}
```

**Evaluation logic per criterion:**

**R1 — Status is a closed/done state**
- Pass if `status.statusCategory.key === "done"` (preferred check — works regardless of custom status names)
- Also pass if `status.name.toLowerCase()` is in: `["done", "closed", "resolved", "complete", "completed", "released", "cancelled"]`
- Fail otherwise, including if status is `"In Progress"`, `"In Review"`, `"To Do"`, or `"Blocked"`

**R2 — Resolution is set**
- Pass if `resolution` is non-null and `resolution.name` is non-empty
- Fail if `resolution` is null or `"Unresolved"`
- Note: A ticket can be in "Done" status without a resolution set — both R1 and R2 must pass independently

**R3 — No open subtasks or child issues**
- Pass automatically if `subtasks` array is empty AND the JQL child query returns 0 results
- Fail if any subtask or child has `statusCategory.key !== "done"`
- Include the open child keys in the failure detail (e.g., "PROJ-124, PROJ-125 are still open")

**REC1 — PR or remote link exists**
- Pass if `remotelinks` array is non-empty
- Also pass if description text contains any URL matching `github.com/.*/pull/\d+`,
  `gitlab.com/.*/merge_requests/\d+`, `bitbucket.org/.*/pull-requests/\d+`,
  or contains `PR #\d+`, `pull request #\d+`, `merge request #\d+`
- Warn if none of the above are found

**REC2 — Description contains implementation notes**
- Pass if the description contains any of these keywords (case-insensitive):
  `implemented`, `solution`, `approach`, `implementation notes`, `changes made`,
  `how to test`, `testing notes`, `deployment notes`, `merged`, `fix details`
- Also pass if `updated` timestamp is more than 1 hour after `created` timestamp
  (signals the description was intentionally updated during work)
- Warn if description is unchanged from creation or contains none of the keywords

---

### Step 4 — Compose the evaluation comment

Construct a structured Markdown comment using the evaluation results from Step 3.

| Symbol | Meaning |
|--------|---------|
| ✅ | Criterion passed |
| ❌ | Required criterion failed — issue is NOT done |
| ⚠️ | Recommended criterion not met — advisory only |

**Comment template:**

```markdown
## 🤖 Definition of Done — Automated Evaluation

> Evaluated by AI agent on {ISO_DATE} using the team's DoD checklist.
> This is an automated assessment. Human acceptance is still required in sprint review.

### Required Criteria

| Status | Criterion | Detail |
|--------|-----------|--------|
| {R1_ICON} | Status is a closed/done state | {R1_DETAIL} |
| {R2_ICON} | Resolution is set | {R2_DETAIL} |
| {R3_ICON} | No open subtasks or child issues | {R3_DETAIL} |

### Recommended Criteria

| Status | Criterion | Detail |
|--------|-----------|--------|
| {REC1_ICON} | PR or remote link exists | {REC1_DETAIL} |
| {REC2_ICON} | Description contains implementation notes | {REC2_DETAIL} |

---

### Verdict

{VERDICT_BLOCK}
```

**Verdict block rules:**

- If ALL required criteria pass → `✅ **This ticket meets the Definition of Done.** It may be accepted in sprint review.`
- If ANY required criterion fails → `❌ **This ticket does NOT meet the Definition of Done.** Resolve the ❌ items above before accepting this ticket.`
- Always append: `_{COUNT} of 3 required criteria passed. {WARN_COUNT} advisory warning(s)._`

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
- The overall verdict (done / not done)
- Which required criteria failed (if any), as a brief bulleted list
- Which recommended criteria triggered warnings (if any)

Do **not** post a comment if the user explicitly requested a dry-run. In that case,
display the comment text in the conversation instead.

---

## Output Example

```
Evaluation posted to PROJ-456.

Verdict: ❌ NOT DONE — 1 of 3 required criteria failed.

Failed required criteria:
  • R3: Open child issues: PROJ-457, PROJ-458 — must be resolved before parent can close

Advisory warnings:
  • REC1: No PR or remote link found — consider linking the merge request for traceability
```

---

## Error Handling

| Condition | Action |
|-----------|--------|
| Issue key not found (404) | Inform the user the issue does not exist and stop |
| Permission denied | Inform the user the agent lacks read access to this project |
| `jira_add_comment` fails | Display the comment in-chat and ask the user to post manually |
| `jira_search` for children returns error | Skip R3 with a note: "Could not verify child issues — manual check required" |
| Description is ADF but unparseable | Treat description as empty; REC2 warns accordingly |
| `remotelinks` not in response | Attempt a second `jira_get_issue` call with `expand=remotelinks`; if still absent, evaluate REC1 via description text only |

---

## Related Skills

- `evaluate-jira-readiness` — Evaluate a ticket against the Definition of Ready before sprint planning
- `triage-issue` — Assign priority and labels to a newly created issue
