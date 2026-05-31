# HITL TUI Implementation Plan (Issue #24)

## Overview
Build interactive Python Terminal UI for real-time HITL approval during continuous runner execution. Three core modules + comprehensive test suite + documentation.

**Scope:** 3 source files (~550 lines) + 3 test files (~400 lines) + updates to docs + requirements.txt

---

## Execution Strategy

### Phase 1: TDD Red-Green-Refactor (Parallel with autopilot_fleet)

**Agent 1: hitl_ui_server.py + test_hitl_ui_server.py**
- `HITLUIServer` - checkpoint polling, approval persistence, atomic file I/O
- 20 unit tests covering polling, persistence, file safety, history tracking

**Agent 2: hitl_tui.py + test_hitl_tui.py**
- `HITLTerminalUI` - Rich-based dashboard, state machine, keyboard input
- 15 unit tests covering rendering, state transitions, input handling

**Agent 3: hitl_tui_main.py + test_hitl_tui_integration.py + docs**
- `HITLTUILauncher` - CLI parsing, lifecycle, audit logging
- 8 integration tests (end-to-end checkpoint → approval flow)
- Update requirements.txt, CHANGELOG.md, README.md, create user guides

---

## Success Criteria

- ✅ 43 tests passing (20+15+8)
- ✅ Zero code quality violations
- ✅ All modules self-documenting (<40 line functions, no single-letter vars)
- ✅ Documentation complete
- ✅ Manual smoke test: create checkpoint → UI detects → approve → file updates
