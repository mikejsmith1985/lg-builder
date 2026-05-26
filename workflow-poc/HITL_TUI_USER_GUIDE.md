# HITL TUI User Guide

Interactive Terminal UI for real-time approval of Human-In-The-Loop decisions in AI workflows.

## Overview

The HITL TUI (Human-In-The-Loop Terminal User Interface) provides an **interactive dashboard** for operators to review and approve agent checkpoint decisions in real-time. Built with the Rich library, it offers a professional terminal interface with keyboard shortcuts for rapid approval workflows.

**Key Features:**
- Real-time checkpoint monitoring with configurable polling
- Approve/Reject/Modify decisions with structured notes
- Automatic audit trail logging (JSONL format for compliance)
- Graceful shutdown with session statistics
- Keyboard-driven workflow for efficiency

## Installation

### Prerequisites
- Python 3.10 or higher
- pip package manager

### Install Dependencies

```bash
cd workflow-poc
pip install -r requirements.txt
```

This installs:
- `rich>=13.0.0` — Terminal UI framework
- `crewai` — AI workflow orchestration
- All other POC dependencies

## Quick Start

The HITL TUI is designed for **dual-terminal operation**: one terminal for the interactive UI, and another for the workflow runner.

### Terminal 1: Start HITL Interactive UI

```bash
cd workflow-poc
python hitl_tui_main.py
```

This starts the approval dashboard. It will monitor `.hitl_checkpoints/` directory for pending approvals.

### Terminal 2: Start Workflow Runner

```bash
cd workflow-poc
python continuous_live_runner.py
```

This runs the AI workflow, which pauses at checkpoints and waits for human approval.

### Operator Workflow

1. **Terminal 2** executes AI workflow tasks
2. When a task requires human approval, it creates a checkpoint file
3. **Terminal 1** detects the new checkpoint and displays it in the pending approvals list
4. Operator reviews the checkpoint details (press `v` to view)
5. Operator approves (`a`), rejects (`r`), or modifies (`m`) with notes
6. **Terminal 2** resumes workflow with the human decision
7. All approvals logged to `.hitl_audit_trail.jsonl` for compliance

## Features

### Real-Time Checkpoint Monitoring

The TUI polls the checkpoint directory every 2 seconds (configurable) for new pending approvals. No manual refresh required — the dashboard updates automatically.

### Approve/Reject/Modify Decisions

Each checkpoint can be:
- **Approved** — Workflow proceeds with agent's proposed action
- **Rejected** — Workflow stops or takes alternative path
- **Modified** — Workflow proceeds with operator's changes (notes field stores modifications)

### Audit Trail Logging

Every approval decision is automatically logged to `.hitl_audit_trail.jsonl` in **JSON Lines** format:

```json
{"timestamp": "2024-01-15T10:30:45.123456", "checkpoint_id": "task_analysis_20240115_103040_123456", "decision": "approved", "notes": "Verified analysis is correct", "audit_entry_type": "approval"}
{"timestamp": "2024-01-15T10:32:10.654321", "checkpoint_id": "gap_identification_20240115_103205_654321", "decision": "modified", "notes": "Added business context to gap analysis", "audit_entry_type": "approval"}
```

This format is:
- **Parsable** by compliance tools (one JSON object per line)
- **Streamable** for real-time log aggregation
- **Immutable** (append-only audit log)

### Graceful Shutdown

Press **Ctrl+C** to exit gracefully. The TUI:
1. Logs final session statistics to audit trail
2. Saves any pending UI state
3. Exits cleanly without data loss

## Keyboard Shortcuts

| Key | Action |
|-----|--------|
| `v` | **View** checkpoint detail panel |
| `a` | **Approve** selected checkpoint |
| `r` | **Reject** selected checkpoint |
| `m` | **Modify** checkpoint with notes |
| `q` | **Quit** the TUI (graceful shutdown) |
| `↑` / `↓` | Navigate pending approvals list |
| `Enter` | Select/confirm action |

## Command-Line Options

### Basic Usage

```bash
python hitl_tui_main.py
```

Uses defaults:
- Checkpoint directory: `.hitl_checkpoints/`
- Poll interval: 2 seconds
- Audit log: `.hitl_audit_trail.jsonl`

### Custom Configuration

```bash
python hitl_tui_main.py --checkpoint-dir /path/to/checkpoints --poll-interval-seconds 1.0
```

**Available Options:**

- `--checkpoint-dir <path>` — Directory to monitor for checkpoint files (default: `.hitl_checkpoints`)
- `--poll-interval-seconds <float>` — How often to scan for new checkpoints (default: `2.0`)
- `--audit-log-file <path>` — Path to JSONL audit trail file (default: `.hitl_audit_trail.jsonl`)
- `--auto-start-runner` — Automatically start workflow runner in background (future feature)

### Examples

**Fast polling for development:**
```bash
python hitl_tui_main.py --poll-interval-seconds 0.5
```

**Custom checkpoint location:**
```bash
python hitl_tui_main.py --checkpoint-dir /shared/team_checkpoints
```

**Custom audit log path:**
```bash
python hitl_tui_main.py --audit-log-file /compliance/audit_logs/hitl_$(date +%Y%m%d).jsonl
```

## Troubleshooting

### "No pending approvals found"

**Cause:** Checkpoint directory is empty or workflow runner isn't creating checkpoints.

**Solution:**
1. Verify workflow runner is running in Terminal 2
2. Check checkpoint directory exists: `ls -la .hitl_checkpoints/`
3. Ensure workflow is configured to require human approval

### Checkpoint files not updating

**Cause:** File permissions issue or disk full.

**Solution:**
1. Check file permissions: `ls -l .hitl_checkpoints/`
2. Verify disk space: `df -h`
3. Check audit log for write errors

### Ctrl+C doesn't exit cleanly

**Cause:** Signal handler not registered or blocked by terminal.

**Solution:**
1. Try pressing `q` to quit via keyboard shortcut
2. If frozen, use `Ctrl+\` (SIGQUIT) as last resort
3. Check terminal emulator settings

## Best Practices

### Security

- **Never commit `.hitl_audit_trail.jsonl`** to version control (contains approval decisions)
- Store audit logs in secure, append-only storage for compliance
- Use role-based access control for operators running the TUI

### Performance

- **Adjust poll interval** based on workflow urgency:
  - Development: 0.5-1 second for rapid iteration
  - Production: 2-5 seconds to reduce file system load
  - Long-running batch: 10+ seconds for overnight workflows

### Compliance

- **Archive audit logs regularly** (daily or weekly)
- Include operator identity in approval notes for accountability
- Set up log aggregation (e.g., Splunk, ELK stack) for centralized audit trails

## Integration with Workflows

### Checkpoint Creation (Workflow Side)

In your workflow code:

```python
from hitl_coordinator import HITLCoordinator

coordinator = HITLCoordinator(checkpoint_directory=".hitl_checkpoints")

# After task execution
checkpoint = coordinator.create_checkpoint(
    task_name="gap_analysis",
    agent_role="Gap Analyst",
    task_output=analysis_result,
    requires_approval=True
)

# Wait for human approval
coordinator.wait_for_approval(checkpoint.checkpoint_id, timeout_seconds=3600)
```

### Approval Retrieval (Workflow Side)

```python
# Check approval status
approval_status = coordinator.get_approval_status(checkpoint.checkpoint_id)

if approval_status == "approved":
    # Continue workflow
    pass
elif approval_status == "modified":
    # Use human feedback
    human_notes = coordinator.get_human_feedback(checkpoint.checkpoint_id)
    # Adjust task output based on notes
else:
    # Handle rejection
    pass
```

## FAQ

**Q: Can multiple operators run the TUI simultaneously?**
A: Yes! Each operator can run their own TUI instance pointing to a shared checkpoint directory. File locking prevents approval conflicts.

**Q: What happens if the TUI crashes?**
A: Pending approvals remain in checkpoint files. Restart the TUI and it will pick up where it left off. No data loss.

**Q: Can I automate approvals for certain tasks?**
A: Not via the TUI (that defeats the purpose of human-in-the-loop). Configure workflow runner to skip HITL for low-risk tasks instead.

**Q: How do I export audit logs for compliance reporting?**
A: The JSONL format is ready for import into compliance tools. Use `jq` for quick queries:
```bash
# Count approvals by decision type
cat .hitl_audit_trail.jsonl | jq -r '.decision' | sort | uniq -c

# Extract all rejected checkpoints
cat .hitl_audit_trail.jsonl | jq 'select(.decision == "rejected")'
```

**Q: Does the TUI work on Windows?**
A: Yes! The Rich library supports Windows, Linux, and macOS terminals.

## Support

For issues or feature requests:
1. Check this guide first
2. Review `.hitl_audit_trail.jsonl` for error entries
3. File a GitHub issue with:
   - Your command-line invocation
   - Checkpoint directory contents (sanitized)
   - Audit log excerpt (sanitized)

## Advanced Usage

### Log Rotation

Set up daily log rotation for audit trails:

```bash
# Add to crontab
0 0 * * * mv .hitl_audit_trail.jsonl .hitl_audit_trail.$(date -d yesterday +\%Y\%m\%d).jsonl && touch .hitl_audit_trail.jsonl
```

### Monitoring

Track TUI health with systemd or supervisord:

```ini
[program:hitl_tui]
command=python hitl_tui_main.py --poll-interval-seconds 2
directory=/path/to/workflow-poc
autostart=true
autorestart=true
stderr_logfile=/var/log/hitl_tui.err.log
stdout_logfile=/var/log/hitl_tui.out.log
```

### Custom Checkpoint Directories per Environment

```bash
# Development
python hitl_tui_main.py --checkpoint-dir .hitl_checkpoints_dev

# Staging
python hitl_tui_main.py --checkpoint-dir /shared/staging/checkpoints

# Production
python hitl_tui_main.py --checkpoint-dir /secure/production/checkpoints --audit-log-file /audit/hitl_prod.jsonl
```
