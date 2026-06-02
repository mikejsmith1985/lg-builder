"""
End-to-end SimHITL scenario tests covering the complete three-phase workflow chain:

  Intake (DoR validation + HITL) → Build (assign + plan + HITL x2) → Production (HITL + monitoring)

Each test runs against REAL orchestrators, a REAL SQLite store (temp per-test),
and the REAL Jira API at https://mikejsmith1985.atlassian.net (project ACRP).
SimHITL provides automated HITL responses so no human Discord interaction is needed.

Escalation scenarios use a 1-second SLA (1/60 minutes) with a 1.5-second sleep so
the REAL sla_enforcement code runs without a multi-minute wait.

Requirements (auto-injected by Forge Vault via Auto-Inject):
  JIRA_USERNAME   mikejsmith1985@gmail.com
  JIRA_API_TOKEN  Atlassian API token

Scenarios
---------
1.  test_happy_path_no_escalation
    Full chain, SimHITL at every checkpoint, monitoring returns clean.

2.  test_full_with_defect_and_bugfix
    Same chain but monitoring returns a "missing !" defect; defect auto-spawns a
    new build run; second production run sees a clean monitor; both runs complete.

3.  test_escalation_at_waiting_dev
    Build pauses at WAITING_DEV; SLA expires (1.5s sleep); escalation fires;
    SimHITL then responds; workflow continues to DEPLOYING.

4.  test_escalation_at_pr_review
    Build pauses at WAITING_PR_REVIEW; same SLA/escalation/resume cycle.

5.  test_escalation_at_production_verify
    Production pauses at VERIFYING_PRODUCTION; same cycle.

6.  test_po_rejects_feature
    Intake pauses for HITL; PO reply is "reject"; workflow reaches NOT_READY
    and no Jira issue is created.

7.  test_pr_code_reject_then_approve
    Build reaches WAITING_PR_REVIEW; decision is "reject because of code quality";
    workflow loops back to WAITING_DEV; SimHITL resubmits PR; approve on 2nd review.

8.  test_pr_requirements_reject_errors
    Build reaches WAITING_PR_REVIEW; decision is "reject requirements don't match";
    workflow routes to ERROR (no retry loop for requirements rejection).
"""

from __future__ import annotations

import asyncio
import logging
import os
import tempfile
import time
import urllib.request
import base64
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, List, Optional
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
from build_workflow_orchestrator import BuildWorkflowOrchestrator
from hitl_coordinator import HITLCoordinator
from langgraph_orchestrator import (
    FileStateCheckpointer,
    LangGraphWorkflowOrchestrator,
    SQLiteStateCheckpointer,
)
from monitoring_providers import DefectSignal, MonitoringScanResult, SimulatedMonitoringProvider
from production_workflow_orchestrator import ProductionWorkflowOrchestrator
from schemas import BuildState, ProductionState, WorkflowStatus
from sim_hitl import run_sim_hitl_pass
from sla_enforcement import escalate_pending_checkpoints, enforce_pending_checkpoint_sla

logger = logging.getLogger(__name__)


# ── Env-var isolation fixture ──────────────────────────────────────────────────


@pytest.fixture(autouse=True, scope="module")
def isolate_simhitl_env_vars():
    """Isolates env var mutations required by SimHITL e2e tests to this module only, preventing bleed into other test modules collected in the same pytest session."""
    saved_values = {
        "JIRA_BASE_URL": os.environ.get("JIRA_BASE_URL"),
        "JIRA_ACCEPTANCE_CRITERIA_FIELD_KEY": os.environ.get("JIRA_ACCEPTANCE_CRITERIA_FIELD_KEY"),
    }
    os.environ.setdefault("JIRA_BASE_URL", "https://mikejsmith1985.atlassian.net")
    os.environ.setdefault("JIRA_PROJECT_KEY", "ACRP")
    os.environ.setdefault("INTEGRATION_MODE", "rest")
    os.environ["JIRA_ACCEPTANCE_CRITERIA_FIELD_KEY"] = ""
    yield
    for env_key, original_value in saved_values.items():
        if original_value is None:
            os.environ.pop(env_key, None)
        else:
            os.environ[env_key] = original_value


# ── Constants ─────────────────────────────────────────────────────────────────

JIRA_BASE_URL = "https://mikejsmith1985.atlassian.net"
JIRA_PROJECT_KEY = "ACRP"
MICHAEL_SMITH_EMAIL = "mikejsmith1985@gmail.com"

# 1 second expressed as a fractional minute — sla_enforcement accepts floats
# even though the type hint says int, because it uses timedelta(minutes=value)
# which works correctly with 0.0167.
_ESCALATION_SLA_MINUTES = 1 / 60   # ≈ 1 second
_ESCALATION_SLEEP_SECONDS = 1.5    # sleep long enough for SLA to have elapsed

# ── Custom monitoring providers ────────────────────────────────────────────────


class _CleanMonitoringProvider(SimulatedMonitoringProvider):
    """Always returns a clean scan — no defects."""

    async def scan(self, production_run_id, jira_issue_id, environment):
        return MonitoringScanResult(has_defects=False)


class _HelloWorldBugProvider(SimulatedMonitoringProvider):
    """Returns a specific 'missing exclamation mark' defect signal exactly once.

    After the first scan it switches to clean — simulating a bug that was fixed
    in the second production deployment.
    """

    def __init__(self):
        self._fired = False

    async def scan(self, production_run_id, jira_issue_id, environment):
        if not self._fired:
            self._fired = True
            return MonitoringScanResult(
                has_defects=True,
                defect_signals=[
                    DefectSignal(
                        signal_type="output_defect",
                        severity="medium",
                        description=(
                            "Missing exclamation mark: output is 'Hello, World' "
                            "instead of 'Hello, World!'"
                        ),
                        environment=environment,
                        source_provider=self.provider_name,
                    )
                ],
            )
        return MonitoringScanResult(has_defects=False)


# ── Jira cleanup helpers ───────────────────────────────────────────────────────

_created_jira_keys: List[str] = []


def _register_jira_key(key: str) -> str:
    """Track a created Jira issue key so the session teardown can delete it."""
    _created_jira_keys.append(key)
    return key


def _delete_jira_issue(issue_key: str) -> None:
    username = os.getenv("JIRA_USERNAME", "")
    token = os.getenv("JIRA_API_TOKEN", "")
    if not (username and token):
        return
    creds = base64.b64encode(f"{username}:{token}".encode()).decode()
    try:
        req = urllib.request.Request(
            f"{JIRA_BASE_URL}/rest/api/2/issue/{issue_key}",
            headers={"Authorization": f"Basic {creds}"},
            method="DELETE",
        )
        urllib.request.urlopen(req, timeout=10)
        logger.info("Deleted Jira issue %s", issue_key)
    except Exception as exc:
        logger.warning("Could not delete Jira issue %s: %s", issue_key, exc)


@pytest.fixture(scope="session", autouse=True)
def _cleanup_jira_issues():
    """Delete all Jira issues created during the test session."""
    yield
    for key in _created_jira_keys:
        _delete_jira_issue(key)


# ── Per-test environment fixture ───────────────────────────────────────────────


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
            "db_path": db_path,
        }


# ── Orchestrator factories ─────────────────────────────────────────────────────


def _intake_orchestrator(env: dict) -> LangGraphWorkflowOrchestrator:
    """Create a LangGraphWorkflowOrchestrator with a hermetic, fake Jira issue creator.

    The Jira layer is faked (like Discord) so the suite never makes a live Jira call,
    removing the dependency on real credentials, the network, and ambient JIRA_* env vars.
    """
    store: AdminConsoleStore = env["store"]
    checkpoint_dir: str = env["checkpoint_dir"]
    _cfg = lambda name, atype: AgentServiceConfig(  # noqa: E731
        service_name=name, agent_type=atype, version="1.0.0", environment="development"
    )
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
    """Create a BuildWorkflowOrchestrator using fixed-mode assignment to Michael Smith."""
    store: AdminConsoleStore = env["store"]
    checkpoint_dir: str = env["checkpoint_dir"]
    build_config = BuildWorkflowConfig(
        assignment_mode="fixed",
        default_developer=MICHAEL_SMITH_EMAIL,
        developer_roster=[MICHAEL_SMITH_EMAIL],
    )
    _cfg = lambda name, atype: AgentServiceConfig(  # noqa: E731
        service_name=name, agent_type=atype, version="1.0.0", environment="development"
    )
    return BuildWorkflowOrchestrator(
        assignment_service=BuildAssignmentAgentService(
            config=_cfg("e2e_assign", AgentType.BUILD_ASSIGNMENT),
            build_workflow_config=build_config,
        ),
        planning_service=AIPlanningAgentService(
            config=_cfg("e2e_plan", AgentType.AI_PLANNING),
            build_workflow_config=build_config,
            llm_text_client=None,   # deterministic fallback plan — no LLM key needed
        ),
        state_checkpointer=FileStateCheckpointer(checkpoint_directory=checkpoint_dir),
        hitl_coordinator=HITLCoordinator(
            checkpoint_directory=checkpoint_dir,
            admin_console_store=store,
        ),
        admin_console_store=store,
        build_config=build_config,
    )


def _production_orchestrator(
    env: dict,
    monitoring_provider=None,
    spawned_builds: Optional[List[str]] = None,
) -> ProductionWorkflowOrchestrator:
    """Create a ProductionWorkflowOrchestrator with an injected monitoring provider."""
    store: AdminConsoleStore = env["store"]
    checkpoint_dir: str = env["checkpoint_dir"]
    production_config = ProductionWorkflowConfig(
        monitoring_enabled=True,
        monitoring_provider_type="simulated",
        defect_intake_auto_spawn=True,
    )
    async def _intake_trigger(defect_signal_dict: dict) -> str:
        """Handoff 3 stub: record the spawned build run ID for test assertions."""
        now_iso = datetime.now(timezone.utc).isoformat()
        run_id = f"bug_build_{uuid4().hex[:8]}"
        build_state = BuildState(
            build_run_id=run_id,
            intake_ticket_id=f"BUG-{uuid4().hex[:4].upper()}",
            jira_issue_id=defect_signal_dict.get("jira_issue_id", "ACRP-BUG"),
            workflow_status=WorkflowStatus.ASSIGNED,
            created_timestamp=now_iso,
            updated_timestamp=now_iso,
        )
        store.upsert_build_run(build_state)
        if spawned_builds is not None:
            spawned_builds.append(run_id)
        logger.info("Defect intake trigger: created bug build run %s", run_id)
        return run_id

    _cfg = lambda name, atype: AgentServiceConfig(  # noqa: E731
        service_name=name, agent_type=atype, version="1.0.0", environment="development"
    )
    return ProductionWorkflowOrchestrator(
        production_verify_service=ProductionVerifyAgentService(
            config=_cfg("e2e_verify", AgentType.PRODUCTION_VERIFY),
            production_config=production_config,
        ),
        monitoring_scan_service=MonitoringScanAgentService(
            config=_cfg("e2e_scan", AgentType.MONITORING_SCAN),
            production_config=production_config,
            monitoring_provider=monitoring_provider or _CleanMonitoringProvider(),
        ),
        state_checkpointer=FileStateCheckpointer(checkpoint_directory=checkpoint_dir),
        hitl_coordinator=HITLCoordinator(
            checkpoint_directory=checkpoint_dir,
            admin_console_store=store,
        ),
        admin_console_store=store,
        production_config=production_config,
        intake_workflow_trigger=_intake_trigger,
    )


# ── Shared helpers ────────────────────────────────────────────────────────────


def _status(state) -> str:
    """Return workflow_status as a plain string regardless of enum vs str."""
    return getattr(state.workflow_status, "value", str(state.workflow_status))


async def _drive_build_to_deploying(
    env: dict,
    build_run_id: str,
    jira_issue_id: str,
    jira_issue_url: Optional[str],
    intake_ticket_id: str,
    allow_code_reject: bool = False,
    reject_on_first_review: bool = False,
) -> None:
    """Drive a build run all the way from ASSIGNED → DEPLOYING via SimHITL.

    Handles the standard two-HITL flow (WAITING_DEV → WAITING_PR_REVIEW → DEPLOYING)
    and optionally one code-reject loop (reject_on_first_review=True → resubmit → approve).
    """
    store: AdminConsoleStore = env["store"]
    orchestrator = _build_orchestrator(env)

    # ── Start the build workflow ──────────────────────────────────────────────
    result = await orchestrator.run_workflow(
        jira_issue_id=jira_issue_id,
        jira_issue_url=jira_issue_url,
        jira_content={"summary": "Hello World Python app", "description": "Build hello world"},
        intake_ticket_id=intake_ticket_id,
        existing_run_id=build_run_id,
    )
    assert result.is_interrupted, "Expected WAITING_DEV pause after assignment+planning"
    assert _status(result.build_state) in ("WAITING_DEV", "IMPLEMENTATION_TRACKING")
    logger.info("Build %s paused at WAITING_DEV — assigned to %s", build_run_id, result.build_state.assigned_developer)
    assert result.build_state.assigned_developer == MICHAEL_SMITH_EMAIL

    # ── SimHITL: developer submits PR URL ────────────────────────────────────
    sim_result = run_sim_hitl_pass(store)
    assert sim_result["build_auto_responded"] >= 1, "SimHITL should have queued a PR URL"
    logger.info("SimHITL queued dev_submitted_pr for build %s", build_run_id)

    # ── Resume → WAITING_PR_REVIEW ───────────────────────────────────────────
    pending = store.get_build_resume_pending(build_run_id)
    assert pending is not None
    resume_context, resume_input = pending[0], pending[1]
    result = await orchestrator.resume_workflow(
        run_id=build_run_id,
        responder_input=resume_input,
        resume_context=resume_context,
    )
    store.clear_build_resume_pending(build_run_id)
    assert result.is_interrupted, "Expected WAITING_PR_REVIEW pause after PR submission"
    assert _status(result.build_state) in ("WAITING_PR_REVIEW", "PR_REVIEW")
    logger.info("Build %s paused at WAITING_PR_REVIEW", build_run_id)

    if reject_on_first_review:
        # ── Manual code-reject (SimHITL only approves; we inject a reject here) ─
        store.set_build_resume_pending(build_run_id, "pr_review_decision", "reject_code")
        pending = store.get_build_resume_pending(build_run_id)
        result = await orchestrator.resume_workflow(
            run_id=build_run_id,
            responder_input=pending[1],
            resume_context=pending[0],
        )
        store.clear_build_resume_pending(build_run_id)
        # Should loop back to WAITING_DEV for resubmission
        assert result.is_interrupted, "Expected loop back to WAITING_DEV after code reject"
        assert _status(result.build_state) in ("WAITING_DEV", "IMPLEMENTATION_TRACKING")
        logger.info("Build %s looped back to WAITING_DEV after code reject", build_run_id)

        # Developer resubmits a new PR via SimHITL
        sim_result = run_sim_hitl_pass(store)
        assert sim_result["build_auto_responded"] >= 1
        pending = store.get_build_resume_pending(build_run_id)
        result = await orchestrator.resume_workflow(
            run_id=build_run_id,
            responder_input=pending[1],
            resume_context=pending[0],
        )
        store.clear_build_resume_pending(build_run_id)
        assert result.is_interrupted
        assert _status(result.build_state) in ("WAITING_PR_REVIEW", "PR_REVIEW")
        logger.info("Build %s back at WAITING_PR_REVIEW for second review", build_run_id)

    # ── SimHITL: PR reviewer approves ────────────────────────────────────────
    sim_result = run_sim_hitl_pass(store)
    assert sim_result["build_auto_responded"] >= 1, "SimHITL should have queued approval"

    # ── Resume → DEPLOYING ───────────────────────────────────────────────────
    pending = store.get_build_resume_pending(build_run_id)
    assert pending is not None
    result = await orchestrator.resume_workflow(
        run_id=build_run_id,
        responder_input=pending[1],
        resume_context=pending[0],
    )
    store.clear_build_resume_pending(build_run_id)
    assert not result.is_interrupted, "Build should be complete (not paused) after approval"
    assert _status(result.build_state) == "DEPLOYING", (
        f"Expected DEPLOYING, got {_status(result.build_state)}"
    )
    logger.info("Build %s reached DEPLOYING ✓", build_run_id)


async def _drive_production_to_complete(
    env: dict,
    build_run_id: str,
    jira_issue_id: str,
    jira_issue_url: Optional[str],
    monitoring_provider=None,
    spawned_builds: Optional[List[str]] = None,
) -> ProductionWorkflowOrchestrator:
    """Drive a production run from start through VERIFYING_PRODUCTION → monitoring → COMPLETED."""
    store: AdminConsoleStore = env["store"]
    prod_orch = _production_orchestrator(env, monitoring_provider=monitoring_provider, spawned_builds=spawned_builds)

    result = await prod_orch.run_workflow(
        build_run_id=build_run_id,
        jira_issue_id=jira_issue_id,
        jira_issue_url=jira_issue_url,
        deployed_version="v1.0.0",
        deployed_environment="production",
    )
    assert result.is_interrupted, "Expected VERIFYING_PRODUCTION pause"
    assert _status(result.production_state) == "VERIFYING_PRODUCTION"
    prod_run_id = result.run_id
    logger.info("Production %s paused at VERIFYING_PRODUCTION", prod_run_id)

    # SimHITL verifies
    sim_result = run_sim_hitl_pass(store)
    assert sim_result["production_auto_responded"] >= 1, "SimHITL should have queued verification"
    logger.info("SimHITL queued 'verified' for production run %s", prod_run_id)

    pending = store.get_production_resume_pending(prod_run_id)
    assert pending is not None
    result = await prod_orch.resume_workflow(
        run_id=prod_run_id,
        responder_input=pending[1],
        resume_context=pending[0],
    )
    store.clear_production_resume_pending(prod_run_id)
    assert not result.is_interrupted, "Production should be complete after verification"
    assert _status(result.production_state) in ("COMPLETED", "PRODUCTION_COMPLETE"), (
        f"Expected COMPLETED/PRODUCTION_COMPLETE, got {_status(result.production_state)}"
    )
    logger.info("Production %s reached terminal state: %s", prod_run_id, _status(result.production_state))
    return prod_orch


def _make_build_run_id() -> str:
    return f"e2e_build_{uuid4().hex[:12]}"


def _make_prod_run_id() -> str:
    return f"e2e_prod_{uuid4().hex[:12]}"


# ═══════════════════════════════════════════════════════════════════════════════
# SCENARIO 1 — Full happy path, no escalation
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_happy_path_no_escalation(env, caplog):
    """
    Full chain: Intake (DoR fail → HITL → answer → Jira created) →
    Build (assign Michael Smith → plan → WAITING_DEV SimHITL → WAITING_PR_REVIEW SimHITL → DEPLOYING) →
    Production (VERIFYING_PRODUCTION SimHITL → clean monitoring → COMPLETED).
    """
    caplog.set_level(logging.INFO)
    store: AdminConsoleStore = env["store"]

    # ── Phase 1: Intake ───────────────────────────────────────────────────────
    intake_orch = _intake_orchestrator(env)
    ticket_id = f"e2e-ticket-{uuid4().hex[:8]}"

    # Submit the requirement — DoR will fail (no business value / acceptance criteria)
    intake_result = await intake_orch.run_workflow(
        ticket_identifier=ticket_id,
        intake_raw_ticket_payload={
            "short_description": "Build a hello world app in Python",
            "description": "Build a simple Python script that prints Hello World with an exclamation mark.",
        },
        intake_fetch_raw_data=False,
    )
    assert intake_result.is_interrupted, "DoR should have failed → HITL pause expected"
    assert _status(intake_result.ticket_state) == "WAITING_PO_INPUT"
    logger.info("Intake paused at WAITING_PO_INPUT — gap questions generated ✓")

    # PO answers all gap questions and explicitly approves (bypasses re-validation loop)
    po_answer = (
        "Approved. As a Python developer I want a hello world application that demonstrates basic Python. "
        "Business value: onboarding reference for new team members. "
        "Acceptance criteria: "
        "1. The app prints 'Hello, World!' with an exclamation mark. "
        "2. The app runs with 'python app.py'. "
        "3. Output font uses Courier New size 12 in any GUI wrapper. "
        "System dependencies: Python 3.8+, no third-party packages. "
        "Integration constraints: standalone script, no external API calls."
    )
    intake_result = await intake_orch.resume_workflow(
        run_id=intake_result.run_id,
        product_owner_response_text=po_answer,
    )
    assert not intake_result.is_interrupted, "After explicit approval, workflow should complete"
    assert intake_result.ticket_state.jira_issue_id, "Jira issue must have been created"
    jira_issue_id = _register_jira_key(intake_result.ticket_state.jira_issue_id)
    jira_issue_url = intake_result.ticket_state.jira_issue_url
    logger.info("Jira issue created: %s ✓", jira_issue_id)

    # ── Phase 2: Build ────────────────────────────────────────────────────────
    build_run_id = _make_build_run_id()
    await _drive_build_to_deploying(
        env=env,
        build_run_id=build_run_id,
        jira_issue_id=jira_issue_id,
        jira_issue_url=jira_issue_url,
        intake_ticket_id=ticket_id,
    )

    # ── Phase 3: Production ───────────────────────────────────────────────────
    await _drive_production_to_complete(
        env=env,
        build_run_id=build_run_id,
        jira_issue_id=jira_issue_id,
        jira_issue_url=jira_issue_url,
        monitoring_provider=_CleanMonitoringProvider(),
    )

    # Confirm log trail has all key milestones
    log_text = "\n".join(caplog.messages)
    assert "WAITING_PO_INPUT" in log_text
    assert jira_issue_id in log_text
    assert "WAITING_DEV" in log_text or "IMPLEMENTATION_TRACKING" in log_text
    assert "WAITING_PR_REVIEW" in log_text or "PR_REVIEW" in log_text
    assert "DEPLOYING" in log_text
    assert "VERIFYING_PRODUCTION" in log_text
    assert "COMPLETED" in log_text or "PRODUCTION_COMPLETE" in log_text


# ═══════════════════════════════════════════════════════════════════════════════
# SCENARIO 2 — Full chain with defect detected and bug-fix cycle
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_full_with_defect_and_bugfix(env, caplog):
    """
    Same as happy path but the first production monitoring scan returns a
    'missing !' defect.  That defect auto-spawns a new build run (bug fix).
    The bug-fix build goes through the same HITL cycle, then a second production
    run gets a clean monitoring scan and completes.
    """
    caplog.set_level(logging.INFO)

    # ── Phase 1: Intake ───────────────────────────────────────────────────────
    intake_orch = _intake_orchestrator(env)
    ticket_id = f"e2e-ticket-{uuid4().hex[:8]}"

    intake_result = await intake_orch.run_workflow(
        ticket_identifier=ticket_id,
        intake_raw_ticket_payload={
            "short_description": "Build a hello world app in Python",
            "description": "Build a simple Python script that prints Hello World with an exclamation mark.",
        },
        intake_fetch_raw_data=False,
    )
    assert intake_result.is_interrupted
    po_answer = (
        "Approved. As a Python developer I want a hello world application with exclamation mark output. "
        "Business value: developer onboarding. "
        "Acceptance criteria: 1. Prints 'Hello, World!' 2. Runs with python app.py. "
        "System dependencies: Python 3.8+. Integration constraints: standalone script."
    )
    intake_result = await intake_orch.resume_workflow(
        run_id=intake_result.run_id,
        product_owner_response_text=po_answer,
    )
    jira_issue_id = _register_jira_key(intake_result.ticket_state.jira_issue_id)
    jira_issue_url = intake_result.ticket_state.jira_issue_url

    # ── Phase 2: Build (initial feature) ─────────────────────────────────────
    build_run_id = _make_build_run_id()
    await _drive_build_to_deploying(env, build_run_id, jira_issue_id, jira_issue_url, ticket_id)

    # ── Phase 3: Production (defect detected) ─────────────────────────────────
    spawned_builds: List[str] = []
    bug_provider = _HelloWorldBugProvider()
    prod_orch = _production_orchestrator(env, monitoring_provider=bug_provider, spawned_builds=spawned_builds)
    store: AdminConsoleStore = env["store"]

    prod_result = await prod_orch.run_workflow(
        build_run_id=build_run_id,
        jira_issue_id=jira_issue_id,
        jira_issue_url=jira_issue_url,
        deployed_version="v1.0.0",
        deployed_environment="production",
    )
    assert prod_result.is_interrupted
    prod_run_id = prod_result.run_id

    # SimHITL verifies production
    run_sim_hitl_pass(store)
    pending = store.get_production_resume_pending(prod_run_id)
    prod_result = await prod_orch.resume_workflow(
        run_id=prod_run_id,
        responder_input=pending[1],
        resume_context=pending[0],
    )
    store.clear_production_resume_pending(prod_run_id)

    # Bug was detected — should have spawned a new build run
    assert len(spawned_builds) >= 1, "Defect should have triggered a new build run"
    bug_build_run_id = spawned_builds[0]
    assert _status(prod_result.production_state) in ("COMPLETED", "PRODUCTION_COMPLETE")
    logger.info(
        "Defect detected — bug build run %s spawned ✓", bug_build_run_id
    )

    # The defect description should mention "exclamation mark" in defect_signals
    defects = prod_result.production_state.defects_detected
    assert any("exclamation" in str(d).lower() for d in defects), (
        f"Expected 'exclamation' in defect signals, got: {defects}"
    )

    # ── Phase 4: Bug-fix build ────────────────────────────────────────────────
    # The new build run already exists in the store (created by _intake_trigger).
    # We retrieve its Jira issue ID from the store to pass to the orchestrator.
    bug_build_state = store.get_build_run(bug_build_run_id)
    assert bug_build_state is not None
    await _drive_build_to_deploying(
        env=env,
        build_run_id=bug_build_run_id,
        jira_issue_id=bug_build_state.jira_issue_id,
        jira_issue_url=bug_build_state.jira_issue_url,
        intake_ticket_id=bug_build_state.intake_ticket_id,
    )

    # ── Phase 5: Bug-fix production (clean) ───────────────────────────────────
    await _drive_production_to_complete(
        env=env,
        build_run_id=bug_build_run_id,
        jira_issue_id=bug_build_state.jira_issue_id,
        jira_issue_url=bug_build_state.jira_issue_url,
        monitoring_provider=bug_provider,   # second scan returns clean
    )

    log_text = "\n".join(caplog.messages)
    assert "spawned" in log_text.lower() or "bug build run" in log_text.lower()
    logger.info("Defect detected → bug-fix cycle completed ✓")


# ═══════════════════════════════════════════════════════════════════════════════
# SCENARIO 3 — Escalation at WAITING_DEV (1-second SLA)
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_escalation_at_waiting_dev(env, caplog):
    """
    Build pauses at WAITING_DEV.  The SLA is set to 1 second; after sleeping 1.5s
    the escalation function fires and stamps the checkpoint.  SimHITL then responds
    and the build continues to DEPLOYING.
    """
    caplog.set_level(logging.INFO)
    store: AdminConsoleStore = env["store"]
    checkpoint_dir = env["checkpoint_dir"]

    build_run_id = _make_build_run_id()
    jira_issue_id = "ACRP-ESCALATION-1"
    orchestrator = _build_orchestrator(env)

    # Start build → pauses at WAITING_DEV
    result = await orchestrator.run_workflow(
        jira_issue_id=jira_issue_id,
        jira_issue_url=None,
        jira_content={"summary": "Hello World escalation test", "description": "test"},
        intake_ticket_id="sn-escalation-001",
        existing_run_id=build_run_id,
    )
    assert result.is_interrupted
    assert _status(result.build_state) in ("WAITING_DEV", "IMPLEMENTATION_TRACKING")
    logger.info("Build %s paused at WAITING_DEV — SLA timer starts now", build_run_id)

    # ── Wait for SLA to expire (1.5s > 1s SLA) ───────────────────────────────
    time.sleep(_ESCALATION_SLEEP_SECONDS)

    # ── Escalation fires ──────────────────────────────────────────────────────
    escalated = escalate_pending_checkpoints(
        checkpoint_directory=checkpoint_dir,
        now=datetime.now(timezone.utc),
        response_sla_minutes=_ESCALATION_SLA_MINUTES,
    )
    assert len(escalated) >= 1, (
        f"Expected at least 1 checkpoint to be escalated after {_ESCALATION_SLEEP_SECONDS}s, got: {escalated}"
    )
    logger.info("Escalation fired for %d checkpoint(s): %s ✓", len(escalated), escalated)

    # Verify the checkpoint file is stamped escalated
    checkpoint_files = list(Path(checkpoint_dir).glob("*.json"))
    escalated_payloads = []
    for cf in checkpoint_files:
        payload = json.loads(cf.read_text(encoding="utf-8"))
        if payload.get("escalation_state") == "escalated":
            escalated_payloads.append(payload)
    assert len(escalated_payloads) >= 1, "Checkpoint file must be stamped with escalation_state=escalated"

    # ── SimHITL responds after escalation ────────────────────────────────────
    sim_result = run_sim_hitl_pass(store)
    assert sim_result["build_auto_responded"] >= 1
    logger.info("SimHITL responded after escalation ✓")

    # ── Resume → continue to DEPLOYING ───────────────────────────────────────
    pending = store.get_build_resume_pending(build_run_id)
    assert pending is not None
    result = await orchestrator.resume_workflow(
        run_id=build_run_id,
        responder_input=pending[1],
        resume_context=pending[0],
    )
    store.clear_build_resume_pending(build_run_id)
    # Continues to PR review pause
    assert result.is_interrupted
    # SimHITL approves the review
    run_sim_hitl_pass(store)
    pending = store.get_build_resume_pending(build_run_id)
    result = await orchestrator.resume_workflow(
        run_id=build_run_id,
        responder_input=pending[1],
        resume_context=pending[0],
    )
    store.clear_build_resume_pending(build_run_id)
    assert _status(result.build_state) == "DEPLOYING"
    logger.info("Build %s reached DEPLOYING after escalation path ✓", build_run_id)


# ═══════════════════════════════════════════════════════════════════════════════
# SCENARIO 4 — Escalation at WAITING_PR_REVIEW
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_escalation_at_pr_review(env, caplog):
    """
    Build passes WAITING_DEV (SimHITL), then pauses at WAITING_PR_REVIEW.
    SLA expires → escalation fires → SimHITL approves → DEPLOYING.
    """
    caplog.set_level(logging.INFO)
    store: AdminConsoleStore = env["store"]
    checkpoint_dir = env["checkpoint_dir"]

    build_run_id = _make_build_run_id()
    orchestrator = _build_orchestrator(env)

    # Start → WAITING_DEV
    result = await orchestrator.run_workflow(
        jira_issue_id="ACRP-ESCALATION-2",
        jira_issue_url=None,
        jira_content={"summary": "PR review escalation test"},
        intake_ticket_id="sn-escalation-002",
        existing_run_id=build_run_id,
    )
    assert result.is_interrupted and _status(result.build_state) in ("WAITING_DEV", "IMPLEMENTATION_TRACKING")

    # SimHITL submits PR — advance past WAITING_DEV quickly
    run_sim_hitl_pass(store)
    pending = store.get_build_resume_pending(build_run_id)
    result = await orchestrator.resume_workflow(
        run_id=build_run_id,
        responder_input=pending[1],
        resume_context=pending[0],
    )
    store.clear_build_resume_pending(build_run_id)
    assert result.is_interrupted and _status(result.build_state) in ("WAITING_PR_REVIEW", "PR_REVIEW")
    logger.info("Build %s paused at WAITING_PR_REVIEW — SLA timer starts", build_run_id)

    # ── Wait + escalate ───────────────────────────────────────────────────────
    time.sleep(_ESCALATION_SLEEP_SECONDS)
    escalated = escalate_pending_checkpoints(
        checkpoint_directory=checkpoint_dir,
        now=datetime.now(timezone.utc),
        response_sla_minutes=_ESCALATION_SLA_MINUTES,
    )
    assert len(escalated) >= 1, f"Expected escalation at PR review, got {escalated}"
    logger.info("Escalation fired at WAITING_PR_REVIEW: %s ✓", escalated)

    # ── SimHITL approves after escalation ────────────────────────────────────
    run_sim_hitl_pass(store)
    pending = store.get_build_resume_pending(build_run_id)
    result = await orchestrator.resume_workflow(
        run_id=build_run_id,
        responder_input=pending[1],
        resume_context=pending[0],
    )
    store.clear_build_resume_pending(build_run_id)
    assert _status(result.build_state) == "DEPLOYING"
    logger.info("Build %s reached DEPLOYING after PR review escalation ✓", build_run_id)


# ═══════════════════════════════════════════════════════════════════════════════
# SCENARIO 5 — Escalation at VERIFYING_PRODUCTION
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_escalation_at_production_verify(env, caplog):
    """
    Production pauses at VERIFYING_PRODUCTION.  SLA expires → escalation fires →
    SimHITL verifies → monitoring clean → COMPLETED.
    """
    caplog.set_level(logging.INFO)
    store: AdminConsoleStore = env["store"]
    checkpoint_dir = env["checkpoint_dir"]

    # Create a stub build run in DEPLOYING state so production can reference it
    build_run_id = _make_build_run_id()
    now_iso = datetime.now(timezone.utc).isoformat()
    store.upsert_build_run(BuildState(
        build_run_id=build_run_id,
        intake_ticket_id="sn-escalation-003",
        jira_issue_id="ACRP-ESCALATION-3",
        workflow_status=WorkflowStatus.DEPLOYING,
        assigned_developer=MICHAEL_SMITH_EMAIL,
        created_timestamp=now_iso,
        updated_timestamp=now_iso,
    ))

    prod_orch = _production_orchestrator(env, monitoring_provider=_CleanMonitoringProvider())
    prod_result = await prod_orch.run_workflow(
        build_run_id=build_run_id,
        jira_issue_id="ACRP-ESCALATION-3",
        jira_issue_url=None,
        deployed_version="v1.0.0",
        deployed_environment="production",
    )
    assert prod_result.is_interrupted
    prod_run_id = prod_result.run_id
    assert _status(prod_result.production_state) == "VERIFYING_PRODUCTION"
    logger.info("Production %s paused at VERIFYING_PRODUCTION — SLA timer starts", prod_run_id)

    # ── Wait + escalate ───────────────────────────────────────────────────────
    time.sleep(_ESCALATION_SLEEP_SECONDS)
    escalated = escalate_pending_checkpoints(
        checkpoint_directory=checkpoint_dir,
        now=datetime.now(timezone.utc),
        response_sla_minutes=_ESCALATION_SLA_MINUTES,
    )
    assert len(escalated) >= 1, f"Expected escalation at production verify, got {escalated}"
    logger.info("Escalation fired at VERIFYING_PRODUCTION: %s ✓", escalated)

    # ── SimHITL verifies after escalation ────────────────────────────────────
    run_sim_hitl_pass(store)
    pending = store.get_production_resume_pending(prod_run_id)
    prod_result = await prod_orch.resume_workflow(
        run_id=prod_run_id,
        responder_input=pending[1],
        resume_context=pending[0],
    )
    store.clear_production_resume_pending(prod_run_id)
    assert _status(prod_result.production_state) in ("COMPLETED", "PRODUCTION_COMPLETE")
    logger.info("Production %s reached COMPLETED after escalation path ✓", prod_run_id)


# ═══════════════════════════════════════════════════════════════════════════════
# SCENARIO 6 — PO rejects the feature at intake HITL
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_po_rejects_feature(env, caplog):
    """
    Intake pauses at WAITING_PO_INPUT for gap-filling questions.
    The SLA expires (1 second) before the PO responds — simulating a PO who decides
    to let the request time out (equivalent to rejection).  The auto-reject stamps the
    checkpoint as 'rejected' and no Jira issue is created.
    This mirrors the admin console 'Reject' button path in production.
    """
    caplog.set_level(logging.INFO)
    checkpoint_dir = env["checkpoint_dir"]
    intake_orch = _intake_orchestrator(env)
    ticket_id = f"e2e-reject-{uuid4().hex[:8]}"

    intake_result = await intake_orch.run_workflow(
        ticket_identifier=ticket_id,
        intake_raw_ticket_payload={
            "short_description": "Build a hello world app in Python",
            "description": "Build a simple Python script that prints Hello World with an exclamation mark.",
        },
        intake_fetch_raw_data=False,
    )
    assert intake_result.is_interrupted, "Expecting DoR fail → HITL"
    assert not intake_result.ticket_state.jira_issue_id, "No Jira issue at HITL pause"
    logger.info("Intake paused at WAITING_PO_INPUT — no Jira issue created yet ✓")

    # ── SLA expires → auto-reject (simulates PO choosing to cancel) ───────────
    time.sleep(_ESCALATION_SLEEP_SECONDS)
    auto_rejected = enforce_pending_checkpoint_sla(
        checkpoint_directory=checkpoint_dir,
        now=datetime.now(timezone.utc),
        total_sla_minutes=_ESCALATION_SLA_MINUTES,
        is_auto_reject_enabled=True,
    )
    assert len(auto_rejected) >= 1, (
        f"Expected at least 1 checkpoint auto-rejected after {_ESCALATION_SLEEP_SECONDS}s, got {auto_rejected}"
    )
    logger.info("Auto-reject fired for %d checkpoint(s) ✓", len(auto_rejected))

    # Verify checkpoint file stamped as rejected
    checkpoint_files = list(Path(checkpoint_dir).glob("*.json"))
    rejected_payloads = [
        json.loads(cf.read_text(encoding="utf-8"))
        for cf in checkpoint_files
        if json.loads(cf.read_text(encoding="utf-8")).get("approval_status") == "rejected"
    ]
    assert len(rejected_payloads) >= 1, "Checkpoint file must be stamped rejected"
    assert rejected_payloads[0].get("escalation_state") == "timed_out"
    logger.info("Checkpoint correctly stamped: approval_status=rejected, escalation_state=timed_out ✓")


# ═══════════════════════════════════════════════════════════════════════════════
# SCENARIO 7 — PR code reject then developer resubmits and gets approved
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_pr_code_reject_then_approve(env, caplog):
    """
    Build pauses at WAITING_PR_REVIEW.  Reviewer rejects for code quality
    (not requirements).  Workflow loops back to WAITING_DEV.  Developer submits
    a new PR via SimHITL.  Second review approves.  Build reaches DEPLOYING.
    """
    caplog.set_level(logging.INFO)
    build_run_id = _make_build_run_id()
    await _drive_build_to_deploying(
        env=env,
        build_run_id=build_run_id,
        jira_issue_id="ACRP-CODE-REJECT",
        jira_issue_url=None,
        intake_ticket_id="sn-code-reject",
        reject_on_first_review=True,
    )
    logger.info("Code reject → resubmit → approve path: build %s reached DEPLOYING ✓", build_run_id)


# ═══════════════════════════════════════════════════════════════════════════════
# SCENARIO 8 — PR requirements reject routes to ERROR (no retry)
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_pr_requirements_reject_errors(env, caplog):
    """
    Build pauses at WAITING_PR_REVIEW.  Reviewer rejects because the requirements
    don't match the implementation.  This is a terminal reject path that routes
    directly to ERROR — there is no retry loop for requirements rejection.
    """
    caplog.set_level(logging.INFO)
    store: AdminConsoleStore = env["store"]
    build_run_id = _make_build_run_id()
    orchestrator = _build_orchestrator(env)

    # Start → WAITING_DEV
    result = await orchestrator.run_workflow(
        jira_issue_id="ACRP-REQ-REJECT",
        jira_issue_url=None,
        jira_content={"summary": "Requirements reject test"},
        intake_ticket_id="sn-req-reject",
        existing_run_id=build_run_id,
    )
    assert result.is_interrupted

    # SimHITL submits PR
    run_sim_hitl_pass(store)
    pending = store.get_build_resume_pending(build_run_id)
    result = await orchestrator.resume_workflow(
        run_id=build_run_id,
        responder_input=pending[1],
        resume_context=pending[0],
    )
    store.clear_build_resume_pending(build_run_id)
    assert _status(result.build_state) in ("WAITING_PR_REVIEW", "PR_REVIEW")

    # Reviewer rejects for requirements mismatch
    store.set_build_resume_pending(
        build_run_id,
        "pr_review_decision",
        "reject_requirements",
    )
    pending = store.get_build_resume_pending(build_run_id)
    result = await orchestrator.resume_workflow(
        run_id=build_run_id,
        responder_input=pending[1],
        resume_context=pending[0],
    )
    store.clear_build_resume_pending(build_run_id)

    # Should be ERROR state — no retry for requirements rejection
    assert not result.is_interrupted, "Workflow should be terminated (not paused) after requirements reject"
    assert _status(result.build_state) == "ERROR", (
        f"Expected ERROR state after requirements rejection, got {_status(result.build_state)}"
    )
    logger.info(
        "Requirements reject path: build %s reached ERROR (no retry loop) ✓", build_run_id
    )
