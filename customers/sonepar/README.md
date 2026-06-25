# AI Transformation Vision

This repository contains our vision, architecture diagrams, governance model, and implementation plan to transform our software development process using AI.

## Vision

We’re transforming how we build and maintain software by moving to an AI-augmented development process.

Instead of manually writing code, we’ll define clear intent and leverage specialized AI agents to generate code, tests, documentation, and architecture. Our developers will shift from being individual coders to orchestrators and reviewers — focusing on system design, complex problem solving, and quality oversight.

This approach will cover the full lifecycle:
- **Idea & R&D Intake** — turning business ideas and research concepts into working prototypes rapidly
- **New Development** — accelerating feature delivery through AI-assisted implementation
- **Production Issue Response** — automatically analyzing production problems, reproducing issues, and generating fixes

The end goal is faster delivery, higher code consistency, fewer production issues, and engineers spending their time on high-value work instead of repetitive tasks.

## Architecture Diagrams

Visual depictions of how AI-augmented development flows through the SDLC, from intake to production.

- **[Lifecycle Overview](../../diagrams/lifecycle-overview.md)** — Main diagram. End-to-end vision showing intake, AI-augmented build, and production phases with feedback loops.
- [Early-Adoption Lifecycle](../../diagrams/lifecycle-early-adoption.md) — The practical starting posture with developer-led implementation and a phased rollout roadmap.
- [Intake Detail](../../diagrams/intake-detail.md) — Drill-down on the AI Refinement Agent's iterative loop with the requestor over Microsoft Teams.

## Repository Structure

- [`/diagrams`](../../diagrams/) - Architecture diagrams (Mermaid)
- [`/workflow-poc`](../../workflow-poc/) - Workflow runner + admin console backend (LangGraph orchestration)
- [`VISION.md`](../../VISION.md) - Full vision document
- [`GOVERNANCE.md`](./GOVERNANCE.md) - Governance and security policies
- [`IMPLEMENTATION.md`](./IMPLEMENTATION.md) - Phased rollout plan
- [`ROI.md`](./ROI.md) - Cost, benefits, and metrics
- [`AI-WORKFLOW.md`](../../AI-WORKFLOW.md) - Framework research and comparison
- [`POC-SETUP.md`](../../POC-SETUP.md) - Setup guide for proof of concept

## Getting Started

### Research Phase
See [`AI-WORKFLOW.md`](../../AI-WORKFLOW.md) for the AI agent framework selection and the LangGraph orchestration approach.

### Running the stack
The working implementation lives in `/workflow-poc` (LangGraph workflow runner +
admin console backend) with a React admin console in `/admin-console-ui`. Bring up
the full stack — API, UI, and runner — with Docker from the repository root:
```bash
docker compose up -d --build
```

See [`workflow-poc/README.md`](../../workflow-poc/README.md) for module details and local-development instructions.

This is a living document. All diagrams are built with Mermaid for easy collaboration and version control.
