# HITL POC Docker Setup Guide for Team

This guide explains how to run the HITL (Human-in-the-Loop) POC using Docker. **No manual credential setup needed** — credentials are automatically fetched from Forge Vault at startup.

---

## Overview

The Docker image includes:

- **HITL TUI (Terminal User Interface)** — Interactive approval dashboard for reviewing workflow decisions
- **Continuous Runner** — Automated ServiceNow → Jira workflow processing
- **Audit Logging** — JSONL-formatted compliance trail of all human decisions
- **Credential Bootstrap** — Automatic credential fetch from Forge Vault at container startup

All you need to provide:

- **Forge Vault URL** (or use localhost default)
- **Forge Vault token** (from your local machine)

No hardcoded credentials. No manual environment variable setup. No risk of credential leaks.

---

## Prerequisites

### 1. Docker & Docker Compose

Verify installation:

```bash
docker --version        # Should be 20.10 or higher
docker-compose --version  # Should be 2.0 or higher
```

**Install:** [https://www.docker.com/products/docker-desktop](https://www.docker.com/products/docker-desktop)

### 2. Access to Forge Vault

You need a valid Vault token. This is typically stored in `~/.vault-token` if you've logged in before.

**Get your token:**

```bash
# If you have the vault CLI
vault token read -format=json | jq -r .auth.client_token

# Or check your home directory
cat ~/.vault-token
```

**Don't have a token?** Contact your team lead or Vault administrator.

---

## Quick Start (60 Seconds to Running TUI)

### Step 1: Create `.env` File

In the repository root directory (`C:\ProjectsWin\DBAI` or your local clone), create a `.env` file:

**For local development (Vault running on localhost):**

```bash
cat > .env <<EOF
FORGE_VAULT_URL=http://host.docker.internal:3005
FORGE_VAULT_TOKEN=$(cat ~/.vault-token)
POLL_INTERVAL=2
RUNNER_MODE=tui
INTEGRATION_MODE=mcp
EOF
```

**For production or cloud environments:**

```bash
cat > .env <<EOF
FORGE_VAULT_URL=https://vault.company.com
FORGE_VAULT_TOKEN=$(cat ~/.vault-token)
POLL_INTERVAL=2
RUNNER_MODE=tui
INTEGRATION_MODE=mcp
EOF
```

**Windows (PowerShell):**

```powershell
@"
FORGE_VAULT_URL=http://host.docker.internal:3005
FORGE_VAULT_TOKEN=$(Get-Content ~/.vault-token)
POLL_INTERVAL=2
RUNNER_MODE=tui
INTEGRATION_MODE=mcp
"@ | Out-File -FilePath .env -Encoding utf8
```

### Step 2: Pull the Latest Docker Image

```bash
docker pull ghcr.io/smithbros/ai-transformation-vision:latest
```

This downloads the pre-built image from GitHub Container Registry. No local build required.

### Step 3: Start the Container

```bash
docker-compose up
```

**Expected output:**

```
🚀 Starting HITL POC Container...
✅ Vault configuration validated
🔐 Fetching credentials from Forge Vault...
📥 Fetching SBRO credentials from vault...
✅ Credentials bootstrapped successfully
✅ All required credentials present
✅ Sensitive data secured

🎯 Launching HITL POC (mode=tui)
   Checkpoints: /app/.hitl_checkpoints
   Audit Log: /app/.hitl_audit_trail/audit.jsonl
   
   Press Ctrl+C to stop gracefully
```

### Step 4: Use the HITL TUI

Once the container starts, you'll see the interactive dashboard:

```
┌─────────────────────────────────────────────┐
│ HITL APPROVAL DASHBOARD                     │
│ Pending: 0  |  Approved: 0                  │
├─────────────────────────────────────────────┤
│ (No pending approvals yet)                  │
│                                             │
│ Waiting for workflow to create checkpoints..│
└─────────────────────────────────────────────┘

[V]iew  [A]pprove  [R]eject  [Q]uit
```

When a workflow checkpoint arrives, you'll see:

```
ID       AGENT          STATUS      TIMESTAMP
────────────────────────────────────────────
CPT-42   Validator      ⏳ Pending  12:37:42
CPT-43   GAP Analyzer   ⏳ Pending  12:38:15
```

**Keyboard shortcuts:**

- `v` — View details of selected checkpoint
- `a` — Approve the selected checkpoint
- `r` — Reject the selected checkpoint
- `m:<notes>` — Resume with Product Owner notes
- `q` — Quit the TUI (gracefully)

---

## Advanced Usage

### Custom Polling Interval

Control how frequently the TUI checks for new approvals:

In `.env`:

```bash
POLL_INTERVAL=5  # Check every 5 seconds (default is 2)
```

Higher values reduce CPU usage but increase response latency.

### Runner Modes

Choose how the container starts:

```bash
RUNNER_MODE=demo   # deterministic proof run, no live credentials required
RUNNER_MODE=runner # live ServiceNow -> Jira processing
RUNNER_MODE=full   # live runner plus HITL approval UI
RUNNER_MODE=tui    # approval dashboard only
```

```bash
INTEGRATION_MODE=mcp  # repo-owned local MCP servers for Jira and ServiceNow
INTEGRATION_MODE=rest # direct HTTP clients
```

Optional live-workflow override:

```bash
SERVICE_NOW_READY_STATE=2   # Standard ServiceNow "In Progress" state after DOR passes
```

When a ServiceNow ticket passes DOR and Jira creation succeeds, the workflow adds the comment `DOR Met, proceed to dev` to the source incident and moves it into the configured working state. Tickets that do not pass DOR stay in the waiting-for-clarification path and are not promoted.

For live-proof runs, keep `INTEGRATION_MODE=mcp`. The container already includes the local MCP server scripts, so no separate Jira or ServiceNow server registration is required.

### View Checkpoints Locally

By default, checkpoints are stored in a Docker volume. To access them on your host machine:

**Edit `docker-compose.yml`:**

```yaml
volumes:
  - ./local_checkpoints:/app/.hitl_checkpoints  # Replace volume with host directory
```

**Then run:**

```bash
docker-compose up

# Checkpoints are now saved to ./local_checkpoints/
ls -la local_checkpoints/
cat local_checkpoints/checkpoint_*.json | python -m json.tool
```

### View Audit Trail

The audit trail records all human decisions (approve/reject) with timestamps and notes.

**After approving/rejecting several checkpoints:**

```bash
cat local_checkpoints/audit.jsonl | python -m json.tool
```

**Example output:**

```json
{"timestamp": "2026-05-26T13:45:22Z", "checkpoint_id": "CPT-42", "decision": "approve", "notes": "Validation looks good"}
{"timestamp": "2026-05-26T13:46:10Z", "checkpoint_id": "CPT-43", "decision": "reject", "notes": "GAP analysis incomplete"}
{"timestamp": "2026-05-26T13:47:03Z", "checkpoint_id": "CPT-44", "decision": "approve", "notes": ""}
```

This JSONL format is compatible with log aggregation tools (Splunk, ELK, etc.).

### Run in Background (Detached Mode)

```bash
docker-compose up -d

# Check logs
docker-compose logs -f hitl-poc

# Stop
docker-compose down
```

### Rebuild Image Locally (for development)

If you're making changes to the Dockerfile or workflow scripts:

```bash
# Build from source
docker-compose build

# Start with the local build
docker-compose up
```

---

## Troubleshooting

### Error: "FORGE_VAULT_TOKEN not set"

**Problem:** The `.env` file is missing or not being loaded by Docker Compose.

**Solution:**

```bash
# Verify .env exists and is readable
cat .env

# Verify token is present
grep FORGE_VAULT_TOKEN .env

# If missing, regenerate:
cat > .env <<EOF
FORGE_VAULT_URL=http://host.docker.internal:3005
FORGE_VAULT_TOKEN=$(cat ~/.vault-token)
POLL_INTERVAL=2
EOF
```

**Note:** The `.env` file must be in the same directory as `docker-compose.yml`.

### Error: "Connection refused" to Vault

**Problem:** Vault is running on `localhost`, but Docker containers can't reach it using `localhost`.

**Solution:** Use `host.docker.internal` (Docker Desktop feature that routes to host machine):

```bash
FORGE_VAULT_URL=http://host.docker.internal:3005
```

**For remote Vault instances:**

```bash
FORGE_VAULT_URL=https://vault.company.com
```

**For Linux hosts without Docker Desktop:**

```bash
# Use the host's gateway IP
FORGE_VAULT_URL=http://172.17.0.1:3005
```

### Error: "Vault entry 'SBRO' not found"

**Problem:** Your Forge Vault doesn't have the required `SBRO` credential entry.

**Solution:** Check what entries are available:

```bash
curl -H "Authorization: Bearer $FORGE_VAULT_TOKEN" \
  http://localhost:3005/api/vault/entries
```

**Expected response should include:**

```json
[
  {
    "secretName": "SBRO",
    "envVarName": "SBRO",
    "shouldAutoInject": true
  }
]
```

**If SBRO is missing:** Create it in the Vault with your ServiceNow/Jira credentials, or contact your administrator.

### TUI Keyboard Input Not Responding

**Problem:** Pressing `v`, `a`, `r`, `q` does nothing in the TUI.

**Solution:** Ensure TTY is allocated. This should happen automatically with `docker-compose up`, but you can force it:

```bash
# Manual run with explicit TTY allocation
docker run -it \
  -e FORGE_VAULT_URL=http://host.docker.internal:3005 \
  -e FORGE_VAULT_TOKEN=$(cat ~/.vault-token) \
  ghcr.io/smithbros/ai-transformation-vision:latest
```

### Container Exits Immediately

**Problem:** Container starts then immediately exits with no error.

**Solution:** Check logs for the root cause:

```bash
docker-compose logs hitl-poc
```

**Common causes:**

- Missing or invalid `FORGE_VAULT_TOKEN`
- Vault server unreachable
- Missing required credential entries in Vault
- Python syntax error in workflow scripts (check logs for traceback)

### Docker Image Not Found

**Problem:** `docker pull ghcr.io/smithbros/ai-transformation-vision:latest` fails with 404.

**Solution:**

1. **Check if you're authenticated to GHCR:**

   ```bash
   echo $GITHUB_TOKEN | docker login ghcr.io -u YOUR_GITHUB_USERNAME --password-stdin
   ```

2. **Verify the image exists:**

   Visit: [https://github.com/orgs/smithbros/packages/container/package/ai-transformation-vision](https://github.com/orgs/smithbros/packages/container/package/ai-transformation-vision)

3. **Use a specific tag instead of `latest`:**

   ```bash
   docker pull ghcr.io/smithbros/ai-transformation-vision:poc-9-team-docker
   ```

---

## How Credentials Work (Security Overview)

Understanding the credential flow helps build confidence in the security model.

```
┌─────────────────────────────────────────────────────┐
│ Your Machine                                        │
│ - .env file (git-ignored, local only)               │
│ - Contains only Vault token from ~/.vault-token     │
│ - Token is ephemeral and user-specific              │
└─────────────────────────────────────────────────────┘
                        ↓
                 docker-compose up
                        ↓
┌─────────────────────────────────────────────────────┐
│ Docker Container (at startup)                       │
│ 1. Runs entrypoint.sh                               │
│ 2. Reads FORGE_VAULT_URL & FORGE_VAULT_TOKEN        │
│ 3. Calls fetch_from_vault.py                        │
│ 4. Fetches ServiceNow/Jira credentials from Vault   │
│ 5. Writes to /tmp/.env.vault (container-local)      │
│ 6. Sources credentials into memory                  │
│ 7. Removes Vault token from environment             │
│ 8. Launches HITL TUI                                │
│ - Credentials live in memory only, never on disk    │
└─────────────────────────────────────────────────────┘
                        ↓
        ┌─────────────────────────────────┐
        │ Forge Vault                     │
        │ - Logs who fetched what & when  │
        │ - Audit trail for compliance    │
        └─────────────────────────────────┘
```

### Security Guarantees

- ✅ **Credentials never in Docker image** — No leak if image is compromised or pushed to public registry
- ✅ **Credentials never in `.env` file** — Only the Vault token (which is ephemeral and rotatable)
- ✅ **Credentials only in container memory** — Cleared on restart, never written to disk
- ✅ **Audit trail in Vault** — Compliance record of who accessed what credentials and when
- ✅ **Team members don't share credentials** — Each uses their own Vault token, isolated access
- ✅ **Token rotation supported** — If a token is compromised, rotate it and restart the container

### Why This Is Better Than `.env` Files

Traditional approach (hardcoded `.env` with credentials):

- ❌ Credentials stored in plaintext on disk
- ❌ Risk of accidental git commit
- ❌ No audit trail of access
- ❌ Shared credentials across team (hard to rotate)
- ❌ Credentials persist even after container stops

Forge Vault approach (this POC):

- ✅ Credentials fetched dynamically at startup
- ✅ Token-based access (rotatable, per-user)
- ✅ Full audit trail in Vault logs
- ✅ Credentials cleared when container stops
- ✅ Zero-trust architecture

---

## Frequently Asked Questions

### Q: What if I lose my Vault token?

**A:** Request a new one from your Vault administrator, or if you have CLI access:

```bash
vault token create
```

The old token will be revoked, and you'll get a fresh one.

### Q: Can multiple team members run this simultaneously?

**A:** Yes! Each team member uses their own Vault token. Credentials are isolated per container. The TUI is single-user (one person per running instance), but you can run multiple containers on different machines or with different ports.

### Q: What happens if Forge Vault is down when I start the container?

**A:** Container startup will fail with a clear error message:

```
❌ Vault unreachable at http://host.docker.internal:3005
   Please ensure Forge Vault is running and accessible.
```

**Solution:** Wait for Vault to come back online, then restart the container with `docker-compose up`.

### Q: Can I run this in production (not just local development)?

**A:** Yes, but with these considerations:

- **Use a production Vault URL:** `FORGE_VAULT_URL=https://vault.company.com` (not localhost)
- **Run in Kubernetes with Vault integration:** Preferred for production workloads (Vault Agent Injector)
- **Or use managed secret stores:** AWS Secrets Manager, Azure Key Vault, GCP Secret Manager (requires code changes)
- **Enable audit logging:** Ensure Vault audit logs are shipped to your SIEM/log aggregator
- **Use HTTPS:** Never send tokens over unencrypted HTTP in production

### Q: How do I update to the latest Docker image?

**A:**

```bash
# Pull the latest image
docker pull ghcr.io/smithbros/ai-transformation-vision:latest

# Restart with the new image
docker-compose down
docker-compose up
```

Docker Compose will automatically use the newly pulled image.

### Q: Why `host.docker.internal` instead of `localhost`?

**A:** Docker containers have their own network namespace. Inside a container, `localhost` refers to the container itself, not your host machine. `host.docker.internal` is a special DNS name (Docker Desktop feature) that resolves to your host machine's IP address, allowing containers to reach services running on your machine.

**For Linux (where `host.docker.internal` may not exist):**

```bash
# Use the Docker bridge gateway IP
FORGE_VAULT_URL=http://172.17.0.1:3005
```

### Q: What logs are generated?

**A:**

- **Container stdout/stderr:** `docker-compose logs -f hitl-poc`
- **Audit trail:** `/app/.hitl_audit_trail.jsonl` (inside container, or mounted volume)
- **Vault access logs:** Stored by Forge Vault server (contact administrator)

### Q: How do I stop the container gracefully?

**A:** Press `Ctrl+C` in the terminal running `docker-compose up`, or:

```bash
docker-compose down
```

The TUI will receive a SIGTERM signal and shut down cleanly, flushing any pending audit logs.

---

## Support & Further Help

- **TUI Help:** Keyboard shortcuts are shown at the bottom of the dashboard
- **Logs:** Always check `docker-compose logs -f hitl-poc` for error details
- **Issues:** Create a GitHub issue with:
  - Error message
  - Full `docker-compose logs` output
  - Your `.env` configuration (with token redacted)
  - Steps to reproduce

**For urgent support:** Contact the HITL POC team lead or check the repository's `README.md` for contact information.

---

## Summary

You now have a fully Dockerized HITL POC that:

- ✅ Fetches credentials securely from Forge Vault at startup
- ✅ Runs the interactive TUI for human approval of workflow decisions
- ✅ Logs all decisions to an audit trail
- ✅ Requires zero manual credential configuration (just a Vault token)
- ✅ Is production-ready (with proper Vault URL and deployment environment)

**Next steps:**

1. Create your `.env` file with Vault URL and token
2. Pull the image: `docker pull ghcr.io/smithbros/ai-transformation-vision:latest`
3. Start the container: `docker-compose up`
4. Approve/reject workflow checkpoints via the TUI
5. Review the audit trail for compliance

**Questions?** Check the FAQ above or create a GitHub issue.
