"""
Tests for the HITL terminal UI using the real server-side approval contract.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from datetime import datetime
from io import StringIO
from unittest.mock import Mock, patch

from rich.console import Console

from hitl_tui import HITLTerminalUI, HITLUIState
from hitl_ui_server import HITLApprovalRequest, HITLDecision, HITLUIServer


def render_to_text(rich_renderable) -> str:
    """Render a Rich object to plain text for assertion-friendly tests."""
    console = Console(file=StringIO(), force_terminal=True, width=120)
    console.print(rich_renderable)
    return console.file.getvalue()


def create_approval_request(
    checkpoint_id: str,
    task_name: str,
    current_status: str,
    task_output: str = "Output",
    agent_role: str = "agent",
) -> HITLApprovalRequest:
    """Create a real approval request object for TUI unit tests."""
    return HITLApprovalRequest(
        checkpoint_id=checkpoint_id,
        agent_role=agent_role,
        task_name=task_name,
        task_output=task_output,
        created_at=datetime.now(),
        requires_approval=True,
        current_status=current_status,
    )


class TestHITLUIState(unittest.TestCase):
    """Test UI state initialization."""

    def test_hitl_ui_state_initializes_empty(self):
        """State should initialize with empty collections and no selected checkpoint."""
        state = HITLUIState()

        self.assertEqual([], state.pending_approvals)
        self.assertEqual([], state.approval_history)
        self.assertIsNone(state.selected_checkpoint_id)
        self.assertFalse(state.is_showing_detail_view)
        self.assertIsInstance(state.last_refresh_time, datetime)
        self.assertEqual(0, state.refresh_count)


class TestDashboardRendering(unittest.TestCase):
    """Test dashboard rendering with real approval request fields."""

    def test_render_dashboard_shows_pending_approvals(self):
        """Dashboard should display checkpoint IDs from pending approvals."""
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = [
            create_approval_request("chk_001", "Analyze ticket gaps", "pending", task_output="Found 3 gaps"),
            create_approval_request("chk_002", "Validate requirements", "pending", task_output="All requirements valid"),
        ]
        mock_server.get_approval_history.return_value = []

        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui._refresh_state()
        dashboard_output = terminal_ui.render_dashboard()

        dashboard_text = render_to_text(dashboard_output)
        self.assertIn("chk_001", dashboard_text)
        self.assertIn("chk_002", dashboard_text)
        self.assertIn("Analyze ticket gaps", dashboard_text)
        self.assertIn("pending", dashboard_text)

    def test_render_dashboard_shows_correct_columns_when_data_exists(self):
        """Dashboard should show the expected table columns when approvals exist."""
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = [create_approval_request("chk_test", "Test task", "pending")]
        mock_server.get_approval_history.return_value = []

        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui._refresh_state()
        dashboard_output = terminal_ui.render_dashboard()

        dashboard_text = render_to_text(dashboard_output)
        self.assertIn("ID", dashboard_text)
        self.assertIn("AGENT", dashboard_text)
        self.assertIn("TASK", dashboard_text)
        self.assertIn("STATUS", dashboard_text)
        self.assertIn("TIMESTAMP", dashboard_text)

    def test_render_dashboard_empty_when_no_pending(self):
        """Dashboard should show an empty-state panel when there are no approvals."""
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = []
        mock_server.get_approval_history.return_value = []

        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui._refresh_state()
        dashboard_output = terminal_ui.render_dashboard()

        dashboard_text = render_to_text(dashboard_output)
        self.assertIn("No pending approvals", dashboard_text)


class TestDetailViewRendering(unittest.TestCase):
    """Test detail view rendering."""

    def test_render_detail_view_shows_full_checkpoint(self):
        """Detail view should include the task output for the selected checkpoint."""
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = [
            create_approval_request(
                "chk_detail",
                "Analyze gaps",
                "pending",
                task_output="Full detailed output from agent task",
                agent_role="gap_analyzer",
            )
        ]
        mock_server.get_approval_history.return_value = []

        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui._refresh_state()
        detail_output = terminal_ui.render_detail_view("chk_detail")

        detail_text = render_to_text(detail_output)
        self.assertIn("Full detailed output from agent task", detail_text)
        self.assertIn("gap_analyzer", detail_text)
        self.assertIn("Analyze gaps", detail_text)

    def test_render_detail_view_returns_error_panel_when_checkpoint_missing(self):
        """Detail view should show an error panel when the selected checkpoint is missing."""
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = []
        mock_server.get_approval_history.return_value = []

        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui._refresh_state()
        detail_output = terminal_ui.render_detail_view("missing_checkpoint")

        detail_text = render_to_text(detail_output)
        self.assertIn("Checkpoint not found", detail_text)


class TestApprovalDialog(unittest.TestCase):
    """Test approval action rendering."""

    def test_render_approval_dialog_shows_options(self):
        """Approval dialog should show all supported operator actions."""
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = []
        mock_server.get_approval_history.return_value = []

        terminal_ui = HITLTerminalUI(mock_server)
        dialog_output = terminal_ui.render_approval_dialog("chk_test")

        dialog_text = render_to_text(dialog_output)
        self.assertIn("Approve", dialog_text)
        self.assertIn("Reject", dialog_text)
        self.assertIn("Modify", dialog_text)
        self.assertIn("Back", dialog_text)


class TestInputHandling(unittest.TestCase):
    """Test keyboard command handling with the real enum contract."""

    def test_handle_input_view_detail(self):
        """The view command should switch the UI into detail mode."""
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = [create_approval_request("chk_001", "Task", "pending")]
        mock_server.get_approval_history.return_value = []

        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui._refresh_state()

        should_continue = terminal_ui.handle_input("v:chk_001")

        self.assertTrue(should_continue)
        self.assertEqual("chk_001", terminal_ui.state.selected_checkpoint_id)
        self.assertTrue(terminal_ui.state.is_showing_detail_view)

    def test_handle_input_approve_uses_enum(self):
        """The approve command should call the server with HITLDecision.APPROVE."""
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = []
        mock_server.get_approval_history.return_value = []

        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui.state.selected_checkpoint_id = "chk_approve"

        should_continue = terminal_ui.handle_input("a")

        self.assertTrue(should_continue)
        mock_server.submit_approval.assert_called_once_with("chk_approve", HITLDecision.APPROVE, "")

    def test_handle_input_reject_uses_enum(self):
        """The reject command should call the server with HITLDecision.REJECT."""
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = []
        mock_server.get_approval_history.return_value = []

        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui.state.selected_checkpoint_id = "chk_reject"

        should_continue = terminal_ui.handle_input("r")

        self.assertTrue(should_continue)
        mock_server.submit_approval.assert_called_once_with("chk_reject", HITLDecision.REJECT, "")

    def test_handle_input_modify_uses_enum_and_notes(self):
        """The modify command should pass the operator notes to the server."""
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = []
        mock_server.get_approval_history.return_value = []

        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui.state.selected_checkpoint_id = "chk_modify"

        should_continue = terminal_ui.handle_input("m:Please revise section 3")

        self.assertTrue(should_continue)
        mock_server.submit_approval.assert_called_once_with(
            "chk_modify",
            HITLDecision.MODIFY,
            "Please revise section 3",
        )

    def test_handle_input_quit(self):
        """The quit command should end the run loop."""
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = []
        mock_server.get_approval_history.return_value = []

        terminal_ui = HITLTerminalUI(mock_server)

        should_continue = terminal_ui.handle_input("q")

        self.assertFalse(should_continue)

    def test_handle_input_back(self):
        """The back command should return the UI to dashboard mode."""
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = []
        mock_server.get_approval_history.return_value = []

        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui.state.is_showing_detail_view = True
        terminal_ui.state.selected_checkpoint_id = "chk_some"

        should_continue = terminal_ui.handle_input("b")

        self.assertTrue(should_continue)
        self.assertFalse(terminal_ui.state.is_showing_detail_view)
        self.assertIsNone(terminal_ui.state.selected_checkpoint_id)


class TestRefreshState(unittest.TestCase):
    """Test server-driven UI refresh behavior."""

    def test_refresh_state_updates_pending(self):
        """Refresh should fetch pending approvals and increment refresh count."""
        mock_server = Mock(spec=HITLUIServer)
        pending_approvals = [create_approval_request("chk_1", "Task", "pending")]
        mock_server.get_pending_approvals.return_value = pending_approvals
        mock_server.get_approval_history.return_value = []

        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui._refresh_state()

        self.assertEqual(pending_approvals, terminal_ui.state.pending_approvals)
        self.assertEqual(1, terminal_ui.state.refresh_count)


class TestHistoryPanel(unittest.TestCase):
    """Test approval history rendering."""

    def test_render_history_panel_shows_recent_approvals(self):
        """History panel should display recent decisions using the real status field."""
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = []
        mock_server.get_approval_history.return_value = [
            create_approval_request("chk_hist_1", "Task 1", "approved"),
            create_approval_request("chk_hist_2", "Task 2", "rejected"),
        ]

        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui._refresh_state()
        history_output = terminal_ui.render_history_panel()

        history_text = render_to_text(history_output)
        self.assertIn("chk_hist_1", history_text)
        self.assertIn("chk_hist_2", history_text)
        self.assertIn("APPROVED", history_text)
        self.assertIn("REJECTED", history_text)


class TestRunLoop(unittest.TestCase):
    """Test the interactive run loop behavior."""

    def test_run_loop_exits_on_quit_command(self):
        """Run loop should delegate exit to handle_input rather than hard-exiting immediately."""
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = []
        mock_server.get_approval_history.return_value = []

        terminal_ui = HITLTerminalUI(mock_server)

        with patch("builtins.input", return_value="q"):
            with patch.object(terminal_ui.console, "print"):
                with patch("time.sleep"):
                    result = terminal_ui.run()

        self.assertEqual("0", result)

    def test_run_loop_handles_eof_cleanly(self):
        """Run loop should exit cleanly in non-interactive environments."""
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = []
        mock_server.get_approval_history.return_value = []

        terminal_ui = HITLTerminalUI(mock_server)

        with patch("builtins.input", side_effect=EOFError):
            with patch.object(terminal_ui.console, "print"):
                result = terminal_ui.run()

        self.assertEqual("0", result)


class TestTUIWithRealServerContract(unittest.TestCase):
    """Regression tests that exercise the real server and the real approval dataclass together."""

    def setUp(self):
        self.temp_directory_path = tempfile.mkdtemp()
        checkpoint_data = {
            "checkpoint_id": "contract_test_001",
            "agent_role": "gap_analyzer",
            "task_name": "Analyze ticket",
            "task_output": "Found 2 gaps",
            "timestamp": datetime.now().isoformat(),
            "requires_human_approval": True,
            "approval_status": "pending",
        }
        checkpoint_file_path = f"{self.temp_directory_path}\\contract_test_001.json"
        with open(checkpoint_file_path, "w", encoding="utf-8") as checkpoint_file_handle:
            json.dump(checkpoint_data, checkpoint_file_handle)

    def tearDown(self):
        shutil.rmtree(self.temp_directory_path)

    def _create_ui(self) -> HITLTerminalUI:
        server = HITLUIServer(checkpoint_dir=self.temp_directory_path)
        terminal_ui = HITLTerminalUI(server)
        terminal_ui._refresh_state()
        return terminal_ui

    def test_render_dashboard_with_real_server_objects(self):
        """Dashboard rendering should work with approval objects produced by the real server."""
        terminal_ui = self._create_ui()

        dashboard_text = render_to_text(terminal_ui.render_dashboard())

        self.assertIn("contract_test_001", dashboard_text)
        self.assertIn("Analyze ticket", dashboard_text)

    def test_render_detail_view_with_real_server_objects(self):
        """Detail view rendering should work with approval objects produced by the real server."""
        terminal_ui = self._create_ui()

        detail_text = render_to_text(terminal_ui.render_detail_view("contract_test_001"))

        self.assertIn("gap_analyzer", detail_text)
        self.assertIn("Found 2 gaps", detail_text)

    def test_submit_decision_updates_file_with_real_enum_contract(self):
        """Submitting a decision should persist the approval to the checkpoint file."""
        terminal_ui = self._create_ui()
        terminal_ui.state.selected_checkpoint_id = "contract_test_001"

        terminal_ui._submit_decision(HITLDecision.APPROVE)

        checkpoint_file_path = f"{self.temp_directory_path}\\contract_test_001.json"
        with open(checkpoint_file_path, "r", encoding="utf-8") as checkpoint_file_handle:
            checkpoint_data = json.load(checkpoint_file_handle)

        self.assertEqual("approved", checkpoint_data["approval_status"])
        self.assertEqual("approve", checkpoint_data["approval_decision"])

    def test_render_history_panel_with_real_server_objects(self):
        """History rendering should work after the real server writes an approval."""
        server = HITLUIServer(checkpoint_dir=self.temp_directory_path)
        server.submit_approval("contract_test_001", HITLDecision.APPROVE, "ok")

        terminal_ui = HITLTerminalUI(server)
        terminal_ui._refresh_state()
        history_text = render_to_text(terminal_ui.render_history_panel())

        self.assertIn("contract_test_001", history_text)
        self.assertIn("APPROVED", history_text)


if __name__ == "__main__":
    unittest.main()
