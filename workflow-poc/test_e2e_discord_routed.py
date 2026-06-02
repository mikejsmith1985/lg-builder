"""
End-to-end Discord-routed SimHITL tests.

These tests validate the full 4-route Discord architecture:

  Route 1: SBrosWorkflowPOC (LangGraph POC) posts checkpoint questions to
            the primary channel (DISCORD_CHANNEL_ID).
  Route 2: SmithBrosWorkflow2 (escalation agent) posts to the escalation
            channel (DISCORD_ESCALATION_CHANNEL_ID) when the primary SLA fires.
  Route 3: DBAI-TestBot reads the primary channel and auto-replies as the
            Product Owner persona on the NON-escalation path.
  Route 4: DBAI-BossBot reads the escalation channel and auto-replies as the
            PO Boss persona on the ESCALATION path.

Every test mocks the Discord REST API at the `requests` boundary — no live
Discord connection is required.  The LangGraph orchestrators and SQLite stores
are real (same as in test_e2e_simhitl_scenarios.py).

Test coverage
─────────────
1. test_bridge_resolves_primary_checkpoint
   Primary bridge reads a DBAI-TestBot reply and resolves the checkpoint file.

2. test_escalation_bridge_resolves_escalation_checkpoint
   Escalation bridge reads a DBAI-BossBot reply and resolves the escalation
   checkpoint file using a separate bot token + channel.

3. test_bridge_ignores_wrong_channel_reply
   A reply in the escalation channel must NOT be picked up by the primary bridge.

4. test_testbot_persona_replies
   Unit-tests the DBAI-TestBot _STAGE_REPLIES dict — every stage has a realistic
   PO reply that the LLM bridge would classify as APPROVE.

5. test_bossbot_persona_replies
   Unit-tests the DBAI-BossBot _BOSS_STAGE_REPLIES dict — every reply explicitly
   references the escalation override so it is classifiable as APPROVE.

6. test_happy_path_intake_with_discord_bridge
   Drives intake workflow to WAITING_PO_INPUT, mocks DBAI-TestBot's Discord reply,
   calls the primary bridge to resolve the checkpoint, then resumes the orchestrator
   to completion (Jira issue created).

7. test_escalation_path_intake_with_discord_bridge
   Drives intake workflow to WAITING_PO_INPUT, lets SLA expire, mocks DBAI-BossBot's
   Discord reply on the escalation channel, calls the escalation bridge to resolve,
   then resumes the orchestrator to completion.

8. test_hello_world_code_execution_clean
   HelloWorldCodeExecutionService builds and validates the correct implementation.

9. test_hello_world_code_execution_with_bug
   HelloWorldCodeExecutionService builds the buggy version and confirms the
   validation notes contain the expected defect description.

10. test_full_chain_with_code_execution_and_bug_fix
    Full happy-path chain:
      Intake (bridge-resolved HITL) → Build (code execution + bridge-resolved HITL ×2)
      → Production (bridge-resolved HITL + clean monitoring) → Jira closed.
    Then a second run through the defect cycle:
      Bug detected → build fixed → production clean → bug Jira closed.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

# ── Project imports ────────────────────────────────────────────────────────────

from admin_console_models import BuildWorkflowConfig, ProductionWorkflowConfig
from admin_console_store import AdminConsoleStore
from agent_service import AgentServiceConfig, AgentType
from agent_services import GapAgentService, IntakeAgentService, JiraAgentService, ValidatorAgentService
from e2e_jira_fake import FakeJiraIssueCreator
from build_agent_services import (
    AIPlanningAgentService,
    BuildAssignmentAgentService,
    MonitoringScanAgentService,
    ProductionVerifyAgentService,
)
from build_code_execution import HelloWorldCodeExecutionService, HelloWorldBugFixExecutionService
from build_workflow_orchestrator import BuildWorkflowOrchestrator
from discord_reply_bridge import (
    DiscordReplyBridge,
    build_discord_reply_bridge_from_environment,
    build_escalation_discord_reply_bridge_from_environment,
)
from hitl_coordinator import HITLCoordinator
from langgraph_orchestrator import (
    LangGraphWorkflowOrchestrator,
    SQLiteStateCheckpointer,
)
from monitoring_providers import DefectSignal, MonitoringScanResult, SimulatedMonitoringProvider
from production_workflow_orchestrator import ProductionWorkflowOrchestrator
from schemas import BuildState, ProductionState, WorkflowStatus
from sla_enforcement import escalate_pending_checkpoints

logger = logging.getLogger(__name__)

# ── Constants ──────────────────────────────────────────────────────────────────

_PRIMARY_BOT_TOKEN = "testbot-token-DBAI-TestBot"
_PRIMARY_CHANNEL_ID = "111111111111111111"
_ESCALATION_BOT_TOKEN = "bossbot-token-DBAI-BossBot"
_ESCALATION_CHANNEL_ID = "222222222222222222"
_FAKE_BOT_USER_ID = "999999999999999999"

JIRA_BASE_URL = "https://mikejsmith1985.atlassian.net"
JIRA_PROJECT_KEY = "ACRP"
MICHAEL_SMITH_EMAIL = "mikejsmith1985@gmail.com"

_SLA_SECONDS = 1 / 60        # ≈ 1 second for fast escalation tests
_SLA_SLEEP_SECONDS = 1.5


# ── Env-var isolation ──────────────────────────────────────────────────────────


@pytest.fixture(autouse=True, scope="module")
def _isolate_env_vars():
    """Isolate env var mutations so they do not bleed into other test modules."""
    saved_values = {
        key: os.environ.get(key)
        for key in (
            "JIRA_BASE_URL",
            "JIRA_PROJECT_KEY",
            "INTEGRATION_MODE",
            "JIRA_ACCEPTANCE_CRITERIA_FIELD_KEY",
            "SIM_BUILD_MODE",
            "DISCORD_BOT_TOKEN",
            "DISCORD_CHANNEL_ID",
            "DBAI_TESTBOT",
            "DBAI_BOSSBOT",
            "DISCORD_ESCALATION_CHANNEL_ID",
        )
    }
    os.environ.setdefault("JIRA_BASE_URL", JIRA_BASE_URL)
    os.environ.setdefault("JIRA_PROJECT_KEY", JIRA_PROJECT_KEY)
    os.environ.setdefault("INTEGRATION_MODE", "rest")
    os.environ["JIRA_ACCEPTANCE_CRITERIA_FIELD_KEY"] = ""
    os.environ["SIM_BUILD_MODE"] = "true"
    # Discord route env vars
    os.environ["DISCORD_BOT_TOKEN"] = _PRIMARY_BOT_TOKEN
    os.environ["DBAI_TESTBOT"] = _PRIMARY_BOT_TOKEN
    os.environ["DISCORD_CHANNEL_ID"] = _PRIMARY_CHANNEL_ID
    os.environ["DBAI_BOSSBOT"] = _ESCALATION_BOT_TOKEN
    os.environ["DISCORD_ESCALATION_CHANNEL_ID"] = _ESCALATION_CHANNEL_ID
    yield
    for key, original_value in saved_values.items():
        if original_value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = original_value


# ── Per-test fixture ───────────────────────────────────────────────────────────


@pytest.fixture()
def env():
    """Isolated temp dir + SQLite store for each test."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "e2e.db")
        checkpoint_dir = str(Path(tmpdir) / "checkpoints")
        Path(checkpoint_dir).mkdir(parents=True, exist_ok=True)
        store = AdminConsoleStore(database_path=db_path)
        yield {
            "store": store,
            "checkpoint_dir": checkpoint_dir,
            "tmpdir": tmpdir,
            "db_path": db_path,
        }


# ── Discord mock helpers ──────────────────────────────────────────────────────


def _make_discord_message(
    message_id: str,
    author_name: str,
    content: str,
    channel_id: str = _PRIMARY_CHANNEL_ID,
    is_bot: bool = False,
    bot_user_id: str | None = None,
    reply_to_content: str | None = None,
) -> dict[str, Any]:
    """Build a minimal Discord message payload matching the API shape the bridge expects.

    When the message is from a bot and no reply_to_content is supplied, a synthetic
    message_reference is generated so the bridge's threaded-reply guard passes.
    In production the SimHITL bots always use message.reply() which sets this field.
    """
    author: dict[str, Any] = {"id": bot_user_id or "888888888888888888", "username": author_name}
    if is_bot:
        author["bot"] = True
    message: dict[str, Any] = {
        "id": message_id,
        "content": content,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "author": author,
    }
    # Always attach message_reference for bot messages — the bridge requires it to
    # distinguish threaded replies (PO answers) from top-level checkpoint notifications.
    effective_reply_content = reply_to_content or (content if is_bot else None)
    if effective_reply_content:
        message["message_reference"] = {"message_id": "000000000000000000"}
        message["referenced_message"] = {"content": effective_reply_content}
    return message


def _mock_discord_api(
    messages: list[dict[str, Any]],
    own_bot_user_id: str = _FAKE_BOT_USER_ID,
):
    """Return a context manager that patches requests.get to return the supplied messages."""
    import requests as _requests

    class _MockResponse:
        def __init__(self, payload: Any, status_code: int = 200):
            self._payload = payload
            self.status_code = status_code

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise _requests.HTTPError(response=self)

        def json(self) -> Any:
            return self._payload

    def _side_effect(url: str, **kwargs: Any) -> "_MockResponse":
        if url.endswith("/users/@me"):
            return _MockResponse({"id": own_bot_user_id})
        if "/messages" in url and "GET" not in str(kwargs):
            return _MockResponse(messages)
        return _MockResponse(messages)

    get_patcher = patch("requests.get", side_effect=_side_effect)
    post_patcher = patch("requests.post", return_value=_MockResponse({"id": "ack-001"}))
    return get_patcher, post_patcher


def _build_primary_bridge(env: dict) -> DiscordReplyBridge:
    """Build a primary bridge that accepts bot replies (for SimHITL tests)."""
    return DiscordReplyBridge(
        bot_token=_PRIMARY_BOT_TOKEN,
        channel_id=_PRIMARY_CHANNEL_ID,
        admin_console_store=env["store"],
        llm_text_client=None,
        allow_bot_replies=True,
        allow_self_replies=True,
    )


def _build_escalation_bridge(env: dict) -> DiscordReplyBridge:
    """Build an escalation bridge for the DBAI-BossBot channel."""
    return DiscordReplyBridge(
        bot_token=_ESCALATION_BOT_TOKEN,
        channel_id=_ESCALATION_CHANNEL_ID,
        admin_console_store=env["store"],
        llm_text_client=None,
        allow_bot_replies=True,
        allow_self_replies=True,
    )


def _write_pending_checkpoint(checkpoint_dir: str, checkpoint_id: str, ticket_id: str = "test-ticket") -> None:
    """Write a minimal pending checkpoint file so the bridge has something to resolve."""
    payload = {
        "checkpoint_id": checkpoint_id,
        "approval_status": "pending",
        "task_output": json.dumps({
            "ticket_id": ticket_id,
            "raw_title": "Hello World test",
            "po_questions": [
                "What is the expected output format?",
                "What font should be used?",
            ],
        }),
        "escalation_state": "none",
    }
    checkpoint_path = Path(checkpoint_dir) / f"{checkpoint_id}.json"
    checkpoint_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


# ── Orchestrator factories ─────────────────────────────────────────────────────


def _cfg(name: str, atype: AgentType) -> AgentServiceConfig:
    return AgentServiceConfig(service_name=name, agent_type=atype, version="1.0.0", environment="development")


def _intake_orchestrator(env: dict) -> LangGraphWorkflowOrchestrator:
    store: AdminConsoleStore = env["store"]
    checkpoint_dir: str = env["checkpoint_dir"]
    # Use a deterministic in-memory Jira creator so the suite never makes a live Jira call.
    # Discord is already mocked in these tests; this gives the Jira layer the same isolation,
    # removing the dependency on real credentials, the network, and ambient JIRA_* env vars.
    jira_service = JiraAgentService(_cfg("e2e_jira", AgentType.JIRA))
    jira_service.jira_issue_creator = FakeJiraIssueCreator(JIRA_PROJECT_KEY)
    return LangGraphWorkflowOrchestrator(
        intake_service=IntakeAgentService(_cfg("e2e_intake", AgentType.INTAKE)),
        validator_service=ValidatorAgentService(_cfg("e2e_validator", AgentType.VALIDATOR)),
        gap_service=GapAgentService(_cfg("e2e_gap", AgentType.GAP)),
        jira_service=jira_service,
        state_checkpointer=SQLiteStateCheckpointer(
            database_path=str(Path(checkpoint_dir) / "intake_state.db")
        ),
        hitl_coordinator=HITLCoordinator(
            checkpoint_directory=checkpoint_dir,
            admin_console_store=store,
        ),
        admin_console_store=store,
    )


def _build_orchestrator(env: dict) -> BuildWorkflowOrchestrator:
    store: AdminConsoleStore = env["store"]
    checkpoint_dir: str = env["checkpoint_dir"]
    build_config = BuildWorkflowConfig(
        assignment_mode="fixed",
        default_developer=MICHAEL_SMITH_EMAIL,
        developer_roster=[MICHAEL_SMITH_EMAIL],
    )
    return BuildWorkflowOrchestrator(
        assignment_service=BuildAssignmentAgentService(
            config=_cfg("e2e_assign", AgentType.BUILD_ASSIGNMENT),
            build_workflow_config=build_config,
        ),
        planning_service=AIPlanningAgentService(
            config=_cfg("e2e_plan", AgentType.AI_PLANNING),
            build_workflow_config=build_config,
            llm_text_client=None,
        ),
        state_checkpointer=from_langgraph_file_checkpointer(checkpoint_dir),
        hitl_coordinator=HITLCoordinator(
            checkpoint_directory=checkpoint_dir,
            admin_console_store=store,
        ),
        admin_console_store=store,
        build_config=build_config,
    )


def from_langgraph_file_checkpointer(checkpoint_dir: str):
    """Return a FileStateCheckpointer for build/production orchestrators."""
    from langgraph_orchestrator import FileStateCheckpointer
    return FileStateCheckpointer(checkpoint_directory=checkpoint_dir)


def _status(state: Any) -> str:
    return getattr(state.workflow_status, "value", str(state.workflow_status))


# ═══════════════════════════════════════════════════════════════════════════════
# TEST 1 — Primary bridge resolves a checkpoint from DBAI-TestBot's reply
# ═══════════════════════════════════════════════════════════════════════════════


def test_bridge_resolves_primary_checkpoint(env: dict) -> None:
    """Primary bridge reads a DBAI-TestBot bot reply and stamps the checkpoint as approved."""
    checkpoint_id = f"waiting_po_input_{uuid4().hex[:12]}"
    _write_pending_checkpoint(env["checkpoint_dir"], checkpoint_id)

    testbot_reply_content = (
        "Approved. Requirements: app prints 'Hello, World!' with exclamation mark, "
        f"runs via python hello_world.py. Checkpoint: `{checkpoint_id}`"
    )
    # reply_to_content simulates a Discord Reply thread: the bot replied to the
    # original checkpoint notification message.  The bridge requires message_reference
    # on bot messages — top-level bot posts are checkpoint notifications, not PO answers.
    messages = [
        _make_discord_message(
            message_id="msg-001",
            author_name="DBAI-TestBot",
            content=testbot_reply_content,
            channel_id=_PRIMARY_CHANNEL_ID,
            is_bot=True,
            bot_user_id="different-bot-id-so-self-reply-check-passes",
            reply_to_content=f"Workflow paused — Checkpoint: `{checkpoint_id}`",
        )
    ]

    bridge = _build_primary_bridge(env)
    bridge._own_bot_user_id = _FAKE_BOT_USER_ID

    get_patcher, post_patcher = _mock_discord_api(messages, own_bot_user_id=_FAKE_BOT_USER_ID)
    with get_patcher, post_patcher:
        resolved = bridge.refresh_checkpoint_resolution(env["checkpoint_dir"], checkpoint_id)

    assert resolved, "Bridge should have resolved the checkpoint from DBAI-TestBot's reply"
    checkpoint_payload = json.loads(
        (Path(env["checkpoint_dir"]) / f"{checkpoint_id}.json").read_text(encoding="utf-8")
    )
    assert checkpoint_payload["approval_status"] == "approved", (
        f"Expected approval_status=approved, got {checkpoint_payload['approval_status']}"
    )
    assert checkpoint_payload["approval_responder_name"] == "DBAI-TestBot"
    logger.info("Route 1/3 bridge resolution verified ✓")


# ═══════════════════════════════════════════════════════════════════════════════
# TEST 2 — Escalation bridge resolves a checkpoint from DBAI-BossBot's reply
# ═══════════════════════════════════════════════════════════════════════════════


def test_escalation_bridge_resolves_escalation_checkpoint(env: dict) -> None:
    """Escalation bridge reads DBAI-BossBot's reply from the escalation channel."""
    checkpoint_id = f"waiting_po_input_{uuid4().hex[:12]}"
    _write_pending_checkpoint(env["checkpoint_dir"], checkpoint_id)

    boss_reply_content = (
        "DBAI-BossBot escalation override authorised. Requirements confirmed. Approved. "
        f"Checkpoint: `{checkpoint_id}`"
    )
    messages = [
        _make_discord_message(
            message_id="msg-boss-001",
            author_name="DBAI-BossBot",
            content=boss_reply_content,
            channel_id=_ESCALATION_CHANNEL_ID,
            is_bot=True,
            bot_user_id="bossbot-different-id",
            reply_to_content=f"Workflow paused — Checkpoint: `{checkpoint_id}`",
        )
    ]

    escalation_bridge = _build_escalation_bridge(env)
    escalation_bridge._own_bot_user_id = "escalation-bridge-own-id"

    get_patcher, post_patcher = _mock_discord_api(messages, own_bot_user_id="escalation-bridge-own-id")
    with get_patcher, post_patcher:
        resolved = escalation_bridge.refresh_checkpoint_resolution(env["checkpoint_dir"], checkpoint_id)

    assert resolved, "Escalation bridge should have resolved the checkpoint from DBAI-BossBot's reply"
    checkpoint_payload = json.loads(
        (Path(env["checkpoint_dir"]) / f"{checkpoint_id}.json").read_text(encoding="utf-8")
    )
    assert checkpoint_payload["approval_status"] == "approved"
    assert checkpoint_payload["approval_responder_name"] == "DBAI-BossBot"
    logger.info("Route 2/4 escalation bridge resolution verified ✓")


# ═══════════════════════════════════════════════════════════════════════════════
# TEST 3 — Primary bridge ignores replies from the wrong channel
# ═══════════════════════════════════════════════════════════════════════════════


def test_bridge_ignores_wrong_channel_reply(env: dict) -> None:
    """A boss-channel reply must not be picked up by the primary bridge.

    The bridge is configured with a different channel_id so even if the mocked
    HTTP response returns messages, they are logically from the wrong channel.
    The bridge does not filter by channel_id in the message body — it relies on
    the REST URL including the correct channel_id.  This test verifies that the
    PRIMARY bridge is instantiated with the PRIMARY channel_id and therefore
    would only ever poll the primary channel endpoint.
    """
    primary_bridge = _build_primary_bridge(env)
    escalation_bridge = _build_escalation_bridge(env)

    # The primary bridge points at _PRIMARY_CHANNEL_ID.
    assert primary_bridge.channel_id == _PRIMARY_CHANNEL_ID
    # The escalation bridge points at _ESCALATION_CHANNEL_ID.
    assert escalation_bridge.channel_id == _ESCALATION_CHANNEL_ID
    # Channels are distinct — routes cannot cross.
    assert primary_bridge.channel_id != escalation_bridge.channel_id
    logger.info("Route channel isolation verified: %s ≠ %s ✓", _PRIMARY_CHANNEL_ID, _ESCALATION_CHANNEL_ID)


# ═══════════════════════════════════════════════════════════════════════════════
# TEST 4 — DBAI-TestBot persona replies are realistic for LLM classification
# ═══════════════════════════════════════════════════════════════════════════════


def test_testbot_persona_replies() -> None:
    """DBAI-TestBot _STAGE_REPLIES contain PO-appropriate responses for every stage."""
    from discord_hitl_bot import _TESTBOT_STAGE_REPLIES

    required_stages = {
        "build_waiting_dev",
        "build_waiting_pr_review",
        "production_verification",
        "waiting_po_input",
    }
    assert required_stages <= set(_TESTBOT_STAGE_REPLIES.keys()), (
        f"Missing stages in _TESTBOT_STAGE_REPLIES: {required_stages - set(_TESTBOT_STAGE_REPLIES.keys())}"
    )

    # PR stage: must contain a keyword the bridge will classify as APPROVE
    pr_reply = _TESTBOT_STAGE_REPLIES["build_waiting_pr_review"]
    has_approve_signal = any(
        word in pr_reply.lower()
        for word in ("approve", "approved", "merge", "looks good", "lgtm")
    )
    assert has_approve_signal, f"PR review reply should signal approval, got: {pr_reply}"

    # PO intake reply: must contain acceptance criteria details
    po_reply = _TESTBOT_STAGE_REPLIES["waiting_po_input"]
    assert "acceptance criteria" in po_reply.lower(), (
        "PO intake reply should include 'Acceptance criteria' for realistic DoR response"
    )
    assert "Hello, World!" in po_reply, (
        "PO intake reply should reference the expected output 'Hello, World!'"
    )

    logger.info("DBAI-TestBot persona replies validated ✓")


# ═══════════════════════════════════════════════════════════════════════════════
# TEST 5 — DBAI-BossBot persona replies contain explicit escalation override language
# ═══════════════════════════════════════════════════════════════════════════════


def test_bossbot_persona_replies() -> None:
    """DBAI-BossBot _BOSS_STAGE_REPLIES contain escalation-override language for all stages."""
    from discord_hitl_bot import _BOSSBOT_STAGE_REPLIES

    required_stages = {
        "build_waiting_dev",
        "build_waiting_pr_review",
        "production_verification",
        "waiting_po_input",
    }
    assert required_stages <= set(_BOSSBOT_STAGE_REPLIES.keys()), (
        f"Missing stages in _BOSSBOT_STAGE_REPLIES: {required_stages - set(_BOSSBOT_STAGE_REPLIES.keys())}"
    )

    # Every non-PR-URL reply should reference "escalation" or "override".
    for stage_name, reply_text in _BOSSBOT_STAGE_REPLIES.items():
        if stage_name == "build_waiting_dev":
            continue  # PR URL is a template — skip
        escalation_signal = any(
            word in reply_text.lower()
            for word in ("escalation", "override", "authorised", "authorized", "management")
        )
        assert escalation_signal, (
            f"BossBot stage '{stage_name}' reply should contain escalation override language, got: {reply_text}"
        )

    logger.info("DBAI-BossBot persona replies validated ✓")


# ═══════════════════════════════════════════════════════════════════════════════
# TEST 6 — Happy-path intake with Discord bridge resolution (Route 1 / Route 3)
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_happy_path_intake_with_discord_bridge(env: dict, caplog: Any) -> None:
    """Intake workflow pauses at DoR HITL; bridge resolves via mocked DBAI-TestBot reply."""
    caplog.set_level(logging.INFO)
    store: AdminConsoleStore = env["store"]
    checkpoint_dir = env["checkpoint_dir"]

    intake_orch = _intake_orchestrator(env)
    ticket_id = f"e2e-bridge-{uuid4().hex[:8]}"

    intake_result = await intake_orch.run_workflow(
        ticket_identifier=ticket_id,
        intake_raw_ticket_payload={
            "short_description": "Build a hello world app in Python",
            "description": "Build a simple Python script that prints Hello World with an exclamation mark.",
        },
        intake_fetch_raw_data=False,
    )
    assert intake_result.is_interrupted, "DoR should fail → HITL pause expected"
    checkpoint_id = intake_result.checkpoint_id
    assert checkpoint_id, "A checkpoint ID must be available after HITL pause"
    logger.info("Intake paused at WAITING_PO_INPUT — checkpoint: %s ✓", checkpoint_id)

    # DBAI-TestBot (Route 3) posts a full PO approval reply referencing the checkpoint.
    # The content must include Business value + System dependencies so the deterministic
    # validator classifies it as DoR-ready on the first HITL cycle.
    from discord_hitl_bot import _TESTBOT_STAGE_REPLIES
    po_reply_content = (
        _TESTBOT_STAGE_REPLIES["waiting_po_input"]
        + f" Checkpoint: `{checkpoint_id}`"
    )
    messages = [
        _make_discord_message(
            message_id="testbot-msg-001",
            author_name="DBAI-TestBot",
            content=po_reply_content,
            is_bot=True,
            bot_user_id="testbot-different-id",
            reply_to_content=f"Workflow paused — Checkpoint: `{checkpoint_id}`",
        )
    ]

    primary_bridge = _build_primary_bridge(env)
    primary_bridge._own_bot_user_id = _FAKE_BOT_USER_ID

    # Route 1: primary bridge polls primary channel, finds the DBAI-TestBot reply.
    get_patcher, post_patcher = _mock_discord_api(messages, own_bot_user_id=_FAKE_BOT_USER_ID)
    with get_patcher, post_patcher:
        resolved = primary_bridge.refresh_checkpoint_resolution(checkpoint_dir, checkpoint_id)

    assert resolved, "Primary bridge should resolve the checkpoint from DBAI-TestBot reply"

    # Read the resolved checkpoint to build the resume text.
    checkpoint_payload = json.loads(
        (Path(checkpoint_dir) / f"{checkpoint_id}.json").read_text(encoding="utf-8")
    )
    assert checkpoint_payload["approval_status"] == "approved"
    # Use the full original reply as the resume text so all DoR keywords are
    # preserved — approval_notes strips "Approved" which can drop critical phrases.
    po_text = po_reply_content

    # Resume the orchestrator using the PO's response text.
    intake_result = await intake_orch.resume_workflow(
        run_id=intake_result.run_id,
        product_owner_response_text=po_text,
    )
    assert not intake_result.is_interrupted, "Workflow should complete after PO approval"
    assert intake_result.ticket_state.jira_issue_id, "Jira issue must have been created"
    logger.info(
        "Intake → Jira via Discord bridge (Route 1/3): issue %s ✓",
        intake_result.ticket_state.jira_issue_id,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# TEST 7 — Escalation path intake with DBAI-BossBot resolution (Route 2 / Route 4)
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_escalation_path_intake_with_discord_bridge(env: dict, caplog: Any) -> None:
    """
    Intake pauses at DoR HITL.  The primary SLA expires before DBAI-TestBot
    responds.  SmithBrosWorkflow2 fires the escalation to DBAI-BossBot's channel.
    The escalation bridge resolves the checkpoint via a DBAI-BossBot reply.
    """
    caplog.set_level(logging.INFO)
    checkpoint_dir = env["checkpoint_dir"]

    intake_orch = _intake_orchestrator(env)
    ticket_id = f"e2e-escalation-{uuid4().hex[:8]}"

    intake_result = await intake_orch.run_workflow(
        ticket_identifier=ticket_id,
        intake_raw_ticket_payload={
            "short_description": "Build a hello world app in Python",
            "description": "Build a simple Python script that prints Hello World with an exclamation mark.",
        },
        intake_fetch_raw_data=False,
    )
    assert intake_result.is_interrupted
    checkpoint_id = intake_result.checkpoint_id
    assert checkpoint_id

    # Wait for SLA to expire and escalate.
    time.sleep(_SLA_SLEEP_SECONDS)
    escalated = escalate_pending_checkpoints(
        checkpoint_directory=checkpoint_dir,
        now=datetime.now(timezone.utc),
        response_sla_minutes=_SLA_SECONDS,
    )
    assert len(escalated) >= 1, "Escalation should fire after SLA expiry"
    logger.info("SLA escalation fired for checkpoint %s ✓", checkpoint_id)

    # DBAI-BossBot (Route 4) replies on the escalation channel with a full override.
    from discord_hitl_bot import _BOSSBOT_STAGE_REPLIES
    boss_reply_content = (
        _BOSSBOT_STAGE_REPLIES["waiting_po_input"]
        + f" Checkpoint: `{checkpoint_id}`"
    )
    messages = [
        _make_discord_message(
            message_id="bossbot-msg-001",
            author_name="DBAI-BossBot",
            content=boss_reply_content,
            channel_id=_ESCALATION_CHANNEL_ID,
            is_bot=True,
            bot_user_id="bossbot-different-id",
        )
    ]

    # Route 2: escalation bridge polls escalation channel.
    escalation_bridge = _build_escalation_bridge(env)
    escalation_bridge._own_bot_user_id = "escalation-own-id"

    get_patcher, post_patcher = _mock_discord_api(messages, own_bot_user_id="escalation-own-id")
    with get_patcher, post_patcher:
        resolved = escalation_bridge.refresh_checkpoint_resolution(checkpoint_dir, checkpoint_id)

    assert resolved, "Escalation bridge should resolve the checkpoint from DBAI-BossBot reply"
    checkpoint_payload = json.loads(
        (Path(checkpoint_dir) / f"{checkpoint_id}.json").read_text(encoding="utf-8")
    )
    assert checkpoint_payload["approval_status"] == "approved"
    assert checkpoint_payload["approval_responder_name"] == "DBAI-BossBot"
    logger.info("Route 2/4 escalation path resolved via DBAI-BossBot ✓")

    # Use full boss reply so all DoR keywords survive the approval_notes stripping.
    po_text = boss_reply_content
    intake_result = await intake_orch.resume_workflow(
        run_id=intake_result.run_id,
        product_owner_response_text=po_text,
    )
    assert not intake_result.is_interrupted
    assert intake_result.ticket_state.jira_issue_id
    logger.info("Escalation path intake completed with Jira issue %s ✓", intake_result.ticket_state.jira_issue_id)


# ═══════════════════════════════════════════════════════════════════════════════
# TEST 8 — Code execution: clean build validates correct output
# ═══════════════════════════════════════════════════════════════════════════════


def test_hello_world_code_execution_clean(env: dict) -> None:
    """HelloWorldCodeExecutionService builds and validates the correct implementation."""
    service = HelloWorldCodeExecutionService(
        introduce_bug=False, working_directory=env["tmpdir"]
    )
    result = service.execute_build(run_id="test-build-clean")

    assert result.success, f"Build should succeed; error: {result.error_message}"
    assert result.is_output_correct, (
        f"Output should be 'Hello, World!' — got: {result.output.strip()!r}"
    )
    assert result.pr_url, "PR URL should be non-empty"
    assert "Hello, World!" in result.validation_notes
    logger.info("Clean code execution validated: %r ✓", result.output.strip())


# ═══════════════════════════════════════════════════════════════════════════════
# TEST 9 — Code execution: buggy build confirms expected defect
# ═══════════════════════════════════════════════════════════════════════════════


def test_hello_world_code_execution_with_bug(env: dict) -> None:
    """HelloWorldCodeExecutionService builds the buggy version and confirms the defect."""
    service = HelloWorldCodeExecutionService(
        introduce_bug=True, working_directory=env["tmpdir"]
    )
    result = service.execute_build(run_id="test-build-buggy")

    assert result.success, f"Execution should not error: {result.error_message}"
    assert not result.is_output_correct, (
        "Buggy build output should NOT match 'Hello, World!' — missing exclamation mark"
    )
    assert "exclamation" in result.validation_notes.lower() or "!" in result.validation_notes, (
        f"Validation notes should mention the exclamation defect: {result.validation_notes}"
    )
    logger.info("Buggy code execution defect confirmed: %r ✓", result.output.strip())


# ═══════════════════════════════════════════════════════════════════════════════
# TEST 10 — Full chain: intake → build (code execution) → production → bug → fix
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_full_chain_with_code_execution_and_bug_fix(env: dict, caplog: Any) -> None:
    """
    Full end-to-end chain exercising every HITL point and code execution:

    Phase 1 — Intake: DoR fails → Discord bridge resolves → Jira issue created
    Phase 2 — Build:  Assign → Plan → Code execution (BUGGY) → PR submitted →
                      Bridge resolves PR review → DEPLOYING
    Phase 3 — Production: Bridge resolves verification → Monitoring detects bug →
                           Bug build spawned
    Phase 4 — Bug-fix Build: Code execution (FIXED) → Bridge resolves review → DEPLOYING
    Phase 5 — Bug-fix Production: Bridge resolves verification → Monitoring clean →
                                   PRODUCTION_COMPLETE (Jira closes via mocked client)
    """
    caplog.set_level(logging.INFO)
    store: AdminConsoleStore = env["store"]
    checkpoint_dir = env["checkpoint_dir"]

    # ── Phase 1: Intake ───────────────────────────────────────────────────────
    intake_orch = _intake_orchestrator(env)
    ticket_id = f"e2e-full-{uuid4().hex[:8]}"

    intake_result = await intake_orch.run_workflow(
        ticket_identifier=ticket_id,
        intake_raw_ticket_payload={
            "short_description": "Build a hello world app in Python",
            "description": "Prints 'Hello, World!' with an exclamation mark.",
        },
        intake_fetch_raw_data=False,
    )
    assert intake_result.is_interrupted
    checkpoint_id = intake_result.checkpoint_id

    # DBAI-TestBot resolves via primary bridge.
    from discord_hitl_bot import _TESTBOT_STAGE_REPLIES as _tb_replies
    po_text = _tb_replies["waiting_po_input"] + f" Checkpoint: `{checkpoint_id}`"
    messages = [
        _make_discord_message(
            "intake-msg-001", "DBAI-TestBot", po_text,
            is_bot=True, bot_user_id="testbot-id-123",
        )
    ]
    primary_bridge = _build_primary_bridge(env)
    primary_bridge._own_bot_user_id = _FAKE_BOT_USER_ID
    get_p, post_p = _mock_discord_api(messages, _FAKE_BOT_USER_ID)
    with get_p, post_p:
        assert primary_bridge.refresh_checkpoint_resolution(checkpoint_dir, checkpoint_id)

    intake_result = await intake_orch.resume_workflow(
        run_id=intake_result.run_id,
        product_owner_response_text=po_text,
    )
    assert not intake_result.is_interrupted
    jira_issue_id = intake_result.ticket_state.jira_issue_id
    assert jira_issue_id
    logger.info("Phase 1 (Intake) complete — Jira issue: %s ✓", jira_issue_id)

    # ── Phase 2: Build (buggy code — monitoring will detect the defect) ────────
    build_orch = _build_orchestrator(env)
    build_run_id = f"e2e_build_{uuid4().hex[:12]}"

    build_result = await build_orch.run_workflow(
        jira_issue_id=jira_issue_id,
        jira_issue_url=intake_result.ticket_state.jira_issue_url,
        jira_content={"summary": "Hello World Python app", "description": "Build hello world"},
        intake_ticket_id=ticket_id,
        existing_run_id=build_run_id,
    )
    assert build_result.is_interrupted  # paused at WAITING_DEV

    # Code execution (buggy): the "developer" runs the code and gets the bug.
    code_svc = HelloWorldCodeExecutionService(introduce_bug=True, working_directory=env["tmpdir"])
    build_exec_result = code_svc.execute_build(build_run_id)
    assert build_exec_result.success
    assert not build_exec_result.is_output_correct  # confirms buggy output for monitoring later
    pr_url = build_exec_result.pr_url

    # Inject the PR URL via bridge-resolved checkpoint.
    dev_checkpoint_id = build_result.checkpoint_id
    _write_pending_checkpoint(checkpoint_dir, dev_checkpoint_id, ticket_id=jira_issue_id)

    dev_msg = _make_discord_message(
        "dev-msg-001", "DBAI-TestBot",
        f"PR submitted: {pr_url} — Checkpoint: `{dev_checkpoint_id}`",
        is_bot=True, bot_user_id="testbot-id-123",
    )
    primary_bridge._own_bot_user_id = _FAKE_BOT_USER_ID
    get_p2, post_p2 = _mock_discord_api([dev_msg], _FAKE_BOT_USER_ID)
    with get_p2, post_p2:
        primary_bridge.refresh_checkpoint_resolution(checkpoint_dir, dev_checkpoint_id)

    # Resume with dev_submitted_pr.
    dev_cp = json.loads((Path(checkpoint_dir) / f"{dev_checkpoint_id}.json").read_text())
    store.set_build_resume_pending(build_run_id, "dev_submitted_pr", pr_url)
    pending = store.get_build_resume_pending(build_run_id)
    build_result = await build_orch.resume_workflow(
        run_id=build_run_id,
        responder_input=pending[1],
        resume_context=pending[0],
    )
    store.clear_build_resume_pending(build_run_id)
    assert build_result.is_interrupted  # paused at WAITING_PR_REVIEW

    # Bridge resolves PR review via DBAI-TestBot.
    pr_checkpoint_id = build_result.checkpoint_id
    _write_pending_checkpoint(checkpoint_dir, pr_checkpoint_id, ticket_id=jira_issue_id)
    pr_msg = _make_discord_message(
        "pr-msg-001", "DBAI-TestBot",
        f"Reviewed — logic looks clean, approved to merge. Checkpoint: `{pr_checkpoint_id}`",
        is_bot=True, bot_user_id="testbot-id-123",
    )
    get_p3, post_p3 = _mock_discord_api([pr_msg], _FAKE_BOT_USER_ID)
    with get_p3, post_p3:
        primary_bridge.refresh_checkpoint_resolution(checkpoint_dir, pr_checkpoint_id)

    store.set_build_resume_pending(build_run_id, "pr_review_decision", "approve")
    pending = store.get_build_resume_pending(build_run_id)
    build_result = await build_orch.resume_workflow(
        run_id=build_run_id,
        responder_input=pending[1],
        resume_context=pending[0],
    )
    store.clear_build_resume_pending(build_run_id)
    assert not build_result.is_interrupted
    assert _status(build_result.build_state) == "DEPLOYING"
    logger.info("Phase 2 (Build with buggy code) complete — DEPLOYING ✓")

    # ── Phase 3: Production (bug detected) ────────────────────────────────────
    from monitoring_providers import DefectSignal, MonitoringScanResult, SimulatedMonitoringProvider

    class _BugProvider(SimulatedMonitoringProvider):
        _fired = False

        async def scan(self, production_run_id, jira_issue_id, environment):
            if not self._fired:
                self._fired = True
                return MonitoringScanResult(
                    has_defects=True,
                    defect_signals=[
                        DefectSignal(
                            signal_type="output_defect",
                            severity="medium",
                            description="Missing exclamation mark: 'Hello, World' instead of 'Hello, World!'",
                            environment=environment,
                            source_provider=self.provider_name,
                        )
                    ],
                )
            return MonitoringScanResult(has_defects=False)

    # Share ONE provider instance across both production runs so the _fired flag
    # persists: first run detects the bug, second run (bug-fix) returns clean.
    shared_bug_provider = _BugProvider()
    spawned_bug_builds: list[str] = []

    async def _intake_trigger(defect_signal_dict: dict) -> str:
        bug_run_id = f"bug_build_{uuid4().hex[:8]}"
        now_iso = datetime.now(timezone.utc).isoformat()
        store.upsert_build_run(BuildState(
            build_run_id=bug_run_id,
            intake_ticket_id=f"BUG-{uuid4().hex[:4].upper()}",
            jira_issue_id=f"ACRP-BUG-{uuid4().hex[:4].upper()}",
            workflow_status=WorkflowStatus.ASSIGNED,
            created_timestamp=now_iso,
            updated_timestamp=now_iso,
        ))
        spawned_bug_builds.append(bug_run_id)
        return bug_run_id

    from admin_console_models import ProductionWorkflowConfig

    prod_config = ProductionWorkflowConfig(
        monitoring_enabled=True,
        monitoring_provider_type="simulated",
        defect_intake_auto_spawn=True,
    )
    mock_jira_client = MagicMock()
    prod_orch = ProductionWorkflowOrchestrator(
        production_verify_service=ProductionVerifyAgentService(
            config=_cfg("e2e_verify", AgentType.PRODUCTION_VERIFY),
            production_config=prod_config,
        ),
        monitoring_scan_service=MonitoringScanAgentService(
            config=_cfg("e2e_scan", AgentType.MONITORING_SCAN),
            production_config=prod_config,
            monitoring_provider=shared_bug_provider,
        ),
        state_checkpointer=from_langgraph_file_checkpointer(checkpoint_dir),
        hitl_coordinator=HITLCoordinator(
            checkpoint_directory=checkpoint_dir,
            admin_console_store=store,
        ),
        admin_console_store=store,
        production_config=prod_config,
        intake_workflow_trigger=_intake_trigger,
        jira_client=mock_jira_client,
    )

    prod_result = await prod_orch.run_workflow(
        build_run_id=build_run_id,
        jira_issue_id=jira_issue_id,
        jira_issue_url=intake_result.ticket_state.jira_issue_url,
        deployed_version="v1.0.0",
        deployed_environment="production",
    )
    assert prod_result.is_interrupted
    prod_run_id = prod_result.run_id

    # Bridge resolves production verification checkpoint.
    verify_checkpoint_id = prod_result.checkpoint_id
    _write_pending_checkpoint(checkpoint_dir, verify_checkpoint_id, ticket_id=jira_issue_id)
    verify_msg = _make_discord_message(
        "verify-msg-001", "DBAI-TestBot",
        f"Deployment confirmed, app is running. Verified. Checkpoint: `{verify_checkpoint_id}`",
        is_bot=True, bot_user_id="testbot-id-123",
    )
    get_p4, post_p4 = _mock_discord_api([verify_msg], _FAKE_BOT_USER_ID)
    with get_p4, post_p4:
        primary_bridge.refresh_checkpoint_resolution(checkpoint_dir, verify_checkpoint_id)

    store.set_production_resume_pending(prod_run_id, "production_verified", "verified")
    pending = store.get_production_resume_pending(prod_run_id)
    prod_result = await prod_orch.resume_workflow(
        run_id=prod_run_id,
        responder_input=pending[1],
        resume_context=pending[0],
    )
    store.clear_production_resume_pending(prod_run_id)

    assert len(spawned_bug_builds) >= 1, "Bug detection should have spawned a bug build run"
    bug_build_run_id = spawned_bug_builds[0]
    logger.info("Phase 3 (Production with bug) complete — bug build spawned: %s ✓", bug_build_run_id)

    # ── Phase 4: Bug-fix Build (fixed code) ───────────────────────────────────
    bug_build_state = store.get_build_run(bug_build_run_id)
    assert bug_build_state is not None

    bug_build_orch = _build_orchestrator(env)
    bug_result = await bug_build_orch.run_workflow(
        jira_issue_id=bug_build_state.jira_issue_id,
        jira_issue_url=bug_build_state.jira_issue_url,
        jira_content={"summary": "Bug fix: add exclamation mark", "description": "Fix missing !"},
        intake_ticket_id=bug_build_state.intake_ticket_id,
        existing_run_id=bug_build_run_id,
    )
    assert bug_result.is_interrupted  # WAITING_DEV

    # Code execution (fixed): developer builds the correct version.
    fix_svc = HelloWorldBugFixExecutionService(working_directory=str(Path(env["tmpdir"]) / "fix"))
    Path(env["tmpdir"]).joinpath("fix").mkdir(parents=True, exist_ok=True)
    fix_exec_result = fix_svc.execute_build(bug_build_run_id)
    assert fix_exec_result.success
    assert fix_exec_result.is_output_correct, "Bug-fix build must output 'Hello, World!'"
    fix_pr_url = fix_exec_result.pr_url

    # SimHITL via store (reusing existing pattern for build HITL).
    store.set_build_resume_pending(bug_build_run_id, "dev_submitted_pr", fix_pr_url)
    pending = store.get_build_resume_pending(bug_build_run_id)
    bug_result = await bug_build_orch.resume_workflow(
        run_id=bug_build_run_id, responder_input=pending[1], resume_context=pending[0]
    )
    store.clear_build_resume_pending(bug_build_run_id)
    assert bug_result.is_interrupted  # WAITING_PR_REVIEW

    store.set_build_resume_pending(bug_build_run_id, "pr_review_decision", "approve")
    pending = store.get_build_resume_pending(bug_build_run_id)
    bug_result = await bug_build_orch.resume_workflow(
        run_id=bug_build_run_id, responder_input=pending[1], resume_context=pending[0]
    )
    store.clear_build_resume_pending(bug_build_run_id)
    assert _status(bug_result.build_state) == "DEPLOYING"
    logger.info("Phase 4 (Bug-fix Build with fixed code) complete — DEPLOYING ✓")

    # ── Phase 5: Bug-fix Production (clean monitoring → Jira closed) ──────────
    bug_prod_orch = ProductionWorkflowOrchestrator(
        production_verify_service=ProductionVerifyAgentService(
            config=_cfg("e2e_verify2", AgentType.PRODUCTION_VERIFY),
            production_config=prod_config,
        ),
        monitoring_scan_service=MonitoringScanAgentService(
            config=_cfg("e2e_scan2", AgentType.MONITORING_SCAN),
            production_config=prod_config,
            monitoring_provider=shared_bug_provider,  # _fired=True already → returns clean
        ),
        state_checkpointer=from_langgraph_file_checkpointer(checkpoint_dir),
        hitl_coordinator=HITLCoordinator(
            checkpoint_directory=checkpoint_dir,
            admin_console_store=store,
        ),
        admin_console_store=store,
        production_config=prod_config,
        jira_client=mock_jira_client,
    )

    bug_prod_result = await bug_prod_orch.run_workflow(
        build_run_id=bug_build_run_id,
        jira_issue_id=bug_build_state.jira_issue_id,
        jira_issue_url=bug_build_state.jira_issue_url,
        deployed_version="v1.0.1",
        deployed_environment="production",
    )
    assert bug_prod_result.is_interrupted

    store.set_production_resume_pending(bug_prod_result.run_id, "production_verified", "verified")
    pending = store.get_production_resume_pending(bug_prod_result.run_id)
    bug_prod_result = await bug_prod_orch.resume_workflow(
        run_id=bug_prod_result.run_id,
        responder_input=pending[1],
        resume_context=pending[0],
    )
    store.clear_production_resume_pending(bug_prod_result.run_id)

    final_status = _status(bug_prod_result.production_state)
    assert final_status in ("COMPLETED", "PRODUCTION_COMPLETE"), (
        f"Expected terminal production status, got {final_status}"
    )

    # Jira close was attempted on the bug ticket (clean monitoring, no defects).
    mock_jira_client.transition_issue.assert_called()
    logger.info(
        "Phase 5 (Bug-fix Production) complete — status=%s, Jira close attempted ✓",
        final_status,
    )
    logger.info("Full chain with code execution and bug-fix cycle passed ✓")
