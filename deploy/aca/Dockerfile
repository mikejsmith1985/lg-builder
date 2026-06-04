# Combined single-container image for Azure Container Apps (scale-to-zero POC).
#
# Runs the three services together behind one ingress so a single URL serves the
# whole app and the entire thing scales to zero when idle:
#   - nginx          : serves the React admin console on :3000 and proxies /api -> the API
#   - admin_console_api (uvicorn) : the FastAPI backend on 127.0.0.1:8000 (internal only)
#   - continuous_live_runner      : the LangGraph workflow poller (background process)
#
# No AI provider key is baked in — each user enters their own in the console. Only shared
# infrastructure credentials (ServiceNow/Jira/Discord) are supplied via environment/secrets.

# ── Stage 1: build the React admin console into static files ──────────────────
FROM node:20-alpine AS ui-builder
WORKDIR /build
COPY admin-console-ui/package*.json ./
RUN npm ci
COPY admin-console-ui/src ./src
COPY admin-console-ui/*.json ./
COPY admin-console-ui/*.js ./
COPY admin-console-ui/index.html ./
RUN npm run build

# ── Stage 2: runtime image (Python API + runner, nginx, supervisor) ───────────
FROM python:3.13-slim
WORKDIR /app

# nginx serves the SPA and proxies the API; supervisor runs all three processes in one container.
RUN apt-get update && apt-get install -y --no-install-recommends nginx supervisor \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies first so this layer is cached across code changes.
COPY workflow-poc/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Backend + runner source code.
COPY workflow-poc/*.py ./
COPY workflow-poc/entrypoint.sh ./

# Bundle the user manual into the backend so the conversational configurator agent can read
# it at runtime (its single source of truth lives in the frontend; copied here, never forked).
COPY admin-console-ui/src/content/admin-console-guide.md ./admin_console_guide.md

# Built admin console static assets from the UI build stage.
COPY --from=ui-builder /build/dist /usr/share/nginx/html

# Pre-built SDLC Diagram Viewer static site — the admin console embeds it in an iframe at
# /diagrams-viewer/, which the API mounts (StaticFiles) and nginx proxies. Without this COPY the
# API can't find the directory and the iframe falls through to the admin SPA (the bug this fixes).
COPY docs/ ./docs/

# Combined-container nginx + supervisor configuration.
COPY deploy/aca/nginx.conf /etc/nginx/nginx.conf
COPY deploy/aca/supervisord.conf /etc/supervisor/supervisord.conf

# SQLite lives on the container's ephemeral filesystem by design — the AI key and config are
# entered per session and intentionally not persisted across scale-to-zero restarts.
ENV ADMIN_CONSOLE_DB_PATH=/data/admin.sqlite3
# Where the API finds the pre-built diagram viewer (COPYed to /app/docs above); without this the
# path defaults to /docs (outside WORKDIR) and the viewer is not served.
ENV DIAGRAMS_VIEWER_DIR=/app/docs
# Default the live integration to REST (the proven path). This image runs supervisord directly and
# never executes entrypoint.sh, where that default otherwise lived — so set it here. The runner
# also applies the console's ai_runtime.integration_mode at runtime, so the UI stays authoritative.
ENV INTEGRATION_MODE=rest
RUN mkdir -p /data

# Azure Container Apps ingress targets nginx on this port.
EXPOSE 3000

CMD ["supervisord", "-c", "/etc/supervisor/supervisord.conf"]
