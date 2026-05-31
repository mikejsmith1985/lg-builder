## 🎯 Overview

Extend the continuous live runner with an **interactive Python Terminal UI (TUI)** that allows humans to be HITL during real-time workflow execution. Operators can monitor ServiceNow→LangGraph→Jira workflows and approve/reject/modify decisions at checkpoints without needing to edit checkpoint files manually.

**Status:** Not Yet Started  
**Depends on:** #9 (POC-9 integration) - continuous runner already operational  
**Type:** New Feature (UI layer on top of existing HITL framework)

---

## 📋 Problem Statement

The current continuous runner (`continuous_live_runner.py`) is fully autonomous:
```
ServiceNow Ticket → LangGraph Validator → Jira Issue → Done
                    (no human input)
```

For high-stakes workflows (security, compliance, major decisions), we need human oversight:
```
ServiceNow Ticket → LangGraph Validator → 🛑 HITL UI PAUSES HERE
                                          👤 Human reviews in TUI
                                          ✅ Approves/Rejects/Modifies
                                          ▶️ Runner resumes with feedback
                                          → Jira Issue → Done
```

**Current workarounds are manual:**
- Edit `.hitl_checkpoints/*.json` files by hand
- Restart runner with modified decisions
- Poor UX; error-prone; not scalable

---

## ✅ Solution: Interactive HITL TUI

### Core Capabilities (3 modules)

#### 1. **hitl_ui_server.py** (120 lines)
Background service that:
- Polls `.hitl_checkpoints/` directory for pending approvals
- Exposes checkpoint state via in-memory cache
- Writes approval decisions back to checkpoint files
- Tracks approval history

#### 2. **hitl_tui.py** (250 lines)
Interactive terminal UI using `rich` library:
- **Dashboard**: Real-time table of pending approvals
  - Checkpoint ID | Agent Role | Task | Status | Timestamp
- **Detail View**: Click to expand and see full agent output
- **Action Panel**: Buttons to approve/reject/modify
- **Input Dialog**: Text input for modification notes
- **History Panel**: Recent approvals with timestamps

#### 3. **hitl_tui_main.py** (180 lines)
Launcher script:
- Start TUI in terminal
- Optionally fork background continuous runner
- Manage graceful shutdown
- Log all approvals to audit trail

---

## 🧪 Test Coverage (40+ tests)

### New Test Files
- **test_hitl_ui_server.py** (20 tests) - Checkpoint polling, approval submission, history tracking
- **test_hitl_tui.py** (15 tests) - UI state rendering, keyboard input, dialogs
- **test_hitl_tui_integration.py** (8 tests) - End-to-end checkpoint → approval flow

---

## 🚀 Workflow Integration

### How It Works

1. **Start the TUI** (terminal window 1)
   ```bash
   python hitl_tui_main.py --poll-interval 2
   ```

2. **Start continuous runner** (terminal window 2)
   ```bash
   python continuous_live_runner.py --auto-resume-not-ready false
   ```

3. **Human monitors TUI** and approves decisions in real-time

4. **Approval Flow**
   - Runner creates checkpoint
   - UI detects it (polls every 2s)
   - UI displays pending approval
   - Human reviews & types approval
   - UI writes to checkpoint file
   - Runner reads approval & resumes

---

## 📦 Dependencies

Add to `requirements.txt`:
```
rich>=13.0.0      # TUI rendering - pure Python, no external deps
```

---

## 🎯 Success Criteria

| Criteria | Definition |
|----------|-----------|
| **Real-time Monitoring** | UI updates within 2 seconds of checkpoint creation |
| **Human Approval** | Operator can approve/reject/modify in <30 seconds |
| **Persistence** | All approvals logged to checkpoint files |
| **Zero Manual Editing** | No `.json` file editing required |
| **Test Coverage** | 40+ tests, 100% pass rate |
| **Documentation** | TUI instructions + 2 walkthroughs |
| **Demo Ready** | Can demo with real ServiceNow + Jira |

---

## 🧠 Design Notes

### Why TUI over Web Dashboard?
- **TUI is faster to implement** (this sprint)
- **DevOps-friendly** - runs in SSH terminal without browser
- **Web dashboard** can be Phase 2
- Both can coexist - share same `hitl_ui_server.py` backend

### Checkpoint File Safety
- UI reads from disk, writes atomically with `.tmp` → `.json` rename
- Multiple readers (UI + runner) safe via OS-level file locking
- Audit trail preserved (all decisions timestamped)

---

## 📊 Metrics

| Metric | Target |
|--------|--------|
| Code | 550 lines (modules) + 250 lines (tests) |
| Tests | 40+ unit + integration tests |
| Pass Rate | 100% |
| Documentation | 2 guides + updated README |
| Time to Approve | <30 seconds (human + system) |
| UI Latency | <2 seconds (checkpoint detect to display) |

---

## 🔄 Dependencies & Merge

- ✅ Requires #9 (POC-9 continuous runner) to be merged first
- ✅ Reuses `hitl_coordinator.py` from PR #6
- ✅ No breaking changes

---

## 📋 Type of Change

- [x] New feature (UI layer on existing HITL framework from #6)
- [ ] Breaking change
- [ ] Bug fix
- [ ] Documentation only
