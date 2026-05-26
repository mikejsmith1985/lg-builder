"""
HITL UI Server for monitoring checkpoints and managing approval submissions.

This module provides the backend server logic for the HITL TUI feature. It scans checkpoint
files created by continuous_live_runner.py, returns pending approvals for human review,
and atomically records approval decisions back to checkpoint JSON files.
"""
import json
import os
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Dict, Any, List


# Constants for checkpoint file handling
DEFAULT_CHECKPOINT_DIR = ".hitl_checkpoints"


@dataclass
class HITLApprovalRequest:
    """
    Represents a checkpoint awaiting human approval in the TUI.
    
    This dataclass contains all metadata needed to render an approval request in the
    terminal UI, including the AI's output and current approval status.
    """
    checkpoint_id: str
    agent_role: str
    task_name: str
    task_output: str
    created_at: datetime
    requires_approval: bool
    current_status: str


class HITLDecision(Enum):
    """
    Human decision options for checkpoint approval.
    
    These map to TUI button actions when a human reviews AI-generated task output.
    """
    APPROVE = "approve"
    REJECT = "reject"
    MODIFY = "modify"


class HITLUIServer:
    """
    Backend server for HITL Terminal User Interface.
    
    This server monitors the checkpoint directory for pending approvals, provides
    structured data to the TUI for rendering, and atomically records human decisions
    back to checkpoint files. All file operations use atomic writes to prevent data
    corruption if the process crashes mid-write.
    """

    def __init__(self, checkpoint_dir: str = DEFAULT_CHECKPOINT_DIR):
        """
        Initialize HITL UI Server.
        
        Args:
            checkpoint_dir: Directory where checkpoint JSON files are stored.
                           Created automatically if it does not exist.
        """
        self.checkpoint_dir = checkpoint_dir
        
        # Create checkpoint directory if it doesn't exist
        if not os.path.exists(self.checkpoint_dir):
            os.makedirs(self.checkpoint_dir)

    def get_pending_approvals(self) -> List[HITLApprovalRequest]:
        """
        Scan checkpoint directory and return all pending approvals.
        
        This method reads all .json files in the checkpoint directory, filters for
        checkpoints with status='pending', and returns them as structured approval
        request objects for the TUI to render.
        
        Returns:
            List of HITLApprovalRequest objects representing pending checkpoints.
            Empty list if no pending approvals exist.
        """
        pending_approvals = []
        
        # Scan checkpoint directory for JSON files
        if not os.path.exists(self.checkpoint_dir):
            return pending_approvals
        
        for filename in os.listdir(self.checkpoint_dir):
            if not filename.endswith(".json"):
                continue
            
            checkpoint_id = filename.replace(".json", "")
            checkpoint_data = self._load_checkpoint(checkpoint_id)
            
            # Filter for pending status only
            if checkpoint_data.get("approval_status") == "pending":
                approval_request = self._parse_checkpoint_to_approval_request(checkpoint_data)
                if approval_request:
                    pending_approvals.append(approval_request)
        
        return pending_approvals

    def submit_approval(
        self, 
        checkpoint_id: str, 
        decision: HITLDecision, 
        notes: str = ""
    ) -> bool:
        """
        Submit human approval decision for a checkpoint.
        
        This method atomically updates the checkpoint JSON file with the human's
        decision, notes, and timestamp. Uses atomic write pattern (temp file → rename)
        to prevent data corruption if the process crashes during the write operation.
        
        Args:
            checkpoint_id: ID of the checkpoint to approve/reject/modify
            decision: HITLDecision enum value (APPROVE/REJECT/MODIFY)
            notes: Optional human notes explaining the decision (for audit trail)
        
        Returns:
            True if approval was successfully recorded, False if checkpoint not found
        """
        checkpoint_data = self._load_checkpoint(checkpoint_id)
        
        if not checkpoint_data:
            return False
        
        # Update checkpoint with approval information
        checkpoint_data["approval_decision"] = decision.value
        checkpoint_data["approval_notes"] = notes
        checkpoint_data["approved_at"] = datetime.now().isoformat()
        
        # Map decision to status for consistency with existing checkpoint schema
        if decision == HITLDecision.APPROVE:
            checkpoint_data["approval_status"] = "approved"
        elif decision == HITLDecision.REJECT:
            checkpoint_data["approval_status"] = "rejected"
        elif decision == HITLDecision.MODIFY:
            checkpoint_data["approval_status"] = "modified"
        
        # Atomic write to prevent corruption
        return self._save_checkpoint(checkpoint_id, checkpoint_data)

    def get_approval_history(self, limit: int = 20) -> List[HITLApprovalRequest]:
        """
        Retrieve recent approval history for audit and review.
        
        Returns checkpoints with finalized decisions (approved/rejected/modified),
        excluding pending checkpoints. Results are sorted by timestamp descending
        (newest first) to show recent activity.
        
        Args:
            limit: Maximum number of history items to return (default 20)
        
        Returns:
            List of HITLApprovalRequest objects for approved/rejected checkpoints,
            ordered by timestamp descending (newest first)
        """
        approval_history = []
        
        if not os.path.exists(self.checkpoint_dir):
            return approval_history
        
        for filename in os.listdir(self.checkpoint_dir):
            if not filename.endswith(".json"):
                continue
            
            checkpoint_id = filename.replace(".json", "")
            checkpoint_data = self._load_checkpoint(checkpoint_id)
            
            # Include only finalized decisions (exclude pending)
            status = checkpoint_data.get("approval_status", "")
            if status in ["approved", "rejected", "modified"]:
                approval_request = self._parse_checkpoint_to_approval_request(checkpoint_data)
                if approval_request:
                    approval_history.append(approval_request)
        
        # Sort by timestamp descending (newest first)
        approval_history.sort(key=lambda req: req.created_at, reverse=True)
        
        # Apply limit
        return approval_history[:limit]

    def _load_checkpoint(self, checkpoint_id: str) -> Dict[str, Any]:
        """
        Load checkpoint data from JSON file.
        
        Args:
            checkpoint_id: ID of the checkpoint to load
        
        Returns:
            Dictionary containing checkpoint data, or empty dict if file not found
            or JSON is malformed (prevents crashes from corrupted files)
        """
        checkpoint_path = os.path.join(self.checkpoint_dir, f"{checkpoint_id}.json")
        
        if not os.path.exists(checkpoint_path):
            return {}
        
        try:
            with open(checkpoint_path, "r") as checkpoint_file:
                return json.load(checkpoint_file)
        except (json.JSONDecodeError, IOError):
            # Return empty dict on malformed JSON or read errors to prevent crashes
            return {}

    def _save_checkpoint(self, checkpoint_id: str, data: Dict[str, Any]) -> bool:
        """
        Save checkpoint data to JSON file using atomic write pattern.
        
        Atomic write prevents data corruption if the process crashes mid-write.
        The pattern is: write to .tmp file → rename to .json (rename is atomic on
        Windows and Unix systems).
        
        Args:
            checkpoint_id: ID of the checkpoint to save
            data: Dictionary to serialize as JSON
        
        Returns:
            True if save succeeded, False otherwise
        """
        checkpoint_path = os.path.join(self.checkpoint_dir, f"{checkpoint_id}.json")
        temp_path = f"{checkpoint_path}.tmp"
        
        try:
            # Write to temporary file first
            with open(temp_path, "w") as temp_file:
                json.dump(data, temp_file, indent=2)
            
            # Atomic rename (overwrites existing .json file)
            os.replace(temp_path, checkpoint_path)
            
            return True
        except (IOError, OSError):
            # Clean up temp file if it exists
            if os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except OSError:
                    pass  # Ignore cleanup errors
            return False

    def _parse_checkpoint_to_approval_request(
        self, 
        checkpoint_data: Dict[str, Any]
    ) -> HITLApprovalRequest | None:
        """
        Parse checkpoint JSON dict into HITLApprovalRequest object.
        
        Maps checkpoint schema fields to approval request dataclass. Handles missing
        fields gracefully by providing sensible defaults.
        
        Args:
            checkpoint_data: Dictionary from checkpoint JSON file
        
        Returns:
            HITLApprovalRequest object, or None if required fields are missing
        """
        # Require minimum fields for valid approval request
        if not checkpoint_data.get("checkpoint_id"):
            return None
        
        # Parse timestamp with fallback to current time if malformed
        timestamp_str = checkpoint_data.get("timestamp", "")
        try:
            created_at = datetime.fromisoformat(timestamp_str)
        except (ValueError, TypeError):
            created_at = datetime.now()
        
        return HITLApprovalRequest(
            checkpoint_id=checkpoint_data.get("checkpoint_id", ""),
            agent_role=checkpoint_data.get("agent_role", "Unknown"),
            task_name=checkpoint_data.get("task_name", ""),
            task_output=checkpoint_data.get("task_output", ""),
            created_at=created_at,
            requires_approval=checkpoint_data.get("requires_human_approval", True),
            current_status=checkpoint_data.get("approval_status", "pending"),
        )
