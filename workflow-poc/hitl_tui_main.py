"""
HITL TUI launcher with CLI, audit logging, and lifecycle management.

This is the main entry point for the HITL interactive terminal UI. It orchestrates:
- CLI argument parsing for configuration
- Audit trail logging (JSONL format for compliance)
- Graceful shutdown handling (Ctrl+C)
- Server and UI initialization
"""
import argparse
import json
import sys
import signal
from datetime import datetime
from pathlib import Path
from typing import Optional

from hitl_ui_server import HITLUIServer
from hitl_tui import HITLTerminalUI


# Configuration constants
DEFAULT_CHECKPOINT_DIR = ".hitl_checkpoints"
DEFAULT_POLL_INTERVAL_SECONDS = 2.0
DEFAULT_AUDIT_LOG_FILE = ".hitl_audit_trail.jsonl"


class HITLTUILauncher:
    """
    Launcher for HITL Terminal UI - manages lifecycle and configuration.
    
    Responsibilities:
    - Parse command-line arguments
    - Initialize UI server and terminal components
    - Set up audit logging for compliance tracking
    - Handle graceful shutdown on Ctrl+C
    """
    
    def __init__(
        self,
        checkpoint_directory: str = DEFAULT_CHECKPOINT_DIR,
        poll_interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
        audit_log_file_path: str = DEFAULT_AUDIT_LOG_FILE,
        should_auto_start_runner: bool = False
    ):
        """
        Initialize the HITL TUI launcher with configuration.
        
        Args:
            checkpoint_directory: Directory to monitor for checkpoint files
            poll_interval_seconds: How often to scan for new checkpoints (seconds)
            audit_log_file_path: Path to JSONL audit trail file
            should_auto_start_runner: Whether to auto-start workflow runner (future feature)
        """
        self.checkpoint_directory = checkpoint_directory
        self.poll_interval_seconds = poll_interval_seconds
        self.audit_log_file_path = Path(audit_log_file_path)
        self.should_auto_start_runner = should_auto_start_runner
        
        self.server: Optional[HITLUIServer] = None
        self.terminal_ui: Optional[HITLTerminalUI] = None
        self.is_shutting_down = False
        self.total_approvals_processed = 0
        
        # Set up audit logging infrastructure
        self._setup_audit_logging()
        
        # Register signal handler for graceful shutdown
        signal.signal(signal.SIGINT, self._handle_graceful_shutdown)
    
    def _setup_audit_logging(self):
        """
        Create audit trail file if it doesn't exist.
        
        Audit trail is JSONL (JSON Lines) format - one JSON object per line.
        This allows streaming append operations and easy parsing by compliance tools.
        """
        if not self.audit_log_file_path.exists():
            # Create empty file to ensure directory exists and file is writable
            self.audit_log_file_path.parent.mkdir(parents=True, exist_ok=True)
            self.audit_log_file_path.touch()
            print(f"✓ Audit trail initialized: {self.audit_log_file_path}")
    
    def _log_approval_to_audit_trail(
        self,
        checkpoint_id: str,
        decision: str,
        approval_notes: str
    ):
        """
        Append approval decision to audit trail in JSONL format.
        
        Each approval is written as a single JSON line with timestamp, checkpoint ID,
        decision, and notes. This creates an immutable audit log for compliance.
        
        Args:
            checkpoint_id: ID of approved checkpoint
            decision: "approved", "rejected", or "modified"
            approval_notes: Human-provided notes explaining the decision
        """
        audit_entry = {
            'timestamp': datetime.now().isoformat(),
            'checkpoint_id': checkpoint_id,
            'decision': decision,
            'notes': approval_notes,
            'audit_entry_type': 'approval'
        }
        
        try:
            with open(self.audit_log_file_path, 'a', encoding='utf-8') as audit_file_handle:
                # Write single JSON object per line (JSONL format)
                json.dump(audit_entry, audit_file_handle)
                audit_file_handle.write('\n')
            
            self.total_approvals_processed += 1
        
        except IOError as error:
            print(f"⚠ Warning: Could not write to audit trail: {error}")
    
    def _handle_graceful_shutdown(self, signal_number, stack_frame):
        """
        Handle Ctrl+C gracefully - log final statistics and exit cleanly.
        
        This prevents data loss by ensuring the UI has time to save any pending state
        before the process terminates. Final stats are logged to audit trail.
        
        Args:
            signal_number: Signal that triggered shutdown (SIGINT for Ctrl+C)
            stack_frame: Current stack frame (unused)
        """
        if self.is_shutting_down:
            # Prevent multiple shutdown attempts from nested signal handlers
            return
        
        self.is_shutting_down = True
        
        print("\n\n🛑 Shutdown requested (Ctrl+C detected)")
        
        # Log final statistics to audit trail
        shutdown_entry = {
            'timestamp': datetime.now().isoformat(),
            'audit_entry_type': 'shutdown',
            'total_approvals_processed': self.total_approvals_processed,
            'shutdown_reason': 'user_interrupt'
        }
        
        try:
            with open(self.audit_log_file_path, 'a', encoding='utf-8') as audit_file_handle:
                json.dump(shutdown_entry, audit_file_handle)
                audit_file_handle.write('\n')
        except IOError:
            # Don't crash during shutdown if audit log write fails
            pass
        
        print(f"✓ Audit trail updated with shutdown stats")
        print(f"✓ Total approvals processed this session: {self.total_approvals_processed}")
        print("\nTUI shutdown complete. Goodbye!\n")
        
        sys.exit(0)
    
    def run(self) -> int:
        """
        Start the HITL TUI and run until user exits or error occurs.
        
        Initializes server and UI components, starts polling loop, and handles
        graceful shutdown. Returns exit code for shell integration.
        
        Returns:
            0 on successful exit, 1 on error
        """
        try:
            # Initialize server component (file I/O and checkpoint monitoring)
            print(f"🚀 Starting HITL TUI Server...")
            print(f"   Checkpoint directory: {self.checkpoint_directory}")
            print(f"   Poll interval: {self.poll_interval_seconds}s")
            print(f"   Audit log: {self.audit_log_file_path}")
            print()
            
            self.server = HITLUIServer(checkpoint_dir=self.checkpoint_directory)
            original_submit_approval = self.server.submit_approval

            def submit_approval_with_audit(checkpoint_id, decision, notes=""):
                """Persist an approval and mirror it into the audit trail when successful."""
                was_submission_recorded = original_submit_approval(checkpoint_id, decision, notes)
                if was_submission_recorded:
                    decision_name = decision.value if hasattr(decision, "value") else str(decision)
                    self._log_approval_to_audit_trail(checkpoint_id, decision_name, notes)
                return was_submission_recorded

            self.server.submit_approval = submit_approval_with_audit
            
            # Initialize terminal UI component (Rich-based interactive display)
            self.terminal_ui = HITLTerminalUI(
                server=self.server,
                poll_interval_seconds=self.poll_interval_seconds
            )
            
            # Start interactive UI loop - blocks until user quits
            print("✓ HITL TUI ready. Press Ctrl+C to exit.\n")
            self.terminal_ui.run()
            
            # Normal exit path (user pressed 'q' to quit)
            return 0
        
        except Exception as error:
            print(f"\n❌ Fatal error in HITL TUI: {error}")
            return 1
    
    @staticmethod
    def parse_arguments() -> argparse.Namespace:
        """
        Parse command-line arguments for TUI configuration.
        
        Supports customization of checkpoint directory, polling interval,
        audit log path, and auto-start behavior.
        
        Returns:
            Namespace containing parsed argument values
        """
        argument_parser = argparse.ArgumentParser(
            description="HITL Terminal UI - Interactive approval dashboard for AI workflows",
            formatter_class=argparse.RawDescriptionHelpFormatter,
            epilog="""
Examples:
  # Start with default settings
  python hitl_tui_main.py
  
  # Custom checkpoint directory and faster polling
  python hitl_tui_main.py --checkpoint-dir /path/to/checkpoints --poll-interval-seconds 1.0
  
  # Enable auto-start of workflow runner (future feature)
  python hitl_tui_main.py --auto-start-runner
            """
        )
        
        argument_parser.add_argument(
            '--checkpoint-dir',
            type=str,
            default=DEFAULT_CHECKPOINT_DIR,
            help=f'Directory to monitor for checkpoint files (default: {DEFAULT_CHECKPOINT_DIR})'
        )
        
        argument_parser.add_argument(
            '--poll-interval-seconds',
            type=float,
            default=DEFAULT_POLL_INTERVAL_SECONDS,
            help=f'How often to scan for new checkpoints in seconds (default: {DEFAULT_POLL_INTERVAL_SECONDS})'
        )
        
        argument_parser.add_argument(
            '--auto-start-runner',
            action='store_true',
            help='Automatically start workflow runner in background (future feature)'
        )
        
        argument_parser.add_argument(
            '--audit-log-file',
            type=str,
            default=DEFAULT_AUDIT_LOG_FILE,
            help=f'Path to JSONL audit trail file (default: {DEFAULT_AUDIT_LOG_FILE})'
        )
        
        return argument_parser.parse_args()


def main() -> int:
    """
    Main entry point for HITL TUI launcher.
    
    Parses CLI arguments, creates launcher instance, and starts the UI.
    Returns exit code suitable for shell scripting.
    
    Returns:
        0 on success, 1 on error
    """
    parsed_arguments = HITLTUILauncher.parse_arguments()
    
    launcher = HITLTUILauncher(
        checkpoint_directory=parsed_arguments.checkpoint_dir,
        poll_interval_seconds=parsed_arguments.poll_interval_seconds,
        audit_log_file_path=parsed_arguments.audit_log_file,
        should_auto_start_runner=parsed_arguments.auto_start_runner
    )
    
    return launcher.run()


if __name__ == "__main__":
    sys.exit(main())
