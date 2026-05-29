# Dockerfile for HITL POC (Human-in-the-Loop Workflow Orchestration)
#
# Purpose: Creates a secure, production-ready container image that bootstraps
# credentials from Forge Vault at runtime without storing secrets in image layers.
#
# Security features:
# - Non-root user (appuser) runs the application
# - Credentials fetched at startup, never baked into image
# - Volume mounts for persistent state (checkpoints, audit trail)
# - Multi-stage build optimizes layer caching

FROM python:3.13-slim

# Set working directory for all subsequent commands
WORKDIR /app

# ────────────────────────────────────────────────────────────
# STEP 1: Install Python Dependencies
# ────────────────────────────────────────────────────────────
# Copy only requirements first to leverage Docker layer caching.
# If requirements.txt doesn't change, this layer is reused on rebuilds.

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

# ────────────────────────────────────────────────────────────
# STEP 2: Copy Application Code
# ────────────────────────────────────────────────────────────
# Copy minimal files needed for runtime (excludes dev artifacts, docs, tests)

COPY entrypoint.sh .
COPY *.py .

# ────────────────────────────────────────────────────────────
# STEP 3: Configure Entrypoint Permissions
# ────────────────────────────────────────────────────────────
# Windows checkouts can inject CRLF line endings into shell scripts, so the
# image normalizes the entrypoint before marking it executable.

RUN sed -i 's/\r$//' entrypoint.sh && chmod +x entrypoint.sh

# ────────────────────────────────────────────────────────────
# STEP 4: Create Non-Root User (Security Best Practice)
# ────────────────────────────────────────────────────────────
# Running as non-root reduces attack surface if container is compromised.
# Creates directories for persistent state before switching users.

RUN useradd -m -u 1001 appuser && \
    mkdir -p /app/.hitl_checkpoints /app/.hitl_audit_trail && \
    chown -R appuser:appuser /app

USER appuser

# ────────────────────────────────────────────────────────────
# STEP 5: Define Runtime Behavior
# ────────────────────────────────────────────────────────────
# Entrypoint: Runs credential bootstrap, then launches the continuous live runner
# CMD: Default arguments (can be overridden at runtime)

ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["--poll-interval-seconds", "2"]

# ────────────────────────────────────────────────────────────
# Runtime Environment Notes
# ────────────────────────────────────────────────────────────
# Required environment variables (passed at runtime):
#   FORGE_VAULT_URL      - URL of Forge Vault API (e.g., http://host.docker.internal:3005)
#   FORGE_VAULT_TOKEN    - Authentication token for Vault access
#
# Volumes (mount these for persistence):
#   /app/.hitl_checkpoints  - Stores workflow checkpoint states
#   /app/.hitl_audit_trail  - Stores compliance audit logs
#
# Example run command:
#   docker run \
#     -e FORGE_VAULT_URL=http://host.docker.internal:3005 \
#     -e FORGE_VAULT_TOKEN=<token> \
#     -v hitl-checkpoints:/app/.hitl_checkpoints \
#     -v hitl-audit:/app/.hitl_audit_trail \
#     hitl-poc:latest
