# Purpose: Defines the Definition of Ready and Definition of Done evaluation criteria
# as named constants and structured types. Edit this file to customize criteria for your org.

from dataclasses import dataclass, field
from enum import Enum
from typing import List

class CriterionSeverity(Enum):
    REQUIRED = "required"    # Ticket fails DoR/DoD if this is missing
    RECOMMENDED = "recommended"  # Warning only — does not block

@dataclass
class EvaluationCriterion:
    """A single checklist item for DoR or DoD evaluation."""
    criterion_id: str
    description: str
    severity: CriterionSeverity
    guidance: str  # Human-readable hint shown when criterion fails

# ── Definition of Ready Criteria ──
DEFINITION_OF_READY_CRITERIA: List[EvaluationCriterion] = [
    EvaluationCriterion(
        criterion_id="dor-summary",
        description="Summary is descriptive and specific (not a placeholder)",
        severity=CriterionSeverity.REQUIRED,
        guidance="The summary should clearly describe what needs to be built. Avoid vague titles like 'Bug fix' or 'Update page'.",
    ),
    EvaluationCriterion(
        criterion_id="dor-description",
        description="Description is present and contains meaningful content",
        severity=CriterionSeverity.REQUIRED,
        guidance="Add a description explaining the business context, expected behavior, and any technical notes.",
    ),
    EvaluationCriterion(
        criterion_id="dor-acceptance-criteria",
        description="Acceptance criteria are defined",
        severity=CriterionSeverity.REQUIRED,
        guidance="Add a section titled 'Acceptance Criteria' with specific, testable conditions that define when this ticket is done.",
    ),
    EvaluationCriterion(
        criterion_id="dor-story-points",
        description="Story points / effort estimate is set",
        severity=CriterionSeverity.REQUIRED,
        guidance="Assign story points before moving to sprint planning.",
    ),
    EvaluationCriterion(
        criterion_id="dor-issue-type",
        description="Issue type is appropriate (not 'Task' used as a catch-all)",
        severity=CriterionSeverity.RECOMMENDED,
        guidance="Ensure the issue type reflects the nature of work: Story, Bug, Task, Spike, etc.",
    ),
    EvaluationCriterion(
        criterion_id="dor-priority",
        description="Priority is set",
        severity=CriterionSeverity.RECOMMENDED,
        guidance="Set a priority so the team can rank work correctly during sprint planning.",
    ),
    EvaluationCriterion(
        criterion_id="dor-assignee",
        description="Assignee or team is identified",
        severity=CriterionSeverity.RECOMMENDED,
        guidance="Assign the ticket to a team member or leave a note about which team owns it.",
    ),
]

# ── Definition of Done Criteria ──
DEFINITION_OF_DONE_CRITERIA: List[EvaluationCriterion] = [
    EvaluationCriterion(
        criterion_id="dod-status",
        description="Issue status is 'Done' or equivalent closed state",
        severity=CriterionSeverity.REQUIRED,
        guidance="Transition the issue to Done when all work is complete.",
    ),
    EvaluationCriterion(
        criterion_id="dod-resolution",
        description="Resolution is set (e.g., Fixed, Done, Won't Fix)",
        severity=CriterionSeverity.REQUIRED,
        guidance="Set the resolution field when closing the ticket.",
    ),
    EvaluationCriterion(
        criterion_id="dod-description-updated",
        description="Description reflects final implementation (not just original intent)",
        severity=CriterionSeverity.RECOMMENDED,
        guidance="Update the description or add a comment summarizing what was actually implemented.",
    ),
    EvaluationCriterion(
        criterion_id="dod-no-open-subtasks",
        description="No open child issues or subtasks remain",
        severity=CriterionSeverity.REQUIRED,
        guidance="Resolve or re-link all child tasks before marking the parent as Done.",
    ),
    EvaluationCriterion(
        criterion_id="dod-linked-pr",
        description="At least one remote link or PR reference exists",
        severity=CriterionSeverity.RECOMMENDED,
        guidance="Link the pull request or deployment reference to this ticket for traceability.",
    ),
]

# Minimum description length to be considered meaningful (in characters)
MINIMUM_MEANINGFUL_DESCRIPTION_LENGTH = 50

# Summary patterns that indicate a placeholder or vague title
VAGUE_SUMMARY_PATTERNS = [
    "bug fix",
    "update",
    "fix",
    "todo",
    "temp",
    "test ticket",
    "placeholder",
    "tbd",
    "wip",
]
