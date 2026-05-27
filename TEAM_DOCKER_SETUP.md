# Team Quick Start — Docker Compose Setup

This guide shows how to run the HITL POC using Docker Compose with zero manual credential configuration.

## Prerequisites

1. **Docker and Docker Compose installed** (or Docker Desktop)
2. **Access to Forge Vault** (local or remote instance)
3. **Vault token** with access to the `SBRO` credential entry

---

## Step 1: Get Your Vault Token

### Option A: From Forge Terminal Vault UI
1. Open Forge Terminal
2. Navigate to Vault → Settings
3. Copy your authentication token

### Option B: From Command Line (if using HashiCorp Vault)
```bash
vault token read -format=json | jq -r .auth.client_token
```

---

## Step 2: Create Local Environment File

Copy the example file and fill in your values:

```bash
cp .env.example .env
```

Edit `.env` with your credentials:

```bash
# Forge Vault Configuration
FORGE_VAULT_URL=http://host.docker.internal:3005    # Local Forge Vault
FORGE_VAULT_TOKEN=your-vault-token-here              # Your personal token
POLL_INTERVAL=2                                       # Optional: checkpoint poll frequency
RUNNER_MODE=tui                                       # demo | runner | full | tui
INTEGRATION_MODE=mcp                                  # mcp | rest
SERVICE_NOW_READY_STATE=2                             # Optional: ServiceNow "In Progress" state code after DOR passes
```

**Important:** Never commit `.env` to git! It's already in `.gitignore`.

---

## Step 3: Verify Vault Entry Exists

Before running, ensure the `SBRO` vault entry exists with these fields:

```json
{
  "service_now_username": "your-servicenow-username",
  "service_now_password": "your-servicenow-password",
  "service_now_url": "https://dev12345.service-now.com",
  "jira_token": "your-jira-api-token",
  "jira_url": "https://yourcompany.atlassian.net",
  "jira_project": "SBRO",
  "jira_username": "your-atlassian-email@company.com"
}
```

To check (from Forge Terminal with vault access):
```bash
curl -H "Authorization: Bearer $FORGE_VAULT_TOKEN" \
     http://localhost:3005/api/vault/entries/SBRO
```

---

## Step 4: Run the HITL POC

From the repository root:

```bash
docker-compose up
```

Set `RUNNER_MODE=demo` for deterministic repo-contained proof, `RUNNER_MODE=runner` for live autonomous processing, `RUNNER_MODE=full` for the combined runner + HITL approval experience, or keep `RUNNER_MODE=tui` to run only the approval dashboard.

Set `INTEGRATION_MODE=mcp` for the MCP-native workflow. In that mode the container uses the repo-owned local MCP servers baked into `workflow-poc`, so Jira and ServiceNow calls flow through MCP without any extra client registration step.

When a live ServiceNow ticket passes DOR and Jira creation succeeds, the workflow appends `DOR Met, proceed to dev` to the incident and moves it into the configured working state. Override `SERVICE_NOW_READY_STATE` only if your ServiceNow instance uses a different numeric state code for active development work.

You should see:

```
🚀 Starting HITL POC Container...
✅ Vault configuration validated
   URL: http://host.docker.internal:3005
🔐 Fetching credentials from Forge Vault...
✅ Credentials bootstrapped successfully
✅ Environment variables loaded
✅ All required credentials present
✅ Sensitive data secured

🎯 Launching HITL POC (mode=tui)

   Checkpoints: /app/.hitl_checkpoints
   Audit Log: /app/.hitl_audit_trail/audit.jsonl

   Press Ctrl+C to stop gracefully
```

---

## Step 5: Interact with the TUI

The interactive terminal UI allows you to:

- **Review** proposed fixes for Gap Analysis failures
- **Approve** or **Request Changes** for workflow checkpoints
- **Escalate** issues that require manual investigation

Use arrow keys to navigate, Enter to select.

---

## Stop the Container

Press `Ctrl+C` to stop gracefully. The container will shut down cleanly.

Or from another terminal:

```bash
docker-compose down
```

---

## Persistence

Workflow state is stored in Docker volumes:

- `hitl_checkpoints` — Workflow checkpoint states (pause/resume points)
- `hitl_audit_trail` — Compliance audit logs (all decisions logged)

These volumes persist across container restarts. To reset state:

```bash
docker-compose down -v  # WARNING: Deletes all checkpoint/audit data
```

---

## Troubleshooting

### Error: `FORGE_VAULT_URL and FORGE_VAULT_TOKEN must be set`

**Cause:** `.env` file missing or not loaded  
**Fix:** Ensure `.env` exists in the same directory as `docker-compose.yml`

### Error: `Vault entry 'SBRO' not found`

**Cause:** Vault entry doesn't exist or your token lacks access  
**Fix:** Create the vault entry or request access from vault admin

### Error: `Required credentials missing after Vault bootstrap`

**Cause:** Vault entry exists but is missing required fields  
**Fix:** Verify the entry has all required fields (see Step 3)

### Container exits immediately

**Cause:** Likely credential validation failed  
**Fix:** Run with `docker-compose up` (not `-d`) to see full error output

### Network connection to Vault fails

**Cause:** `host.docker.internal` doesn't resolve (Linux)  
**Fix:** On Linux, use `--network host` or set `FORGE_VAULT_URL` to `http://172.17.0.1:3005`

---

## Advanced Configuration

### Custom Checkpoint Directory

To use a local directory instead of Docker volumes:

```yaml
# docker-compose.yml (uncomment this line)
volumes:
  - ./local_checkpoints:/app/.hitl_checkpoints
```

Then checkpoints are visible in `./local_checkpoints/` on your host.

### Resource Limits

Adjust CPU/memory limits in `docker-compose.yml`:

```yaml
deploy:
  resources:
    limits:
      cpus: '4'      # Increase for complex workflows
      memory: 2G     # Increase if OOM errors occur
```

### Custom Poll Interval

Faster checkpoint polling (higher CPU usage):

```bash
# .env
POLL_INTERVAL=1  # Poll every 1 second
```

Slower polling (lower CPU, slower response):

```bash
# .env
POLL_INTERVAL=5  # Poll every 5 seconds
```

---

## Security Notes

- **Never share your `.env` file** — it contains your personal Vault token
- **Never commit `.env` to git** — use `.env.example` as a template
- **Vault token has full access** — treat it like a password
- **Credentials stored in /tmp/.env.vault** — deleted on container exit
- **File permissions restricted** — 0o600 (owner read/write only)

---

## What Happens at Startup?

The bootstrap process (`entrypoint.sh`):

1. Validates `FORGE_VAULT_URL` and `FORGE_VAULT_TOKEN` are set
2. Calls `fetch_from_vault.py` to fetch credentials from Vault API
3. Writes credentials to `/tmp/.env.vault` (ephemeral, in-memory)
4. Sources credentials as environment variables
5. Exports `INTEGRATION_MODE` so the workflow chooses MCP or REST explicitly
6. Verifies all required credentials present
7. Removes Vault token from environment (no longer needed)
8. Launches the selected workflow mode with credentials ready

**Credentials are never stored in the image layers** — they are fetched at runtime only.

---

## Next Steps

- **Customize workflows** in `hitl_coordinator.py`
- **Add new credential sources** by updating `fetch_from_vault.py`
- **View audit trail** in the `hitl_audit_trail` volume
- **Monitor checkpoints** in the `hitl_checkpoints` volume

For development workflow, see `workflow-poc/README.md`.
