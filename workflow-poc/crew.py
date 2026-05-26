"""
Crew orchestration for the AI development workflow
"""
from crewai import Crew, Process
from agents import architect_agent, developer_agent, reviewer_agent
from tasks import create_architecture_task, create_implementation_task, create_review_task


def create_development_crew(feature_description: str) -> Crew:
    """
    Creates a crew to handle the complete feature development workflow
    """

    # Create tasks
    architecture_task = create_architecture_task(feature_description)
    implementation_task = create_implementation_task(
        "{architecture_task.output}"  # This references the previous task's output
    )
    review_task = create_review_task()

    # Create the crew with sequential process
    crew = Crew(
        agents=[architect_agent, developer_agent, reviewer_agent],
        tasks=[architecture_task, implementation_task, review_task],
        process=Process.sequential,  # Tasks run in order
        verbose=2  # Show detailed output
    )

    return crew


def run_development_workflow(feature_description: str) -> str:
    """
    Runs the complete development workflow for a feature

    Args:
        feature_description: Description of the feature to develop

    Returns:
        Final output from the workflow
    """
    print(f"\n{'='*60}")
    print(f"Starting AI Development Workflow")
    print(f"{'='*60}\n")
    print(f"Feature: {feature_description}\n")

    crew = create_development_crew(feature_description)
    result = crew.kickoff()

    print(f"\n{'='*60}")
    print(f"Workflow Complete!")
    print(f"{'='*60}\n")

    return result
