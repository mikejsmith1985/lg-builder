"""
Task definitions for the AI development workflow POC
"""
from crewai import Task
from agents import architect_agent, developer_agent, reviewer_agent


def create_architecture_task(feature_description: str) -> Task:
    """Create a task for designing the architecture"""
    return Task(
        description=f"""Design the architecture for the following feature:

        {feature_description}

        Your design should include:
        1. High-level component architecture
        2. Data flow and interactions
        3. Key design decisions and trade-offs
        4. Security considerations
        5. Scalability considerations
        6. Testing strategy

        Provide a clear, actionable design document.""",
        agent=architect_agent,
        expected_output="A detailed architectural design document"
    )


def create_implementation_task(architecture_output: str) -> Task:
    """Create a task for implementing the solution"""
    return Task(
        description=f"""Based on this architectural design:

        {architecture_output}

        Create a detailed implementation plan including:
        1. File structure and organization
        2. Key functions/classes to implement
        3. External dependencies needed
        4. Database schema changes (if any)
        5. API endpoints (if applicable)
        6. Unit test specifications

        Provide pseudocode or code snippets for critical components.""",
        agent=developer_agent,
        expected_output="A comprehensive implementation plan with code structure"
    )


def create_review_task() -> Task:
    """Create a task for reviewing the implementation"""
    return Task(
        description="""Review the architectural design and implementation plan.

        Check for:
        1. Security vulnerabilities (SQL injection, XSS, authentication issues)
        2. Performance bottlenecks
        3. Edge cases not handled
        4. Code quality and maintainability issues
        5. Test coverage gaps
        6. Scalability concerns
        7. Compliance with coding standards

        Provide a list of issues found (if any) and recommendations.
        If everything looks good, approve for implementation.""",
        agent=reviewer_agent,
        expected_output="A detailed review report with findings and recommendations"
    )
