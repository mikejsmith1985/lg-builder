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

### Changed

### Fixed

### Removed
