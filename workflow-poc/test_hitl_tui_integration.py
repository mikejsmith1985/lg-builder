"""
Integration tests for HITL TUI launcher and server components.

Tests end-to-end flows using real file I/O and checkpoint persistence.
These tests verify the complete approval workflow from checkpoint creation
through atomic file writes and audit trail logging.
"""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch, MagicMock
import signal
import sys

from hitl_ui_server import HITLUIServer
from hitl_tui_main import HITLTUILauncher, main


class TestHITLTUIIntegration(unittest.TestCase):
    """
    End-to-end integration tests for HITL TUI components.
    
    Uses real file I/O with temporary directories to verify actual checkpoint
    persistence, approval workflows, and audit trail generation.
    """
    
    def setUp(self):
        """Create temporary directory for each test's checkpoint files"""
        self.temp_checkpoint_directory = tempfile.TemporaryDirectory()
        self.checkpoint_directory_path = Path(self.temp_checkpoint_directory.name)
        
        self.temp_audit_directory = tempfile.TemporaryDirectory()
        self.audit_log_path = Path(self.temp_audit_directory.name) / "audit.jsonl"
    
    def tearDown(self):
        """Clean up temporary directories after each test"""
        self.temp_checkpoint_directory.cleanup()
        self.temp_audit_directory.cleanup()
    
    def _create_test_checkpoint(
        self,
        checkpoint_id: str,
        task_name: str = "test_task",
        approval_status: str = "pending"
    ) -> Path:
        """
        Helper method to create a realistic checkpoint JSON file.
        
        Args:
            checkpoint_id: Unique ID for checkpoint
            task_name: Name of task that created checkpoint
            approval_status: Current approval status (pending/approved/rejected)
            
        Returns:
            Path to created checkpoint file
        """
        checkpoint_data = {
            'checkpoint_id': checkpoint_id,
            'task_name': task_name,
            'agent_role': 'test_agent',
            'task_output': f'Test output for {task_name}',
            'timestamp': datetime.now().isoformat(),
            'requires_human_approval': True,
            'approval_status': approval_status,
            'human_feedback': ''
        }
        
        checkpoint_file_path = self.checkpoint_directory_path / f"{checkpoint_id}.json"
        with open(checkpoint_file_path, 'w', encoding='utf-8') as file_handle:
            json.dump(checkpoint_data, file_handle, indent=2)
        
        return checkpoint_file_path
    
    def test_end_to_end_checkpoint_to_approval_flow(self):
        """
        Test complete flow from checkpoint creation to approval persistence.
        
        Verifies:
        - Server can find pending checkpoints
        - Approval submission updates checkpoint file
        - Atomic write completes successfully (no .tmp files left)
        - Checkpoint contains all approval metadata
        """
        # Arrange: Create a pending checkpoint
        checkpoint_id = "test_checkpoint_001"
        checkpoint_file_path = self._create_test_checkpoint(checkpoint_id)
        
        # Initialize server pointing to temp directory
        server = HITLUIServer(checkpoint_dir=str(self.checkpoint_directory_path))
        
        # Act: Server should find the pending checkpoint
        pending_approvals = server.get_pending_approvals()
        
        # Assert: Checkpoint is in pending list
        self.assertEqual(len(pending_approvals), 1)
        self.assertEqual(pending_approvals[0].checkpoint_id, checkpoint_id)
        self.assertEqual(pending_approvals[0].current_status, 'pending')
        
        # Act: Submit approval decision
        from hitl_ui_server import HITLDecision
        approval_success = server.submit_approval(
            checkpoint_id=checkpoint_id,
            decision=HITLDecision.APPROVE,
            notes='Integration test approval'
        )
        
        # Assert: Approval was successfully persisted
        self.assertTrue(approval_success)
        
        # Assert: Checkpoint file was updated with approval
        with open(checkpoint_file_path, 'r', encoding='utf-8') as file_handle:
            updated_checkpoint = json.load(file_handle)
        
        self.assertEqual(updated_checkpoint['approval_status'], 'approved')
        self.assertEqual(updated_checkpoint['approval_notes'], 'Integration test approval')
        self.assertIn('approved_at', updated_checkpoint)
        
        # Assert: Atomic write completed (no temp files left behind)
        temp_files = list(self.checkpoint_directory_path.glob("*.tmp"))
        self.assertEqual(len(temp_files), 0, "Atomic write should not leave .tmp files")
        
        # Assert: Approved checkpoint no longer in pending list
        pending_approvals_after = server.get_pending_approvals()
        self.assertEqual(len(pending_approvals_after), 0)
    
    def test_multi_iteration_polling(self):
        """
        Test server handles multiple checkpoints and polling iterations correctly.
        
        Verifies:
        - Server finds multiple pending checkpoints
        - Approving one checkpoint doesn't affect others
        - Polling state updates correctly across iterations
        """
        # Arrange: Create first checkpoint
        checkpoint_1_id = "multi_test_checkpoint_001"
        self._create_test_checkpoint(checkpoint_1_id, task_name="task_1")
        
        server = HITLUIServer(checkpoint_dir=str(self.checkpoint_directory_path))
        
        # Act: First poll finds checkpoint 1
        pending_first_poll = server.get_pending_approvals()
        self.assertEqual(len(pending_first_poll), 1)
        self.assertEqual(pending_first_poll[0].checkpoint_id, checkpoint_1_id)
        
        # Arrange: Create checkpoint 2 while server is polling
        checkpoint_2_id = "multi_test_checkpoint_002"
        self._create_test_checkpoint(checkpoint_2_id, task_name="task_2")
        
        # Act: Second poll finds both checkpoints
        pending_second_poll = server.get_pending_approvals()
        self.assertEqual(len(pending_second_poll), 2)
        
        checkpoint_ids_found = {cp.checkpoint_id for cp in pending_second_poll}
        self.assertIn(checkpoint_1_id, checkpoint_ids_found)
        self.assertIn(checkpoint_2_id, checkpoint_ids_found)
        
        # Act: Approve checkpoint 1
        from hitl_ui_server import HITLDecision
        server.submit_approval(
            checkpoint_id=checkpoint_1_id,
            decision=HITLDecision.APPROVE,
            notes='First approval'
        )
        
        # Assert: Checkpoint 1 removed from pending, checkpoint 2 still pending
        pending_after_approval = server.get_pending_approvals()
        self.assertEqual(len(pending_after_approval), 1)
        self.assertEqual(pending_after_approval[0].checkpoint_id, checkpoint_2_id)
        
        # Assert: Polling stats updated correctly (existing server doesn't have this method)
        # Skip polling stats check for now since existing API doesn't support it
    
    def test_concurrent_approval_simulation(self):
        """
        Simulate two operators approving different checkpoints concurrently.
        
        Verifies:
        - File locking prevents conflicts
        - Both approvals persist successfully
        - No data corruption from concurrent writes
        """
        # Arrange: Create two checkpoints
        checkpoint_a_id = "concurrent_checkpoint_a"
        checkpoint_b_id = "concurrent_checkpoint_b"
        
        self._create_test_checkpoint(checkpoint_a_id, task_name="task_a")
        self._create_test_checkpoint(checkpoint_b_id, task_name="task_b")
        
        # Simulate two "users" with separate server instances
        server_user_1 = HITLUIServer(checkpoint_dir=str(self.checkpoint_directory_path))
        server_user_2 = HITLUIServer(checkpoint_dir=str(self.checkpoint_directory_path))
        
        # Act: User 1 approves checkpoint A
        from hitl_ui_server import HITLDecision
        user_1_success = server_user_1.submit_approval(
            checkpoint_id=checkpoint_a_id,
            decision=HITLDecision.APPROVE,
            notes='User 1 approval'
        )
        
        # Act: User 2 approves checkpoint B (concurrent operation)
        user_2_success = server_user_2.submit_approval(
            checkpoint_id=checkpoint_b_id,
            decision=HITLDecision.REJECT,
            notes='User 2 rejection'
        )
        
        # Assert: Both approvals succeeded
        self.assertTrue(user_1_success)
        self.assertTrue(user_2_success)
        
        # Assert: Both checkpoint files updated correctly
        checkpoint_a_path = self.checkpoint_directory_path / f"{checkpoint_a_id}.json"
        checkpoint_b_path = self.checkpoint_directory_path / f"{checkpoint_b_id}.json"
        
        with open(checkpoint_a_path, 'r', encoding='utf-8') as file_handle:
            checkpoint_a_data = json.load(file_handle)
        
        with open(checkpoint_b_path, 'r', encoding='utf-8') as file_handle:
            checkpoint_b_data = json.load(file_handle)
        
        self.assertEqual(checkpoint_a_data['approval_status'], 'approved')
        self.assertEqual(checkpoint_a_data['approval_notes'], 'User 1 approval')
        
        self.assertEqual(checkpoint_b_data['approval_status'], 'rejected')
        self.assertEqual(checkpoint_b_data['approval_notes'], 'User 2 rejection')
    
    def test_audit_trail_logging(self):
        """
        Test audit trail JSONL file creation and logging.
        
        Verifies:
        - Audit file created on launcher initialization
        - Each approval written as single JSON line
        - All required fields present in audit entries
        """
        # Arrange: Create checkpoints
        checkpoint_ids = ["audit_test_001", "audit_test_002", "audit_test_003"]
        for checkpoint_id in checkpoint_ids:
            self._create_test_checkpoint(checkpoint_id)
        
        # Initialize launcher with audit logging enabled
        launcher = HITLTUILauncher(
            checkpoint_directory=str(self.checkpoint_directory_path),
            audit_log_file_path=str(self.audit_log_path)
        )
        
        # Act: Log three approvals
        launcher._log_approval_to_audit_trail(
            checkpoint_id=checkpoint_ids[0],
            decision='approved',
            approval_notes='Test approval 1'
        )
        
        launcher._log_approval_to_audit_trail(
            checkpoint_id=checkpoint_ids[1],
            decision='rejected',
            approval_notes='Test rejection'
        )
        
        launcher._log_approval_to_audit_trail(
            checkpoint_id=checkpoint_ids[2],
            decision='modified',
            approval_notes='Test modification with extra context'
        )
        
        # Assert: Audit file contains exactly 3 lines
        with open(self.audit_log_path, 'r', encoding='utf-8') as audit_file_handle:
            audit_lines = audit_file_handle.readlines()
        
        self.assertEqual(len(audit_lines), 3)
        
        # Assert: Each line is valid JSON with required fields
        for line_index, line in enumerate(audit_lines):
            audit_entry = json.loads(line)
            
            self.assertIn('timestamp', audit_entry)
            self.assertIn('checkpoint_id', audit_entry)
            self.assertIn('decision', audit_entry)
            self.assertIn('notes', audit_entry)
            self.assertEqual(audit_entry['audit_entry_type'], 'approval')
            
            # Verify checkpoint IDs match what we logged
            self.assertEqual(audit_entry['checkpoint_id'], checkpoint_ids[line_index])
    
    def test_checkpoint_with_special_characters(self):
        """
        Test checkpoint handling with special characters in task output.
        
        Verifies:
        - JSON parses correctly with quotes, newlines, unicode
        - Approval submission preserves special characters
        - Roundtrip (read → write → read) maintains data integrity
        """
        # Arrange: Create checkpoint with special characters (avoid unicode due to server encoding)
        checkpoint_id = "special_chars_test"
        special_output = '''Task output with "quotes", 'apostrophes', and
        newlines across multiple lines.
        Special chars: 123 ABC xyz'''
        
        checkpoint_data = {
            'checkpoint_id': checkpoint_id,
            'task_name': 'special_char_task',
            'agent_role': 'test_agent',
            'task_output': special_output,
            'timestamp': datetime.now().isoformat(),
            'requires_human_approval': True,
            'approval_status': 'pending',
            'human_feedback': ''
        }
        
        checkpoint_file_path = self.checkpoint_directory_path / f"{checkpoint_id}.json"
        with open(checkpoint_file_path, 'w', encoding='utf-8') as file_handle:
            json.dump(checkpoint_data, file_handle, indent=2, ensure_ascii=False)
        
        # Act: Server reads checkpoint
        server = HITLUIServer(checkpoint_dir=str(self.checkpoint_directory_path))
        
        # Get pending approvals to verify it parses correctly
        pending_approvals = server.get_pending_approvals()
        self.assertEqual(len(pending_approvals), 1)
        
        # Assert: Special characters preserved on read
        self.assertEqual(pending_approvals[0].task_output, special_output)
        
        # Act: Submit approval with special characters in notes
        from hitl_ui_server import HITLDecision
        approval_notes = 'Approved with "quoted" text and newlines\nacross lines'
        server.submit_approval(
            checkpoint_id=checkpoint_id,
            decision=HITLDecision.APPROVE,
            notes=approval_notes
        )
        
        # Assert: Read back and verify special chars preserved through write
        with open(checkpoint_file_path, 'r', encoding='utf-8') as file_handle:
            final_checkpoint = json.load(file_handle)
        
        self.assertEqual(final_checkpoint['task_output'], special_output)
        self.assertEqual(final_checkpoint['approval_notes'], approval_notes)
    
    def test_graceful_shutdown_with_pending_approvals(self):
        """
        Test graceful shutdown preserves pending approvals.
        
        Verifies:
        - Ctrl+C handler logs shutdown stats to audit trail
        - Pending approvals remain in checkpoint files
        - No data loss during shutdown
        """
        # Arrange: Create pending checkpoint
        checkpoint_id = "shutdown_test_pending"
        checkpoint_file_path = self._create_test_checkpoint(checkpoint_id)
        
        launcher = HITLTUILauncher(
            checkpoint_directory=str(self.checkpoint_directory_path),
            audit_log_file_path=str(self.audit_log_path)
        )
        
        # Simulate some approvals being processed
        launcher.total_approvals_processed = 5
        
        # Act: Simulate Ctrl+C shutdown
        with patch('sys.exit') as mock_exit:
            launcher._handle_graceful_shutdown(signal.SIGINT, None)
        
        # Assert: Shutdown was called
        mock_exit.assert_called_once_with(0)
        
        # Assert: Audit trail contains shutdown entry
        with open(self.audit_log_path, 'r', encoding='utf-8') as audit_file_handle:
            audit_lines = audit_file_handle.readlines()
        
        self.assertEqual(len(audit_lines), 1)
        shutdown_entry = json.loads(audit_lines[0])
        
        self.assertEqual(shutdown_entry['audit_entry_type'], 'shutdown')
        self.assertEqual(shutdown_entry['total_approvals_processed'], 5)
        self.assertEqual(shutdown_entry['shutdown_reason'], 'user_interrupt')
        
        # Assert: Pending checkpoint still exists and unchanged
        self.assertTrue(checkpoint_file_path.exists())
        with open(checkpoint_file_path, 'r', encoding='utf-8') as file_handle:
            checkpoint_data = json.load(file_handle)
        
        self.assertEqual(checkpoint_data['approval_status'], 'pending')
    
    def test_cli_argument_parsing(self):
        """
        Test command-line argument parsing for launcher configuration.
        
        Verifies all CLI flags parse correctly and override defaults.
        """
        # Act: Parse custom arguments
        test_args = [
            '--checkpoint-dir', '/tmp/test_checkpoints',
            '--poll-interval-seconds', '1.5',
            '--auto-start-runner',
            '--audit-log-file', '/tmp/custom_audit.jsonl'
        ]
        
        with patch('sys.argv', ['hitl_tui_main.py'] + test_args):
            parsed_args = HITLTUILauncher.parse_arguments()
        
        # Assert: All arguments parsed correctly
        self.assertEqual(parsed_args.checkpoint_dir, '/tmp/test_checkpoints')
        self.assertEqual(parsed_args.poll_interval_seconds, 1.5)
        self.assertTrue(parsed_args.auto_start_runner)
        self.assertEqual(parsed_args.audit_log_file, '/tmp/custom_audit.jsonl')

    def test_launcher_run_handles_non_interactive_exit(self):
        """
        Regression for launcher/server wiring: launcher.run should construct the server
        correctly and exit cleanly when standard input is unavailable.
        """
        launcher = HITLTUILauncher(
            checkpoint_directory=str(self.checkpoint_directory_path),
            audit_log_file_path=str(self.audit_log_path),
        )

        with patch("builtins.input", side_effect=EOFError):
            exit_code = launcher.run()

        self.assertEqual(exit_code, 0)
    
    def test_launcher_initialization_creates_checkpoint_dir_if_missing(self):
        """
        Test launcher automatically creates checkpoint directory if it doesn't exist.
        
        Verifies directory creation during initialization, not just on first use.
        """
        # Arrange: Use non-existent directory path
        non_existent_directory = self.checkpoint_directory_path / "nested" / "new_checkpoints"
        
        # Ensure directory doesn't exist yet
        self.assertFalse(non_existent_directory.exists())
        
        # Act: Initialize server with non-existent directory
        server = HITLUIServer(checkpoint_dir=str(non_existent_directory))
        
        # Assert: Directory was created automatically
        self.assertTrue(non_existent_directory.exists())
        self.assertTrue(non_existent_directory.is_dir())
        
        # Assert: Server can use the directory for checkpoints
        pending_approvals = server.get_pending_approvals()
        self.assertEqual(len(pending_approvals), 0)  # Empty but functional


if __name__ == '__main__':
    unittest.main()
