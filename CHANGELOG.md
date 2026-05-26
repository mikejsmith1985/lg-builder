# Changelog — DBAI

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Forge Workflow initialized with Forge Terminal Workflow Architect
- Added AI/Agentic Coding Pitfalls and Forge Terminal Mitigations document
- **[POC-9.1]** Comprehensive Pydantic schemas for SDLC Intake & Validation workflow
  - TicketState model as central state container for workflow orchestration
  - ValidationResult, GapAnalysisResult, NormalizedTicketData, JiraContent models
  - Agent input/output contracts for type-safe agent communication
  - WorkflowStatus enum with 9 workflow phases (INTAKE → COMPLETED)
  - 36 comprehensive unit tests covering all schema models and workflows
  - Support for complete workflow: intake → normalize → validate → gap analysis → HITL → Jira creation
- **[POC-9.2]** API-hosted agent service scaffolding for Azure Functions / App Service
  - BaseAgentService abstract base class with health checks, authentication, security boundaries
  - Concrete implementations: IntakeAgentService, ValidatorAgentService, GapAgentService, JiraAgentService
  - FastAPI application wrapper (AgentServiceApplication) with standard HTTP endpoints
  - AuthenticationHandler for Bearer token validation and Azure AD integration
  - SecurityBoundary for request size validation and sensitive data sanitization
  - Four standard endpoints: POST /process, GET /health, GET /ready, GET /info
  - Comprehensive hosting and security documentation (AGENT_HOSTING_SECURITY.md)
  - Deployment guide for Azure Functions with managed identities
  - 29 comprehensive unit tests covering all agent services, authentication, security
  - Support for dev/staging/production environments with different auth policies
  - Factory function for creating agent services with correct configuration
- **[POC-9.3]** Requirements Validator Agent with deterministic + LLM-ready enforcement
  - Added `validator_logic.py` with rule-based DoR evaluation for all 4 criteria
  - Added configurable constraint rules (API dependencies, data volume, compliance/security)
  - Added optional LLM structured validation path using `ValidationResult.model_json_schema()`
  - Added conservative merge strategy to combine rule-based and LLM validation decisions
  - Updated `ValidatorAgentService` to use the new orchestrated validator implementation
  - Added realistic sample ServiceNow-like ticket fixtures (ready and not-ready cases)
  - Added `test_validator_logic.py` to verify DoR coverage, determinism, extensibility, and schema usage
  - Expanded test coverage; full `workflow-poc` suite now passes with validator enhancements
- **[POC-9.4]** Requirements Gap Agent with targeted clarification generation
  - Added `gap_logic.py` with deterministic gap-question generation from missing DoR criteria
  - Enforced max 4 questions and non-duplication when ticket text already contains criterion details
  - Added focus coverage for business impact, edge cases, permissions, and workflow paths
  - Added explicit JSON-array-of-strings output (`questions_json_array`) for PO-ready prompts
  - Updated `GapAgentService` to use shared gap logic and return both structured + JSON-array question outputs
  - Added realistic incomplete ticket fixtures in `gap_sample_incomplete_tickets.json`
  - Added `test_gap_logic.py` and expanded `test_agent_service.py` coverage for gap behavior
  - Full `workflow-poc` suite passes with 112 tests
- **[POC-9.5]** Jira Creation Agent for developer-ready story output
  - Added `jira_logic.py` with deterministic Jira story composition from validated requirements
  - Enforced full Jira markdown structure with required sections for business context, user story, scope, criteria, and edge cases
  - Added handling for both original ticket content and Product Owner response clarifications
  - Added structured JiraContent generation with actionable acceptance criteria and constraints
  - Updated `JiraAgentService` to use shared composer logic instead of placeholder templates
  - Added realistic validated ticket fixtures in `jira_sample_validated_tickets.json`
  - Added `test_jira_logic.py` and expanded `test_agent_service.py` Jira coverage
  - Full `workflow-poc` suite passes with 117 tests
- **[POC-9.6]** ServiceNow Intake Agent with API fetch and normalization
  - Added `intake_logic.py` with ServiceNow API client, ticket not-found handling, and payload normalizer
  - Implemented authenticated ServiceNow fetch flow for ticket number or sys_id lookups
  - Added normalization that removes UI boilerplate/presentation noise and maps fields into internal schema
  - Updated `IntakeAgentService` to fetch from ServiceNow API, normalize payloads, and surface API/missing-ticket errors
  - Added realistic ServiceNow raw ticket fixture in `servicenow_sample_raw_ticket.json`
  - Added `test_intake_logic.py` plus expanded intake service tests for success and failure paths
  - Full `workflow-poc` suite now passes with 123 tests
- **[POC-9.7]** LangGraph-style orchestration and workflow state management
  - Added `langgraph_orchestrator.py` with a thin orchestration layer independent from agent business logic
  - Added external checkpointer contract with file-backed implementation for persistent workflow state
  - Implemented conditional routing between ready (`Jira`) and not-ready (`Gap + HITL interrupt`) paths
  - Implemented interrupt/resume flow for Product Owner review and follow-up validation
  - Added explicit workflow error transitions and persisted error state handling
  - Added `test_langgraph_orchestrator.py` to validate state persistence, routing, interrupt/resume, and error transitions
  - Full `workflow-poc` suite now passes with 127 tests
- **[POC-9.8]** ServiceNow integration via webhook and polling
  - Added `servicenow_integration.py` with webhook intake authentication, polling intake, and TicketState transformation
  - Extended `ServiceNowApiClient` with `fetch_recent_tickets(limit, query)` for polling-based ingestion
  - Added payload boundary checks for webhook input and optional HMAC signature verification (`X-ServiceNow-Signature`)
  - Added observability logging for inbound webhook and polling ticket ingestion paths
  - Added `servicenow_integration_sample_tickets.json` realistic fixtures for webhook + polling scenarios
  - Added `test_servicenow_integration.py` covering webhook success/failure, polling flow, transformation, logging, and end-to-end samples
  - Full `workflow-poc` suite now passes with 132 tests
- **[POC-9.9]** Jira API integration and issue creation wiring
  - Added `jira_integration.py` with authenticated Jira REST client, field mapping, and project assignment support
  - Added `JiraIssueCreator` to create Jira issues from composed markdown content and return issue ID/URL
  - Updated `JiraAgentService` to support API-backed issue creation and include `jira_issue_id` in service responses
  - Updated `LangGraphWorkflowOrchestrator` to persist `jira_issue_id`, `jira_issue_url`, and Jira creation timestamp in workflow state
  - Added `test_jira_integration.py` plus Jira service/orchestrator test updates for API creation and state propagation
  - Full `workflow-poc` suite now passes with 137 tests
- **[POC-9.10]** End-to-end hardening, observability, and leadership demo support
  - Added `test_end_to_end_workflow.py` to validate happy path (ServiceNow → ready → Jira) and not-ready resume path (ServiceNow → gap → resume → Jira)
  - Added `observability.py` with provider-aware trace sinks for logging, LangSmith-style, and Application Insights-style envelopes
  - Updated `langgraph_orchestrator.py` to emit workflow trace events across start, validation, gap interruption/resume, Jira completion, and error transitions
  - Added `demo_leadership_walkthrough.py` and `test_demo_leadership_walkthrough.py` for deterministic leadership walkthrough execution and persisted demo results
  - Added `LEADERSHIP_DEMO.md` documenting demo steps, outcomes, and error handling/retry path guidance
  - Updated `workflow-poc/README.md` with leadership walkthrough entry point
- **[POC-9.11]** Live integration bootstrap and continuous runner defaults
  - Added `runtime_env_bootstrap.py` to infer Jira and ServiceNow base URLs from local vault metadata without reading secret values
  - Added ServiceNow dev-admin env alias support (`SNOW_DEV_ADMIN_URL`, `SNOW_DEV_ADMIN_USERNAME`, `SNOW_DEV_ADMIN_PASSWORD`) for live runner compatibility
  - Updated `demo_leadership_walkthrough.py` with `--mode {auto,real,demo}` and auto-mode fallback logic based on live integration readiness
  - Added `continuous_live_runner.py` for continuous ServiceNow polling, workflow execution, and optional auto-resume of not-ready tickets
  - Added tests for runtime bootstrap behavior, walkthrough mode selection, and bounded continuous runner iteration logic
  - Updated `workflow-poc/README.md` and `workflow-poc/LEADERSHIP_DEMO.md` with auto mode and continuous runner commands
- **[POC-9.12]** HITL Terminal UI for interactive approval workflow
  - **REBUILT** `hitl_ui_server.py` using TDD methodology with complete test-first implementation
    - Added `HITLApprovalRequest` dataclass for structured checkpoint metadata
    - Added `HITLDecision` enum with APPROVE/REJECT/MODIFY options
    - Added `HITLUIServer` class with checkpoint monitoring and atomic approval persistence
    - Implemented `get_pending_approvals()` to scan checkpoint directory for pending status
    - Implemented `submit_approval()` with atomic file writes (temp → rename pattern)
    - Implemented `get_approval_history()` with timestamp-based sorting and limit parameter
    - Added private methods: `_load_checkpoint()`, `_save_checkpoint()`, `_parse_checkpoint_to_approval_request()`
    - All public methods have comprehensive docstrings readable by non-developers
    - All functions ≤40 lines following Forge Workflow code quality standards
    - No single-letter variables except loop indices
    - Boolean fields use is/has/can/should prefix convention
    - Magic numbers replaced with named constants (DEFAULT_CHECKPOINT_DIR)
  - Added `test_hitl_ui_server.py` with 21 comprehensive unit tests covering:
    - Dataclass creation and enum values
    - Server initialization and directory creation
    - Pending approval scanning with status filtering
    - Approval submission with atomic writes and timestamp recording
    - Approval history retrieval with sorting and limiting
    - Checkpoint loading/saving with error handling
    - Malformed JSON resilience (returns empty dict instead of crashing)
    - Atomic write verification (no orphaned .tmp files)
  - Added `hitl_tui.py` with Rich-based terminal UI components (HITLUIState, HITLTerminalUI)
  - Implemented dashboard table, detail view panel, approval dialog, and history panel using Rich library
  - Added keyboard-driven input handling: v(view), a(approve), r(reject), m(modify), b(back), q(quit)
  - Added state management for pending approvals, history, and view selection (dashboard ↔ detail)
  - Added `test_hitl_tui.py` with 16 unit tests covering state initialization, rendering, input handling, and run loop
  - All functions refactored to <40 lines following code quality standards
  - Added `hitl_tui_main.py` launcher with CLI argument parsing, audit trail logging (JSONL format), and graceful shutdown handling
  - Added Rich-based terminal UI for real-time checkpoint monitoring and keyboard-driven approval workflow
  - Added `test_hitl_tui_integration.py` with 8 end-to-end integration tests covering checkpoint persistence, multi-iteration polling, concurrent approvals, audit trail logging, special character handling, graceful shutdown, CLI argument parsing, and directory auto-creation
  - Added `HITL_TUI_USER_GUIDE.md` with installation instructions, quick start guide, keyboard shortcuts, CLI options, troubleshooting, and best practices
  - Updated `requirements.txt` with `rich>=13.0.0` for terminal UI framework
  - Updated `workflow-poc/README.md` with HITL TUI dual-terminal workflow documentation
  - All approvals logged to `.hitl_audit_trail.jsonl` for compliance tracking with immutable audit trail
- **[POC-9.13]** Docker image definition and bootstrap entrypoint for containerized deployment
  - Added `Dockerfile` with Python 3.14-slim base, multi-stage build optimization, and non-root user (appuser)
  - Implemented `entrypoint.sh` bash script for Forge Vault credential bootstrap at container startup
  - Added validation steps: Vault config check → credential fetch → env sourcing → verification → cleanup → TUI launch
  - Security hardening: Vault tokens removed after use, credential file permissions restricted to 600
  - Added `.dockerignore` to exclude secrets, dev artifacts, and documentation from image layers
  - Added `DOCKER_USAGE.md` with build instructions, run examples, volume mount guidance, and troubleshooting
  - Container fetches credentials at runtime (never baked into image layers)
  - Volume mounts configured for `.hitl_checkpoints` and `.hitl_audit_trail` persistence
  - Ready for GitHub Actions build/push to GHCR and docker-compose multi-container orchestration

### Changed

### Fixed

### Removed
