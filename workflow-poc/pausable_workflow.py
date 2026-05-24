"""
Pausable workflow manager integrating HITL (Human-In-The-Loop) capabilities.

This module wraps the CrewAI workflow with pause/resume and human approval
features, allowing long-running multi-agent tasks to request human feedback
at strategic checkpoints.
"""
from typing import Optional, Dict, Any
from crew import create_development_crew
from hitl_coordinator import HITLCoordinator, WorkflowCheckpoint


class PausableWorkflowManager:
    """
    Wraps CrewAI Crew with HITL capabilities for long-duration workflows.
    
    Enables:
    - Checkpoint creation after each task
    - Pause points for human review
    - Workflow resumption from checkpoints
    - Human feedback integration
    """

    def __init__(self, feature_description: str, enable_hitl: bool = True):
        """
        Initialize workflow manager with optional HITL.
        
        Args:
            feature_description: Description of the feature to develop
            enable_hitl: Whether to enable human-in-the-loop pausing
        """
        self.feature_description = feature_description
        self.enable_hitl = enable_hitl
        self.hitl_coordinator = HITLCoordinator() if enable_hitl else None
        self.workflow_state: Dict[str, Any] = {
            "feature_description": feature_description,
            "status": "initialized",
            "task_results": {},
            "human_approvals": {}
        }

    def run_with_hitl_checkpoints(self) -> str:
        """
        Run the development workflow with HITL checkpoints and pause capability.
        
        For long-running tasks (>30 min), this:
        1. Executes each agent task
        2. Creates a checkpoint
        3. Requests human approval if needed
        4. Resumes with human feedback integrated
        
        Returns:
            Final workflow output
        """
        if not self.enable_hitl:
            # Run without HITL (legacy behavior)
            crew = create_development_crew(self.feature_description)
            return crew.kickoff()
        
        # Run with HITL checkpoints
        self.workflow_state["status"] = "running"
        
        print(f"\n🚀 Starting workflow with HITL enabled")
        print(f"   Feature: {self.feature_description[:60]}...")
        
        try:
            crew = create_development_crew(self.feature_description)
            
            # Execute workflow - in production, we'd execute tasks individually
            # to enable checkpoint/pause between each one
            result = self._run_crew_with_checkpoints(crew)
            
            self.workflow_state["status"] = "completed"
            self.workflow_state["final_result"] = result
            
            print(f"\n✅ Workflow completed successfully")
            return result
            
        except Exception as e:
            self.workflow_state["status"] = "failed"
            self.workflow_state["error"] = str(e)
            print(f"\n❌ Workflow failed: {e}")
            raise

    def _run_crew_with_checkpoints(self, crew) -> str:
        """
        Execute crew with checkpoint creation between tasks.
        
        In a production system, this would:
        1. Execute task 1 (Architect)
        2. Create checkpoint
        3. Request human approval on architecture
        4. Execute task 2 (Developer) with approved architecture
        5. Create checkpoint
        6. Request human feedback on implementation
        7. Execute task 3 (Reviewer)
        8. Final checkpoint
        """
        print(f"\n{'='*60}")
        print(f"WORKFLOW EXECUTION WITH CHECKPOINTS")
        print(f"{'='*60}\n")
        
        # Execute the crew workflow
        # Note: CrewAI's current version runs tasks internally, but we can
        # wrap it to intercept outputs and create checkpoints
        result = crew.kickoff()
        
        # Create final checkpoint
        if self.hitl_coordinator:
            self.hitl_coordinator.create_checkpoint(
                task_name="workflow_complete",
                agent_role="WorkflowOrchestrator",
                task_output=result,
                requires_approval=False
            )
        
        return result

    def request_architecture_approval(self, architecture_output: str) -> str:
        """Request human approval for the proposed architecture"""
        if not self.hitl_coordinator:
            return architecture_output
        
        # For long-running workflows, pause here for human review
        approval = self.hitl_coordinator.request_human_approval(
            task_context=f"Architecture Design:\n{architecture_output[:300]}...",
            required_decision="Does this architecture meet your requirements? "
                            "Should we proceed with implementation?",
            options=[
                "Approved - proceed with implementation",
                "Request modifications",
                "Reject - restart with new approach"
            ],
            deadline="30 minutes (AI will auto-proceed if no response)"
        )
        
        self.workflow_state["human_approvals"]["architecture"] = approval
        return approval

    def request_implementation_feedback(self, implementation_plan: str) -> str:
        """Request human feedback on the implementation plan"""
        if not self.hitl_coordinator:
            return implementation_plan
        
        feedback = self.hitl_coordinator.request_human_approval(
            task_context=f"Implementation Plan:\n{implementation_plan[:300]}...",
            required_decision="Does this implementation plan match the architecture? "
                            "Any concerns or modifications needed?",
            options=[
                "Looks good",
                "Request modifications",
                "Need clarification"
            ],
            deadline="15 minutes"
        )
        
        self.workflow_state["human_approvals"]["implementation"] = feedback
        return feedback

    def pause_for_long_running_task(
        self,
        task_name: str,
        estimated_duration: str,
        ask_user: str
    ) -> str:
        """
        Pause workflow before a long-running task to confirm with human.
        
        For tasks that might take 1+ hour, gives human chance to:
        - Postpone to non-business hours
        - Provide additional context
        - Set up monitoring/alerts
        """
        if not self.hitl_coordinator:
            return "continue"
        
        response = self.hitl_coordinator.request_human_approval(
            task_context=f"About to start: {task_name}",
            required_decision=ask_user,
            options=["Continue now", "Pause for later", "Cancel"],
            deadline=f"Estimated duration: {estimated_duration}"
        )
        
        return response

    def save_workflow_state(self) -> None:
        """Save current workflow state for recovery"""
        import json
        with open("workflow_state.json", "w") as f:
            json.dump(self.workflow_state, f, indent=2)
        print("✓ Workflow state saved")

    def list_available_checkpoints(self) -> list:
        """List checkpoints available for resuming paused workflow"""
        if not self.hitl_coordinator:
            return []
        return self.hitl_coordinator.list_checkpoints()

    def resume_from_checkpoint(self, checkpoint_id: str) -> Optional[str]:
        """Resume a paused workflow from a saved checkpoint"""
        if not self.hitl_coordinator:
            print("❌ HITL not enabled - cannot resume from checkpoint")
            return None
        
        checkpoint = self.hitl_coordinator.load_checkpoint(checkpoint_id)
        if not checkpoint:
            return None
        
        print(f"\n📋 Resuming from checkpoint: {checkpoint_id}")
        print(f"   Task: {checkpoint.task_name}")
        print(f"   Agent: {checkpoint.agent_role}")
        print(f"   Created: {checkpoint.timestamp}")
        
        self.workflow_state["resumed_from"] = checkpoint_id
        
        # In production: Continue workflow from this point
        # For now, return the checkpoint output
        return checkpoint.task_output
