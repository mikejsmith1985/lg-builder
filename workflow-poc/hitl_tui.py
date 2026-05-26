"""
Terminal UI for HITL approval using Rich library.
Provides interactive dashboard for reviewing and approving agent checkpoints.
"""
from dataclasses import dataclass, field
from datetime import datetime
from rich.table import Table
from rich.panel import Panel
from rich.console import Console


# Poll interval for checking new approvals (seconds)
DEFAULT_POLL_INTERVAL_SECONDS = 2.0


@dataclass
class HITLUIState:
    """
    Manages all UI state for the HITL terminal interface.
    Tracks pending approvals, history, and current view selection.
    """
    pending_approvals: list = field(default_factory=list)
    approval_history: list = field(default_factory=list)
    selected_checkpoint_id: str | None = None
    is_showing_detail_view: bool = False
    last_refresh_time: datetime = field(default_factory=datetime.now)
    refresh_count: int = 0


class HITLTerminalUI:
    """
    Main terminal UI for HITL checkpoint approval workflow.
    Renders dashboard, detail views, and handles user input.
    """
    
    def __init__(self, server, poll_interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS):
        """
        Initialize terminal UI with server connection.
        
        Args:
            server: HITLUIServer instance for fetching approval data
            poll_interval_seconds: How often to refresh pending approvals
        """
        self.server = server
        self.poll_interval_seconds = poll_interval_seconds
        self.state = HITLUIState()
        self.console = Console()
    
    def _refresh_state(self):
        """
        Fetch latest approval data from server and update UI state.
        Called periodically to keep dashboard current.
        """
        self.state.pending_approvals = self.server.get_pending_approvals()
        self.state.approval_history = self.server.get_approval_history()
        self.state.last_refresh_time = datetime.now()
        self.state.refresh_count += 1
    
    def render_dashboard(self):
        """
        Create Rich table showing all pending approvals.
        
        Returns:
            Rich Table with columns: ID, AGENT, TASK, STATUS, TIMESTAMP
        """
        table = Table(title="HITL Approval Dashboard")
        
        # Define columns
        table.add_column("ID", style="cyan")
        table.add_column("AGENT", style="magenta")
        table.add_column("TASK", style="green")
        table.add_column("STATUS", style="yellow")
        table.add_column("TIMESTAMP", style="blue")
        
        # Guard clause: show message if no pending approvals
        if not self.state.pending_approvals:
            # Return panel with message instead of empty table
            return Panel("No pending approvals", title="Dashboard", border_style="yellow")
        
        # Add rows for each pending approval
        for approval_request in self.state.pending_approvals:
            table.add_row(
                approval_request.checkpoint_id,
                approval_request.agent_role,
                approval_request.task_description,
                approval_request.status,
                approval_request.timestamp.strftime("%H:%M:%S")
            )
        
        return table
    
    def render_detail_view(self, checkpoint_id: str):
        """
        Show full checkpoint details in a Rich panel.
        
        Args:
            checkpoint_id: ID of checkpoint to display
            
        Returns:
            Rich Panel with full checkpoint information
        """
        # Find the checkpoint in pending approvals
        checkpoint_data = None
        for approval_request in self.state.pending_approvals:
            if approval_request.checkpoint_id == checkpoint_id:
                checkpoint_data = approval_request
                break
        
        # Guard clause: if not found, return error panel
        if not checkpoint_data:
            return Panel("Checkpoint not found", title="Error", border_style="red")
        
        # Build detail content showing agent, task, output, status
        detail_content = f"""
Agent: {checkpoint_data.agent_role}
Task: {checkpoint_data.task_description}
Status: {checkpoint_data.status}

Output:
{checkpoint_data.task_output}
        """.strip()
        
        return Panel(
            detail_content,
            title=f"Checkpoint Details: {checkpoint_id}",
            border_style="cyan"
        )
    
    def render_approval_dialog(self, checkpoint_id: str):
        """
        Display approval options for a checkpoint.
        
        Args:
            checkpoint_id: ID of checkpoint for approval
            
        Returns:
            Rich Panel with approval action choices
        """
        dialog_content = """
[A] Approve  - Accept and continue
[R] Reject   - Decline this checkpoint
[M] Modify   - Request changes with notes
[B] Back     - Return to dashboard
        """.strip()
        
        return Panel(
            dialog_content,
            title=f"Approval Actions: {checkpoint_id}",
            border_style="green"
        )
    
    def render_history_panel(self):
        """
        Display table of recent approval history.
        Shows last 10 approved/rejected checkpoints.
        
        Returns:
            Rich Table with recent approval decisions
        """
        table = Table(title="Recent Approval History")
        
        # Define columns
        table.add_column("CHECKPOINT", style="cyan")
        table.add_column("DECISION", style="yellow")
        table.add_column("TIMESTAMP", style="blue")
        
        # Show last 10 approvals from history
        recent_history = self.state.approval_history[-10:]
        
        for approval_request in recent_history:
            table.add_row(
                approval_request.checkpoint_id,
                approval_request.status.upper(),
                approval_request.timestamp.strftime("%H:%M:%S")
            )
        
        return table
    
    def _handle_view_command(self, checkpoint_id: str):
        """Switch to detail view for selected checkpoint."""
        self.state.selected_checkpoint_id = checkpoint_id
        self.state.is_showing_detail_view = True
    
    def _handle_back_command(self):
        """Return to dashboard view from detail view."""
        self.state.is_showing_detail_view = False
        self.state.selected_checkpoint_id = None
    
    def _submit_decision(self, decision: str, notes: str = ""):
        """Submit approval decision to server if checkpoint is selected."""
        if self.state.selected_checkpoint_id:
            self.server.submit_approval(
                self.state.selected_checkpoint_id,
                decision,
                notes
            )
    
    def handle_input(self, user_input: str) -> bool:
        """
        Process user keyboard input and execute corresponding action.
        
        Args:
            user_input: String command from user
            
        Returns:
            False if user wants to quit, True to continue running
        """
        # Parse input (format: "command" or "command:arg")
        parts = user_input.split(":", 1)
        command = parts[0].lower().strip()
        argument = parts[1] if len(parts) > 1 else ""
        
        # Command dispatch - delegate to helper methods
        if command == "q":
            return False
        
        if command == "b":
            self._handle_back_command()
            return True
        
        if command == "v":
            self._handle_view_command(argument)
            return True
        
        if command == "a":
            self._submit_decision("APPROVE", argument)
            return True
        
        if command == "r":
            self._submit_decision("REJECT", argument)
            return True
        
        if command == "m":
            self._submit_decision("MODIFY", argument)
            return True
        
        return True
    
    def run(self) -> str:
        """
        Main event loop: refresh, render, handle input, repeat.
        
        Returns:
            Final approval count as string (for testing)
        """
        is_running = True
        
        while is_running:
            # Refresh state from server
            self._refresh_state()
            
            # Render appropriate view
            if self.state.is_showing_detail_view and self.state.selected_checkpoint_id:
                self.console.print(self.render_detail_view(self.state.selected_checkpoint_id))
                self.console.print(self.render_approval_dialog(self.state.selected_checkpoint_id))
            else:
                self.console.print(self.render_dashboard())
            
            # In a real implementation, this would read keyboard input
            # For now, return immediately for testing
            is_running = False
        
        return str(len(self.state.approval_history))

