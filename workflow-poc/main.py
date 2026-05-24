"""
Main entry point for the AI development workflow POC

This demonstrates a simple 3-agent workflow for feature development:
1. Architect designs the solution
2. Developer creates implementation plan
3. Reviewer validates and approves
"""
from crew import run_development_workflow
from config import validate_config, print_config_info


def main():
    """
    Run the POC with a sample feature request
    """

    # Print configuration info
    print_config_info()

    # Validate configuration
    is_valid, error_message = validate_config()
    if not is_valid:
        print(error_message)
        print("See POC-SETUP.md for instructions")
        return

    # Example feature request
    feature_description = """
    Add a user authentication system with the following requirements:
    - Email/password login
    - JWT token-based authentication
    - Password reset functionality
    - Rate limiting to prevent brute force attacks
    - Session management
    - Security best practices (password hashing, etc.)
    """

    # Run the workflow
    try:
        result = run_development_workflow(feature_description)

        # Save results
        with open('output_result.txt', 'w') as f:
            f.write(str(result))

        print("\nResults saved to output_result.txt")

    except Exception as e:
        print(f"\nError running workflow: {e}")
        print("\nTroubleshooting:")
        print("1. Check your API key is set correctly")
        print("2. Ensure you have internet connection")
        print("3. Check API quota/limits")
        print("4. See POC-SETUP.md for more help")


if __name__ == "__main__":
    main()
