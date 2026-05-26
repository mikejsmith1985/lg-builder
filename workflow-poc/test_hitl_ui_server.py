"""
Tests for HITL UI Server module (TDD approach).

This test suite verifies checkpoint monitoring, approval submission, and atomic file operations
for the Human-In-The-Loop Terminal User Interface backend server.
"""
import json
import os
import tempfile
import time
from datetime import datetime
from pathlib import Path
import pytest

from hitl_ui_server import (
    HITLApprovalRequest,
    HITLDecision,
    HITLUIServer,
)


class TestHITLApprovalRequest:
    """Test the HITLApprovalRequest dataclass structure and behavior"""

    def test_approval_request_creation(self):
        """HITLApprovalRequest should store all checkpoint metadata for UI rendering"""
        current_timestamp = datetime.now()
        approval_request = HITLApprovalRequest(
            checkpoint_id="ckpt_001",
            agent_role="Gap Analyst",
            task_name="Analyze ticket completeness",
            task_output="Found 3 missing fields: priority, component, severity",
            created_at=current_timestamp,
            requires_approval=True,
            current_status="pending",
        )

        assert approval_request.checkpoint_id == "ckpt_001"
        assert approval_request.agent_role == "Gap Analyst"
        assert approval_request.task_name == "Analyze ticket completeness"
        assert "3 missing fields" in approval_request.task_output
        assert approval_request.created_at == current_timestamp
        assert approval_request.requires_approval is True
        assert approval_request.current_status == "pending"


class TestHITLDecisionEnum:
    """Test HITLDecision enum values match expected approval actions"""

    def test_decision_enum_values(self):
        """HITLDecision must provide approve/reject/modify options for TUI"""
        assert HITLDecision.APPROVE.value == "approve"
        assert HITLDecision.REJECT.value == "reject"
        assert HITLDecision.MODIFY.value == "modify"


class TestHITLUIServerInitialization:
    """Test server initialization and directory setup"""

    def test_server_creates_checkpoint_directory_if_not_exists(self):
        """HITLUIServer should create checkpoint directory on init if missing"""
        with tempfile.TemporaryDirectory() as temp_directory:
            checkpoint_directory = os.path.join(temp_directory, "test_checkpoints")
            assert not os.path.exists(checkpoint_directory)

            server = HITLUIServer(checkpoint_dir=checkpoint_directory)

            assert os.path.exists(checkpoint_directory)
            assert os.path.isdir(checkpoint_directory)


class TestGetPendingApprovals:
    """Test scanning checkpoint directory for pending approvals"""

    def test_get_pending_approvals_scans_checkpoint_dir(self):
        """get_pending_approvals should return all checkpoints with status='pending'"""
        with tempfile.TemporaryDirectory() as temp_directory:
            server = HITLUIServer(checkpoint_dir=temp_directory)

            # Create a pending checkpoint JSON file
            checkpoint_data = {
                "checkpoint_id": "ckpt_001",
                "agent_role": "Gap Analyst",
                "task_name": "Validate ticket",
                "task_output": "Ticket is incomplete",
                "timestamp": datetime.now().isoformat(),
                "requires_human_approval": True,
                "approval_status": "pending",
            }
            checkpoint_path = os.path.join(temp_directory, "ckpt_001.json")
            with open(checkpoint_path, "w") as checkpoint_file:
                json.dump(checkpoint_data, checkpoint_file)

            pending_approvals = server.get_pending_approvals()

            assert len(pending_approvals) == 1
            assert pending_approvals[0].checkpoint_id == "ckpt_001"
            assert pending_approvals[0].agent_role == "Gap Analyst"
            assert pending_approvals[0].current_status == "pending"

    def test_get_pending_approvals_ignores_approved(self):
        """get_pending_approvals should NOT return checkpoints with status='approved'"""
        with tempfile.TemporaryDirectory() as temp_directory:
            server = HITLUIServer(checkpoint_dir=temp_directory)

            # Create approved checkpoint
            approved_checkpoint = {
                "checkpoint_id": "ckpt_approved",
                "agent_role": "Validator",
                "task_name": "Validation",
                "task_output": "OK",
                "timestamp": datetime.now().isoformat(),
                "approval_status": "approved",
            }
            approved_path = os.path.join(temp_directory, "ckpt_approved.json")
            with open(approved_path, "w") as checkpoint_file:
                json.dump(approved_checkpoint, checkpoint_file)

            # Create pending checkpoint
            pending_checkpoint = {
                "checkpoint_id": "ckpt_pending",
                "agent_role": "Analyst",
                "task_name": "Analysis",
                "task_output": "Result",
                "timestamp": datetime.now().isoformat(),
                "approval_status": "pending",
            }
            pending_path = os.path.join(temp_directory, "ckpt_pending.json")
            with open(pending_path, "w") as checkpoint_file:
                json.dump(pending_checkpoint, checkpoint_file)

            pending_approvals = server.get_pending_approvals()

            # Should only return the pending one
            assert len(pending_approvals) == 1
            assert pending_approvals[0].checkpoint_id == "ckpt_pending"

    def test_get_pending_approvals_empty_when_no_checkpoints(self):
        """get_pending_approvals should return empty list when checkpoint directory is empty"""
        with tempfile.TemporaryDirectory() as temp_directory:
            server = HITLUIServer(checkpoint_dir=temp_directory)

            pending_approvals = server.get_pending_approvals()

            assert pending_approvals == []


class TestSubmitApproval:
    """Test approval submission with atomic file writes"""

    def test_submit_approval_updates_checkpoint_status(self):
        """submit_approval should write decision and notes to checkpoint JSON"""
        with tempfile.TemporaryDirectory() as temp_directory:
            server = HITLUIServer(checkpoint_dir=temp_directory)

            # Create initial pending checkpoint
            checkpoint_data = {
                "checkpoint_id": "ckpt_001",
                "agent_role": "Analyst",
                "task_name": "Task",
                "task_output": "Output",
                "timestamp": datetime.now().isoformat(),
                "approval_status": "pending",
            }
            checkpoint_path = os.path.join(temp_directory, "ckpt_001.json")
            with open(checkpoint_path, "w") as checkpoint_file:
                json.dump(checkpoint_data, checkpoint_file)

            # Submit approval
            result = server.submit_approval(
                checkpoint_id="ckpt_001",
                decision=HITLDecision.APPROVE,
                notes="Looks good to proceed",
            )

            assert result is True

            # Verify checkpoint was updated
            with open(checkpoint_path, "r") as checkpoint_file:
                updated_data = json.load(checkpoint_file)

            assert updated_data["approval_status"] == "approved"
            assert updated_data["approval_decision"] == "approve"
            assert updated_data["approval_notes"] == "Looks good to proceed"
            assert "approved_at" in updated_data

    def test_submit_approval_atomic_write(self):
        """submit_approval must use atomic write pattern (temp file → rename) to prevent corruption"""
        with tempfile.TemporaryDirectory() as temp_directory:
            server = HITLUIServer(checkpoint_dir=temp_directory)

            # Create checkpoint
            checkpoint_data = {
                "checkpoint_id": "ckpt_atomic",
                "approval_status": "pending",
            }
            checkpoint_path = os.path.join(temp_directory, "ckpt_atomic.json")
            with open(checkpoint_path, "w") as checkpoint_file:
                json.dump(checkpoint_data, checkpoint_file)

            # Submit approval - should use .tmp file internally
            server.submit_approval(
                checkpoint_id="ckpt_atomic",
                decision=HITLDecision.APPROVE,
                notes="Test atomic write",
            )

            # After atomic write completes, .tmp file should NOT exist
            temp_file_pattern = os.path.join(temp_directory, "ckpt_atomic.json.tmp")
            assert not os.path.exists(temp_file_pattern)

            # But main file should exist and be valid JSON
            assert os.path.exists(checkpoint_path)
            with open(checkpoint_path, "r") as checkpoint_file:
                data = json.load(checkpoint_file)
            assert data["approval_status"] == "approved"

    def test_submit_approval_returns_false_if_checkpoint_not_found(self):
        """submit_approval should return False when checkpoint ID does not exist"""
        with tempfile.TemporaryDirectory() as temp_directory:
            server = HITLUIServer(checkpoint_dir=temp_directory)

            result = server.submit_approval(
                checkpoint_id="nonexistent_checkpoint",
                decision=HITLDecision.APPROVE,
                notes="This should fail",
            )

            assert result is False

    def test_submit_approval_records_timestamp(self):
        """submit_approval must record when the approval was submitted (approved_at field)"""
        with tempfile.TemporaryDirectory() as temp_directory:
            server = HITLUIServer(checkpoint_dir=temp_directory)

            checkpoint_data = {
                "checkpoint_id": "ckpt_timestamp",
                "approval_status": "pending",
            }
            checkpoint_path = os.path.join(temp_directory, "ckpt_timestamp.json")
            with open(checkpoint_path, "w") as checkpoint_file:
                json.dump(checkpoint_data, checkpoint_file)

            time_before_approval = datetime.now()
            server.submit_approval(
                checkpoint_id="ckpt_timestamp",
                decision=HITLDecision.REJECT,
                notes="",
            )
            time_after_approval = datetime.now()

            with open(checkpoint_path, "r") as checkpoint_file:
                updated_data = json.load(checkpoint_file)

            assert "approved_at" in updated_data
            approved_timestamp = datetime.fromisoformat(updated_data["approved_at"])
            assert time_before_approval <= approved_timestamp <= time_after_approval

    def test_submit_approval_records_notes(self):
        """submit_approval should store human notes in the checkpoint for audit trail"""
        with tempfile.TemporaryDirectory() as temp_directory:
            server = HITLUIServer(checkpoint_dir=temp_directory)

            checkpoint_data = {
                "checkpoint_id": "ckpt_notes",
                "approval_status": "pending",
            }
            checkpoint_path = os.path.join(temp_directory, "ckpt_notes.json")
            with open(checkpoint_path, "w") as checkpoint_file:
                json.dump(checkpoint_data, checkpoint_file)

            server.submit_approval(
                checkpoint_id="ckpt_notes",
                decision=HITLDecision.MODIFY,
                notes="Please add severity field before proceeding",
            )

            with open(checkpoint_path, "r") as checkpoint_file:
                updated_data = json.load(checkpoint_file)

            assert updated_data["approval_notes"] == "Please add severity field before proceeding"


class TestGetApprovalHistory:
    """Test retrieval of approval history for audit and review"""

    def test_get_approval_history_returns_recent(self):
        """get_approval_history should return approved + rejected checkpoints ordered by timestamp"""
        with tempfile.TemporaryDirectory() as temp_directory:
            server = HITLUIServer(checkpoint_dir=temp_directory)

            # Create multiple checkpoints with different statuses
            for index, status in enumerate(["approved", "rejected", "approved", "pending"]):
                checkpoint_data = {
                    "checkpoint_id": f"ckpt_{index}",
                    "approval_status": status,
                    "timestamp": datetime.now().isoformat(),
                }
                checkpoint_path = os.path.join(temp_directory, f"ckpt_{index}.json")
                with open(checkpoint_path, "w") as checkpoint_file:
                    json.dump(checkpoint_data, checkpoint_file)
                time.sleep(0.01)  # Ensure different timestamps

            approval_history = server.get_approval_history()

            # Should return 3 items (2 approved + 1 rejected, excluding pending)
            assert len(approval_history) == 3
            # Should be ordered newest first
            statuses = [item.current_status for item in approval_history]
            assert "pending" not in statuses

    def test_get_approval_history_limits_results(self):
        """get_approval_history should respect the limit parameter"""
        with tempfile.TemporaryDirectory() as temp_directory:
            server = HITLUIServer(checkpoint_dir=temp_directory)

            # Create 10 approved checkpoints
            for index in range(10):
                checkpoint_data = {
                    "checkpoint_id": f"ckpt_{index}",
                    "approval_status": "approved",
                    "timestamp": datetime.now().isoformat(),
                }
                checkpoint_path = os.path.join(temp_directory, f"ckpt_{index}.json")
                with open(checkpoint_path, "w") as checkpoint_file:
                    json.dump(checkpoint_data, checkpoint_file)

            approval_history = server.get_approval_history(limit=5)

            assert len(approval_history) == 5

    def test_get_approval_history_excludes_pending(self):
        """get_approval_history should NOT include pending checkpoints (only finalized decisions)"""
        with tempfile.TemporaryDirectory() as temp_directory:
            server = HITLUIServer(checkpoint_dir=temp_directory)

            # Create mix of statuses
            for index, status in enumerate(["pending", "pending", "approved"]):
                checkpoint_data = {
                    "checkpoint_id": f"ckpt_{index}",
                    "approval_status": status,
                    "timestamp": datetime.now().isoformat(),
                }
                checkpoint_path = os.path.join(temp_directory, f"ckpt_{index}.json")
                with open(checkpoint_path, "w") as checkpoint_file:
                    json.dump(checkpoint_data, checkpoint_file)

            approval_history = server.get_approval_history()

            assert len(approval_history) == 1
            assert all(item.current_status != "pending" for item in approval_history)

    def test_get_approval_history_sorts_by_timestamp(self):
        """get_approval_history must return results sorted by timestamp descending (newest first)"""
        with tempfile.TemporaryDirectory() as temp_directory:
            server = HITLUIServer(checkpoint_dir=temp_directory)

            # Create checkpoints with explicit timestamps
            timestamps = [
                "2024-01-01T10:00:00",
                "2024-01-01T12:00:00",
                "2024-01-01T08:00:00",
            ]
            for index, timestamp_value in enumerate(timestamps):
                checkpoint_data = {
                    "checkpoint_id": f"ckpt_{index}",
                    "approval_status": "approved",
                    "timestamp": timestamp_value,
                }
                checkpoint_path = os.path.join(temp_directory, f"ckpt_{index}.json")
                with open(checkpoint_path, "w") as checkpoint_file:
                    json.dump(checkpoint_data, checkpoint_file)

            approval_history = server.get_approval_history()

            # Should be sorted newest first: 12:00, 10:00, 08:00
            assert approval_history[0].checkpoint_id == "ckpt_1"  # 12:00
            assert approval_history[1].checkpoint_id == "ckpt_0"  # 10:00
            assert approval_history[2].checkpoint_id == "ckpt_2"  # 08:00


class TestLoadCheckpoint:
    """Test internal checkpoint loading logic"""

    def test_load_checkpoint_reads_json(self):
        """_load_checkpoint should parse checkpoint JSON and return dict"""
        with tempfile.TemporaryDirectory() as temp_directory:
            server = HITLUIServer(checkpoint_dir=temp_directory)

            checkpoint_data = {
                "checkpoint_id": "ckpt_load",
                "agent_role": "Tester",
                "task_output": "Test data",
            }
            checkpoint_path = os.path.join(temp_directory, "ckpt_load.json")
            with open(checkpoint_path, "w") as checkpoint_file:
                json.dump(checkpoint_data, checkpoint_file)

            loaded_data = server._load_checkpoint("ckpt_load")

            assert loaded_data == checkpoint_data
            assert loaded_data["checkpoint_id"] == "ckpt_load"

    def test_load_checkpoint_returns_empty_dict_if_not_found(self):
        """_load_checkpoint should return empty dict when checkpoint file does not exist"""
        with tempfile.TemporaryDirectory() as temp_directory:
            server = HITLUIServer(checkpoint_dir=temp_directory)

            loaded_data = server._load_checkpoint("nonexistent")

            assert loaded_data == {}

    def test_load_checkpoint_handles_malformed_json(self):
        """_load_checkpoint should return empty dict when JSON is malformed (prevents crashes)"""
        with tempfile.TemporaryDirectory() as temp_directory:
            server = HITLUIServer(checkpoint_dir=temp_directory)

            # Write invalid JSON
            checkpoint_path = os.path.join(temp_directory, "ckpt_malformed.json")
            with open(checkpoint_path, "w") as checkpoint_file:
                checkpoint_file.write("{ this is not valid JSON }")

            loaded_data = server._load_checkpoint("ckpt_malformed")

            assert loaded_data == {}


class TestSaveCheckpoint:
    """Test internal checkpoint saving logic with atomic writes"""

    def test_save_checkpoint_writes_json(self):
        """_save_checkpoint should create valid JSON file from dict"""
        with tempfile.TemporaryDirectory() as temp_directory:
            server = HITLUIServer(checkpoint_dir=temp_directory)

            checkpoint_data = {
                "checkpoint_id": "ckpt_save",
                "status": "test",
            }

            result = server._save_checkpoint("ckpt_save", checkpoint_data)

            assert result is True
            checkpoint_path = os.path.join(temp_directory, "ckpt_save.json")
            assert os.path.exists(checkpoint_path)

            with open(checkpoint_path, "r") as checkpoint_file:
                loaded_data = json.load(checkpoint_file)

            assert loaded_data == checkpoint_data

    def test_save_checkpoint_atomic(self):
        """_save_checkpoint must use atomic write pattern (.tmp → .json rename)"""
        with tempfile.TemporaryDirectory() as temp_directory:
            server = HITLUIServer(checkpoint_dir=temp_directory)

            checkpoint_data = {"test": "data"}
            server._save_checkpoint("ckpt_atomic_save", checkpoint_data)

            # Temp file should not exist after successful save
            temp_path = os.path.join(temp_directory, "ckpt_atomic_save.json.tmp")
            assert not os.path.exists(temp_path)

            # Main file should exist
            main_path = os.path.join(temp_directory, "ckpt_atomic_save.json")
            assert os.path.exists(main_path)


class TestApprovalRequestParsing:
    """Test parsing checkpoint JSON into HITLApprovalRequest objects"""

    def test_approval_request_parsing_from_checkpoint(self):
        """get_pending_approvals should correctly map all JSON fields to HITLApprovalRequest"""
        with tempfile.TemporaryDirectory() as temp_directory:
            server = HITLUIServer(checkpoint_dir=temp_directory)

            checkpoint_data = {
                "checkpoint_id": "ckpt_parse_test",
                "agent_role": "Gap Analyst",
                "task_name": "Check ticket fields",
                "task_output": "Missing: priority, severity",
                "timestamp": "2024-01-15T10:30:00",
                "requires_human_approval": True,
                "approval_status": "pending",
            }
            checkpoint_path = os.path.join(temp_directory, "ckpt_parse_test.json")
            with open(checkpoint_path, "w") as checkpoint_file:
                json.dump(checkpoint_data, checkpoint_file)

            pending_approvals = server.get_pending_approvals()

            assert len(pending_approvals) == 1
            approval = pending_approvals[0]
            assert approval.checkpoint_id == "ckpt_parse_test"
            assert approval.agent_role == "Gap Analyst"
            assert approval.task_name == "Check ticket fields"
            assert approval.task_output == "Missing: priority, severity"
            assert approval.created_at == datetime.fromisoformat("2024-01-15T10:30:00")
            assert approval.requires_approval is True
            assert approval.current_status == "pending"
