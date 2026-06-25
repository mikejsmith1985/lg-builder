"""
Interactive HITL demo - Shows the pause/resume workflow in isolation.

This is a simplified demo that shows the HITL system in action with mocked AI agents.
Great for understanding the pause/resume/checkpoint flow without an orchestration layer.
"""
from hitl_coordinator import HITLCoordinator
import time


def print_header(text):
    """Print formatted header"""
    print(f"\n{'='*70}")
    print(f"  {text}")
    print(f"{'='*70}\n")


def print_section(text):
    """Print formatted section"""
    print(f"\n{'─'*70}")
    print(f"  {text}")
    print(f"{'─'*70}\n")


def demo_simple_checkpoint_workflow():
    """Show basic checkpoint/recovery workflow"""
    print_header("DEMO 1: Checkpoint & Recovery Workflow")
    
    coordinator = HITLCoordinator(checkpoint_directory=".demo_checkpoints")
    
    # Simulate 3-agent workflow
    print("🤖 ARCHITECT AGENT: Designing system architecture...")
    print("   - Analyzing requirements")
    print("   - Designing database schema")
    print("   - Planning API endpoints")
    time.sleep(1)
    
    architecture_output = """
    ARCHITECTURE DESIGN:
    - Frontend: React with TypeScript
    - Backend: Python with FastAPI
    - Database: PostgreSQL with Redis cache
    - Auth: JWT tokens with refresh rotation
    - API: RESTful with OpenAPI docs
    """
    
    checkpoint1 = coordinator.create_checkpoint(
        task_name="architecture_design",
        agent_role="Software Architect",
        task_output=architecture_output,
        requires_approval=True
    )
    
    print("\n✅ Architecture checkpoint saved!")
    print(f"   ID: {checkpoint1.checkpoint_id}\n")
    
    time.sleep(1)
    print("🤖 DEVELOPER AGENT: Creating implementation plan...")
    print("   - File structure: src/api, src/models, src/auth")
    print("   - Dependencies: FastAPI, SQLAlchemy, Pydantic")
    print("   - Tests: pytest with coverage")
    time.sleep(1)
    
    implementation_output = """
    IMPLEMENTATION PLAN:
    - Create main.py with FastAPI app
    - Define models: User, Token, RefreshToken
    - Implement auth routes: /login, /register, /refresh
    - Add middleware for JWT verification
    - Create database migrations
    """
    
    checkpoint2 = coordinator.create_checkpoint(
        task_name="implementation_plan",
        agent_role="Senior Developer",
        task_output=implementation_output,
        requires_approval=True
    )
    
    print("\n✅ Implementation checkpoint saved!")
    print(f"   ID: {checkpoint2.checkpoint_id}\n")
    
    time.sleep(1)
    print("🤖 REVIEWER AGENT: Analyzing for quality & security...")
    print("   - Checking security vulnerabilities")
    print("   - Verifying test coverage")
    print("   - Confirming performance")
    time.sleep(1)
    
    review_output = """
    REVIEW REPORT:
    ✅ Security: Excellent JWT implementation
    ✅ Performance: Good use of caching
    ⚠️  Coverage: Need 85%+ test coverage
    ✅ Maintainability: Clear code structure
    RECOMMENDATION: Approved with test coverage requirement
    """
    
    checkpoint3 = coordinator.create_checkpoint(
        task_name="code_review",
        agent_role="Code Reviewer",
        task_output=review_output,
        requires_approval=False
    )
    
    print("\n✅ Review checkpoint saved!")
    print(f"   ID: {checkpoint3.checkpoint_id}\n")
    
    # Show all checkpoints
    print_section("ALL SAVED CHECKPOINTS")
    all_checkpoints = coordinator.list_checkpoints()
    for i, cp_id in enumerate(all_checkpoints, 1):
        print(f"  {i}. {cp_id}")
    
    print(f"\n✅ Total checkpoints: {len(all_checkpoints)}")
    
    # Simulate recovery
    print_section("RECOVERY DEMO: Restarting from checkpoint 2")
    print("💥 Simulating computer crash...")
    time.sleep(1)
    print("🔄 Restarting system...")
    time.sleep(1)
    
    recovered = coordinator.load_checkpoint(checkpoint2.checkpoint_id)
    print(f"\n✅ Recovered checkpoint: {recovered.checkpoint_id}")
    print(f"   Agent: {recovered.agent_role}")
    print(f"   Status: {recovered.approval_status}")
    print(f"   Output preview: {recovered.task_output[:100]}...\n")
    
    print("✅ READY TO RESUME FROM HERE!")


def demo_human_approval_flow():
    """Show human approval request flow"""
    print_header("DEMO 2: Human Approval Request Flow")
    
    coordinator = HITLCoordinator(checkpoint_directory=".demo_checkpoints")
    
    # Create a checkpoint first
    architecture = """
    PROPOSED ARCHITECTURE:
    - Use OAuth2 for authentication instead of JWT
    - Store sessions in Redis
    - Implement rate limiting on all endpoints
    """
    
    checkpoint = coordinator.create_checkpoint(
        "auth_architecture",
        "Architect",
        architecture
    )
    
    print("✅ Architect has finished designing!\n")
    
    # Simulate approval request (non-interactive version)
    print_section("HUMAN APPROVAL CHECKPOINT")
    print("🛑 WORKFLOW PAUSED - WAITING FOR HUMAN APPROVAL\n")
    
    print("📋 CONTEXT:")
    print("   The Architect has designed the authentication system")
    print("   using OAuth2 and Redis sessions.\n")
    
    print("❓ DECISION NEEDED:")
    print("   Do you approve this architecture approach?")
    print("   - Pros: Industry standard, good security")
    print("   - Cons: More complex than JWT\n")
    
    print("📌 OPTIONS:")
    print("   1. Approve - proceed with OAuth2 approach")
    print("   2. Modify - use JWT instead")
    print("   3. Reject - try completely different approach\n")
    
    # For demo, show what would happen with each choice
    print("─" * 70)
    print("DEMO RESPONSES:\n")
    
    print("✅ If human chooses: '1' (Approve)")
    print("   → Workflow resumes")
    print("   → Developer starts implementation")
    print("   → Next checkpoint after dev completes\n")
    
    print("🔧 If human chooses: '2' (Modify to JWT)")
    print("   → Architect gets feedback")
    print("   → Architecture modified to use JWT")
    print("   → New checkpoint created")
    print("   → Workflow resumes with updated design\n")
    
    print("❌ If human chooses: '3' (Reject)")
    print("   → Workflow stops")
    print("   → Return to requirements analysis")
    print("   → Architect starts over with new approach\n")


def demo_approval_tracking():
    """Show how approvals are tracked"""
    print_header("DEMO 3: Approval Tracking & Audit Trail")
    
    coordinator = HITLCoordinator(checkpoint_directory=".demo_checkpoints")
    
    # Simulate workflow with approvals
    print("Creating workflow with human approvals...\n")
    
    # Phase 1
    cp1 = coordinator.create_checkpoint(
        "requirements",
        "Analyst",
        "Requirements: User auth, JWT, rate limiting"
    )
    print("✅ Requirements checkpoint created")
    print("   Status: PENDING (awaiting approval)\n")
    
    time.sleep(0.5)
    
    # Phase 2
    cp2 = coordinator.create_checkpoint(
        "architecture",
        "Architect",
        "Architecture: FastAPI + PostgreSQL + Redis"
    )
    print("✅ Architecture checkpoint created")
    print("   Status: PENDING (awaiting approval)\n")
    
    time.sleep(0.5)
    
    # Phase 3
    cp3 = coordinator.create_checkpoint(
        "implementation",
        "Developer",
        "Implementation: Code complete with tests"
    )
    print("✅ Implementation checkpoint created")
    print("   Status: PENDING (awaiting approval)\n")
    
    # Show the audit trail
    print_section("AUDIT TRAIL")
    print("All checkpoints saved to disk:\n")
    
    checkpoints = coordinator.list_checkpoints()
    for i, cp_id in enumerate(checkpoints[-3:], 1):  # Show last 3
        cp = coordinator.load_checkpoint(cp_id)
        print(f"{i}. {cp.checkpoint_id}")
        print(f"   Agent: {cp.agent_role}")
        print(f"   Status: {cp.approval_status}")
        print(f"   Timestamp: {cp.timestamp}")
        print()
    
    print("💾 Each checkpoint is saved as JSON file")
    print("📋 Provides complete audit trail for compliance")
    print("🔐 Immutable record of all approvals")


def demo_multi_agent_workflow():
    """Show complete multi-agent workflow"""
    print_header("DEMO 4: Complete Multi-Agent Workflow with Pauses")
    
    coordinator = HITLCoordinator(checkpoint_directory=".demo_checkpoints")
    
    print("🚀 STARTING: Build User Authentication System\n")
    
    workflow = [
        {
            "agent": "👨 ARCHITECT",
            "action": "Designs system architecture",
            "output": "Use FastAPI + JWT + PostgreSQL + Redis caching",
            "needs_approval": True,
            "pause_reason": "Design review needed"
        },
        {
            "agent": "👨 DEVELOPER",
            "action": "Creates implementation plan",
            "output": "Structure: api/, models/, auth/, tests/",
            "needs_approval": True,
            "pause_reason": "Code structure review"
        },
        {
            "agent": "👨 REVIEWER",
            "action": "Validates quality & security",
            "output": "Security: ✅ Performance: ✅ Tests: ⚠️ (85% needed)",
            "needs_approval": False,
            "pause_reason": "Review complete"
        }
    ]
    
    for step_num, step in enumerate(workflow, 1):
        print(f"STEP {step_num}: {step['agent']} - {step['action']}")
        print(f"─" * 70)
        print(f"Output: {step['output']}\n")
        
        # Create checkpoint
        checkpoint = coordinator.create_checkpoint(
            f"step_{step_num}",
            step['agent'].replace("👨 ", "").strip(),
            step['output'],
            requires_approval=step['needs_approval']
        )
        
        if step['needs_approval']:
            print(f"🛑 WORKFLOW PAUSED")
            print(f"   Reason: {step['pause_reason']}")
            print(f"   Waiting for human approval...")
            print(f"   Checkpoint saved: {checkpoint.checkpoint_id}\n")
            time.sleep(0.5)
            print(f"✅ APPROVED by human reviewer\n")
        else:
            print(f"✅ Complete\n")
        
        time.sleep(0.5)
    
    print("=" * 70)
    print("🎉 WORKFLOW COMPLETE!")
    print("=" * 70)
    print("\nAll work saved in checkpoints:")
    for cp in coordinator.list_checkpoints()[-3:]:
        print(f"  ✅ {cp}")
    print("\nReady to deploy or recover at any point!")


def show_menu():
    """Show interactive menu"""
    print("\n" + "=" * 70)
    print("  HITL & PAUSING WORKFLOW - INTERACTIVE DEMO")
    print("=" * 70)
    print("\nSelect a demo:\n")
    print("  1. Checkpoint & Recovery Workflow")
    print("  2. Human Approval Request Flow")
    print("  3. Approval Tracking & Audit Trail")
    print("  4. Complete Multi-Agent Workflow")
    print("  5. Run All Demos")
    print("  0. Exit\n")
    print("-" * 70)


def main():
    """Main interactive demo"""
    while True:
        show_menu()
        choice = input("Enter your choice (0-5): ").strip()
        
        if choice == "1":
            demo_simple_checkpoint_workflow()
        elif choice == "2":
            demo_human_approval_flow()
        elif choice == "3":
            demo_approval_tracking()
        elif choice == "4":
            demo_multi_agent_workflow()
        elif choice == "5":
            demo_simple_checkpoint_workflow()
            input("\nPress Enter to continue...")
            demo_human_approval_flow()
            input("\nPress Enter to continue...")
            demo_approval_tracking()
            input("\nPress Enter to continue...")
            demo_multi_agent_workflow()
        elif choice == "0":
            print("\n👋 Exiting demo. Thanks for watching!\n")
            break
        else:
            print("\n❌ Invalid choice. Please try again.\n")
        
        # Ask if user wants to continue
        cont = input("\nPress Enter to continue (or 'q' to quit): ").strip().lower()
        if cont == 'q':
            print("\n👋 Exiting demo.\n")
            break


if __name__ == "__main__":
    main()
