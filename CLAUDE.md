# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Repository Purpose

This is a **documentation and planning repository** for AI transformation vision. It contains strategic documents outlining how to transform software development processes using AI-augmented workflows.

## Document Structure

The repository follows a clear document hierarchy:

- **README.md** - Overview and navigation
- **VISION.md** - Detailed transformation vision
- **GOVERNANCE.md** - AI governance policies, security, and compliance
- **IMPLEMENTATION.md** - Phased rollout plan (Phases 1-4)
- **ROI.md** - Cost analysis, benefits, and success metrics
- **AI-WORKFLOW.md** - Research links and workflow documentation
- **/workflow-poc** - Workflow runner + admin console backend (LangGraph orchestration; the original CrewAI POC was removed)
- **/diagrams** - Architecture diagrams (planned, not yet created)

## Key Concepts

This repository documents a three-phase AI transformation approach:
1. **Idea & R&D Intake** - Rapid prototyping from business ideas
2. **New Development** - AI-assisted feature implementation
3. **Production Issue Response** - Automated issue analysis and fixes

The vision shifts developers from individual coders to orchestrators and reviewers, focusing on system design and quality oversight.

## Working with This Repository

- All diagrams should be created using **Mermaid** syntax for version control and collaboration
- This is a **living document** - content should be kept up-to-date as the transformation progresses
- Documents are standalone and self-contained - each can be read independently
- No build tools or dependencies - this is pure documentation

## Governance Principles

When suggesting changes, respect these core principles documented in GOVERNANCE.md:
- Human oversight required for all AI outputs
- No sensitive data in public AI models
- Transparency and traceability in AI usage
- Enterprise-grade tools with zero-data-retention agreements

<!-- SPECKIT START -->
## Active Spec Kit Feature

- **Active feature**: Full Agent Configurability & Visibility
- **Plan**: `specs/002-agent-config-visibility/plan.md` (spec, research, data-model, contracts/, quickstart, tasks alongside)
- **Also in progress**: Point the Pipeline at Any Repository — `specs/001-point-to-any-repo/plan.md` (through tasks + analyze; not yet implemented)
- **Branch note**: both specs currently share `feature/point-to-any-repo`; 002 needs its own `feature/agent-config-visibility` before implementation (Article III).
<!-- SPECKIT END -->
