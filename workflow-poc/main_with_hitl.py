"""
Main entry point demonstrating HITL and pausable workflow capabilities.

This module shows how to use the POC with:
- Human-in-the-loop checkpoints for approval/feedback
- Pause capability for long-running tasks
- Resume capability from saved checkpoints
"""
from crew import run_development_workflow
from pausable_workflow import PausableWorkflowManager
from config import validate_config, print_config_info


def demonstrate_basic_workflow():
    """Run the basic workflow without HITL (original POC behavior)"""
    print("\n" + "="*60)
    print("DEMO 1: BASIC WORKFLOW (No HITL)")
    print("="*60)
    
    feature_description = """
    Add a user authentication system with the following requirements:
    - Email/password login
    - JWT token-based authentication
    - Password reset functionality
    - Rate limiting to prevent brute force attacks
    - Session management
    - Security best practices (password hashing, etc.)
    """
    
    try:
        result = run_development_workflow(feature_description)
        print("\n✅ Basic workflow completed")
        return result
    except Exception as e:
        print(f"\n❌ Workflow failed: {e}")
        return None


def demonstrate_hitl_workflow():
    """Run workflow with HITL checkpoints and human approval"""
    print("\n" + "="*60)
    print("DEMO 2: HITL WORKFLOW (With Human Checkpoints)")
    print("="*60)
    
    feature_description = """
    Add a user authentication system with the following requirements:
    - Email/password login
    - JWT token-based authentication  
    - Password reset functionality
    - Rate limiting to prevent brute force attacks
    - Session management
    - Security best practices (password hashing, etc.)
    """
    
    # Create workflow manager with HITL enabled
    workflow_manager = PausableWorkflowManager(
        feature_description=feature_description,
        enable_hitl=True
    )
    
    try:
        result = workflow_manager.run_with_hitl_checkpoints()
        workflow_manager.save_workflow_state()
        print("\n✅ HITL workflow completed")
        return result
    except Exception as e:
        print(f"\n❌ Workflow failed: {e}")
        return None


def demonstrate_checkpoint_recovery():
    """Show how to recover from a paused workflow checkpoint"""
    print("\n" + "="*60)
    print("DEMO 3: CHECKPOINT RECOVERY")
    print("="*60)
    
    feature_description = "Example feature for checkpoint demo"
    
    workflow_manager = PausableWorkflowManager(
        feature_description=feature_description,
        enable_hitl=True
    )
    
    # List available checkpoints
    available_checkpoints = workflow_manager.list_available_checkpoints()
    
    if not available_checkpoints:
        print("\n📋 No checkpoints available")
        print("   Run DEMO 1 or DEMO 2 first to create checkpoints")
        return
    
    print(f"\n📋 Available checkpoints ({len(available_checkpoints)}):")
    for i, checkpoint_id in enumerate(available_checkpoints, 1):
        print(f"   {i}. {checkpoint_id}")
    
    # Try to resume from first checkpoint
    if available_checkpoints:
        checkpoint_id = available_checkpoints[0]
        print(f"\n🔄 Attempting to resume from: {checkpoint_id}")
        
        output = workflow_manager.resume_from_checkpoint(checkpoint_id)
        if output:
            print(f"\n✅ Successfully resumed from checkpoint")
            print(f"   Output: {output[:100]}...")


def show_menu():
    """Display interactive menu for demos"""
    print("\n" + "="*60)
    print("AI DEVELOPMENT WORKFLOW - HITL & PAUSE DEMO")
    print("="*60)
    print("\nSelect a demo to run:")
    print("  1. Basic Workflow (Original POC - No HITL)")
    print("  2. HITL Workflow (With Human Checkpoints)")
    print("  3. Checkpoint Recovery Demo")
    print("  4. Run All Demos")
    print("  0. Exit")
    print("-"*60)


def main():
    """Main entry point with demo selection"""
    
    # Validate configuration
    print_config_info()
    is_valid, error_message = validate_config()
    if not is_valid:
        print(error_message)
        print("See POC-SETUP.md for instructions")
        return
    
    # Interactive menu
    while True:
        show_menu()
        choice = input("Enter your choice (0-4): ").strip()
        
        if choice == "1":
            demonstrate_basic_workflow()
        elif choice == "2":
            demonstrate_hitl_workflow()
        elif choice == "3":
            demonstrate_checkpoint_recovery()
        elif choice == "4":
            demonstrate_basic_workflow()
            demonstrate_hitl_workflow()
            demonstrate_checkpoint_recovery()
        elif choice == "0":
            print("\n👋 Exiting...")
            break
        else:
            print("\n❌ Invalid choice. Please try again.")
        
        # Ask if user wants to continue
        cont = input("\nPress Enter to continue (or 'q' to quit): ").strip().lower()
        if cont == 'q':
            print("\n👋 Exiting...")
            break


def run_simple_hitl_demo():
    """
    Simple non-interactive demo for running in scripts/CI.
    Just runs the HITL workflow once.
    """
    print("\n" + "="*60)
    print("SIMPLE HITL DEMO")
    print("="*60)
    
    feature_description = """
    Add a user authentication system with the following requirements:
    - Email/password login
    - JWT token-based authentication
    - Password reset functionality
    - Rate limiting to prevent brute force attacks
    - Session management
    - Security best practices (password hashing, etc.)
    """
    
    # Validate configuration
    print_config_info()
    is_valid, error_message = validate_config()
    if not is_valid:
        print(error_message)
        print("See POC-SETUP.md for instructions")
        return
    
    # Run with HITL
    workflow_manager = PausableWorkflowManager(
        feature_description=feature_description,
        enable_hitl=True
    )
    
    try:
        result = workflow_manager.run_with_hitl_checkpoints()
        workflow_manager.save_workflow_state()
        
        # Save results
        with open('hitl_result.txt', 'w') as f:
            f.write(str(result))
        
        print("\n✅ Results saved to hitl_result.txt")
        
    except Exception as e:
        print(f"\n❌ Error: {e}")
        print("\nTroubleshooting:")
        print("1. Check your API key is set correctly")
        print("2. Ensure you have internet connection")
        print("3. Check API quota/limits")
        print("4. See POC-SETUP.md for more help")


if __name__ == "__main__":
    # Uncomment the desired demo:
    main()  # Interactive menu
    # run_simple_hitl_demo()  # Simple non-interactive demo
