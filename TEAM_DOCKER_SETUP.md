# Team Quick Start — Docker Compose Setup

Run the full HITL POC stack (admin UI, API, and workflow runner) with a single command.
All shared ServiceNow and Jira credentials are committed in `team.env` — no vault access
or environment variable setup required.

---

## Prerequisites

- **Docker Desktop** (Windows/Mac) or Docker Engine + Compose plugin (Linux)
- **An AI provider API key** — Anthropic, OpenAI, or Gemini (see Step 2)

---

## Step 1: Clone and Start

```bash
git clone git@github.com:danbridgellc/ai-transformation-vision.git
cd ai-transformation-vision
docker compose up -d
```

That is it. `team.env` ships with all ServiceNow and Jira credentials pre-configured.
The three services start automatically:

| Service          | URL                    | Purpose                                    |
|------------------|------------------------|--------------------------------------------|
| admin-ui         | http://localhost:3000  | Admin console (React SPA)                  |
| admin-api        | http://localhost:8000  | REST API backend                           |
| workflow-runner  | (background)           | Polls ServiceNow, sends Discord/Teams alerts |

---

## Step 2: Add Your AI API Key

The AI provider key is **not** included in `team.env` — each person must supply their own.

1. Open the admin UI at **http://localhost:3000**
2. Navigate to **Settings -> AI Runtime**
3. Select your provider (Anthropic, OpenAI, or Gemini)
4. Paste your API key and save

The workflow runner picks this up automatically on the next poll cycle.

---

## Step 3: Configure Discord Notifications (Optional)

To receive HITL checkpoint prompts in Discord:

1. In the admin UI go to **Settings -> Notification Channels**
2. Add a Discord webhook URL (Discord: Server Settings -> Integrations -> Webhooks)
3. Toggle **Notify on Stop** on

To also enable the Discord **reply bridge** (PO answers in Discord resume the workflow),
set `DISCORD_CHANNEL_ID` in `team.env` and restart the runner:

```
# team.env
DISCORD_CHANNEL_ID=your-channel-id-here
```

```bash
docker compose up -d --force-recreate workflow-runner
```

---

## Stopping and Resetting

```bash
# Stop all services (preserve data volumes)
docker compose down

# Stop and wipe all data volumes (full reset)
docker compose down -v
```

---

## Troubleshooting

**Docker Desktop not running** — Start Docker Desktop and wait for the whale icon to stop
animating before running compose commands.

**Runner exits immediately** — Check logs for the real error:
```bash
docker compose logs workflow-runner
```
The most common cause is a missing AI key. Configure it in the admin UI (Step 2).

**Admin UI shows stale data** — The UI polls automatically. Force a refresh with
`Ctrl+Shift+R` (hard reload).

---

## What Is in `team.env`?

`team.env` contains credentials for the **shared developer sandbox** instances:

- ServiceNow dev sandbox (`dev275188.service-now.com`) — throwaway ServiceNow developer program instance
- Jira team demo org (`mikejsmith1985.atlassian.net`)
- Discord bot token for the reply bridge

> These are shared demo credentials. **Do not use them for production workloads.**
