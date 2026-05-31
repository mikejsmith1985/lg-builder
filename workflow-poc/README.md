# Workflow Runner + Admin Console Backend

This directory contains the LangGraph-based workflow runner and the FastAPI backend that
powers the admin console. The runner polls ServiceNow for intake tickets, validates them
against a Definition of Ready, pauses for human input when clarification is needed
(Human-in-the-Loop), and creates Jira issues for ready work.

> The original CrewAI multi-agent code-generation proof of concept has been removed.
> Orchestration now runs entirely on LangGraph (`langgraph_orchestrator.py`).

## Running the stack (Docker)

From the repository root:

```bash
docker compose up -d --build
```

This starts three services:
- **admin-api** at `http://localhost:8000` — FastAPI backend for the admin console
- **admin-ui** at `http://localhost:3000` — React admin console (see `../admin-console-ui`)
- **workflow-runner** — continuous ServiceNow polling, validation, HITL pause/resume, and Jira creation

Configure the AI provider/model and integrations from the admin console
(Settings → AI Runtime, ServiceNow, Jira). AI provider keys are entered per-user in the UI
and stored obfuscated; they are intentionally not baked into the image.

## Local development

Backend API:
```bash
python -m admin_console_api          # serves on :8000
```
Frontend (separate terminal):
```bash
cd ../admin-console-ui && npm install && npm run dev   # serves on :5173, proxies /api to :8000
```

## Key modules

- `langgraph_orchestrator.py` — the LangGraph `StateGraph`: intake → validation → (ready path → Jira/ServiceNow writeback) or (not-ready path → gap analysis → HITL pause).
- `agent_services.py` — the intake/validator/gap/Jira services the graph drives.
- `validator_logic.py` + `llm_validation_client.py` — Definition of Ready validation. Deterministic keyword/structure rules, with semantic LLM judgment when a model is configured (model selection is enforced from runtime config; a low-tier model like Haiku is used exactly as configured, never a high-tier default).
- `continuous_live_runner.py` — the long-running poll/resume loop, including periodic checkpoint maintenance.
- `checkpoint_maintenance.py` — purges resolved/terminal checkpoints and stop events older than the retention window (`CLEANUP_RETENTION_DAYS`, default 3); never removes pending items.
- `discord_reply_bridge.py` — lets a Product Owner answer HITL questions from Discord.
- `admin_console_api.py` / `admin_console_store.py` / `admin_console_models.py` — REST API, SQLite persistence, and domain models for the console.

## Runner behavior

By default the runner waits indefinitely for Product Owner input; auto-resume is an explicit
exception path, and persisted workflow state lets a restart continue the same checkpoint
instead of starting over. When a ticket passes the Definition of Ready and Jira creation
succeeds, the runner writes back to the source ServiceNow incident (a "DOR Met" comment plus
the Jira reference) and moves it into the configured working state (override with
`SERVICE_NOW_READY_STATE`).

`INTEGRATION_MODE` defaults to `mcp` in Docker Compose: the workflow spawns repo-owned local
stdio MCP servers (`mcp_jira_server.py`, `mcp_servicenow_server.py`) and calls them through
the Python MCP SDK. Set `INTEGRATION_MODE=rest` to call the REST integrations directly.

### Answering HITL questions from chat

Discord:
```bash
DISCORD_BOT_TOKEN=your_discord_bot_token
DISCORD_CHANNEL_ID=123456789012345678
```
The runner posts checkpoint questions to the channel and resumes when a human **replies to
that message** (the checkpoint id rides along via Discord's reply reference).

Microsoft Teams (Graph polling):
```bash
TEAMS_GRAPH_ACCESS_TOKEN=your_graph_access_token
TEAMS_TEAM_ID=your_team_id
TEAMS_CHANNEL_ID=your_channel_id
```

Conflicting multi-channel replies are resolved by the runtime `multi_response_policy`:
`first_response_wins` (default), `latest_response_wins`, or `primary_channel_only`.

## Testing

```bash
pytest                                   # full unit/integration suite
LIVE_E2E_SERVICENOW_DISCORD=1 pytest -q test_live_servicenow_discord_e2e.py   # opt-in live E2E
```
Frontend tests live in `../admin-console-ui` (`npm run test`, `npm run test:e2e`).

## Tech stack

**Backend:** FastAPI, Pydantic v2, SQLite, LangGraph. **Frontend:** React, Vite, TypeScript, TailwindCSS.
