"""
HITL (Human-In-The-Loop) coordinator for pausing workflows and collecting human feedback.

This module enables long-running AI workflows to pause at checkpoints, request human
validation/input, and resume with human-approved modifications. Essential for high-stakes
decisions where AI judgment alone is insufficient.
"""
import json
import os
from datetime import datetime, timezone
import logging
from typing import Any, Dict, List, Optional, Protocol
from dataclasses import dataclass, field

from admin_console_models import WorkflowStopEvent
from admin_console_store import AdminConsoleStore

logger = logging.getLogger(__name__)


class HITLNotificationAdapter(Protocol):
    """Adapter contract for emitting notifications when a workflow pauses."""

    def notify_checkpoint_created(self, checkpoint: "WorkflowCheckpoint") -> None:
        """Publish a checkpoint notification without blocking workflow progress."""


@dataclass
class WorkflowCheckpoint:
    """Represents a saved state of the workflow for pause/resume capability"""
    checkpoint_id: str
    task_name: str
    agent_role: str
    task_output: str
    timestamp: str
    requires_human_approval: bool = True
    human_feedback: str = ""
    approval_status: str = "pending"  # pending, approved, rejected, modified


@dataclass
class HITLRequest:
    """Request for human intervention in the workflow"""
    request_id: str
    request_type: str  # "approval", "feedback", "modification", "clarification"
    task_context: str
    required_decision: str
    suggested_options: List[str] = field(default_factory=list)
    deadline_description: str = ""  # e.g., "2 hours" for long-running tasks


class HITLCoordinator:
    """
    Manages human-in-the-loop workflow pausing, checkpointing, and resumption.
    
    For long-duration workflows, this coordinator:
    1. Creates checkpoints after each task
    2. Pauses for human review at strategic points
    3. Collects structured feedback
    4. Resumes with human-approved modifications
    """

    def __init__(
        self,
        checkpoint_directory: str = ".hitl_checkpoints",
        notification_adapter: HITLNotificationAdapter | None = None,
        admin_console_store: AdminConsoleStore | None = None,
    ):
        """
        Initialize HITL coordinator with checkpoint storage.

        Args:
            checkpoint_directory: Directory to store workflow checkpoints for recovery
            notification_adapter: Adapter for sending checkpoint notifications (Discord, Teams, etc.)
            admin_console_store: Store for recording stop events so the admin console execution
                log shows HITL pauses immediately, not after the first bridge poll.
        """
        self.checkpoint_directory = checkpoint_directory
        self.current_checkpoint: Optional[WorkflowCheckpoint] = None
        self.pending_human_input: Dict[str, HITLRequest] = {}
        self.notification_adapter = notification_adapter
        self.admin_console_store = admin_console_store

        # Create checkpoint directory if it doesn't exist
        os.makedirs(checkpoint_directory, exist_ok=True)

    def create_checkpoint(
        self,
        task_name: str,
        agent_role: str,
        task_output: str,
        requires_approval: bool = True
    ) -> WorkflowCheckpoint:
        """
        Create a checkpoint after task completion. Saves state for potential pause/resume.
        
        Args:
            task_name: Name of the task that just completed
            agent_role: Role of the agent that executed the task
            task_output: The output/result from the task
            requires_approval: Whether human approval is needed before proceeding
            
        Returns:
            WorkflowCheckpoint containing the saved state
        """
        # Include microseconds to prevent ID collisions on rapid-fire checkpoints.
        # Use UTC everywhere: sla_enforcement compares this timestamp against
        # datetime.now(timezone.utc), so a naive local timestamp would appear hours
        # stale and trip the SLA instantly (the cause of premature escalations).
        timestamp_str = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')
        checkpoint_id = f"{task_name}_{timestamp_str}"

        checkpoint = WorkflowCheckpoint(
            checkpoint_id=checkpoint_id,
            task_name=task_name,
            agent_role=agent_role,
            task_output=task_output,
            timestamp=datetime.now(timezone.utc).isoformat(),
            requires_human_approval=requires_approval
        )
        
        self.current_checkpoint = checkpoint
        self._save_checkpoint_to_disk(checkpoint)
        self._record_stop_event(checkpoint)
        self._notify_checkpoint_created(checkpoint)

        logger.info("Checkpoint created: %s", checkpoint_id)
        return checkpoint

    def request_human_approval(
        self,
        task_context: str,
        required_decision: str,
        options: Optional[List[str]] = None,
        deadline: str = ""
    ) -> str:
        """
        Pause the workflow and request human approval for a decision.
        
        For long-running tasks (>1 hour), this allows humans to review intermediate
        results and provide guidance before the workflow continues.
        
        Args:
            task_context: Context about what the task did
            required_decision: What decision is needed from the human
            options: List of suggested options for the human to choose from
            deadline: Estimated time before AI will proceed anyway
            
        Returns:
            Human's chosen approval/feedback/modification
        """
        request_id = f"hitl_request_{len(self.pending_human_input)}"
        
        # Create the request and save it for potential later retrieval
        hitl_request = HITLRequest(
            request_id=request_id,
            request_type="approval",
            task_context=task_context,
            required_decision=required_decision,
            suggested_options=options or [],
            deadline_description=deadline
        )
        
        self.pending_human_input[request_id] = hitl_request
        self._save_hitl_request_to_disk(hitl_request)
        
        logger.info("WORKFLOW PAUSED - HUMAN APPROVAL REQUIRED")
        logger.info("Task Context: %s", task_context)
        logger.info("Decision Needed: %s", required_decision)
        if options:
            logger.info("Suggested Options: %s", options)
        if deadline:
            logger.info("Timeline: %s", deadline)

        # Collect human input
        human_response = self._get_human_input(options)

        logger.info("Approval received: %s", human_response[:50])
        return human_response

    def _get_human_input(self, options: Optional[List[str]] = None) -> str:
        """
        Get structured human input. In production, this could be:
        - Interactive CLI prompt
        - Web form/API endpoint
        - Slack/email interaction
        - Human review dashboard
        """
        logger.info("Enter your decision/feedback (or select from options):")
        
        if options:
            try:
                choice = int(input("Select option number (or type custom feedback): "))
                if 1 <= choice <= len(options):
                    return options[choice - 1]
            except ValueError:
                pass
        
        # Allow freeform input
        human_input = input("Your feedback: ").strip()
        return human_input if human_input else "approved"

    def request_modifications(
        self,
        current_output: str,
        what_to_modify: str
    ) -> str:
        """
        Request human to suggest modifications to AI output before proceeding.
        
        Common for long workflows where intermediate outputs need adjustments
        that an AI cannot make without explicit human direction.
        """
        request_id = f"hitl_modify_{len(self.pending_human_input)}"
        
        hitl_request = HITLRequest(
            request_id=request_id,
            request_type="modification",
            task_context=f"Current output:\n{current_output[:200]}...",
            required_decision=what_to_modify
        )
        
        self.pending_human_input[request_id] = hitl_request
        self._save_hitl_request_to_disk(hitl_request)
        
        logger.info("MODIFICATION REQUEST")
        logger.info("Current Output: %s", current_output[:200])
        logger.info("Please specify modifications: %s", what_to_modify)
        
        modifications = input("\nYour modifications: ").strip()
        return modifications

    def _save_checkpoint_to_disk(self, checkpoint: WorkflowCheckpoint) -> None:
        """Save checkpoint to disk for workflow recovery"""
        filepath = os.path.join(
            self.checkpoint_directory,
            f"{checkpoint.checkpoint_id}.json"
        )
        
        checkpoint_data = {
            "checkpoint_id": checkpoint.checkpoint_id,
            "task_name": checkpoint.task_name,
            "agent_role": checkpoint.agent_role,
            "task_output": checkpoint.task_output,
            "timestamp": checkpoint.timestamp,
            "requires_human_approval": checkpoint.requires_human_approval,
            "approval_status": checkpoint.approval_status
        }
        
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(checkpoint_data, f, indent=2)

    def _record_stop_event(self, checkpoint: WorkflowCheckpoint) -> None:
        """Write a stop event to the admin console store immediately at checkpoint creation.

        Recording here — not deferred to the first bridge poll — ensures the admin console
        execution log shows the HITL pause as soon as the checkpoint fires rather than only
        after the Discord bridge has polled at least once.
        """
        if self.admin_console_store is None or not checkpoint.requires_human_approval:
            return
        try:
            checkpoint_state: dict[str, Any] = {}
            try:
                checkpoint_state = json.loads(checkpoint.task_output)
            except (json.JSONDecodeError, TypeError):
                pass

            # intake workflows set ticket_id/raw_title; build/production workflows
            # use intake_ticket_id and jira_issue_id — try all variants.
            ticket_id = str(
                checkpoint_state.get("ticket_id")
                or checkpoint_state.get("intake_ticket_id")
                or checkpoint.task_name
            ).strip()
            raw_title = str(
                checkpoint_state.get("raw_title")
                or checkpoint_state.get("jira_issue_id")
                or ""
            ).strip()
            workflow_name = f"{ticket_id} — {raw_title}" if raw_title else ticket_id

            custom_summary = checkpoint_state.get("_checkpoint_summary", "")
            stop_event = WorkflowStopEvent(
                workflow_name=workflow_name,
                stop_reason="hitl_checkpoint",
                stop_summary=(
                    custom_summary if custom_summary
                    else f"Workflow paused for Product Owner input. Checkpoint: {checkpoint.checkpoint_id}"
                ),
                checkpoint_id=checkpoint.checkpoint_id,
                stop_event_id=checkpoint.checkpoint_id,
                payload={
                    "approval_status": "pending",
                    "ticket_id": ticket_id,
                    "raw_title": raw_title,
                    "po_questions": checkpoint_state.get("po_questions", []),
                    "task_name": checkpoint.task_name,
                    "agent_role": checkpoint.agent_role,
                    # build_run_id is present for build/production checkpoints (None for intake);
                    # the Review Queue uses it to resolve a PR-review checkpoint through the build
                    # runner (resume) rather than the generic intake approve/reject flow.
                    "build_run_id": checkpoint_state.get("build_run_id"),
                },
            )
            self.admin_console_store.record_stop_event(stop_event)
            logger.info(
                "Recorded admin console stop event for HITL checkpoint %s (ticket: %s).",
                checkpoint.checkpoint_id,
                ticket_id,
            )
        except Exception as store_error:
            logger.warning(
                "Failed to record admin console stop event for checkpoint %s: %s",
                checkpoint.checkpoint_id,
                store_error,
            )

    def _notify_checkpoint_created(self, checkpoint: WorkflowCheckpoint) -> None:
        """Emit a checkpoint notification without letting adapter failures interrupt the workflow."""
        if self.notification_adapter is None or not checkpoint.requires_human_approval:
            return

        try:
            self.notification_adapter.notify_checkpoint_created(checkpoint)
        except Exception as notification_error:
            logger.warning(
                "HITL notification delivery failed for checkpoint %s: %s",
                checkpoint.checkpoint_id,
                notification_error,
            )

        # Also post clickable decision buttons (push-based reply path). A reviewer clicks Approve /
        # Reject / Verified instead of typing a reply a bot has to poll for; the click POSTs to the
        # interactions endpoint, which resumes the run. No-op for non-decision checkpoints (intake /
        # PR-URL) and when the bot token / channel aren't configured.
        self._post_decision_buttons(checkpoint)

    def _post_decision_buttons(self, checkpoint: WorkflowCheckpoint) -> None:
        """Post Approve/Reject (or Verified/Issue) buttons for a build/production decision checkpoint."""
        task_name = (checkpoint.task_name or "").lower()
        if "pr_review" in task_name:
            status = "WAITING_PR_REVIEW"
        elif "production" in task_name and "verif" in task_name:
            status = "VERIFYING_PRODUCTION"
        else:
            return  # WAITING_DEV (PR URL) and intake free-text need a modal, not buttons

        bot_token = (
            os.getenv("DBAI_TESTBOT")
            or os.getenv("DISCORD_TEST_BOT_TOKEN")
            or os.getenv("DISCORD_BOT_TOKEN")
            or ""
        ).strip()
        channel_id = os.getenv("DISCORD_CHANNEL_ID", "").strip()
        if not bot_token or not channel_id:
            return

        try:
            from discord_hitl_buttons import post_checkpoint_buttons

            content = (
                f"**Decision needed** — {checkpoint.task_name}\n"
                f"Pick an option below. (checkpoint `{checkpoint.checkpoint_id}`)"
            )
            posted = post_checkpoint_buttons(
                bot_token, channel_id, content, checkpoint.checkpoint_id, status
            )
            if posted:
                logger.info("Posted HITL decision buttons for checkpoint %s", checkpoint.checkpoint_id)
        except Exception as button_error:
            logger.warning(
                "Failed to post HITL buttons for checkpoint %s: %s",
                checkpoint.checkpoint_id,
                button_error,
            )

    def _save_hitl_request_to_disk(self, hitl_request: HITLRequest) -> None:
        """Save human request to disk for audit trail"""
        filepath = os.path.join(
            self.checkpoint_directory,
            f"{hitl_request.request_id}.json"
        )
        
        request_data = {
            "request_id": hitl_request.request_id,
            "request_type": hitl_request.request_type,
            "task_context": hitl_request.task_context,
            "required_decision": hitl_request.required_decision,
            "suggested_options": hitl_request.suggested_options,
            "deadline_description": hitl_request.deadline_description,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(request_data, f, indent=2)

    def load_checkpoint(self, checkpoint_id: str) -> Optional[WorkflowCheckpoint]:
        """Load a checkpoint from disk to resume a paused workflow"""
        filepath = os.path.join(
            self.checkpoint_directory,
            f"{checkpoint_id}.json"
        )
        
        if not os.path.exists(filepath):
            logger.warning("Checkpoint not found: %s", checkpoint_id)
            return None
        
        with open(filepath, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        checkpoint = WorkflowCheckpoint(
            checkpoint_id=data['checkpoint_id'],
            task_name=data['task_name'],
            agent_role=data['agent_role'],
            task_output=data['task_output'],
            timestamp=data['timestamp'],
            requires_human_approval=data['requires_human_approval'],
            approval_status=data['approval_status']
        )
        
        logger.info("Checkpoint loaded: %s", checkpoint_id)
        return checkpoint

    def list_checkpoints(self) -> List[str]:
        """List all available checkpoints for recovery"""
        if not os.path.exists(self.checkpoint_directory):
            return []
        
        checkpoints = [
            f[:-5] for f in os.listdir(self.checkpoint_directory)
            if f.endswith('.json') and f.startswith('hitl_') is False
        ]
        return sorted(checkpoints)
