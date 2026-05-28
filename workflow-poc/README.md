# AI Development Workflow - Proof of Concept

This POC demonstrates a multi-agent AI workflow for software development using CrewAI.

## Quick Start

1. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

2. **Set up environment:**
   ```bash
   cp .env.example .env
   # Edit .env and add your API key
   ```

3. **Run the POC:**
   ```bash
   python main.py
   ```

## What This Demonstrates

This POC shows a 3-agent workflow:

1. **Architect Agent** - Designs the solution architecture
2. **Developer Agent** - Creates implementation plan
3. **Reviewer Agent** - Reviews for quality and security

The agents work sequentially, with each agent building on the previous agent's output.

## Agents

### Architect Agent
- Role: Software Architect
- Responsibility: Design robust, scalable solutions
- Output: Architectural design document

### Developer Agent
- Role: Senior Developer
- Responsibility: Create implementation plans
- Output: Detailed implementation specification

### Reviewer Agent
- Role: Code Reviewer
- Responsibility: Validate quality and security
- Output: Review report with recommendations

## Customization

### Change the Feature Request
Edit `main.py` and modify the `feature_description` variable.

### Add More Agents
1. Define new agent in `agents.py`
2. Create task in `tasks.py`
3. Add to crew in `crew.py`

### Change LLM Provider
Set the appropriate API key in `.env`:
- `ANTHROPIC_API_KEY` for Claude
- `OPENAI_API_KEY` for GPT
- `GEMINI_API_KEY` for Gemini

### Use Custom API Endpoints
Override API URLs for proxies or custom endpoints:
- `ANTHROPIC_API_URL` - Custom Anthropic API endpoint
- `OPENAI_API_BASE` - Custom OpenAI API base URL
- `GEMINI_API_URL` - Custom Gemini OpenAI-compatible endpoint

Example use cases:
- Using a proxy server
- Local LLM servers compatible with Anthropic/OpenAI APIs
- Custom enterprise endpoints

### Tool Decorator Compatibility
This POC uses `from crewai.tools import tool` in `tools.py` for compatibility with current CrewAI package APIs.

## Next Steps

After validating this POC:
1. Add real integrations (GitHub, Jira)
2. Implement actual code generation
3. Add more specialized agents (tester, security)
4. Integrate with CI/CD pipeline
5. Add monitoring and metrics

## Admin Console Web UI

The admin console provides a full-featured web interface for managing workflows, watchers, notification routes, and stop events.

### Quick Start

**Using Docker Compose (Recommended):**
```bash
docker-compose up -d
```

This starts:
- **admin-ui** at `http://localhost:3000`
- **admin-api** at `http://localhost:8000`
- **workflow-runner** (continuous ServiceNow polling, stop-event generation, and Discord bridge loop)

The runner requires live integration credentials (ServiceNow, Jira, and optional Discord bot/channel) in environment variables or vault auto-injection.

**Local Development:**

Terminal 1 (Backend API):
```bash
cd workflow-poc
python -m admin_console_api
```

Terminal 2 (Frontend UI):
```bash
cd admin-console-ui
npm install
npm run dev
```

The web UI will be available at **http://localhost:5173** and proxies `/api` requests to the backend on port 8000.

### Features

- **Dashboard** — Real-time status overview of all workflows, watchers, and notification routes
- **Workflow Editor** — Create, edit, and delete workflow definitions with validation rules
- **Watcher Manager** — Configure resource watchers (CPU, memory, disk, network thresholds)
- **Notification Routes** — Set up Discord/Slack webhook integrations and routing rules
- **Stop Event Queue** — Approve, reject, or modify pending stop events through interactive dashboard

### Testing

**API Tests:**
```bash
cd workflow-poc
pytest test_admin_console_api.py       # 47 unit tests
pytest test_admin_console_integration.py # 15 integration tests
```

**Live ServiceNow + Discord E2E Test (manual response, long-running):**
```bash
cd workflow-poc
LIVE_E2E_SERVICENOW_DISCORD=1 pytest -q test_live_servicenow_discord_e2e.py
```
This live test creates a real ServiceNow incident, waits for the runner to post clarification questions in Discord, then waits for a human Discord reply to resolve the checkpoint.

**UI Tests:**
```bash
cd admin-console-ui
npm run test      # 36 unit tests (vitest)
npm run test:e2e  # 12 E2E tests (Playwright)
```

### Tech Stack

**Backend:** FastAPI, Pydantic v2, SQLite

**Frontend:** React 19, Vite, TypeScript, TailwindCSS, Axios

See `admin-console-ui/README.md` for detailed frontend documentation.

## Leadership Walkthrough Demo (POC-9.10)

Run the leadership walkthrough in auto mode (tries live integrations first, then falls back to deterministic demo):

```bash
python demo_leadership_walkthrough.py --mode auto
```

This script generates `leadership_demo_results.json`. When `HITL_CHECKPOINTS_DIR` is set, the evidence file is written into that shared checkpoint directory; otherwise it is written beside the script. See `LEADERSHIP_DEMO.md`.

## Continuous Live Runner

Run the continuous live integration runner (ServiceNow polling + Jira creation):

```bash
python continuous_live_runner.py
```

Runtime bootstrap uses local vault metadata (`/api/vault/entries`) to auto-resolve Jira and ServiceNow base URLs. Credentials are still expected through vault auto-injected environment variables. Runner state now persists in a SQLite-backed store under the shared checkpoint directory so resume survives process restarts.
By default the runner now waits forever for Product Owner input. Auto-resume is only used for explicit exception paths, and the persisted workflow state lets a restart continue the same checkpoint instead of starting over.

When a ServiceNow-sourced ticket passes DOR and Jira creation succeeds, the workflow now writes back to the source incident by adding the comment `DOR Met, proceed to dev` plus the Jira reference and moving the incident into the configured working state. Override that target state with `SERVICE_NOW_READY_STATE` when your instance uses a value other than the standard `2` (`In Progress`).

`INTEGRATION_MODE` defaults to `rest` for backward compatibility, but the Docker Compose path now defaults to `mcp`. In MCP mode, the workflow spawns repo-owned local stdio MCP servers (`mcp_jira_server.py` and `mcp_servicenow_server.py`) and calls them through the Python MCP SDK, so the live runner and walkthrough can exercise Jira and ServiceNow through MCP without any separate server registration step.

Use the MCP-native path explicitly with:

```bash
INTEGRATION_MODE=mcp python continuous_live_runner.py
INTEGRATION_MODE=mcp python demo_leadership_walkthrough.py --mode real
```

## Running with HITL Interactive UI

For long-running workflows with human oversight, use the dual-terminal approach:

**Terminal 1 (HITL Approvals):**
```bash
python hitl_tui_main.py --poll-interval-seconds 2
```

**Terminal 2 (Continuous Runner):**
```bash
python continuous_live_runner.py --checkpoint-dir .hitl_checkpoints
```

The operator monitors the interactive TUI in Terminal 1, reviews the checkpoint JSON written by the runner, and uses approval notes as the Product Owner response text when resuming not-ready workflows. All approvals are automatically logged to `.hitl_audit_trail.jsonl` for compliance tracking.

Ready tickets continue automatically through Jira creation and ServiceNow write-back. Tickets that fail DOR stay in `WAITING_PO_INPUT` until the Product Owner responds, which keeps incomplete requests from being promoted into development.

**Key Features:**
- Real-time checkpoint monitoring with Rich terminal UI
- Keyboard shortcuts for rapid approval workflow (v/a/r/m/q)
- Automatic audit trail logging (JSONL format)
- Graceful shutdown with session statistics

See `HITL_TUI_USER_GUIDE.md` for detailed usage instructions and keyboard shortcuts.

### Discord reply bridge

If you want the Product Owner to answer in Discord instead of the terminal UI, set these environment variables before starting the runner:

```bash
DISCORD_BOT_TOKEN=your_discord_bot_token_here
DISCORD_CHANNEL_ID=123456789012345678
```

When configured, the runner posts the checkpoint questions to Discord, watches the channel for a human reply that includes the checkpoint id, and writes that reply back into the checkpoint file so the workflow can resume from the same response.

### Teams reply bridge

If you want Product Owners or architects to respond from Microsoft Teams, configure the Graph polling bridge:

```bash
TEAMS_GRAPH_ACCESS_TOKEN=your_graph_access_token
TEAMS_TEAM_ID=your_team_id
TEAMS_CHANNEL_ID=your_channel_id
```

The runner will poll Teams messages for checkpoint replies and apply them to workflow checkpoints the same way as Discord.

### Multi-channel HITL response policy

Runtime settings now support `multi_response_policy` with these values:
- `first_response_wins` (default): first valid response resolves the checkpoint; later responses are ignored
- `latest_response_wins`: later responses can override earlier ones when they arrive later in time
- `primary_channel_only`: only replies from the configured `primary_channel_platform` are accepted

## Cost Estimate

For this POC (per run):
- Claude Sonnet: ~$0.03-0.05
- GPT-4: ~$0.08-0.15

## Troubleshooting

See `../POC-SETUP.md` for detailed troubleshooting steps.
