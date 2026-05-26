"""
Tests for HITL Terminal UI using Rich library.
TDD approach: Write failing tests, then implement to pass.
"""
import unittest
from unittest.mock import Mock, patch, MagicMock
from datetime import datetime
from dataclasses import dataclass
from io import StringIO
from rich.console import Console


# Stub types for hitl_ui_server (being built in parallel by Agent 4)
@dataclass
class HITLApprovalRequest:
    """Stub for testing - represents a checkpoint awaiting approval."""
    checkpoint_id: str
    agent_role: str
    task_description: str
    task_output: str
    status: str
    timestamp: datetime


class HITLUIServer:
    """Stub for testing - will be replaced by real hitl_ui_server.HITLUIServer."""
    def get_pending_approvals(self):
        return []
    
    def get_approval_history(self):
        return []
    
    def submit_approval(self, checkpoint_id: str, decision: str, notes: str = ""):
        pass


def render_to_text(rich_renderable):
    """Helper to convert Rich renderable to plain text for testing."""
    console = Console(file=StringIO(), force_terminal=True, width=120)
    console.print(rich_renderable)
    return console.file.getvalue()


class TestHITLUIState(unittest.TestCase):
    """Test HITLUIState dataclass initialization and state management."""

    def test_hitl_ui_state_initializes_empty(self):
        """State should initialize with empty lists and None selected checkpoint."""
        # This test will fail until we create HITLUIState
        from hitl_tui import HITLUIState
        
        state = HITLUIState()
        
        self.assertEqual([], state.pending_approvals)
        self.assertEqual([], state.approval_history)
        self.assertIsNone(state.selected_checkpoint_id)
        self.assertFalse(state.is_showing_detail_view)
        self.assertIsInstance(state.last_refresh_time, datetime)
        self.assertEqual(0, state.refresh_count)


class TestDashboardRendering(unittest.TestCase):
    """Test dashboard table rendering with Rich."""

    def test_render_dashboard_shows_pending_approvals(self):
        """Dashboard table should display all pending approval checkpoint IDs."""
        from hitl_tui import HITLTerminalUI
        
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = [
            HITLApprovalRequest(
                checkpoint_id="chk_001",
                agent_role="gap_analyzer",
                task_description="Analyze ticket gaps",
                task_output="Found 3 gaps",
                status="pending",
                timestamp=datetime.now()
            ),
            HITLApprovalRequest(
                checkpoint_id="chk_002",
                agent_role="validator",
                task_description="Validate requirements",
                task_output="All requirements valid",
                status="pending",
                timestamp=datetime.now()
            )
        ]
        mock_server.get_approval_history.return_value = []
        
        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui._refresh_state()
        dashboard_output = terminal_ui.render_dashboard()
        
        # Use helper to render Rich object to text
        dashboard_text = render_to_text(dashboard_output)
        self.assertIn("chk_001", dashboard_text)
        self.assertIn("chk_002", dashboard_text)

    def test_render_dashboard_shows_correct_columns(self):
        """Dashboard should have ID, AGENT, TASK, STATUS, TIMESTAMP columns."""
        from hitl_tui import HITLTerminalUI
        
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = []
        mock_server.get_approval_history.return_value = []
        
        terminal_ui = HITLTerminalUI(mock_server)
        dashboard_output = terminal_ui.render_dashboard()
        
        # When there are no approvals, we show a panel, not a table
        # So this test should check for table columns when data exists
        mock_server.get_pending_approvals.return_value = [
            HITLApprovalRequest(
                checkpoint_id="chk_test",
                agent_role="tester",
                task_description="Test task",
                task_output="Output",
                status="pending",
                timestamp=datetime.now()
            )
        ]
        terminal_ui._refresh_state()
        dashboard_output = terminal_ui.render_dashboard()
        
        dashboard_text = render_to_text(dashboard_output)
        self.assertIn("ID", dashboard_text)
        self.assertIn("AGENT", dashboard_text)
        self.assertIn("TASK", dashboard_text)
        self.assertIn("STATUS", dashboard_text)
        self.assertIn("TIMESTAMP", dashboard_text)

    def test_render_dashboard_empty_when_no_pending(self):
        """Dashboard should show 'No pending approvals' when list is empty."""
        from hitl_tui import HITLTerminalUI
        
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = []
        mock_server.get_approval_history.return_value = []
        
        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui._refresh_state()
        dashboard_output = terminal_ui.render_dashboard()
        
        dashboard_text = render_to_text(dashboard_output)
        self.assertIn("No pending approvals", dashboard_text)


class TestDetailViewRendering(unittest.TestCase):
    """Test detail view panel rendering."""

    def test_render_detail_view_shows_full_checkpoint(self):
        """Detail view should display full task output."""
        from hitl_tui import HITLTerminalUI
        
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = [
            HITLApprovalRequest(
                checkpoint_id="chk_detail",
                agent_role="gap_analyzer",
                task_description="Analyze gaps",
                task_output="Full detailed output from agent task",
                status="pending",
                timestamp=datetime.now()
            )
        ]
        mock_server.get_approval_history.return_value = []
        
        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui._refresh_state()
        detail_output = terminal_ui.render_detail_view("chk_detail")
        
        detail_text = render_to_text(detail_output)
        self.assertIn("Full detailed output from agent task", detail_text)

    def test_render_detail_view_shows_agent_role(self):
        """Detail view should display the agent role."""
        from hitl_tui import HITLTerminalUI
        
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = [
            HITLApprovalRequest(
                checkpoint_id="chk_agent",
                agent_role="validator_agent",
                task_description="Validate",
                task_output="Output",
                status="pending",
                timestamp=datetime.now()
            )
        ]
        mock_server.get_approval_history.return_value = []
        
        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui._refresh_state()
        detail_output = terminal_ui.render_detail_view("chk_agent")
        
        detail_text = render_to_text(detail_output)
        self.assertIn("validator_agent", detail_text)


class TestApprovalDialog(unittest.TestCase):
    """Test approval dialog rendering."""

    def test_render_approval_dialog_shows_options(self):
        """Approval dialog should show [A]pprove [R]eject [M]odify [B]ack options."""
        from hitl_tui import HITLTerminalUI
        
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
    """Test keyboard input handling."""

    def test_handle_input_view_detail(self):
        """'v' input should select checkpoint for detail view."""
        from hitl_tui import HITLTerminalUI
        
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = [
            HITLApprovalRequest(
                checkpoint_id="chk_001",
                agent_role="agent",
                task_description="Task",
                task_output="Output",
                status="pending",
                timestamp=datetime.now()
            )
        ]
        mock_server.get_approval_history.return_value = []
        
        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui._refresh_state()
        
        # Simulate viewing first checkpoint
        should_continue = terminal_ui.handle_input("v:chk_001")
        
        self.assertTrue(should_continue)
        self.assertEqual("chk_001", terminal_ui.state.selected_checkpoint_id)
        self.assertTrue(terminal_ui.state.is_showing_detail_view)

    def test_handle_input_approve(self):
        """'a' input should call server.submit_approval with APPROVE."""
        from hitl_tui import HITLTerminalUI
        
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = []
        mock_server.get_approval_history.return_value = []
        
        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui.state.selected_checkpoint_id = "chk_approve"
        
        should_continue = terminal_ui.handle_input("a")
        
        self.assertTrue(should_continue)
        mock_server.submit_approval.assert_called_once_with("chk_approve", "APPROVE", "")

    def test_handle_input_reject(self):
        """'r' input should call server.submit_approval with REJECT."""
        from hitl_tui import HITLTerminalUI
        
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = []
        mock_server.get_approval_history.return_value = []
        
        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui.state.selected_checkpoint_id = "chk_reject"
        
        should_continue = terminal_ui.handle_input("r")
        
        self.assertTrue(should_continue)
        mock_server.submit_approval.assert_called_once_with("chk_reject", "REJECT", "")

    def test_handle_input_modify(self):
        """'m' input should call server.submit_approval with MODIFY and notes."""
        from hitl_tui import HITLTerminalUI
        
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = []
        mock_server.get_approval_history.return_value = []
        
        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui.state.selected_checkpoint_id = "chk_modify"
        
        should_continue = terminal_ui.handle_input("m:Please revise section 3")
        
        self.assertTrue(should_continue)
        mock_server.submit_approval.assert_called_once_with("chk_modify", "MODIFY", "Please revise section 3")

    def test_handle_input_quit(self):
        """'q' input should return False to exit loop."""
        from hitl_tui import HITLTerminalUI
        
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = []
        mock_server.get_approval_history.return_value = []
        
        terminal_ui = HITLTerminalUI(mock_server)
        
        should_continue = terminal_ui.handle_input("q")
        
        self.assertFalse(should_continue)

    def test_handle_input_back(self):
        """'b' input should return to dashboard view."""
        from hitl_tui import HITLTerminalUI
        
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
    """Test state refresh from server."""

    def test_refresh_state_updates_pending(self):
        """Refresh should fetch pending approvals and update state."""
        from hitl_tui import HITLTerminalUI
        
        mock_server = Mock(spec=HITLUIServer)
        pending = [
            HITLApprovalRequest(
                checkpoint_id="chk_1",
                agent_role="agent",
                task_description="Task",
                task_output="Output",
                status="pending",
                timestamp=datetime.now()
            )
        ]
        mock_server.get_pending_approvals.return_value = pending
        mock_server.get_approval_history.return_value = []
        
        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui._refresh_state()
        
        self.assertEqual(pending, terminal_ui.state.pending_approvals)
        self.assertEqual(1, terminal_ui.state.refresh_count)


class TestHistoryPanel(unittest.TestCase):
    """Test approval history panel rendering."""

    def test_render_history_panel_shows_recent_approvals(self):
        """History panel should display recent approval decisions."""
        from hitl_tui import HITLTerminalUI
        
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = []
        
        history = [
            HITLApprovalRequest(
                checkpoint_id="chk_hist_1",
                agent_role="agent",
                task_description="Task 1",
                task_output="Output",
                status="approved",
                timestamp=datetime.now()
            ),
            HITLApprovalRequest(
                checkpoint_id="chk_hist_2",
                agent_role="agent",
                task_description="Task 2",
                task_output="Output",
                status="rejected",
                timestamp=datetime.now()
            )
        ]
        mock_server.get_approval_history.return_value = history
        
        terminal_ui = HITLTerminalUI(mock_server)
        terminal_ui._refresh_state()
        history_output = terminal_ui.render_history_panel()
        
        history_text = render_to_text(history_output)
        self.assertIn("chk_hist_1", history_text)
        self.assertIn("chk_hist_2", history_text)
        self.assertIn("CHECKPOINT", history_text)
        self.assertIn("DECISION", history_text)
        self.assertIn("TIMESTAMP", history_text)


class TestRunLoop(unittest.TestCase):
    """Test main run loop."""

    def test_run_loop_exits_on_quit(self):
        """Run loop should exit when user presses 'q'."""
        from hitl_tui import HITLTerminalUI
        
        mock_server = Mock(spec=HITLUIServer)
        mock_server.get_pending_approvals.return_value = []
        mock_server.get_approval_history.return_value = []
        
        terminal_ui = HITLTerminalUI(mock_server)
        
        # Mock the console input to immediately return 'q'
        with patch.object(terminal_ui, 'handle_input', return_value=False):
            with patch.object(terminal_ui, '_refresh_state'):
                with patch.object(terminal_ui.console, 'print'):
                    result = terminal_ui.run()
        
        # Should return final count as string
        self.assertIsInstance(result, str)


if __name__ == '__main__':
    unittest.main()
