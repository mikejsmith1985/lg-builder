# Docker Build & Run Instructions — HITL POC

## Prerequisites

- Docker Desktop installed and running
- Access to Forge Vault (URL and authentication token)
- ServiceNow and Jira credentials stored in Forge Vault

## Build Image

From `workflow-poc/` directory:

```bash
docker build -t hitl-poc:latest .
```

**Build optimizations:**
- Requirements cached in separate layer (rebuilds faster when code changes)
- Only runtime files included (see `.dockerignore`)
- Multi-stage approach minimizes image size

## Run Container

### Basic Run (No Persistence)

```bash
docker run \
  -e FORGE_VAULT_URL=http://host.docker.internal:3005 \
  -e FORGE_VAULT_TOKEN=your-vault-token \
  hitl-poc:latest
```

### Production Run (With Persistence)

```bash
docker run \
  -e FORGE_VAULT_URL=http://host.docker.internal:3005 \
  -e FORGE_VAULT_TOKEN=your-vault-token \
  -v hitl-checkpoints:/app/.hitl_checkpoints \
  -v hitl-audit:/app/.hitl_audit_trail \
  --name hitl-poc \
  hitl-poc:latest
```

### Override Poll Interval

```bash
docker run \
  -e FORGE_VAULT_URL=http://host.docker.internal:3005 \
  -e FORGE_VAULT_TOKEN=your-vault-token \
  hitl-poc:latest \
  --poll-interval-seconds 5
```

## Required Credentials in Vault

The entrypoint verifies these environment variables are present after bootstrap:

- `SNOW_DEV_ADMIN_USERNAME` — ServiceNow username
- `SNOW_DEV_ADMIN_PASSWORD` — ServiceNow password
- `SNOW_DEV_ADMIN_URL` — ServiceNow instance URL
- `JIRA_API_TOKEN` — Jira API token
- `JIRA_BASE_URL` — Jira base URL

Store these in Forge Vault with matching `envVarName` fields.

## Security Features

✅ **Non-root execution** — Container runs as `appuser` (UID 1001)  
✅ **No secrets in image** — Credentials fetched at runtime from Vault  
✅ **Token cleanup** — Vault token removed from environment after bootstrap  
✅ **File permissions** — Credential files restricted to owner-only (600)  
✅ **Early validation** — Fails fast if any credential is missing

## Volumes

| Path | Purpose |
|------|---------|
| `/app/.hitl_checkpoints` | Workflow checkpoint states (persistent) |
| `/app/.hitl_audit_trail` | Compliance audit logs (persistent) |

Mount these as named volumes or bind mounts for production.

## Troubleshooting

### "FORGE_VAULT_URL not set"
Pass the Vault URL via `-e FORGE_VAULT_URL=<url>` at runtime.

### "FORGE_VAULT_TOKEN not set"
Obtain a token from Forge Vault and pass via `-e FORGE_VAULT_TOKEN=<token>`.

### "Credential bootstrap failed"
Check `fetch_from_vault.py` logs. Verify:
- Vault is reachable from container
- Token is valid
- Credentials exist in Vault with correct env var names

### "Required variable X not set after Vault bootstrap"
Verify the credential is stored in Forge Vault with `envVarName` matching the expected variable name.

## GitHub Actions Integration

See `.github/workflows/docker-build.yml` for automated build/push to GHCR.

## Docker Compose

See `docker-compose.yml` for multi-container setup with TUI + API server.
