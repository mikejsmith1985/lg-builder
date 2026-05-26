"""
Quick demo script - runs HITL demo 1 automatically
"""
from demo_hitl_interactive import demo_simple_checkpoint_workflow, demo_human_approval_flow, demo_approval_tracking, demo_multi_agent_workflow

if __name__ == "__main__":
    print("\n🎬 Running HITL Demos...\n")
    
    print("=" * 70)
    print("DEMO 1: Checkpoint & Recovery Workflow")
    print("=" * 70)
    demo_simple_checkpoint_workflow()
    
    print("\n\n" + "=" * 70)
    print("DEMO 2: Human Approval Requests")
    print("=" * 70)
    demo_human_approval_flow()
    
    print("\n\n" + "=" * 70)
    print("DEMO 3: Approval Tracking")
    print("=" * 70)
    demo_approval_tracking()
    
    print("\n\n" + "=" * 70)
    print("DEMO 4: Complete Multi-Agent Workflow")
    print("=" * 70)
    demo_multi_agent_workflow()
    
    print("\n✅ All demos completed!")
    print("Check .demo_checkpoints/ for saved workflow states\n")
