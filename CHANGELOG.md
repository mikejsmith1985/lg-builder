# Changelog — DBAI

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **[POC EXPANSION] Harness robustness — test-data isolation, deterministic reset, coherent scenario (issue #28)** — Hardened the live harness so a drive can no longer be derailed by ambient/foreign ServiceNow incidents or stale state, surfaced while driving it live: (1) **test-data isolation** — `_create_servicenow_incident_record` tags every harness-created incident with a `correlation_id` (`DBAI-E2E`), and in SimHITL mode `continuous_live_runner` scopes its ServiceNow poll to only those tagged incidents (`sim_hitl_e2e.build_sim_hitl_poll_query`), so foreign tickets are never picked up and answered with the fixed SimHITL persona reply; (2) **deterministic reset** — `run_live_harness.py --reset` (`harness_reset.py`) clears local run state (build/production runs via new `AdminConsoleStore.delete_all_build_runs`/`delete_all_production_runs`, stop events, pending checkpoint files) and closes the harness's own tagged ServiceNow incidents, so every drive starts known-clean; (3) **coherent narrative** — the `hitl_path`/`ready_path` scenarios are now both the hello-world feature (vague vs DoR-ready) so intake, the SimHITL PO answer, the build artifact, the deploy, and the missing-`!` defect are one consistent story.
- **[POC EXPANSION] Live end-to-end harness — one-command launcher + full-chain drive spec (issue #28)** — `workflow-poc/run_live_harness.py` boots the entire SimHITL backend process set (admin API + both Discord bots + intake/build/production runners) in dependency order with health-gating and per-process logs under `.local-demo/logs/`, mirroring the production supervisord topology so the local stack matches the deployed ACA image. `admin-console-ui/tests/live-e2e-drive.spec.ts` triggers the HITL path and asserts every phase handoff against the live run-state APIs (intake→Jira issue→build reaches `DEPLOYING`→production run created→`PRODUCTION_COMPLETE` with a detected defect and a spawned bug-fix intake), guarded behind `LIVE_E2E_DRIVE=1`. `deploy/aca/supervisord.conf` now also runs the build and production runners so the deployed image has full idea→production parity with the harness. The setup spec (`live-e2e-setup.spec.ts`) selects the real Azure App Insights monitoring backend when `AZURE_APP_INSIGHTS_APP_ID` is present (deterministic `simulated` fallback otherwise). 28 new unit tests.
- **[POC EXPANSION] 4-route Discord SimHITL architecture + escalation path (issue #28)** — Split the single Discord channel into four routes proving the full production HITL mechanic with no human dependency: Route 1 `SBrosWorkflowPOC` → poc-chat (primary outbound), Route 2 `SmithBrosWorkflow2` → poc-escalation-chat (escalation outbound), Route 3 `DBAI-TestBot` (primary PO simulator), Route 4 `DBAI-BossBot` (escalation PO-boss simulator). `discord_hitl_bot.py` refactored to role-based (`SIM_HITL_BOT_ROLE`=testbot|bossbot) with persona-constrained reply dicts, recognition of the SLA-escalation alert format (`_derive_stage_from_checkpoint_id`), and a `SIM_HITL_TESTBOT_RESPONDS` toggle to force the escalation path. `sim_hitl.py` split into primary/escalation passes (pytest-only; removed from the live runners, which now always use the Discord bridge). `build_production_discord_bridge.py` polls both channels. Both happy and escalation paths verified end-to-end against live Discord. POC-only — gated behind `SIM_HITL_MODE=true`.
- **[POC EXPANSION] Agentic build execution + ACA deployment + Jira lifecycle (issue #28)** — `build_code_execution.py` writes/runs/validates `hello_world.py` (supports `introduce_bug=True` for the defect demo). `hello_world_aca_deployment.py` toggles the hello-world ACA app's `INTRODUCE_BUG` env var via `az containerapp update`. `hello-world-app/` is a deployable FastAPI service with App Insights telemetry whose `/hello` returns 500 when the bug flag is set (so the monitoring KQL detects a real `failed_request`). `jira_integration.py` gained `get_transitions`/`transition_issue`; `production_workflow_orchestrator` closes the Jira issue on clean production completion. All POC-only paths gated behind `SIM_BUILD_MODE=true`.
- **[POC EXPANSION] First-run setup wizard + zero-touch startup config (issue #28)** — `GET/POST /api/setup/*` endpoints plus `SetupWizard.jsx`: a fresh deployment prompts only for the user's LLM key + model; everything else is pre-seeded. `startup_configure.py` seeds the admin console DB from env vars on every ACA cold start (Jira→SBRO, SimHITL, App Insights, AI provider, Langfuse). Deployment infra: `deploy/aca/deploy-hello-world.sh`, `scripts/deploy-azure.sh`, `team.env.example`, supervisord entries for both SimHITL bots.
- **[POC EXPANSION] Phase 1 — Schema & Shared Foundation (issue #28)** — Extended `WorkflowStatus` with 9 new values covering the build and production lifecycle (`ASSIGNED`, `AI_PLANNING`, `WAITING_DEV`, `WAITING_PR_REVIEW`, `DEPLOYING`, `VERIFYING_PRODUCTION`, `MONITORING`, `ENHANCEMENT_FLAGGED`, `PRODUCTION_COMPLETE`). Added `ImplementationPlan`, `BuildState`, and `ProductionState` Pydantic models. Added `BuildWorkflowConfig` and `ProductionWorkflowConfig` frozen dataclasses with `to_dict`/`from_dict`. Added 4 `AgentType` enum values and 17 step/log-event constants. Added 4 new SQLite tables with CRUD methods to `AdminConsoleStore`. 10 new tests — all passing.
- **[POC EXPANSION] Phase 2 — Build Agent Services (issue #28)** — Added `workflow-poc/build_agent_services.py` with four `BaseAgentService` subclasses: `BuildAssignmentAgentService` (round-robin / fixed / manual developer assignment), `AIPlanningAgentService` (LLM-powered implementation brief with deterministic fallback), `ProductionVerifyAgentService` (records human verification decisions), `MonitoringScanAgentService` (delegates to pluggable `MonitoringProvider`). 12 unit tests — all passing.
- **[POC EXPANSION] Monitoring Plugin Infrastructure — Azure App Insights (issue #28)** — Added `workflow-poc/monitoring_providers.py` implementing a fully pluggable `MonitoringProvider` abstraction. `SimulatedMonitoringProvider` replaces the hardcoded `SIMULATE_DEFECT` env-var logic. `AzureAppInsightsMonitoringProvider` queries the App Insights REST API via KQL (exceptions + failed requests), with `_perform_api_query` separated for clean test injection. The API key is never stored in the database — it is injected at runtime via `AZURE_APP_INSIGHTS_API_KEY` (Forge Vault pattern). `create_monitoring_provider_from_config()` builds the correct backend from `ProductionWorkflowConfig` transparently. `ProductionWorkflowConfig` extended with `monitoring_provider_type`, `azure_app_insights_app_id`, and `azure_app_insights_query_window_minutes` — fully backward-compatible. 15 new tests (async + sync, both anyio backends) — all passing; 554 total, zero regressions.

### Removed
- **[HITL] Deleted the dead terminal UI (TUI)** — The stdlib-based HITL terminal UI is superseded by the React web admin console plus the Discord reply bridge and was never imported by the runtime path (the runner uses `continuous_live_runner.py`; the API uses `admin_console_api.py`). Removed `hitl_tui.py`, `hitl_tui_main.py`, `hitl_ui_server.py`, and their tests (`test_hitl_tui.py`, `test_hitl_tui_integration.py`, `test_hitl_ui_server.py`), plus the now-orphaned `HITL_TUI_USER_GUIDE.md`. Dropped the `tui` and `full` launch modes from `entrypoint.sh` (default mode is now `runner`) and updated `LEADERSHIP_DEMO.md` to point operators at the web console / Discord HITL surface instead of the TUI.
- **[POC] Deleted the stale CrewAI code** — The runtime workflow runs on LangGraph (`langgraph_orchestrator.py` + deterministic `agent_services.py`); the original CrewAI code-generation POC was dead weight never imported by the runner or admin console. Removed `agents.py`, `crew.py`, `tasks.py`, `tools.py`, `config.py`, `main.py`, `main_with_hitl.py`, `pausable_workflow.py`, `validate.py`, and their tests, and dropped `crewai`/`crewai-tools` from `requirements.txt`. Verified: full test suite green (apart from two pre-existing, unrelated failures), the runner image rebuilds without crewai, and the container boots cleanly on LangGraph with semantic Haiku validation.

### Changed
- **[ADMIN-UI] Model dropdown now fetches available models dynamically** — The AI model selection dropdown on the Runtime page no longer uses a hardcoded list. It now fetches available models from the provider API based on the selected provider and credential, ensuring the list is always current and accurate. Handles loading and error states gracefully.
- **[DOCKER] Zero-setup team credentials** — Shared ServiceNow and Jira credentials are now committed in `team.env` and loaded via `env_file` in `docker-compose.yml`. Team members can run `docker compose up` with no environment variable setup. The workflow-runner now starts unconditionally instead of requiring `SERVICE_NOW_INSTANCE_URL`/`JIRA_BASE_URL` to be set in the host shell. AI provider API keys are intentionally excluded — each user must configure their own key through the admin UI (Settings → AI Runtime).
- **[HITL] Discord reply instructions updated** — HITL checkpoint messages now prompt the user to use Discord's native Reply button and include explicit `approve`/`modify`/`reject` keyword examples.
- **[RUNTIME] AI API token is now a manual UI entry, stored obfuscated** — The credential field on the Runtime page accepts raw API keys (rendered as a password input). Keys are base64-obfuscated before being written to SQLite. The frontend receives a `__KEY_STORED__` sentinel on load and sends it back on save to preserve the stored key. A "Remove stored key" control allows clearing a saved key. The runner decodes stored keys at startup.

### Fixed
- **[POC EXPANSION] Reply bridge re-classified stale replies every poll, starving the runner (issue #28)** — `DiscordReplyBridge.refresh_checkpoint_resolution` ran the expensive LLM intent classification for a matching reply on every poll cycle, so a leftover reply still sitting in the channel (e.g. from a previous run) triggered a fresh LLM call each cycle and starved the runner's ServiceNow poll, blocking new work. Added a `_should_classify_reply` guard that skips a `(checkpoint, reply-message-id)` pair already classified, so each unique reply hits the LLM at most once — while still classifying a *newer* reply (new message id) so the latest-response/reopen policies keep working. Also initialised the guard on `TeamsReplyBridge`.
- **[POC EXPANSION] Reply bridge posted under the wrong Discord identity (a leftover "GithubLink" bot) (issue #28)** — The reply/build bridges resolved their bot token as `DISCORD_BOT_TOKEN or DBAI_TESTBOT`, and `team.env` carried a stale `DISCORD_BOT_TOKEN` for an unrelated **GithubLink** bot — so the bridge silently posted clarification messages in poc-chat under the wrong identity, with no error. Fixed at the root: both bridges now resolve `DBAI_TESTBOT` (vault) → `DISCORD_TEST_BOT_TOKEN` (team.env) → `DISCORD_BOT_TOKEN` (legacy), the wrong `DISCORD_BOT_TOKEN` was removed from `team.env`, and a new `discord_identity.verify_bot_identity` startup self-check calls Discord `/users/@me` and **fails fast** in SimHITL mode if the resolved bot is not DBAI-TestBot/DBAI-BossBot — turning a silent misconfiguration into an immediate, obvious failure.
- **[POC EXPANSION] Build always deployed the clean app, so the production defect loop could never fire (issue #28)** — `BuildWorkflowOrchestrator`'s merge/deploy node called `self._aca_deployment_service.deploy()` with no argument, so `introduce_bug` always defaulted to `False`. The deployed hello-world therefore never emitted the HTTP 500 `failed_request` that real Azure App Insights monitoring is meant to detect, leaving the monitoring→defect→bug-fix loop impossible to exercise end-to-end. The deploy now reflects the artifact the build genuinely produced, via the pure `should_deploy_with_introduced_bug` decision: gated behind `DEMO_INTRODUCE_BUG`, the initial feature build deploys the genuinely buggy app (missing `!`) while auto-spawned bug-fix builds (recognised by their synthetic `DEFECT-`/`AUTO-DEFECT` identifiers) always deploy the fix so the failure clears and the production run completes. Off by default → normal builds always deploy clean; no production behaviour change.
- **[HITL] Naive-local checkpoint timestamps caused every checkpoint to auto-reject instantly (production bug)** — `HITLCoordinator` wrote checkpoint timestamps with `datetime.now()` (naive local time), but `sla_enforcement` compares them against `datetime.now(timezone.utc)` and assumes a naive timestamp is UTC. In any non-UTC timezone (e.g. EDT, −4h) every checkpoint appeared hours stale and tripped the response SLA on the first poll, firing premature escalations and auto-rejections — the cause of the mass instant auto-rejects seen in live runs. Fixed by writing UTC (`datetime.now(timezone.utc)`) for both the checkpoint id and the `timestamp` field.
- **[HITL] SLA sweep auto-rejected workflow state-persistence files** — The build/production `FileStateCheckpointer` writes run-state files (keyed by run id, e.g. `esc_xxx.json`) into the same directory as HITL checkpoint files. `escalate_pending_checkpoints`/`enforce_pending_checkpoint_sla` scanned every `*.json` and, because a state file has no `approval_status` field, `.get("approval_status", "pending")` treated it as a pending checkpoint and auto-rejected it — posting phantom auto-reject alerts (with no preceding escalation) and corrupting the saved state. Fixed with `_is_hitl_checkpoint_payload` (requires an explicit `approval_status`) so state files are skipped.
- **[HITL] Escalation bridge could not ingest the PO-boss reply** — `BuildProductionDiscordBridge` reads poc-escalation-chat using `DBAI_BOSSBOT`'s own token, but `DBAI-BossBot` is also the responder, so the self-reply guard skipped exactly the reply the bridge needed — the checkpoint went unresolved and auto-rejected despite a valid escalation response. The bridge never posts to Discord (it writes resolutions to the store), so self-exclusion is a no-op loop-guard here; it is now skipped when `allow_bot_replies` is set, while the `message_reference` requirement still filters top-level notifications.
- **[HITL] `_find_latest_matching_reply` referenced `message_content` before assignment** — A pre-existing `NameError` in `discord_reply_bridge.py` crashed the bot-message filter path whenever a bot reply was processed. The content is now resolved before the bot-filter block.
- **[TESTING] Tests no longer make accidental real LLM calls** — Added a `conftest.py` autouse fixture that clears `ANTHROPIC_API_KEY`/`OPENAI_API_KEY`/`GEMINI_API_KEY`/`MODEL_NAME` by default, so integration tests exercise the deterministic rule-based validation path regardless of a developer's ambient AI keys. Without this, now that semantic validation honors OpenAI/Gemini keys, an ambient provider key made non-mocked end-to-end tests hit the live API (401s). Tests that intentionally drive a provider still set the keys via `patch.dict`.
- **[TESTING] Fixed cross-test environment pollution that broke `runtime_env_bootstrap` under full-suite ordering** — `test_apply_runtime_live_integration_environment_settings_sets_missing_env_from_store` called the real store-hydration function, which writes `SNOW_DEV_ADMIN_URL` (and related vars) directly via `os.environ[...]`; because monkeypatch cannot auto-restore keys it never set, the leaked `SNOW_DEV_ADMIN_URL` survived teardown. On a later run, `ensure_live_integration_environment` aliased that leaked value onto `SERVICE_NOW_INSTANCE_URL` before the vault-metadata step, so `test_bootstrap_sets_urls_and_default_project_key_from_vault_metadata` saw the URL already set and reported `was_service_now_instance_url_set_from_vault_metadata` as False. The polluting test now unsets the hydrated vars in a `finally` block, and the bootstrap test additionally `delenv`s `SNOW_DEV_ADMIN_URL` so it is deterministic regardless of order.
- **[TESTING] Aligned a stale Discord notification test with the shipped message** — `test_discord_checkpoint_message_includes_gap_questions_and_reply_template` asserted obsolete `"Conversational"`/`"Batch"` delivery-mode labels that the current message builder no longer produces; replaced with the actual shipped `"Reply to this message"` guidance.
- **[ADMIN-UI] Test-reset endpoint now actually clears stop events** — `DELETE /api/test/stop-events/all` was a non-functional stub that referenced a non-existent `.id` attribute (raising HTTP 500) and never deleted anything. It now deletes all stop events and responses via `store.delete_all_stop_events()` and returns 204.
- **[DOCKER] Workflow runner can now write the shared database (fixes silently dropped stop events)** — The `admin-api` container ran as root and created the shared SQLite database (`/data/admin.sqlite3`) root-owned, while `workflow-runner` runs as the non-root `appuser` (uid 1001). The runner could read but not write, so every stop-event and inbound-response write failed with `attempt to write a readonly database`. The result looked like a broken workflow: validation and gap analysis ran and Discord HITL notifications were dispatched, but the stop events never reached the database, so the UI showed "No stop event found." Fixed by running `admin-api` as the same non-root uid 1001 (no more root-created files) and adding an idempotent `db-init` service that ensures the shared volume is owned by 1001 on every startup — repairing pre-existing root-owned volumes without wiping their data.
- **[ADMIN-UI] Model dropdown now actually populates (missing backend endpoint added)** — The Runtime page called `POST /api/config/ai-models` to populate the model dropdown, but that endpoint was never implemented, so the request 404'd and the frontend silently swallowed the error — leaving the dropdown empty and forcing a stale, hand-typed model name (e.g. `claude-haiku-3.5`) that the provider then rejected with HTTP 404 on "Test AI Connection". Added the endpoint (live model listing for Anthropic `/v1/models`, OpenAI `/v1/models` filtered to chat/reasoning families, and Gemini `/v1beta/models` filtered to `generateContent`), resolving the `__KEY_STORED__` sentinel so it works with an already-saved key. The frontend now surfaces fetch errors beneath the dropdown instead of hiding them.
- **[ADMIN-UI] Model dropdown stayed empty after a page refresh** — When an API key was already stored, page load cleared the credential input to blank, but the model-fetch effect only ran when the input was non-empty, so models were never fetched after a refresh. The effect now sends the `__KEY_STORED__` sentinel (and re-runs when the stored-key state changes), matching the behavior of the Save and Test AI Connection actions.
- **[HITL] Discord reply bridge now detects Discord "Reply" messages** — `_find_latest_matching_reply` now also inspects `referenced_message.content` (the message the user replied to) so replies made via Discord's Reply button are correctly associated with the right checkpoint. Previously only messages containing the checkpoint ID in their own body were matched.
- **[HITL] `DISCORD_CHANNEL_ID` set in `team.env`** — Channel ID `1509282870194343946` is now committed so the Discord reply bridge activates for all team members without manual setup.
- **[PO-UAT] Form validation working end-to-end** — Stop Event Queue review form now properly validates required fields (responder email and comments) before API submission. Validation error messages display when user attempts to submit empty form. All 17 E2E tests validate the complete user workflow from opening the review panel through decision submission. Fixed Playwright test strategy to use `form.dispatchEvent` for proper form submission testing in React components.
- **[RUNNER] Admin API and runner now share the same default SQLite database** — `AdminConsoleStore` now resolves a shared default DB path (`workflow-poc/admin.sqlite3`) and `admin_console_api` uses the same resolver. This removes split-brain behavior where the UI/API and `continuous_live_runner.py` could read different stores, which caused missing stop events and notification routes in live runs.
- **[RUNTIME] Admin-selected AI provider/model now drives runner environment selection** — `continuous_live_runner` now applies runtime `ai_provider`, `model_name`, and `credential_reference` from active admin config at startup, and clears non-selected provider keys so provider precedence can no longer drift away from runtime settings.
- **[ADMIN-UI] Connection test result mapping now matches API contract** — The UI now maps FastAPI connectivity responses (`is_reachable`, `status_message`) to the displayed success/error state, preventing false immediate failures when ServiceNow/Jira/notification tests are actually reachable.
- **[RUNNER] Continuous runner now hydrates ServiceNow/Jira env wiring from saved admin config before live readiness checks** — Startup no longer fails purely because container-level env vars are absent when equivalent integration settings are already saved in Admin Console.
- **[RUNNER] HITL notifications now use full-config notification channels (not only legacy routes)** — Discord/Teams/Slack/Webex checkpoint notifications now load from `notification_channels` in active admin config, restoring route delivery for current UI-managed channel settings.

### Added
- `workflow-poc/build_agent_services.py` — four new `BaseAgentService` subclasses for the post-intake lifecycle: `BuildAssignmentAgentService` (round-robin / fixed / manual developer assignment), `AIPlanningAgentService` (LLM-powered implementation brief with deterministic fallback when LLM is absent or errors), `ProductionVerifyAgentService` (records human verification decisions), `MonitoringScanAgentService` (pluggable defect scanner; Phase 1 is simulated via `SIMULATE_DEFECT` env var for future Datadog/PagerDuty integration)
- `workflow-poc/test_build_agent_services.py` — 12 unit tests covering all four services, round-robin cycling, LLM parse fallback, graceful error handling, and simulated defect detection. All pass; zero regressions against the 527-test baseline.
- **[POC EXPANSION] Phase 3 — Build Workflow Orchestrator (issue #28)** — Added `workflow-poc/build_workflow_orchestrator.py`: a LangGraph StateGraph that drives the full developer-assignment → AI-planning → dev-HITL → PR-review-HITL → deploy lifecycle. `BuildWorkflowOrchestrator` supports two HITL interrupt/resume points (`dev_submitted_pr` and `pr_review_decision`), a reject-code loop-back to the implementation tracking node, and a reject-requirements path that records a `WorkflowStopEvent` with `stop_reason="requirements_unclear"`. All external services (assignment, planning, HITL, store, observability) are injected dependencies. State is persisted to `AdminConsoleStore` at every HITL pause and on terminal states. 8 unit tests, all passing; zero regressions against the 554-test baseline.
- **[DEPLOY] Jira config seeded from environment on cold start** — Mirrors the ServiceNow seeding: the admin API now seeds the Jira connection config (base URL, username, API token, and project key) from `JIRA_*` env secrets when the active config has none, so the console's Jira settings and issue creation work on a cold start of the ephemeral-database deployment. No-op when already configured or when the env secrets are absent.
- **[DEPLOY] Cold-start config seeding from environment secrets** — Two settings that normally live in the (now ephemeral) database are seeded from environment secrets so the scale-to-zero deployment works on every cold start without UI configuration: (1) outbound HITL notifications now fall back to a Discord webhook from `DISCORD_WEBHOOK_URL` when no notification channel is stored, so checkpoint questions post to Discord automatically; and (2) the admin API seeds the ServiceNow connection config (instance URL + admin credentials, preferring `SNOW_DEV_ADMIN_*`) from env when the active config has none, so the console's ServiceNow page and field-label loading work instead of showing an empty form. Both no-op when already configured or when the env secrets are absent.
- **[RUNTIME] ServiceNow write-back on auto-rejection** — When a ticket is terminally auto-rejected (response-SLA elapsed, or rejected without approval), the runner now writes a rejection comment back to the source ServiceNow incident and moves it to a non-active state (defaults to "Canceled"/`8`, overridable via `SERVICE_NOW_REJECTED_STATE`). This makes the terminal decision visible to the requester and removes the incident from the `active=true` poll, so an auto-rejected ticket stops being re-picked up. Reuses the existing source-ticket extraction; no-ops for non-ServiceNow tickets.
- **[RUNTIME] Semantic DoR validation now supports OpenAI and Google Gemini (not just Anthropic)** — `llm_validation_client` adds `OpenAIValidationLlmClient` (POSTs to OpenAI `/v1/chat/completions` with a strict JSON system message and `response_format=json_object`) and `GeminiValidationLlmClient` (POSTs to the Gemini `generateContent` endpoint with the key in an `x-goog-api-key` header, never the URL). `build_validation_llm_client_from_environment()` now selects the provider by whichever single key the runner applied (Anthropic → OpenAI → Gemini), still requires `MODEL_NAME`, uses exactly the configured model with bounded output tokens, and makes no LLM call (zero cost, rules-only) when nothing is configured — so a team on OpenAI or Gemini gets the same semantic validation Anthropic teams already had.
- **[RUNTIME] Product Owner response-SLA rule is now enforced** — The conversation-policy SLA (`response_sla_minutes` + `escalation_sla_minutes` + `is_auto_reject_enabled`) was configurable in the console but never actually applied, so unanswered checkpoints sat pending forever and the queue grew. A new `sla_enforcement` module runs a **non-blocking per-cycle sweep** that auto-rejects pending checkpoints left unanswered past the combined SLA window (when auto-reject is enabled), reusing the runner's existing rejected→finalize path so the ticket terminates and leaves the poll. Disabled auto-reject or an SLA of 0 means "wait forever" (unchanged). This closes the *pending*-checkpoint buildup gap that the maintenance janitor (resolved items only) couldn't. The SLA is read at runner startup, so the scale-to-zero deployment picks up console changes on each cold start.
- **[DEPLOY] Azure Container Apps scale-to-zero deployment** — Added `deploy/aca/` (Dockerfile, nginx, supervisord, `deploy.sh`) that packages the UI, API, and runner into one container behind a single ingress on port 3000. Designed for the ACA serverless Consumption plan at 0.25 vCPU / 0.5 GiB with min-replicas 0 / max-replicas 1, so it scales to zero (≈$0) when idle and runs (including polling) while in use. Shared infra credentials (ServiceNow/Jira/Discord from `team.env`) are injected as Container App secrets; the per-user AI provider key is intentionally not baked in — each user enters their own in the console, so no one spends on someone else's key. Image pushes to Docker Hub (no ACR storage fee). Verified locally: all three processes run under supervisor, nginx serves the SPA and proxies `/api`, idle footprint ~120 MiB.
- **[RUNTIME] Runner applies a console-entered AI key without a restart** — Because the API and runner are separate processes sharing only the SQLite store, the runner now re-reads the admin AI configuration each poll cycle and rebuilds the validator when the model/key changes. This lets a key entered in the console take effect mid-session (essential for the bring-your-own-key cloud deployment), while still falling back to deterministic rules when nothing is configured.
- **[RUNNER] Automated checkpoint/stop-event maintenance** — A periodic janitor (runs on startup and roughly hourly) purges resolved/terminal checkpoint files and resolved stop events older than a retention window so the HITL queue never grows without bound. Retention defaults to **3 days** and is configurable via `CLEANUP_RETENTION_DAYS`. Pending human reviews are never removed — expiring those is a Workflow Builder SLA decision, not the janitor's job. New `checkpoint_maintenance` module plus store methods `delete_stop_event`, `delete_all_stop_events`, and `purge_resolved_stop_events_older_than`.
- **[RUNTIME] Semantic, LLM-backed Definition of Ready validation with enforced model selection** — DoR validation can now judge tickets by meaning instead of only keyword matching. A new `llm_validation_client` builds an Anthropic client from the admin-selected runtime model and is injected into `ValidatorAgentService`; when a model is configured, the LLM verdict is authoritative (so a well-described requirement passes even without the exact rule keywords), and the deterministic rules remain the fallback. **Model selection is strictly enforced:** the request always uses exactly the configured `MODEL_NAME` (e.g. a low-tier model like Haiku), never substitutes a default/high-tier model, bounds output tokens, and — when no model/key is configured — makes no LLM call at all (zero token cost, rules-only). Replaces the previous unused "optional LLM" path that was never wired to a real client and the conservative AND-merge that could never rescue a keyword-free answer.
- **[TESTING] Test tab execution logs now persist across navigation** — Live Scenario test logs survive navigating away and back. Logs are stored in `localStorage` (200-entry cap) and are only cleared when the user clicks the Clear button.
- **[ADMIN-UI] LLM connection validation** — New "Test AI Connection" button on the Runtime page sends a minimal one-token prompt to the configured provider and verifies the model identity returned in the response. Fails with a clear warning if the provider silently used a different model tier (e.g. `gpt-4.1-mini` instead of `gpt-4.1`). Accepts current form values so settings can be tested before saving. Supports Anthropic, OpenAI, and Gemini; API key sent via allowlisted env var only (no credential exfiltration). Backend: `POST /api/config/test-ai`.
- **[ADMIN-UI] Workflow Builder MVP with strict save validation** — Added a no-freeform Workflow Builder tab with a fixed step catalog (`intake`, `validation`, `gap_analysis`, `hitl_pause`, `jira_create`, `servicenow_writeback`) and a new `PUT /api/config/workflow-blueprint` endpoint. Saves now reject invalid blueprints with clear validation messages (locked intake/validation order, completion-path Jira→ServiceNow requirement, and required gap/HITL steps when Not Ready branching is enabled).
- **[TESTING] Live ServiceNow→Discord E2E test for real-world validation** — Added `workflow-poc/test_live_servicenow_discord_e2e.py`, an opt-in long-running test that creates a real ServiceNow incident, waits for Discord clarification questions, and verifies checkpoint resolution after a human Discord response.
- **[PO-UAT] Runtime experience controls and lifecycle timeline** — Added a dedicated Runtime page in the admin UI with plain-language conversation policy and AI runtime settings, plus runtime readiness status and recent lifecycle timeline visibility for Product Owner follow-up loops. Added backend runtime config/status endpoints and full-config runtime persistence with compatibility for existing stored configs.
- **[PO-UAT] ServiceNow field-label discovery + one-click live scenario APIs** — Added `GET /api/config/servicenow/fields` to return table field labels for dropdown mapping and `POST /api/test/live-scenarios/{scenario}` to create real ready-path/HITL-path ServiceNow incidents for live validation.
- **[ADMIN-UI] Test tab and label-based field mapping dropdowns** — System Configuration now includes a **Test** tab with one-click ready-path and HITL incident creation, and ServiceNow mapping inputs now use label-driven dropdowns backed by instance metadata.
- **[HITL] Teams inbound response bridge and multi-channel policy controls** — Added Microsoft Teams Graph polling support (`TEAMS_GRAPH_ACCESS_TOKEN`, `TEAMS_TEAM_ID`, `TEAMS_CHANNEL_ID`) for checkpoint replies and introduced runtime `multi_response_policy` settings (`first_response_wins`, `latest_response_wins`, `primary_channel_only`) to control conflicting human responses across routes.

- **[RUNNER] Wait forever for Product Owner input by default** — The continuous runner now treats human review as an indefinite wait, keeps auto-resume as an explicit exception path, and restores interrupted runs from persisted workflow state after restarts.

- **[HITL] Discord checkpoint data now appears in the admin UI** — Stop events now carry the Discord gap-analysis payload, and the dashboard plus stop-event queue auto-refresh to show PO questions, checkpoint IDs, and Discord responses.

- **[HITL] Discord reply bridge for checkpoint follow-up** — Workflow checkpoints now post the PO questions and a reply template to Discord, then poll the channel for a human response that updates the checkpoint file so the runner can resume from the Discord answer.

- **[RUNNER] Load runtime parameters from admin store at startup** — `continuous_live_runner.py` now reads `poll_interval_seconds`, `human_wait_timeout_seconds`, and `max_auto_resume_attempts` from `AdminConsoleStore.get_active_config()` at startup. Changes saved via the admin UI take effect on next runner restart without code changes. Falls back to compiled defaults when no active config exists. CLI `--poll-interval-seconds` still overrides the stored value.

- **[ADMIN-UI] Rebuild admin console UI with real structured config forms** — Replaces placeholder free-text forms with typed, field-accurate forms matching the control-plane API:
  - **`ServiceNowConfig`, `JiraConfig`, `RunnerConfig`, `ValidationConfig`, `NotificationChannel`, `AdminConsoleConfig`** TypeScript interfaces replacing vague `Watcher`/`NotificationRoute` types
  - **WatcherManager** rebuilt as "System Configuration" page with ServiceNow, Jira, and Runner Settings tabs; each tab contains fully-labeled, grouped form fields with test-connection and save buttons
  - **NotificationRoutes** rebuilt as notification channel manager with platform picker (Discord/Teams/Slack/Webex), per-event checkboxes, and per-channel test/delete actions
  - **WorkflowEditor** rebuilt with a "Validation Rules" tab (keyword `TagListEditor` chips + numeric thresholds) and a "Gap Analysis Templates" tab (information panel + legacy workflow table)
  - **TagListEditor**, **PasswordInput**, **TabBar** — three new shared components with full ARIA attributes and accessible markup
  - `api/client.ts` updated: old watcher/route functions removed; 10 new config API exports added with explicit snake_case↔camelCase mapper functions; no silent mock fallback on config endpoints
  - Dashboard updated to use `getAdminConfig` / `NotificationChannel` in place of removed `Watcher` model
  - **84 tests across 18 test files** — all pass; TypeScript build (`tsc + vite`) succeeds

- **[POC-13] Typed admin console config API** — Extends the control-plane with real, structured configuration endpoints covering every configurable parameter in the POC workflow:
  - **`ServiceNowConnectionConfig`**: Typed dataclass capturing instance URL, credentials, table name, poll filter, ticket limit, timeout, field mappings, writeback comment/state, and webhook secret
  - **`JiraConnectionConfig`**: Typed dataclass capturing base URL, credentials, project key, issue type, priority, API version (`"2"` or `"3"`), and auto-labels
  - **`NotificationChannelConfig`**: Per-channel settings with platform enum (`discord`, `teams`, `slack`, `webex`), webhook URL, and per-event enable flags
  - **`RunnerConfig`**: Typed dataclass for poll interval, human wait timeout, max auto-resume attempts, checkpoint directory, and environment label
  - **`ValidationKeywordConfig`**: Typed dataclass for all three keyword lists and the `min_words_for_llm` / `max_gap_questions` thresholds
  - **`AdminConsoleConfig`**: Top-level config bundle combining all sub-configs; stored atomically in a new `full_config` SQLite table
  - **`GET /api/config`**: Returns the active full configuration (auto-seeds a default on first call)
  - **`PUT /api/config/servicenow`**: Saves ServiceNow connection settings; password and webhook secret are masked as `***` in all responses
  - **`PUT /api/config/jira`**: Saves Jira settings; API token is masked as `***` in all responses; `api_version` validated to `"2"` or `"3"` only
  - **`PUT /api/config/runner`**: Saves runner timing settings; `poll_interval_seconds` enforced ≥ 5.0 to prevent source-system rate-limiting
  - **`PUT /api/config/validation`**: Saves DOR keyword lists and thresholds
  - **`POST /api/config/channels`**: Adds a notification channel; platform enum validated; returns 400 on duplicate name
  - **`DELETE /api/config/channels/{channel_name}`**: Removes a channel by name; returns 404 if not found
  - **`POST /api/config/test-servicenow`**: Pings the configured ServiceNow instance URL; HTTP 4xx/5xx responses count as reachable
  - **`POST /api/config/test-jira`**: Pings the configured Jira base URL
  - **`POST /api/config/test-notification/{channel_name}`**: Pings the configured channel webhook URL
  - **25 new tests** covering all new endpoints, secret masking, platform enum validation, duplicate-channel guard, and connectivity test response structure (57 tests total in `test_admin_console_api.py`)

 — Real webhook notifiers for Teams, Slack, and Webex alongside extended Discord support, wired to the HITL coordinator at runtime:
  - **`TeamsWebhookNotifier`**: Posts Teams MessageCard format with checkpoint facts table and an "Open Admin Console" OpenUri action button
  - **`SlackWebhookNotifier`**: Posts Slack Block Kit format with section fields and a primary-style "Review" button linking to the admin console
  - **`WebexWebhookNotifier`**: Posts both `text` and `markdown` fields for client compatibility, with an inline admin console link in the markdown variant
  - **`MultiChannelNotifier`**: Fan-out adapter that dispatches to all configured channels in sequence; individual failures are caught and logged without blocking other channels
  - **`NotifierFactory`**: Static factory that maps `channel_type` strings (`teams`, `teams_webhook`, `slack`, `slack_webhook`, `webex`, `webex_webhook`, `discord`, `discord_webhook`) to the correct notifier instance
  - **`DiscordWebhookNotifier`** extended with `notify_checkpoint_created` so it satisfies `HITLNotificationAdapter` in addition to `WorkflowStopNotifier`
  - **`ConsoleNotifier`** extended with `notify_checkpoint_created` as a zero-dependency fallback
  - **`continuous_live_runner`** now loads active notification routes from `AdminConsoleStore` at startup and passes a `MultiChannelNotifier` as `notification_adapter` to `HITLCoordinator`; falls back to `ConsoleNotifier` when no routes are configured
  - **26 new tests** covering all four notifiers, fan-out resilience, per-notifier failure isolation, and factory platform routing

- **[POC-11] Admin Console Web UI** — Full-stack web management interface for workflow, watcher, and notification configuration:
  - **Backend API** (`workflow-poc/admin_console_api.py`): 14 RESTful endpoints for workflows, watchers, notification routes, and stop events; CORS-enabled, dependency injection, structured logging
  - **API Models** (`workflow-poc/admin_console_api_models.py`): Pydantic v2 schemas — `WorkflowRequest/Response`, `WatcherRequest/Response`, `RouteRequest/Response`, `StopEventResponse`, `ApprovalRequest`, `StatusResponse`
  - **React UI** (`admin-console-ui/`): React 19 + Vite + TypeScript with TailwindCSS; 5 pages — Dashboard (overview + status), Workflow Editor (create/edit workflows), Watcher Manager (configure resource watchers), Notification Routes (Discord/Slack integrations), Stop Event Queue (approval workflow dashboard); responsive Layout with sidebar navigation; Axios client with mock-data fallback for standalone dev
  - **Docker Support**: Both backend and frontend containerized; compose orchestration with backend on port 8000, frontend on port 5173, web UI accessible at http://localhost:3000 when running via `docker-compose up`
  - **Testing Suite**: 47 API unit tests + 15 integration tests (SQLite persistence, error handling) + 36 UI unit tests + 12 E2E Playwright tests = 110 tests total
  - **Store Extensions**: `AdminConsoleStore` enhanced with delete methods (`delete_workflow_definition`, `delete_watcher`, `delete_notification_route`) and stop-event helpers (`get_stop_event`, `list_all_stop_events`, `list_resolved_stop_events`, `resolve_stop_event`)
  - **Deprecation Notice**: Admin console CLI replaced by web UI; CLI commands remain for compatibility but web UI is the recommended interface

### Changed
- **[ADMIN-UI] Workflow Builder now includes guided onboarding copy and guardrail explanations** — Added plain-language "Workflow Builder Guide" instructions, Ready/Not Ready path purpose cards, and explicit save-time guardrail messaging so non-technical users understand what each section controls before saving.
- **[RUNNER] Workflow execution now follows saved Workflow Builder blueprint paths** — `continuous_live_runner` now passes `workflow_blueprint` from active admin config into `LangGraphWorkflowOrchestrator`, and the orchestrator executes ready/not-ready route nodes from that saved blueprint (including explicit `servicenow_writeback` completion step and HITL pause routing) instead of relying on a hardcoded post-validation graph.
- **[JIRA] Jira issue payload now includes required Acceptance Criteria custom field** — Jira field mapping now writes acceptance criteria into `customfield_10137` (configurable via `JIRA_ACCEPTANCE_CRITERIA_FIELD_KEY`), and MCP Jira issue creation now forwards custom fields so required project validation fields are satisfied.
- **[HITL] Discord checkpoint prompts now feel conversational with guided first-question flow** — Checkpoint notifications now open with friendly guidance, present **Question 1 of N** first, and still include optional batch answering for users who prefer responding to all questions at once.
- **[RUNNER] Pending checkpoints no longer trigger repeated re-processing of the same ticket while waiting for PO input** — `run_single_poll_iteration` now skips ServiceNow tickets that already have an active interrupted run, which prevents repeated Discord repost loops and makes wait behavior feel correct.
- **[HITL] Duplicate checkpoint notification suppression added** — Multi-channel notifier now applies a short per-checkpoint cooldown window to suppress duplicate sends for the same checkpoint ID.
- **[ADMIN-UI] Test tab now tracks actual workflow stage for created incidents** — After creating a live scenario incident, the Test tab now polls stop events for that incident and logs whether it paused for HITL (checkpoint) or continued without a human stop, so operators can see workflow progression instead of only “incident created.”
- **[PO-UAT] Ready-path live scenario payload now includes explicit persona and system constraints** — `POST /api/test/live-scenarios/ready_path` now generates content with clear user persona wording plus dependency/rate-limit/SLA/encryption/RBAC constraint terms so deterministic DoR validation can route the scenario to Jira without requiring human clarification.
- **[ADMIN-UI] Runtime AI configuration now uses guided dropdowns** — The Runtime page now provides a provider dropdown (Anthropic/OpenAI/Gemini), provider-specific model dropdown options, and renames **Credential reference** to **API Token** for clearer Product Owner UX.
- **[ADMIN-UI] Test tab now includes a timestamped execution log** — Scenario test runs append step-by-step entries (start, API call, success/error, incident IDs) so operators can see exactly what happened and when during validation.
- **[RUNNER] ServiceNow polling now respects configured query filter + ticket limit** — Continuous runner now uses the saved `poll_query_filter`/`poll_ticket_limit` settings instead of a hardcoded `active=true` query, enabling deterministic live validation scenarios.
- **[PO-UAT] Stop-event decision flow now preserves true lifecycle outcomes** — Admin approvals now record `approved`, `modified`, or `rejected` outcomes with resolved timestamps and timeline entries. The API exposes explicit resolution metadata, supports **Modify** and **Reopen** actions, and the UI now supports both flows with channel-neutral Product Owner wording.
- **[RUNNER] Timeout handling now supports auto-reject policy from runtime config** — When a checkpoint response window expires and auto-reject is enabled, the runner records a deterministic rejected decision, clears the active interrupted run, and prevents indefinite retry loops for timed-out reviews.

- `workflow-poc` now treats integration mode as an explicit runtime boundary: Docker can run with `INTEGRATION_MODE=mcp`, the workflow calls repo-owned local Jira and ServiceNow MCP servers through the Python MCP SDK, and direct REST clients still fail fast if they are invoked directly during MCP-mode runs.
- `workflow-poc` validator and gap services can now load rule thresholds and question templates from admin-console workflow definitions, and HITL checkpoints can emit optional notifications through a pluggable adapter.
- `workflow-poc` now includes a Python admin console control plane with a SQLite-backed configuration store, workflow configuration models, notification adapters, Discord webhook support, and a CLI runner for seeding, listing, editing, and recording stop/response events.

### Added (Historical)
- Forge Workflow initialized with Forge Terminal Workflow Architect
- Added AI/Agentic Coding Pitfalls and Forge Terminal Mitigations document
- **[POC-9.1]** Comprehensive Pydantic schemas for SDLC Intake & Validation workflow
  - TicketState model as central state container for workflow orchestration
  - ValidationResult, GapAnalysisResult, NormalizedTicketData, JiraContent models
  - Agent input/output contracts for type-safe agent communication
  - WorkflowStatus enum with 9 workflow phases (INTAKE → COMPLETED)
  - 36 comprehensive unit tests covering all schema models and workflows
  - Support for complete workflow: intake → normalize → validate → gap analysis → HITL → Jira creation
- **[POC-9.2]** API-hosted agent service scaffolding for Azure Functions / App Service
  - BaseAgentService abstract base class with health checks, authentication, security boundaries
  - Concrete implementations: IntakeAgentService, ValidatorAgentService, GapAgentService, JiraAgentService
  - FastAPI application wrapper (AgentServiceApplication) with standard HTTP endpoints
  - AuthenticationHandler for Bearer token validation and Azure AD integration
  - SecurityBoundary for request size validation and sensitive data sanitization
  - Four standard endpoints: POST /process, GET /health, GET /ready, GET /info
  - Comprehensive hosting and security documentation (AGENT_HOSTING_SECURITY.md)
  - Deployment guide for Azure Functions with managed identities
  - 29 comprehensive unit tests covering all agent services, authentication, security
  - Support for dev/staging/production environments with different auth policies
  - Factory function for creating agent services with correct configuration
- **[POC-9.3]** Requirements Validator Agent with deterministic + LLM-ready enforcement
  - Added `validator_logic.py` with rule-based DoR evaluation for all 4 criteria
  - Added configurable constraint rules (API dependencies, data volume, compliance/security)
  - Added optional LLM structured validation path using `ValidationResult.model_json_schema()`
  - Added conservative merge strategy to combine rule-based and LLM validation decisions
  - Updated `ValidatorAgentService` to use the new orchestrated validator implementation
  - Added realistic sample ServiceNow-like ticket fixtures (ready and not-ready cases)
  - Added `test_validator_logic.py` to verify DoR coverage, determinism, extensibility, and schema usage
  - Expanded test coverage; full `workflow-poc` suite now passes with validator enhancements
- **[POC-9.4]** Requirements Gap Agent with targeted clarification generation
  - Added `gap_logic.py` with deterministic gap-question generation from missing DoR criteria
  - Enforced max 4 questions and non-duplication when ticket text already contains criterion details
  - Added focus coverage for business impact, edge cases, permissions, and workflow paths
  - Added explicit JSON-array-of-strings output (`questions_json_array`) for PO-ready prompts
  - Updated `GapAgentService` to use shared gap logic and return both structured + JSON-array question outputs
  - Added realistic incomplete ticket fixtures in `gap_sample_incomplete_tickets.json`
  - Added `test_gap_logic.py` and expanded `test_agent_service.py` coverage for gap behavior
  - Full `workflow-poc` suite passes with 112 tests
- **[POC-9.5]** Jira Creation Agent for developer-ready story output
  - Added `jira_logic.py` with deterministic Jira story composition from validated requirements
  - Enforced full Jira markdown structure with required sections for business context, user story, scope, criteria, and edge cases
  - Added handling for both original ticket content and Product Owner response clarifications
  - Added structured JiraContent generation with actionable acceptance criteria and constraints
  - Updated `JiraAgentService` to use shared composer logic instead of placeholder templates
  - Added realistic validated ticket fixtures in `jira_sample_validated_tickets.json`
  - Added `test_jira_logic.py` and expanded `test_agent_service.py` Jira coverage
  - Full `workflow-poc` suite passes with 117 tests
- **[POC-9.6]** ServiceNow Intake Agent with API fetch and normalization
  - Added `intake_logic.py` with ServiceNow API client, ticket not-found handling, and payload normalizer
  - Implemented authenticated ServiceNow fetch flow for ticket number or sys_id lookups
  - Added normalization that removes UI boilerplate/presentation noise and maps fields into internal schema
  - Updated `IntakeAgentService` to fetch from ServiceNow API, normalize payloads, and surface API/missing-ticket errors
  - Added realistic ServiceNow raw ticket fixture in `servicenow_sample_raw_ticket.json`
  - Added `test_intake_logic.py` plus expanded intake service tests for success and failure paths
  - Full `workflow-poc` suite now passes with 123 tests
- **[POC-9.7]** LangGraph-style orchestration and workflow state management
  - Added `langgraph_orchestrator.py` with a thin orchestration layer independent from agent business logic
  - Added external checkpointer contract with file-backed implementation for persistent workflow state
  - Implemented conditional routing between ready (`Jira`) and not-ready (`Gap + HITL interrupt`) paths
  - Implemented interrupt/resume flow for Product Owner review and follow-up validation
  - Added explicit workflow error transitions and persisted error state handling
  - Added `test_langgraph_orchestrator.py` to validate state persistence, routing, interrupt/resume, and error transitions
  - Full `workflow-poc` suite now passes with 127 tests
- **[POC-9.8]** ServiceNow integration via webhook and polling
  - Added `servicenow_integration.py` with webhook intake authentication, polling intake, and TicketState transformation
  - Extended `ServiceNowApiClient` with `fetch_recent_tickets(limit, query)` for polling-based ingestion
  - Added payload boundary checks for webhook input and optional HMAC signature verification (`X-ServiceNow-Signature`)
  - Added observability logging for inbound webhook and polling ticket ingestion paths
  - Added `servicenow_integration_sample_tickets.json` realistic fixtures for webhook + polling scenarios
  - Added `test_servicenow_integration.py` covering webhook success/failure, polling flow, transformation, logging, and end-to-end samples
  - Full `workflow-poc` suite now passes with 132 tests
- **[POC-9.9]** Jira API integration and issue creation wiring
  - Added `jira_integration.py` with authenticated Jira REST client, field mapping, and project assignment support
  - Added `JiraIssueCreator` to create Jira issues from composed markdown content and return issue ID/URL
  - Updated `JiraAgentService` to support API-backed issue creation and include `jira_issue_id` in service responses
  - Updated `LangGraphWorkflowOrchestrator` to persist `jira_issue_id`, `jira_issue_url`, and Jira creation timestamp in workflow state
  - Added `test_jira_integration.py` plus Jira service/orchestrator test updates for API creation and state propagation
  - Full `workflow-poc` suite now passes with 137 tests
- **[POC-9.10]** End-to-end hardening, observability, and leadership demo support
  - Added `test_end_to_end_workflow.py` to validate happy path (ServiceNow → ready → Jira) and not-ready resume path (ServiceNow → gap → resume → Jira)
  - Added `observability.py` with provider-aware trace sinks for logging, LangSmith-style, and Application Insights-style envelopes
  - Updated `langgraph_orchestrator.py` to emit workflow trace events across start, validation, gap interruption/resume, Jira completion, and error transitions
  - Added `demo_leadership_walkthrough.py` and `test_demo_leadership_walkthrough.py` for deterministic leadership walkthrough execution and persisted demo results
  - Added `LEADERSHIP_DEMO.md` documenting demo steps, outcomes, and error handling/retry path guidance
  - Updated `workflow-poc/README.md` with leadership walkthrough entry point
- **[POC-9.11]** Live integration bootstrap and continuous runner defaults
  - Added `runtime_env_bootstrap.py` to infer Jira and ServiceNow base URLs from local vault metadata without reading secret values
  - Added ServiceNow dev-admin env alias support (`SNOW_DEV_ADMIN_URL`, `SNOW_DEV_ADMIN_USERNAME`, `SNOW_DEV_ADMIN_PASSWORD`) for live runner compatibility
  - Updated `demo_leadership_walkthrough.py` with `--mode {auto,real,demo}` and auto-mode fallback logic based on live integration readiness
  - Added `continuous_live_runner.py` for continuous ServiceNow polling, workflow execution, and optional auto-resume of not-ready tickets
  - Added tests for runtime bootstrap behavior, walkthrough mode selection, and bounded continuous runner iteration logic
  - Updated `workflow-poc/README.md` and `workflow-poc/LEADERSHIP_DEMO.md` with auto mode and continuous runner commands
- **[POC-9.12]** HITL Terminal UI for interactive approval workflow
  - **REBUILT** `hitl_ui_server.py` using TDD methodology with complete test-first implementation
    - Added `HITLApprovalRequest` dataclass for structured checkpoint metadata
    - Added `HITLDecision` enum with APPROVE/REJECT/MODIFY options
    - Added `HITLUIServer` class with checkpoint monitoring and atomic approval persistence
    - Implemented `get_pending_approvals()` to scan checkpoint directory for pending status
    - Implemented `submit_approval()` with atomic file writes (temp → rename pattern)
    - Implemented `get_approval_history()` with timestamp-based sorting and limit parameter
    - Added private methods: `_load_checkpoint()`, `_save_checkpoint()`, `_parse_checkpoint_to_approval_request()`
    - All public methods have comprehensive docstrings readable by non-developers
    - All functions ≤40 lines following Forge Workflow code quality standards
    - No single-letter variables except loop indices
    - Boolean fields use is/has/can/should prefix convention
    - Magic numbers replaced with named constants (DEFAULT_CHECKPOINT_DIR)
  - Added `test_hitl_ui_server.py` with 21 comprehensive unit tests covering:
    - Dataclass creation and enum values
    - Server initialization and directory creation
    - Pending approval scanning with status filtering
    - Approval submission with atomic writes and timestamp recording
    - Approval history retrieval with sorting and limiting
    - Checkpoint loading/saving with error handling
    - Malformed JSON resilience (returns empty dict instead of crashing)
    - Atomic write verification (no orphaned .tmp files)
  - Added `hitl_tui.py` with Rich-based terminal UI components (HITLUIState, HITLTerminalUI)
  - Implemented dashboard table, detail view panel, approval dialog, and history panel using Rich library
  - Added keyboard-driven input handling: v(view), a(approve), r(reject), m(modify), b(back), q(quit)
  - Added state management for pending approvals, history, and view selection (dashboard ↔ detail)
  - Added `test_hitl_tui.py` with 16 unit tests covering state initialization, rendering, input handling, and run loop
  - All functions refactored to <40 lines following code quality standards
  - Added `hitl_tui_main.py` launcher with CLI argument parsing, audit trail logging (JSONL format), and graceful shutdown handling
  - Added Rich-based terminal UI for real-time checkpoint monitoring and keyboard-driven approval workflow
  - Added `test_hitl_tui_integration.py` with 8 end-to-end integration tests covering checkpoint persistence, multi-iteration polling, concurrent approvals, audit trail logging, special character handling, graceful shutdown, CLI argument parsing, and directory auto-creation
  - Added `HITL_TUI_USER_GUIDE.md` with installation instructions, quick start guide, keyboard shortcuts, CLI options, troubleshooting, and best practices
  - Updated `requirements.txt` with `rich>=13.0.0` for terminal UI framework
  - Updated `workflow-poc/README.md` with HITL TUI dual-terminal workflow documentation
  - All approvals logged to `.hitl_audit_trail.jsonl` for compliance tracking with immutable audit trail
- **[POC-9.13]** Docker image definition and bootstrap entrypoint for containerized deployment
  - Added `Dockerfile` with Python 3.14-slim base, multi-stage build optimization, and non-root user (appuser)
  - Implemented `entrypoint.sh` bash script for Forge Vault credential bootstrap at container startup
  - Added validation steps: Vault config check → credential fetch → env sourcing → verification → cleanup → TUI launch
  - Security hardening: Vault tokens removed after use, credential file permissions restricted to 600
  - Added `.dockerignore` to exclude secrets, dev artifacts, and documentation from image layers
  - Added `DOCKER_USAGE.md` with build instructions, run examples, volume mount guidance, and troubleshooting
  - Container fetches credentials at runtime (never baked into image layers)
  - Volume mounts configured for `.hitl_checkpoints` and `.hitl_audit_trail` persistence
  - Ready for GitHub Actions build/push to GHCR and docker-compose multi-container orchestration
- **[POC-9.14]** Vault bootstrap script and team Docker Compose configuration
  - Added `fetch_from_vault.py` with VaultCredentialFetcher class for secure credential retrieval
  - Implemented Vault API communication with timeout handling, 404 detection, and error messages
  - Added shell-safe value escaping to prevent injection attacks in environment files
  - Environment file written to `/tmp/.env.vault` with 0o600 permissions (owner read/write only)
  - Added comprehensive unit tests (18 tests) covering API success/failure, escaping, file permissions
  - Added `docker-compose.yml` for team-friendly zero-configuration setup
  - Configured environment variable passthrough for `FORGE_VAULT_URL` and `FORGE_VAULT_TOKEN`
  - Added named volumes for persistent checkpoint and audit trail storage across container restarts
  - Configured interactive TUI support with `stdin_open` and `tty` for keyboard input
  - Added resource limits (CPU: 2 cores, Memory: 1GB) with reservations for production safety
  - Added `.env.example` template with clear instructions for team onboarding
  - Added `TEAM_DOCKER_SETUP.md` comprehensive guide: token retrieval, setup steps, troubleshooting
  - Team workflow: `cp .env.example .env` → fill token → `docker-compose up` (zero manual credential setup)
  - All credentials fetched from Forge Vault at runtime (never committed to git or stored in image)

### Changed
- **[POC-9.15]** HITL runtime and proof-path hardening for issue #9 closure
  - Fixed the HITL terminal UI to use the real approval contract, submit enum-backed decisions, and stay interactive instead of exiting after a single render
  - Fixed the HITL launcher to construct the server correctly and log real approvals into the audit trail during interactive sessions
  - Added Vault/bootstrap seam tests and now hydrate `JIRA_USERNAME` so live Jira creation can pass runtime bootstrap validation
  - Moved the leadership demo evidence path to prefer `HITL_CHECKPOINTS_DIR` so repo-contained and Docker proof runs persist artifacts in the shared checkpoint directory
  - Upgraded the continuous live runner to use a SQLite-backed workflow state store and shared checkpoint directory instead of temp-only state
  - Added a human-driven resume path so `--no-auto-resume-not-ready` can wait for TUI approval notes and resume the orchestrator with operator-provided Product Owner context
  - Kept interrupted tickets attached to follow-up checkpoints so a second not-ready pause is not orphaned after the first human resume
  - Made the runner recover from top-level polling failures instead of dying silently in combined `RUNNER_MODE=full` sessions
  - Normalized the SQLite state checkpointer default path so it creates `.workflow_state/workflow_state.sqlite3` on both Windows and Linux
  - Normalized `entrypoint.sh` line endings during image build so Docker containers started from Windows checkouts boot correctly on the Linux engine
  - Added ServiceNow write-back after successful DOR validation and Jira creation so ready incidents receive the comment `DOR Met, proceed to dev` and move into the configured working state
  - Made the ServiceNow write-back atomic by sending the DOR comment and state transition in one PATCH request, preventing partial success from leaving tickets in a contradictory state
  - Normalized unsupported workflow priorities such as `Planning` into Jira-safe priorities so live Jira creation succeeds against standard cloud projects
  - Updated the Docker image, entrypoint, compose settings, and team setup guides to support `demo`, `runner`, `full`, and `tui` startup modes

### Fixed
- Jira integration: guard `priority` field behind `JIRA_PRIORITY_ENABLED` env var; team-managed projects (e.g. SBRO) return HTTP 400 if priority is sent (issue #28)
- Jira integration: update JQL search endpoint from deprecated `/rest/api/2/search` to `/rest/api/3/search/jql` (issue #28)
- Test suite: move module-level `os.environ` mutations in `test_e2e_simhitl_scenarios.py` into a module-scoped autouse fixture to prevent collection-time env var bleed causing 4 unrelated test failures (issue #28)

### Removed
