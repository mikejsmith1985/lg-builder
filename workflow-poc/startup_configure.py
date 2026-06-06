"""
One-shot startup configurator for the DBAI Azure Container Apps deployment.
POC deployment infrastructure — not intended for production use.

Runs once at container startup (via supervisord) before the runners start.
Polls until the admin API is ready, then configures every setting that can be
expressed as an environment variable so the container is fully operational
on every cold start — including scale-to-zero restarts where the SQLite DB
resets to defaults.

No manual admin console configuration is needed after a deploy or restart.

Environment variables consumed (all optional — defaults shown):
  Jira
    JIRA_BASE_URL                   https://mikejsmith1985.atlassian.net/
    JIRA_USERNAME                   mikejsmith1985@gmail.com
    JIRA_API_TOKEN                  (from vault)
    JIRA_PROJECT_KEY                SBRO

  Runtime / SimHITL
    SIM_HITL_ENABLED                true
    DISCORD_WEBHOOK_URL             (Discord webhook for SimHITL notifications)
    DISCORD_ESCALATION_WEBHOOK_URL  (Discord webhook for escalation notifications)
    RESPONSE_SLA_MINUTES            1
    ESCALATION_SLA_MINUTES          2
    AI_MODEL_NAME                   claude-sonnet-4-6  (default model; the logged-in user picks theirs)
    INTEGRATION_MODE_DEFAULT        rest  (console-controllable; rest is the proven live path)

  NOTE: the LLM API key is NOT seeded from the environment. Everything LLM uses the single key
  the logged-in user enters in the console (per-user). See _configure_runtime.

  Build workflow
    BUILD_ASSIGNMENT_MODE           fixed
    BUILD_DEFAULT_DEVELOPER         mikejsmith1985@gmail.com

  Production workflow / App Insights
    MONITORING_PROVIDER_TYPE        azure_app_insights  (falls back to simulated if no app_id)
    AZURE_APP_INSIGHTS_APP_ID       (from env — required for real monitoring)
    AZURE_APP_INSIGHTS_QUERY_WINDOW_MINUTES  30
"""

from __future__ import annotations

import json
import logging
import os
import time
from urllib import error, parse, request

logging.basicConfig(
    level=logging.INFO,
    format="[startup_configure] %(levelname)s %(message)s",
)
logger = logging.getLogger(__name__)

ADMIN_API_BASE = "http://localhost:8000"
API_READY_POLL_INTERVAL_SECONDS = 2
API_READY_MAX_WAIT_SECONDS = 90


# ── API helpers ───────────────────────────────────────────────────────────────


def _wait_for_api() -> bool:
    """Poll until the admin API responds to GET /api/config or the timeout elapses."""
    elapsed = 0
    while elapsed < API_READY_MAX_WAIT_SECONDS:
        try:
            with request.urlopen(f"{ADMIN_API_BASE}/api/config", timeout=3):
                logger.info("Admin API is ready.")
                return True
        except Exception:
            time.sleep(API_READY_POLL_INTERVAL_SECONDS)
            elapsed += API_READY_POLL_INTERVAL_SECONDS
    logger.error("Admin API did not become ready within %ds.", API_READY_MAX_WAIT_SECONDS)
    return False


def _put(path: str, data: dict) -> dict | None:
    """PUT JSON to the admin API and return the parsed response."""
    payload = json.dumps(data).encode("utf-8")
    req = request.Request(
        f"{ADMIN_API_BASE}{path}",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="PUT",
    )
    try:
        with request.urlopen(req, timeout=15) as response:
            return json.loads(response.read())
    except error.HTTPError as http_error:
        body = ""
        try:
            body = http_error.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        logger.warning("PUT %s returned %d: %s", path, http_error.code, body)
        return None
    except Exception as exc:
        logger.warning("PUT %s failed: %s", path, exc)
        return None


def _post_channel(data: dict) -> dict | None:
    """POST a notification channel to the admin API; treat "already exists" as success.

    The channels endpoint rejects duplicates with HTTP 400/409 — those are not errors
    for an idempotent startup configurator, so we swallow them and return None.
    """
    payload = json.dumps(data).encode("utf-8")
    req = request.Request(
        f"{ADMIN_API_BASE}/api/config/channels",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=15) as response:
            return json.loads(response.read())
    except error.HTTPError as http_error:
        body = ""
        try:
            body = http_error.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        if http_error.code in (400, 409) and "already exists" in body.lower():
            logger.info("Channel '%s' already exists — leaving as-is.", data.get("channel_name"))
            return None
        logger.warning("POST /api/config/channels returned %d: %s", http_error.code, body)
        return None
    except Exception as exc:
        logger.warning("POST /api/config/channels failed: %s", exc)
        return None


def _delete_channel(channel_name: str) -> None:
    """DELETE a notification channel by name; a 404 (not present) is a no-op success.

    Used to make channel seeding converge: when a channel's correct settings are fixed
    (e.g. the escalation channel must NOT fire on stop), we delete-then-recreate so an old,
    mis-seeded row from a previous deploy is corrected rather than left as-is.
    """
    req = request.Request(
        f"{ADMIN_API_BASE}/api/config/channels/{parse.quote(channel_name)}",
        method="DELETE",
    )
    try:
        with request.urlopen(req, timeout=15):
            return
    except error.HTTPError as http_error:
        if http_error.code == 404:
            return
        logger.warning("DELETE /api/config/channels/%s returned %d", channel_name, http_error.code)
    except Exception as exc:
        logger.warning("DELETE /api/config/channels/%s failed: %s", channel_name, exc)


def _env(key: str, default: str = "") -> str:
    return os.getenv(key, default).strip()


def _env_bool(key: str, default: bool = False) -> bool:
    raw = _env(key)
    if not raw:
        return default
    return raw.lower() in ("true", "1", "yes")


def _env_int(key: str, default: int) -> int:
    raw = _env(key)
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


# ── Configuration sections ────────────────────────────────────────────────────


def _configure_jira() -> None:
    """Seed Jira connection details from environment variables."""
    base_url = _env("JIRA_BASE_URL")
    username = _env("JIRA_USERNAME")
    api_token = _env("JIRA_API_TOKEN")
    project_key = _env("JIRA_PROJECT_KEY", "SBRO")

    if not base_url or not username or not api_token:
        logger.info("Jira env vars not fully set — skipping Jira config.")
        return

    result = _put("/api/config/jira", {
        "base_url": base_url,
        "username": username,
        "api_token": api_token,
        "project_key": project_key,
    })
    if result:
        logger.info("Jira configured: project=%s", result.get("project_key"))


def _configure_runtime() -> None:
    """Configure SimHITL, SLA timers, and the AI runtime from environment variables.

    The LLM API key is NOT seeded here. Everything LLM-related uses the single key the
    logged-in user enters in the console (Flowbot → /setup/configure-llm), which is stored
    as RAW_KEY:<base64> in ai_runtime.credential_reference and which the background runner
    picks up live (it re-reads the store each poll and hot-reloads the validator + gap agent).
    So this cold-start seed sends the "keep the existing key" sentinel for credential_reference:
    it must never (a) clobber a key the user already entered, nor (b) seed a literal reference
    string — the runtime PUT would obfuscate any unrecognized string into a *garbage* key, which
    then 401s on every call and silently drops the agents back to canned templates.
    """
    sim_hitl_enabled = _env_bool("SIM_HITL_ENABLED", default=True)
    # Per-persona SimHITL auto-respond toggles (replace the old normal|escalation|all enum).
    # Back-compat: derive defaults from the legacy SIM_HITL_MODE_VALUE so existing env stays valid,
    # but explicit SIM_HITL_TESTBOT_RESPONDS / SIM_HITL_BOSSBOT_RESPONDS win when set.
    legacy_mode = _env("SIM_HITL_MODE_VALUE", "all").strip().lower()  # "normal"|"escalation"|"all"
    sim_hitl_testbot_responds = _env_bool(
        "SIM_HITL_TESTBOT_RESPONDS", default=(legacy_mode != "escalation")
    )
    sim_hitl_bossbot_responds = _env_bool(
        "SIM_HITL_BOSSBOT_RESPONDS", default=(legacy_mode in ("escalation", "all"))
    )
    discord_webhook_url = _env("DISCORD_WEBHOOK_URL")
    escalation_webhook_url = _env("DISCORD_ESCALATION_WEBHOOK_URL")
    response_sla = _env_int("RESPONSE_SLA_MINUTES", default=1)
    escalation_sla = _env_int("ESCALATION_SLA_MINUTES", default=2)
    ai_model = _env("AI_MODEL_NAME", "claude-sonnet-4-6")
    # REST is the proven live integration path; MCP spawns a per-call subprocess that is
    # unreliable in the slim combined container. The mode is console-controllable (ai_runtime),
    # so an operator can switch it in the UI — this is just the safe default.
    integration_mode = _env("INTEGRATION_MODE_DEFAULT", "rest")

    result = _put("/api/config/runtime", {
        "is_enabled": True,
        "conversation_policy": {
            "primary_channel_platform": "discord",
            "response_sla_minutes": response_sla,
            "escalation_sla_minutes": escalation_sla,
            "is_auto_reject_enabled": True,
            "is_reopen_allowed": True,
            "multi_response_policy": "first_response_wins",
            "sim_hitl_enabled": sim_hitl_enabled,
            "sim_hitl_webhook_url": discord_webhook_url,
            "sim_hitl_testbot_responds": sim_hitl_testbot_responds,
            "sim_hitl_bossbot_responds": sim_hitl_bossbot_responds,
            "escalation_channel_webhook_url": escalation_webhook_url,
        },
        "ai_runtime": {
            "integration_mode": integration_mode,
            "ai_provider": "anthropic",
            "model_name": ai_model,
            # "__KEY_STORED__" = keep the existing key. The key comes solely from the logged-in
            # user's per-user setup; never seed one here (see the function docstring).
            "credential_reference": "__KEY_STORED__",
            "system_prompt": (
                "Validate readiness, ask clarifying questions, "
                "and keep explanations business-friendly."
            ),
            "temperature": 0.2,
        },
    })
    if result:
        logger.info(
            "Runtime configured: sim_hitl=%s sla=%dmin escalation=%dmin model=%s integration=%s "
            "(LLM key is per-user, entered in the console — not seeded here)",
            result.get("conversation_policy", {}).get("sim_hitl_enabled"),
            response_sla,
            escalation_sla,
            ai_model,
            integration_mode,
        )


def _configure_build_workflow() -> None:
    """Configure build assignment mode and default developer from environment variables."""
    assignment_mode = _env("BUILD_ASSIGNMENT_MODE", "fixed")
    default_developer = _env("BUILD_DEFAULT_DEVELOPER", "")

    result = _put("/api/config/build-workflow", {
        "assignment_mode": assignment_mode,
        "default_developer": default_developer,
        "developer_roster": [default_developer] if default_developer else [],
    })
    if result:
        logger.info(
            "Build workflow configured: mode=%s developer=%s",
            result.get("assignment_mode"),
            result.get("default_developer"),
        )


def _configure_langfuse() -> None:
    """Enable Langfuse LLM observability when keys are present in the environment."""
    public_key = _env("LANGFUSE_PUBLIC_KEY")
    secret_key = _env("LANGFUSE_SECRET_KEY")
    host = _env("LANGFUSE_HOST", "https://cloud.langfuse.com")

    if not public_key or not secret_key:
        logger.info("LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY not set — skipping Langfuse config.")
        return

    result = _put("/api/config/langfuse", {
        "public_key": public_key,
        "secret_key": secret_key,
        "host": host,
        "is_enabled": True,
    })
    if result:
        logger.info("Langfuse configured: host=%s dashboard=%s", host, result.get("dashboard_url", ""))


def _configure_production_workflow() -> None:
    """Configure monitoring provider and App Insights credentials from environment variables."""
    app_id = _env("AZURE_APP_INSIGHTS_APP_ID")
    query_window = _env_int("AZURE_APP_INSIGHTS_QUERY_WINDOW_MINUTES", default=30)

    # Default to real App Insights when an app_id is configured.
    # Fall back to simulated if not — so the container still works for
    # local development where App Insights credentials aren't available.
    if app_id:
        provider_type = _env("MONITORING_PROVIDER_TYPE", "azure_app_insights")
    else:
        provider_type = _env("MONITORING_PROVIDER_TYPE", "simulated")
        logger.info("AZURE_APP_INSIGHTS_APP_ID not set — using simulated monitoring.")

    result = _put("/api/config/production-workflow", {
        "monitoring_provider_type": provider_type,
        "azure_app_insights_app_id": app_id,
        "azure_app_insights_query_window_minutes": query_window,
        "defect_intake_auto_spawn": True,
        "monitoring_enabled": True,
    })
    if result:
        logger.info(
            "Production workflow configured: provider=%s app_id=%s",
            result.get("monitoring_provider_type"),
            result.get("azure_app_insights_app_id") or "(none)",
        )


def _configure_notification_channels() -> None:
    """Ensure both poc-chat (primary) and poc-escalation-chat (escalation) channels exist.

    The primary channel is the one that matters for HITL: the runner's HITL notification
    adapter only fans out to enabled channels whose notify_on_stop is set, so without a
    primary poc-chat channel seeded here every checkpoint notification (including production
    verification) silently fell back to the console instead of reaching Discord (bug B1).

    CRITICAL: the escalation channel must NOT have notify_on_stop. The HITL checkpoint adapter
    fans out to EVERY notify_on_stop channel, so seeding the escalation channel with
    notify_on_stop=True made every initial Definition-of-Ready question post twice (once per
    channel). The escalation channel only carries SLA-breach escalations, which are delivered
    through the dedicated escalation_channel_webhook_url path (set in conversation_policy), not
    through the stop fan-out — so here it is seeded as escalation-only (notify_on_stop=False).
    """
    # ── Primary channel (poc-chat) — carries HITL checkpoint notifications ──────
    primary_webhook = _env("DISCORD_WEBHOOK_URL")
    if primary_webhook:
        try:
            result = _post_channel({
                "channel_name": "poc-chat",
                "platform": "discord",
                "webhook_url": primary_webhook,
                "is_enabled": True,
                "notify_on_stop": True,
                "notify_on_complete": True,
                "notify_on_error": True,
            })
            if result:
                logger.info("Primary notification channel (poc-chat) configured.")
        except Exception as exc:
            logger.warning("Could not add primary notification channel: %s", exc)
    else:
        logger.warning(
            "DISCORD_WEBHOOK_URL not set — primary poc-chat channel not seeded; "
            "HITL checkpoint notifications will not reach Discord."
        )

    # ── Escalation channel (poc-escalation-chat) — SLA escalations ONLY ─────────
    escalation_webhook = _env("DISCORD_ESCALATION_WEBHOOK_URL")
    if not escalation_webhook:
        logger.info("DISCORD_ESCALATION_WEBHOOK_URL not set — skipping escalation channel config.")
        return

    # Converge: delete any pre-existing row first so an old mis-seeded escalation channel
    # (notify_on_stop=True, which double-posted every DoR question) is corrected on cold start
    # rather than left as-is by the create-if-absent POST. This is the self-healing the operator
    # expects — no manual UI cleanup to undo a previous deploy's bug.
    _delete_channel("poc-escalation-chat")
    result = None
    try:
        result = _post_channel({
            "channel_name": "poc-escalation-chat",
            "platform": "discord",
            "webhook_url": escalation_webhook,
            "is_enabled": True,
            # Escalation-only: never fires on the HITL checkpoint (that is the primary channel's
            # job). Avoids the duplicate DoR post. SLA escalations reach this channel via
            # conversation_policy.escalation_channel_webhook_url, not the stop fan-out.
            "notify_on_stop": False,
            "notify_on_complete": False,
            "notify_on_error": False,
        })
    except Exception as exc:
        logger.warning("Could not add escalation notification channel: %s", exc)
    if result:
        logger.info("Escalation notification channel (poc-escalation-chat) configured (escalation-only).")


# ── Entry point ───────────────────────────────────────────────────────────────


def main() -> None:
    logger.info("Starting — waiting for admin API...")
    if not _wait_for_api():
        return

    _configure_jira()
    _configure_runtime()
    _configure_build_workflow()
    _configure_production_workflow()
    _configure_langfuse()
    _configure_notification_channels()

    logger.info("Startup configuration complete.")


if __name__ == "__main__":
    main()
