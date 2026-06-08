# Integration Architecture — MCP-First Decision Record

> This document records how and why DBAI connects to external systems (Jira, ServiceNow, GitHub),
> the architectural principle that governs those choices, and the explicit justification for any
> case where direct REST is retained instead of MCP. Read this before adding a new external
> integration or before modifying an existing one.

## Governing principle: MCP-first, REST as a justified exception

The pipeline uses the **Model Context Protocol (MCP)** as its primary integration mechanism for
all external systems where a viable MCP server exists. MCP is preferred over hand-rolled REST
clients because:

- **Prebuilt tooling** — well-maintained MCP servers (from vendors or the ecosystem) evolve with
  their API; we do not absorb breaking-change maintenance.
- **Consistent adapter seam** — one runtime mode flag (`INTEGRATION_MODE`) switches all
  integrations simultaneously; there is no per-system flag to forget.
- **Testability** — swapping the `McpToolInvokerProtocol` injected into adapters is the entire
  test seam; no HTTP mocking or credential management in tests.
- **Agent-native** — MCP tools are first-class Claude tool-use constructs; using them here keeps
  the integration model consistent with how Claude agents consume external capabilities.

REST is retained **only when one of these conditions holds**:

1. No viable MCP server exists for the target system.
2. The operation is so narrow (one read, one field) that the subprocess-per-call overhead of
   MCP would materially degrade a latency-sensitive hot path.
3. The official vendor MCP server requires a runtime dependency (e.g. a Node.js binary) that
   would be added to the container image solely for one call.

"More work to switch" is explicitly NOT an acceptable reason to keep a REST client.

---

## Runtime mode selection

```
INTEGRATION_MODE=rest   (default — backward-compatible, all direct REST clients)
INTEGRATION_MODE=mcp    (all integrations route through MCP subprocess servers)
```

Set in `team.env` (Docker-compose / local dev), the admin console Runtime settings, or as an
ACA environment variable for a live deployment. The runtime is enforced at the boundary:
`ensure_rest_mode_for_direct_client()` in `integration_adapters.py` raises `IntegrationModeError`
if a direct REST client is instantiated while `INTEGRATION_MODE=mcp`, making silent downgrades
impossible.

---

## Jira — MCP, complete

**MCP server:** `mcp_jira_server.py` (local subprocess, `FastMCP`)  
**Adapter:** `McpJiraAdapter` / `RestJiraAdapter` (via `JiraIntegrationAdapter.create()`)  
**Status:** ✅ all operations covered

| Operation | MCP tool |
|-----------|----------|
| Create issue | `jira_create_issue` |
| Transition issue | `jira_transition_issue` |
| Get issue | `jira_get_issue` |
| Search issues (JQL) | `jira_search_issues` |
| Add comment | `jira_add_comment` |
| Add remote link | `jira_add_remote_link` |
| Get remote links | `jira_get_remote_links` |

**Why our own MCP server instead of the official Atlassian MCP server:** the official server
requires a cloud-connected Atlassian account and is not a local-subprocess script. Our server
wraps the same Jira REST API the official server uses, is self-contained in the repo, runs as a
Python subprocess with no additional runtime dependencies, and does not require a separate
authentication flow. When Atlassian ships a server that can run as a local subprocess without
additional cloud auth, migrate to it; the adapter seam makes that a one-line swap.

**Credential model (REST mode):** explicit creds injected from the live admin console config
(`JiraConnectionConfig`). MCP mode reads `JIRA_BASE_URL`, `JIRA_USERNAME`, `JIRA_API_TOKEN` from
the process environment — the same values the admin console writes to the Docker env via `team.env`.

---

## ServiceNow — MCP, complete

**MCP server:** `mcp_servicenow_server.py` (local subprocess, `FastMCP`)  
**Adapter:** `McpServiceNowRecordClient` / `ServiceNowApiClient` (via `create_service_now_record_client()`)  
**Status:** ✅ all operations covered

| Operation | MCP tool |
|-----------|----------|
| Fetch ticket | `servicenow_fetch_ticket` |
| Fetch recent tickets | `servicenow_fetch_recent_tickets` |
| Patch ticket record | `servicenow_patch_ticket_record` |
| Create incident | `servicenow_create_incident` |
| Add comment | `servicenow_add_comment` |

**Table name in MCP mode:** the MCP server creates `ServiceNowApiClient()` with no args, so it
reads the table name from `SERVICE_NOW_TABLE_NAME` env (default: `incident`). All current
operations target the `incident` table. If a future operation targets a different table, either
set `SERVICE_NOW_TABLE_NAME` in the process env before the subprocess call, or extend the MCP
tools to accept an optional `table_name` parameter.

---

## GitHub — REST, justified exception

**MCP server:** none (see rationale below)  
**Current uses:**

| Consumer | Operation | Location |
|----------|-----------|----------|
| DoD validator | Check if a linked PR is merged | `dod_validator_logic.py` |
| Build runner | Poll for open PRs by branch name | `github_integration.py` (GithubPrPoller) |
| Connector adapters | Create/close issues, post comments | `github_write_client.py` (GitHubWriteClient) |

**Why REST is retained for GitHub:**

1. **Official GitHub MCP server requires Node.js.** The `github-mcp-server` package
   (`@github/github-mcp-server`) is a Node.js binary. Adding it to the Python container image
   solely to wrap one or two REST calls would increase the image size and introduce a Node.js
   runtime dependency for no net benefit — the REST calls are simpler, faster, and already
   well-tested.

2. **Graceful-degradation requirement in the DoD validator.** `dod_validator_logic.py`'s PR check
   is designed to skip (not block) on any API failure, including timeouts. A direct `urllib` call
   with a 15-second timeout enforces this semantics cleanly. Routing through an MCP subprocess
   adds a process-spawn overhead on a path that is explicitly designed to be optional.

3. **Narrow, stable operations.** `GET /repos/{owner}/{repo}/pulls/{number}` (check `merged`
   field) has been stable for years and is unlikely to change in a breaking way. The DoR/DoD
   symmetry adds one field read per close cycle — the maintenance burden is negligible.

**When to revisit:** if GitHub operations expand to writes (auto-creating fix branches, filing
issues from the pipeline's own error node) at scale, extract a `GitHubIntegrationAdapter` with
the same REST/MCP seam as Jira and ServiceNow, and evaluate the official MCP server at that point.

---

## Adding a new external integration

1. **Check for an existing MCP server** (vendor-official or community). If it runs as a local
   subprocess with no extra runtime dependencies, use it directly via `LocalSubprocessMcpToolInvoker`.
2. **If no suitable MCP server exists,** write a repo-owned one in `mcp_<system>_server.py` using
   `FastMCP`. Mirror the pattern in `mcp_jira_server.py`: one `@mcp.tool()` per operation, REST
   client created fresh per tool call, `if __name__ == "__main__": mcp.run(transport="stdio")`.
3. **Add the server name** to `SUPPORTED_MCP_SERVER_NAMES` in `integration_adapters.py`.
4. **Write both adapters** — `RestXyzAdapter` and `McpXyzAdapter` — implementing a shared Protocol.
5. **Add a factory** (`XyzIntegrationAdapter.create()`) that dispatches on `resolve_integration_mode()`.
6. **Document the decision** in this file under a new `## System — status` heading.

Direct REST is acceptable only against the criteria in "Governing principle" above. Document the
reason here if you choose REST.
