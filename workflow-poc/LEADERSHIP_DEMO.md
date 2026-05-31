# Leadership Walkthrough — POC-9.10

This walkthrough demonstrates both end-to-end workflow routes, observability traces, and hardening expectations for leadership review.

## Demo Scope

1. **Happy path:** ServiceNow intake → validation ready → Jira issue creation.
2. **Not-ready path:** ServiceNow intake → gap questions → human response → resume → Jira issue creation.
3. **Observability:** workflow trace events emitted at each phase transition, compatible with:
   - `WORKFLOW_OBSERVABILITY_PROVIDER=langsmith`
   - `WORKFLOW_OBSERVABILITY_PROVIDER=application_insights`
   - `WORKFLOW_OBSERVABILITY_PROVIDER=both`

## Run the Demo

From `workflow-poc`:

```powershell
python demo_leadership_walkthrough.py --mode auto
```

The script writes `leadership_demo_results.json` in the same directory by default. When `HITL_CHECKPOINTS_DIR` is set, the file is written into that shared checkpoint directory so Docker and local proof runs can persist the evidence artifact outside the script directory.
Auto mode attempts live integrations first and falls back to deterministic demo mode when required runtime values are still missing.

For continuous live processing:

```powershell
python continuous_live_runner.py
```

The runtime bootstrap reads vault metadata from local Forge `/api/vault/entries` endpoints to infer base URLs. Secret values are never read from metadata, and credentials are expected through vault auto-injected environment variables.

For live ServiceNow tickets that pass DOR, the workflow adds the comment `DOR Met, proceed to dev` to the source incident and moves the record into the configured working state after Jira creation succeeds. The target state defaults to `2` (`In Progress`) and can be overridden with `SERVICE_NOW_READY_STATE`.

To require human checkpoint approval instead of synthetic auto-resume:

```powershell
python continuous_live_runner.py --no-auto-resume-not-ready --checkpoint-dir .hitl_checkpoints
```

The operator reviews and approves, modifies, or rejects waiting checkpoints through the React web admin console (Stop Event Queue) or by replying in the configured Discord channel — these are the supported human-in-the-loop surfaces.

## Expected Demo Outcomes

- Two scenarios complete and return Jira issue IDs.
- Not-ready scenario shows at least one generated Product Owner clarification question.
- Workflow status reaches `COMPLETED` after resume.
- Trace envelopes are emitted in logs for workflow start, validation, gap interruption/resume, Jira completion, and workflow completion.
- In live mode, ready ServiceNow incidents are commented and moved forward, while incomplete incidents remain blocked in the waiting-for-clarification path.

## Error Handling and Retry Paths

### Current handling (implemented)

- **ServiceNow API failures**
  - `ServiceNowApiError` and `ServiceNowTicketNotFoundError` are surfaced as explicit failures.
- **Jira API failures**
  - `JiraApiError` is surfaced from API call failures or malformed Jira responses.
- **Workflow failures**
  - Orchestrator transitions to `ERROR`, persists state, and emits error trace events.

### Retry guidance (documented for operations)

- **ServiceNow transient failures (`5xx`, connection reset):**
  - Recommended: bounded retries with exponential backoff in ingestion entrypoints.
- **Jira transient failures (`429`, `5xx`):**
  - Recommended: retry with backoff and jitter, honoring Jira rate-limit headers.
- **Resume safety:**
  - Resume paths are idempotent at workflow level because state is persisted and validated before Jira creation.

These retry policies are intentionally documented for operational rollout and can be enforced through gateway/orchestrator policy in production hosting.
