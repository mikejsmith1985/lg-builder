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

### Changed

### Fixed

### Removed
