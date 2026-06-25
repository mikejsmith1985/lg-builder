"""
Standalone tests for HITL coordinator - tests core checkpoint functionality
in isolation. These tests verify the HITL system works independently of any
orchestration layer.
"""
import os
import json
import tempfile
import unittest
from hitl_coordinator import HITLCoordinator, WorkflowCheckpoint, HITLRequest


class TestHITLCoordinatorStandalone(unittest.TestCase):
    """Tests for HITL checkpoint and approval system - no orchestrator required"""

    def setUp(self):
        """Create temporary checkpoint directory for each test"""
        self.temp_dir = tempfile.mkdtemp()
        self.coordinator = HITLCoordinator(checkpoint_directory=self.temp_dir)

    def tearDown(self):
        """Clean up temporary files"""
        import shutil
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_hitl_coordinator_initialization(self):
        """Verify HITL coordinator initializes properly"""
        self.assertIsNotNone(self.coordinator)
        self.assertEqual(
            self.coordinator.checkpoint_directory,
            self.temp_dir
        )
        self.assertEqual(len(self.coordinator.pending_human_input), 0)

    def test_create_checkpoint_successfully(self):
        """Verify checkpoint creation with all required fields"""
        checkpoint = self.coordinator.create_checkpoint(
            task_name="architecture_design",
            agent_role="Software Architect",
            task_output="High-level system architecture...",
            requires_approval=True
        )
        
        self.assertEqual(checkpoint.task_name, "architecture_design")
        self.assertEqual(checkpoint.agent_role, "Software Architect")
        self.assertEqual(checkpoint.approval_status, "pending")
        self.assertTrue(checkpoint.requires_human_approval)
        self.assertIn("architecture_design", checkpoint.checkpoint_id)

    def test_create_checkpoint_notifies_pluggable_adapter(self):
        """Verify the coordinator can emit checkpoint notifications through an adapter."""
        adapter = RecordingNotificationAdapter()
        coordinator = HITLCoordinator(
            checkpoint_directory=self.temp_dir,
            notification_adapter=adapter,
        )

        checkpoint = coordinator.create_checkpoint(
            task_name="architecture_design",
            agent_role="Software Architect",
            task_output="High-level system architecture...",
            requires_approval=True,
        )

        self.assertEqual(len(adapter.notifications), 1)
        self.assertEqual(adapter.notifications[0].checkpoint_id, checkpoint.checkpoint_id)

    def test_checkpoint_creation_survives_notification_adapter_failure(self):
        """Verify notification failures do not block checkpoint persistence."""
        adapter = FailingNotificationAdapter()
        coordinator = HITLCoordinator(
            checkpoint_directory=self.temp_dir,
            notification_adapter=adapter,
        )

        checkpoint = coordinator.create_checkpoint(
            task_name="implementation",
            agent_role="Developer",
            task_output="Implementation output",
            requires_approval=True,
        )

        checkpoint_file = os.path.join(
            self.temp_dir,
            f"{checkpoint.checkpoint_id}.json",
        )
        self.assertTrue(os.path.exists(checkpoint_file))

    def test_checkpoint_persisted_to_disk(self):
        """Verify checkpoint is saved to disk for recovery"""
        checkpoint = self.coordinator.create_checkpoint(
            task_name="implementation",
            agent_role="Senior Developer",
            task_output="Implementation plan details",
            requires_approval=True
        )
        
        # Verify file exists on disk
        checkpoint_file = os.path.join(
            self.temp_dir,
            f"{checkpoint.checkpoint_id}.json"
        )
        self.assertTrue(os.path.exists(checkpoint_file))
        
        # Verify file contains correct data
        with open(checkpoint_file, 'r') as f:
            data = json.load(f)
        
        self.assertEqual(data['task_name'], "implementation")
        self.assertEqual(data['agent_role'], "Senior Developer")
        self.assertEqual(data['approval_status'], "pending")

    def test_checkpoint_contains_timestamp(self):
        """Verify checkpoint includes ISO timestamp for audit"""
        checkpoint = self.coordinator.create_checkpoint(
            task_name="test_task",
            agent_role="Test Agent",
            task_output="Test output"
        )
        
        # Verify timestamp exists and is ISO format
        self.assertIsNotNone(checkpoint.timestamp)
        self.assertIn("T", checkpoint.timestamp)  # ISO format marker
        
        # Verify it's in the saved file
        checkpoint_file = os.path.join(
            self.temp_dir,
            f"{checkpoint.checkpoint_id}.json"
        )
        with open(checkpoint_file, 'r') as f:
            data = json.load(f)
        self.assertEqual(data['timestamp'], checkpoint.timestamp)

    def test_load_checkpoint_from_disk(self):
        """Verify checkpoint recovery from saved state"""
        # Create and save checkpoint
        saved_checkpoint = self.coordinator.create_checkpoint(
            task_name="review",
            agent_role="Code Reviewer",
            task_output="Review findings: 3 issues found",
            requires_approval=False
        )
        
        # Create new coordinator instance with same directory
        new_coordinator = HITLCoordinator(checkpoint_directory=self.temp_dir)
        
        # Load checkpoint
        loaded_checkpoint = new_coordinator.load_checkpoint(
            saved_checkpoint.checkpoint_id
        )
        
        self.assertIsNotNone(loaded_checkpoint)
        self.assertEqual(loaded_checkpoint.task_name, "review")
        self.assertEqual(loaded_checkpoint.agent_role, "Code Reviewer")
        self.assertEqual(
            loaded_checkpoint.task_output,
            "Review findings: 3 issues found"
        )
        self.assertFalse(loaded_checkpoint.requires_human_approval)

    def test_load_nonexistent_checkpoint_returns_none(self):
        """Verify graceful handling of missing checkpoint"""
        result = self.coordinator.load_checkpoint("nonexistent_checkpoint_id")
        self.assertIsNone(result)

    def test_list_available_checkpoints(self):
        """Verify listing of all saved checkpoints"""
        # Create multiple checkpoints
        cp1 = self.coordinator.create_checkpoint("task1", "Agent1", "output1")
        cp2 = self.coordinator.create_checkpoint("task2", "Agent2", "output2")
        cp3 = self.coordinator.create_checkpoint("task3", "Agent3", "output3")
        
        checkpoints = self.coordinator.list_checkpoints()
        
        self.assertEqual(len(checkpoints), 3)
        
        # Verify checkpoint IDs are in the list
        checkpoint_ids = [c for c in checkpoints]
        self.assertIn(cp1.checkpoint_id, checkpoint_ids)
        self.assertIn(cp2.checkpoint_id, checkpoint_ids)
        self.assertIn(cp3.checkpoint_id, checkpoint_ids)

    def test_hitl_request_persisted_for_audit(self):
        """Verify HITL requests are saved for compliance/audit trail"""
        request_id = "test_request_audit"
        hitl_request = HITLRequest(
            request_id=request_id,
            request_type="approval",
            task_context="Architecture design complete",
            required_decision="Should we proceed with implementation?",
            suggested_options=["Yes, proceed", "No, modify first"],
            deadline_description="Expires in 1 hour"
        )
        
        # Save request
        self.coordinator._save_hitl_request_to_disk(hitl_request)
        
        # Verify file exists
        request_file = os.path.join(self.temp_dir, f"{request_id}.json")
        self.assertTrue(os.path.exists(request_file))
        
        # Verify content
        with open(request_file, 'r') as f:
            data = json.load(f)
        
        self.assertEqual(data['request_id'], request_id)
        self.assertEqual(data['request_type'], "approval")
        self.assertEqual(
            data['required_decision'],
            "Should we proceed with implementation?"
        )
        self.assertIn("Yes, proceed", data['suggested_options'])

    def test_checkpoint_directory_created_if_missing(self):
        """Verify checkpoint directory is auto-created"""
        new_dir = os.path.join(self.temp_dir, "new_checkpoints")
        self.assertFalse(os.path.exists(new_dir))
        
        coordinator = HITLCoordinator(checkpoint_directory=new_dir)
        
        # Directory should be created
        self.assertTrue(os.path.exists(new_dir))

    def test_checkpoint_approval_status_tracking(self):
        """Verify approval status is properly tracked"""
        checkpoint = self.coordinator.create_checkpoint(
            task_name="test",
            agent_role="Agent",
            task_output="Output",
            requires_approval=True
        )
        
        # Initial status should be pending
        self.assertEqual(checkpoint.approval_status, "pending")
        
        # Save and reload to verify persistence
        checkpoint.approval_status = "approved"
        self.coordinator._save_checkpoint_to_disk(checkpoint)
        
        loaded = self.coordinator.load_checkpoint(checkpoint.checkpoint_id)
        self.assertEqual(loaded.approval_status, "approved")

    def test_multiple_checkpoints_no_collision(self):
        """Verify multiple checkpoints don't overwrite each other"""
        cp1 = self.coordinator.create_checkpoint(
            "task1",
            "Agent1",
            "Output for task 1"
        )
        cp2 = self.coordinator.create_checkpoint(
            "task1",  # Same task name
            "Agent1",
            "Output for task 1 - second run"
        )
        
        # IDs should be different (includes timestamp)
        self.assertNotEqual(cp1.checkpoint_id, cp2.checkpoint_id)
        
        # Both should load correctly
        loaded1 = self.coordinator.load_checkpoint(cp1.checkpoint_id)
        loaded2 = self.coordinator.load_checkpoint(cp2.checkpoint_id)
        
        self.assertEqual(loaded1.task_output, "Output for task 1")
        self.assertEqual(loaded2.task_output, "Output for task 1 - second run")

    def test_checkpoint_with_long_output(self):
        """Verify checkpoints handle large output correctly"""
        large_output = "X" * 10000  # 10KB output
        
        checkpoint = self.coordinator.create_checkpoint(
            "large_task",
            "Agent",
            large_output
        )
        
        loaded = self.coordinator.load_checkpoint(checkpoint.checkpoint_id)
        self.assertEqual(loaded.task_output, large_output)
        self.assertEqual(len(loaded.task_output), 10000)

    def test_checkpoint_preserves_special_characters(self):
        """Verify checkpoints handle special characters in output"""
        special_output = '''
        Complex output with:
        - JSON: {"key": "value", "emoji": "🚀"}
        - Unicode: café, 日本語
        - Newlines and\ttabs
        - Quotes: "single" and 'double'
        - Escapes: backslash \\ forward /
        '''
        
        checkpoint = self.coordinator.create_checkpoint(
            "special_task",
            "Agent",
            special_output
        )
        
        loaded = self.coordinator.load_checkpoint(checkpoint.checkpoint_id)
        self.assertEqual(loaded.task_output, special_output)

    def test_workflow_checkpoint_dataclass(self):
        """Verify WorkflowCheckpoint dataclass works correctly"""
        checkpoint = WorkflowCheckpoint(
            checkpoint_id="test_123",
            task_name="test_task",
            agent_role="Test Agent",
            task_output="Test output",
            timestamp="2024-05-24T16:00:00",
            requires_human_approval=True,
            approval_status="pending"
        )
        
        self.assertEqual(checkpoint.checkpoint_id, "test_123")
        self.assertTrue(checkpoint.requires_human_approval)
        self.assertEqual(checkpoint.approval_status, "pending")

    def test_hitl_request_dataclass_with_defaults(self):
        """Verify HITLRequest dataclass defaults work"""
        request = HITLRequest(
            request_id="req_001",
            request_type="approval",
            task_context="Context",
            required_decision="What to do?"
        )
        
        # Defaults should be set
        self.assertEqual(request.suggested_options, [])
        self.assertEqual(request.deadline_description, "")


class TestCheckpointRecoveryScenario(unittest.TestCase):
    """Integration-style tests for checkpoint recovery scenarios"""

    def setUp(self):
        """Set up for integration tests"""
        self.temp_dir = tempfile.mkdtemp()

    def tearDown(self):
        """Clean up"""
        import shutil
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_multi_checkpoint_recovery_sequence(self):
        """
        Simulate real workflow:
        1. Create multiple checkpoints (Architect, Developer, Reviewer)
        2. Simulate failure after step 2
        3. Recover from checkpoint 2
        """
        coordinator = HITLCoordinator(checkpoint_directory=self.temp_dir)
        
        # Simulate 3-agent workflow
        cp1 = coordinator.create_checkpoint(
            "architecture",
            "Architect",
            "Architecture design complete"
        )
        
        cp2 = coordinator.create_checkpoint(
            "implementation",
            "Developer",
            "Implementation plan complete"
        )
        
        cp3 = coordinator.create_checkpoint(
            "review",
            "Reviewer",
            "Review complete"
        )
        
        # All 3 should exist
        all_checkpoints = coordinator.list_checkpoints()
        self.assertEqual(len(all_checkpoints), 3)
        
        # Simulate recovery: create new coordinator and verify we can reload
        new_coordinator = HITLCoordinator(checkpoint_directory=self.temp_dir)
        recovered_checkpoints = new_coordinator.list_checkpoints()
        self.assertEqual(len(recovered_checkpoints), 3)
        
        # Verify we can load checkpoint 2 and continue from there
        cp2_recovered = new_coordinator.load_checkpoint(cp2.checkpoint_id)
        self.assertEqual(cp2_recovered.agent_role, "Developer")
        self.assertEqual(
            cp2_recovered.task_output,
            "Implementation plan complete"
        )


class RecordingNotificationAdapter:
    """Test adapter that records delivered checkpoint notifications."""

    def __init__(self):
        self.notifications = []

    def notify_checkpoint_created(self, checkpoint: WorkflowCheckpoint) -> None:
        self.notifications.append(checkpoint)


class FailingNotificationAdapter:
    """Test adapter that simulates a notification delivery failure."""

    def notify_checkpoint_created(self, checkpoint: WorkflowCheckpoint) -> None:
        del checkpoint
        raise RuntimeError("Notification delivery failed")


if __name__ == "__main__":
    unittest.main(verbosity=2)


# ── Admin console stop-event recording ───────────────────────────────────────

class _InMemoryAdminConsoleStore:
    """Lightweight in-memory store that captures recorded stop events."""

    def __init__(self):
        self.recorded_events: list = []

    def record_stop_event(self, stop_event) -> None:
        self.recorded_events.append(stop_event)

    def resolve_stop_event(self, stop_event_id: str) -> None:
        pass


def test_create_checkpoint_records_stop_event_immediately():
    """GIVEN admin_console_store WHEN checkpoint created THEN stop event is written at once."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        store = _InMemoryAdminConsoleStore()
        coordinator = HITLCoordinator(
            checkpoint_directory=tmp_dir,
            notification_adapter=RecordingNotificationAdapter(),
            admin_console_store=store,
        )

        ticket_state = json.dumps({
            "ticket_id": "INC-STOP-001",
            "raw_title": "Enable Slack expense approvals",
            "po_questions": ["What is the approval limit?", "Which managers are in scope?"],
        })

        checkpoint = coordinator.create_checkpoint(
            task_name="waiting_po_input",
            agent_role="LangGraphOrchestrator",
            task_output=ticket_state,
            requires_approval=True,
        )

        assert len(store.recorded_events) == 1
        event = store.recorded_events[0]
        assert event.checkpoint_id == checkpoint.checkpoint_id
        assert "INC-STOP-001" in event.workflow_name
        assert "Enable Slack expense approvals" in event.workflow_name
        assert event.requires_response is True
        assert event.payload["approval_status"] == "pending"
        assert "What is the approval limit?" in event.payload["po_questions"]


def test_create_checkpoint_without_store_raises_no_error():
    """GIVEN no admin_console_store WHEN checkpoint created THEN no exception is raised."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        coordinator = HITLCoordinator(
            checkpoint_directory=tmp_dir,
            admin_console_store=None,
        )
        checkpoint = coordinator.create_checkpoint(
            task_name="waiting_po_input",
            agent_role="LangGraphOrchestrator",
            task_output=json.dumps({"ticket_id": "INC-NO-STORE"}),
            requires_approval=True,
        )
        assert checkpoint.checkpoint_id.startswith("waiting_po_input_")


def test_create_checkpoint_skips_stop_event_when_approval_not_required():
    """GIVEN requires_approval=False WHEN checkpoint created THEN no stop event is written."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        store = _InMemoryAdminConsoleStore()
        coordinator = HITLCoordinator(
            checkpoint_directory=tmp_dir,
            admin_console_store=store,
        )
        coordinator.create_checkpoint(
            task_name="intermediate_step",
            agent_role="IntakeAgent",
            task_output=json.dumps({"ticket_id": "INC-NA"}),
            requires_approval=False,
        )
        assert len(store.recorded_events) == 0


def test_create_checkpoint_handles_malformed_task_output_gracefully():
    """GIVEN invalid JSON in task_output WHEN checkpoint created THEN stop event still written."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        store = _InMemoryAdminConsoleStore()
        coordinator = HITLCoordinator(
            checkpoint_directory=tmp_dir,
            admin_console_store=store,
        )
        coordinator.create_checkpoint(
            task_name="waiting_po_input",
            agent_role="LangGraphOrchestrator",
            task_output="not valid json {{{{",
            requires_approval=True,
        )
        assert len(store.recorded_events) == 1


def test_create_checkpoint_handles_store_write_failure_gracefully():
    """GIVEN a store that raises WHEN checkpoint created THEN checkpoint is still returned."""
    class _FailingStore:
        def record_stop_event(self, stop_event) -> None:
            raise RuntimeError("DB write failed")

    with tempfile.TemporaryDirectory() as tmp_dir:
        coordinator = HITLCoordinator(
            checkpoint_directory=tmp_dir,
            admin_console_store=_FailingStore(),
        )
        checkpoint = coordinator.create_checkpoint(
            task_name="waiting_po_input",
            agent_role="LangGraphOrchestrator",
            task_output=json.dumps({"ticket_id": "INC-FAIL"}),
            requires_approval=True,
        )
        assert checkpoint is not None


def test_build_checkpoint_records_build_run_id_in_stop_event_payload():
    """GIVEN a build PR-review checkpoint THEN its stop event payload carries build_run_id and
    task_name, so the Review Queue can resolve it through the build runner (A4)."""
    import json as _json
    import tempfile

    from admin_console_store import AdminConsoleStore
    from hitl_coordinator import HITLCoordinator

    with tempfile.TemporaryDirectory() as temporary_directory:
        store = AdminConsoleStore(database_path=f"{temporary_directory}/admin.sqlite3")
        coordinator = HITLCoordinator(
            checkpoint_directory=f"{temporary_directory}/checkpoints", admin_console_store=store
        )
        coordinator.create_checkpoint(
            task_name="build_waiting_pr_review",
            agent_role="BuildWorkflowOrchestrator",
            task_output=_json.dumps(
                {"build_run_id": "build_run_42", "intake_ticket_id": "INC0010082", "jira_issue_id": "SBRO-28"}
            ),
            requires_approval=True,
        )

        pending_events = store.list_pending_stop_events()
        assert len(pending_events) == 1
        assert pending_events[0].payload["build_run_id"] == "build_run_42"
        assert pending_events[0].payload["task_name"] == "build_waiting_pr_review"
