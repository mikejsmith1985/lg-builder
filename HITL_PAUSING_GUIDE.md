# HITL & Pausable Workflow Guide

## Overview

The HITL (Human-In-The-Loop) and pausable workflow extension enables long-running multi-agent AI tasks to **pause at strategic checkpoints** and collect human feedback before proceeding.

**When is this critical?**
- Tasks estimated to take >30 minutes
- High-stakes decisions requiring human judgment
- Workflows that cross organizational boundaries
- Compliance-heavy processes needing audit trails

---

## Core Concepts (Explained Like You're 5)

Imagine a long road trip with multiple stops:

### Without HITL
```
Your car (AI agents) drives non-stop:
🚗 → Architect designs everything → Developer codes everything → Reviewer checks everything
   [No breaks, no input, no control]
```

### With HITL
```
Your car pulls over at checkpoints:
🚗 → ✋ STOP [Checkpoint 1] 
     👤 "Does the map look right?" 
     ✅ Human approves
     → Developer codes 
     ✋ STOP [Checkpoint 2]
     👤 "Is the code doing what we want?"
     ✅ Human approves & suggests changes
     → Reviewer validates
     ✅ Done!
```

**Key difference:** Humans stay in control. The AI asks permission before big decisions.

---

## File Structure

```
workflow-poc/
├── hitl_coordinator.py          # Core HITL logic (pausing, checkpoints)
├── pausable_workflow.py          # Wraps CrewAI with pause/resume
├── main_with_hitl.py             # Demo of HITL workflow
├── test_hitl_workflow.py          # Tests for pause/resume
├── main.py                        # Original POC (no HITL)
└── .hitl_checkpoints/             # Auto-created: saved workflow states
```

---

## How It Works

### Step 1: Create Checkpoints
After each task completes, save its output:

```python
# File: hitl_coordinator.py
checkpoint = coordinator.create_checkpoint(
    task_name="architecture",
    agent_role="Software Architect", 
    task_output="High-level system design...",
    requires_approval=True
)
```

**What gets saved:**
- ✅ Task name & agent role
- ✅ Complete task output  
- ✅ Timestamp
- ✅ Approval status

**Where:** `.hitl_checkpoints/` directory as JSON files

---

### Step 2: Request Human Approval
Pause the workflow and ask a human to review:

```python
# File: pausable_workflow.py
approval = workflow_manager.request_architecture_approval(
    architecture_output="..."
)
# Workflow pauses here ⏸️ until human responds
```

**Possible responses:**
1. ✅ "Approved - proceed"
2. 🔧 "Request modifications"  
3. ❌ "Reject - try again"

---

### Step 3: Resume or Modify
- If approved → Continue to next agent
- If modifications needed → Human provides feedback → Continue
- If rejected → Restart with new approach

---

## Usage Examples

### Example 1: Basic HITL Workflow

```python
# File: main_with_hitl.py
from pausable_workflow import PausableWorkflowManager

feature = "Add user authentication system"

# Create manager with HITL enabled
manager = PausableWorkflowManager(
    feature_description=feature,
    enable_hitl=True  # ← This enables pausing!
)

# Run workflow - will pause for human approval at checkpoints
result = manager.run_with_hitl_checkpoints()
```

**What happens:**
1. Architect designs → 🛑 PAUSED for approval
2. Human reviews and approves → Workflow resumes
3. Developer implements → 🛑 PAUSED for feedback
4. Human reviews → Workflow resumes
5. Reviewer validates → Complete

---

### Example 2: Resume from Checkpoint

Long-running task got interrupted? Resume from where you left off:

```python
manager = PausableWorkflowManager(feature, enable_hitl=True)

# List available saved checkpoints
checkpoints = manager.list_available_checkpoints()
# Output: ['architecture_20240524_160000', 'implementation_20240524_165000']

# Resume from specific checkpoint
output = manager.resume_from_checkpoint('architecture_20240524_160000')
# Workflow continues from this point, with human context preserved
```

---

### Example 3: Request Modifications

Sometimes the AI needs to change its output based on human feedback:

```python
modifications = coordinator.request_modifications(
    current_output="Current architecture: Use monolithic approach",
    what_to_modify="Should we use microservices instead?"
)
# Human provides: "Yes, use microservices for scalability"
# Workflow can then integrate this feedback
```

---

## Architecture Diagram

```
┌─────────────────────────────────────────────────┐
│         PausableWorkflowManager                  │
│    (Wraps CrewAI with HITL capabilities)        │
└────────────┬────────────────────────────────────┘
             │
             ├─→ run_with_hitl_checkpoints()
             │       ├─ Execute Architect Task
             │       ├─ Create Checkpoint
             │       ├─ request_human_approval()  ⏸️ PAUSED HERE
             │       ├─ Execute Developer Task
             │       ├─ Create Checkpoint
             │       ├─ request_human_approval()  ⏸️ PAUSED HERE
             │       └─ Execute Reviewer Task
             │
             ├─→ list_available_checkpoints()
             │
             ├─→ resume_from_checkpoint(id)
             │
             └─→ save_workflow_state()

┌─────────────────────────────────────────────────┐
│         HITLCoordinator                          │
│    (Manages checkpoints and human requests)      │
└────────────┬────────────────────────────────────┘
             │
             ├─→ create_checkpoint()
             │       → Saves to .hitl_checkpoints/
             │
             ├─→ request_human_approval()
             │       → Pauses until human responds
             │
             ├─→ load_checkpoint()
             │       → Recovers saved workflow state
             │
             └─→ list_checkpoints()
                     → Shows all saved states
```

---

## When to Use HITL

### ✅ USE HITL for:
- **Long workflows** (>30 min): Let humans review progress
- **High-risk decisions**: Authentication, payments, data deletion
- **Compliance requirements**: Financial, healthcare, legal processes
- **Cross-team approval**: Design review, stakeholder sign-off
- **External dependencies**: Waiting for 3rd-party APIs or human teams

### ❌ SKIP HITL for:
- **Real-time systems**: Where latency matters (e.g., chat, live updates)
- **Low-risk operations**: Auto-scaling, cache invalidation
- **Simple tasks**: Under 30 seconds to complete
- **Fully autonomous systems**: Where humans shouldn't be in the loop

---

## Configuration

### Enable/Disable HITL

```python
# With HITL (pauses at checkpoints)
manager = PausableWorkflowManager(feature, enable_hitl=True)

# Without HITL (runs straight through like original POC)
manager = PausableWorkflowManager(feature, enable_hitl=False)
```

### Set Timeout for Long Tasks

```python
manager.pause_for_long_running_task(
    task_name="data_processing",
    estimated_duration="2 hours",
    ask_user="Continue now or reschedule for after hours?"
)
```

---

## Testing

Run the test suite:

```bash
python test_hitl_workflow.py
```

**Tests cover:**
- ✅ Checkpoint creation and disk persistence
- ✅ Checkpoint recovery (resume from saved state)
- ✅ HITL request logging (for audit trails)
- ✅ Workflow state management
- ✅ Multi-agent checkpoint sequences

---

## Demo Usage

### Interactive Demo

```bash
python main_with_hitl.py
```

Menu options:
1. **Basic Workflow** - Original POC without HITL
2. **HITL Workflow** - With human checkpoints
3. **Checkpoint Recovery** - Resume from saved state
4. **Run All Demos** - See everything

### Non-Interactive Demo (for CI/scripts)

```bash
python -c "from main_with_hitl import run_simple_hitl_demo; run_simple_hitl_demo()"
```

---

## File Descriptions

### `hitl_coordinator.py` (319 lines)
**Purpose:** Checkpoint creation and human request management

**Key classes:**
- `WorkflowCheckpoint` - Represents saved workflow state
- `HITLRequest` - Represents human intervention request  
- `HITLCoordinator` - Manages checkpoints and pausing

**Key methods:**
- `create_checkpoint()` - Save workflow state
- `request_human_approval()` - Pause and ask human
- `load_checkpoint()` - Resume from saved state

---

### `pausable_workflow.py` (250 lines)
**Purpose:** Integrate HITL with CrewAI workflow

**Key class:**
- `PausableWorkflowManager` - Wraps CrewAI Crew with pause/resume

**Key methods:**
- `run_with_hitl_checkpoints()` - Run workflow with pauses
- `request_architecture_approval()` - Ask about design
- `request_implementation_feedback()` - Ask about code
- `resume_from_checkpoint()` - Continue from saved state

---

### `main_with_hitl.py` (231 lines)
**Purpose:** Demo showing how to use HITL

**Demos:**
1. `demonstrate_basic_workflow()` - Original behavior
2. `demonstrate_hitl_workflow()` - With pauses
3. `demonstrate_checkpoint_recovery()` - Resume capability

---

### `test_hitl_workflow.py` (356 lines)
**Purpose:** Comprehensive test suite

**Test classes:**
- `TestHITLCoordinator` - Tests checkpoint system
- `TestPausableWorkflowManager` - Tests pause/resume
- `TestLongRunningWorkflowScenario` - Integration tests

**Coverage:** Checkpoints, recovery, state persistence, multi-agent sequences

---

## Workflow State Files

After running a workflow with HITL, check these files:

### `.hitl_checkpoints/` directory
```
architecture_20240524_160000.json
    {
      "checkpoint_id": "architecture_20240524_160000",
      "task_name": "architecture",
      "agent_role": "Software Architect",
      "task_output": "...",
      "timestamp": "2024-05-24T16:00:00",
      "approval_status": "pending"
    }

hitl_request_001.json
    {
      "request_id": "hitl_request_001",
      "request_type": "approval",
      "task_context": "...",
      "required_decision": "...",
      "created_at": "2024-05-24T16:00:30"
    }
```

### `workflow_state.json`
```json
{
  "feature_description": "...",
  "status": "completed",
  "task_results": {...},
  "human_approvals": {
    "architecture": "Approved - proceed with implementation",
    "implementation": "Looks good"
  },
  "final_result": "..."
}
```

---

## Next Steps & Future Enhancements

### Phase 1 (Current)
- ✅ Checkpoint creation and disk persistence
- ✅ Human approval requests
- ✅ Workflow resume capability

### Phase 2 (Planned)
- 🔜 Web dashboard for reviewing checkpoints
- 🔜 Email/Slack notifications for approval requests
- 🔜 Time-based auto-approval (if no response after N hours)
- 🔜 Collaborative feedback (multiple reviewers)

### Phase 3 (Future)
- 🔜 Integration with project management tools (Jira, Azure DevOps)
- 🔜 Audit trail and compliance reporting
- 🔜 API endpoint for programmatic approval
- 🔜 Role-based access control (RBAC)

---

## Troubleshooting

### Checkpoint Not Found
```
❌ Checkpoint not found: architecture_20240524_160000
```
**Solution:** List available checkpoints with `list_available_checkpoints()`

### Workflow Pauses Indefinitely
```
🔴 WORKFLOW PAUSED - HUMAN APPROVAL REQUIRED
[No response from human for 1+ hour]
```
**Solution:** Implement timeout with auto-approval or escalation

### Lost Approval History
```
❌ Workflow state missing approval decisions
```
**Solution:** Check `.hitl_checkpoints/` directory for JSON files with approval history

---

## Questions?

Refer to the code comments in:
- `hitl_coordinator.py` - HITL mechanics
- `pausable_workflow.py` - Integration details
- `main_with_hitl.py` - Usage examples

Or run the tests to see expected behavior:
```bash
python test_hitl_workflow.py -v
```
